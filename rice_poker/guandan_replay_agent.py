"""Rule-based Guandan replay analysis agent."""

from __future__ import annotations

import argparse
import html
import json
import os
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

from .guandan_agent import (
    POKER_STRATEGY_GUIDE,
    load_guandan_skill_markdown,
    load_llm_config,
    parse_json_object,
    ranked_candidates,
)
from .guandan_llm_match import legal_candidates_for_scene, previous_from_trick
from .guandan_referee import RANKS, analyze_play, deck_counter, normalize_card, point_value, validate_game
from .guandan_simulator import DEFAULT_PLAYERS, partner_of, player_ids, sorted_cards, team_map


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = PROJECT_ROOT / "templates" / "guandan_replay_report.html"
DEFAULT_OUTPUT = PROJECT_ROOT / "out" / "guandan_replay_analysis.html"
DEFAULT_CARD_ASSET_DIR = PROJECT_ROOT / "assets" / "poker_cards"
MAX_ANALYSIS_CHARS = 200
VALID_RATINGS = {"good", "bad", "unable"}
DEFAULT_REPLAY_PROVIDER = "deepseek"
DEFAULT_REPLAY_MODEL: str | None = None
REPLAY_HEART_LEVEL_FACE_WEIGHT = 3.0
SELF_CHECK_NO_DISTINCT_TEXT = "自检修正：没有找到不同且更优的合法建议，不能把同一手牌判为差。"


def extract_game(data: dict[str, Any]) -> dict[str, Any]:
    nested = data.get("game")
    if isinstance(nested, dict) and "initialHands" in nested:
        return nested
    if "initialHands" in data and "rounds" in data:
        return data
    raise ValueError("input JSON does not look like a Guandan hand record")


def should_skip_legacy_invalid_pass(round_item: dict[str, Any], validation: dict[str, Any]) -> tuple[bool, list[str]]:
    if str(round_item.get("action", "play")).lower() != "pass":
        return False, []
    if round_item.get("cards"):
        return False, []
    round_results = validation.get("rounds") or []
    if not round_results:
        return False, []
    errors = list(round_results[-1].get("errors") or [])
    if "leading player cannot pass" not in errors:
        return False, errors
    allowed_prefixes = ("out of turn:",)
    if all(error == "leading player cannot pass" or error.startswith(allowed_prefixes) for error in errors):
        return True, errors
    return False, errors


def repair_legacy_invalid_pass_rounds(game: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Drop old generated PASS rows that occur after a trick has already closed."""

    repaired = dict(game)
    kept_rounds: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for round_item in game.get("rounds") or []:
        candidate = dict(repaired)
        candidate["rounds"] = kept_rounds + [round_item]
        validation = validate_game(candidate)
        if validation["ok"]:
            kept_rounds.append(round_item)
            continue
        should_skip, errors = should_skip_legacy_invalid_pass(round_item, validation)
        if should_skip:
            skipped.append(
                {
                    "turn": round_item.get("turn"),
                    "player": round_item.get("player"),
                    "action": round_item.get("action"),
                    "errors": errors,
                }
            )
            continue
        return game, validation, skipped

    repaired["rounds"] = kept_rounds
    return repaired, validate_game(repaired), skipped


def legacy_turn_order_errors(validation: dict[str, Any]) -> list[dict[str, Any]]:
    round_errors = [item for item in validation.get("rounds", []) if item.get("errors")]
    if validation.get("errors") or not round_errors:
        return []
    normalized: list[dict[str, Any]] = []
    for item in round_errors:
        errors = list(item.get("errors") or [])
        if not errors or not all(str(error).startswith("out of turn:") for error in errors):
            return []
        normalized.append({"turn": item.get("turn"), "player": item.get("player"), "action": item.get("action"), "errors": errors})
    return normalized


def active_players(players: list[str], hands: dict[str, list[str]], finish_order: list[str]) -> set[str]:
    finished = set(finish_order)
    return {uid for uid in players if uid not in finished and hands.get(uid)}


def next_active_after(players: list[str], active: set[str], uid: str) -> str | None:
    if not active:
        return None
    start = players.index(uid) if uid in players else 0
    for offset in range(1, len(players) + 1):
        candidate = players[(start + offset) % len(players)]
        if candidate in active:
            return candidate
    return None


def card_list(value: Any) -> list[str]:
    return [normalize_card(card) for card in (value or [])]


def play_key(play: dict[str, Any]) -> tuple[str, tuple[str, ...], str | None]:
    action = str(play.get("action", "play")).lower()
    if action == "pass":
        return ("pass", (), None)
    cards = tuple(sorted_cards(play.get("cards") or []))
    declared_type = play.get("type") or play.get("declaredType")
    analysis = play.get("analysis") if isinstance(play.get("analysis"), dict) else {}
    declared_type = declared_type or analysis.get("kind")
    return ("play", cards, str(declared_type) if declared_type else None)


def play_action_cards_key(play: dict[str, Any] | None) -> tuple[str, tuple[str, ...]]:
    if not isinstance(play, dict):
        return ("pass", ())
    action, cards, _ = play_key(play)
    return (action, cards)


def same_action_cards(left: dict[str, Any] | None, right: dict[str, Any] | None) -> bool:
    return play_action_cards_key(left) == play_action_cards_key(right)


def matching_candidate(actual: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    actual_action, actual_cards, actual_type = play_key(actual)
    for candidate in candidates:
        candidate_play = candidate.get("play") or candidate
        candidate_action, candidate_cards, candidate_type = play_key(candidate_play)
        if actual_action != candidate_action or actual_cards != candidate_cards:
            continue
        if actual_action == "pass" or actual_type is None or candidate_type is None or actual_type == candidate_type:
            return candidate
    return None


def heart_level_count(cards: list[str], level_rank: str) -> int:
    heart_level = f"{str(level_rank).upper()}H"
    return sum(1 for card in cards if normalize_card(card) == heart_level)


def max_face_value(level_rank: str) -> int:
    return max(point_value("BJ", level_rank), point_value("SJ", level_rank), point_value(level_rank, level_rank))


def replay_candidate_score(candidate: dict[str, Any], level_rank: str, hand_size: int) -> float:
    """Replay scoring treats the red-heart level card as a max-face resource."""
    score = float(candidate.get("score", 0.0))
    play = candidate.get("play") or {}
    if str(play.get("action", "play")).lower() == "pass":
        return score
    cards = card_list(play.get("cards"))
    remaining_after = max(hand_size - len(cards), 0)
    wildcards = heart_level_count(cards, level_rank)
    if wildcards and remaining_after > 0:
        score -= wildcards * max_face_value(level_rank) * REPLAY_HEART_LEVEL_FACE_WEIGHT
    return score


def rank_replay_candidates(candidates: list[dict[str, Any]], level_rank: str, hand_size: int) -> list[dict[str, Any]]:
    adjusted: list[dict[str, Any]] = []
    for candidate in candidates:
        item = dict(candidate)
        item["rawScore"] = float(candidate.get("score", 0.0))
        item["score"] = replay_candidate_score(candidate, level_rank, hand_size)
        adjusted.append(item)
    adjusted.sort(key=lambda item: item["score"], reverse=True)
    return adjusted


def distinct_alternatives(actual: dict[str, Any], candidates: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    alternatives: list[dict[str, Any]] = []
    for candidate in candidates:
        play = candidate.get("play") or candidate
        if same_action_cards(actual, play):
            continue
        alternatives.append(
            {
                "play": play,
                "score": candidate.get("score"),
                "reason": candidate.get("reason"),
            }
        )
        if len(alternatives) >= limit:
            break
    return alternatives


def short_cards(cards: list[str]) -> str:
    return ",".join(cards) if cards else "PASS"


def clamp_analysis(text: str) -> str:
    clean = " ".join(str(text).split())
    return clean[:MAX_ANALYSIS_CHARS]


def perspective_for(uid: str, focus_player: str, teams: dict[str, str]) -> str:
    if uid == focus_player:
        return "self"
    return "partner" if teams.get(uid) == teams.get(focus_player) else "opponent"


def card_recorder_snapshot(hand: list[str], played_cards: Counter[str], level_rank: str) -> dict[str, Any]:
    counts = deck_counter()
    counts.subtract(played_cards)
    counts.subtract(Counter(hand))
    counts = Counter({card: max(0, count) for card, count in counts.items()})
    rank_counts: Counter[str] = Counter()
    for card, count in counts.items():
        if card in {"SJ", "BJ"}:
            continue
        rank_counts[card[:-1]] += count
    rank_rows = [
        {
            "rank": rank,
            "label": rank,
            "count": max(0, rank_counts[rank]),
            "isLevel": rank == level_rank,
        }
        for rank in RANKS
    ]
    heart_level = f"{level_rank}H"
    rank_rows.append(
        {
            "rank": heart_level,
            "label": f"红桃{level_rank}",
            "count": max(0, counts[heart_level]),
            "isLevel": True,
            "isHeartLevel": True,
        }
    )
    rank_rows.append({"rank": "SJ", "label": "小王", "count": max(0, counts["SJ"]), "isLevel": False})
    rank_rows.append({"rank": "BJ", "label": "大王", "count": max(0, counts["BJ"]), "isLevel": False})
    return {
        "cards": {card: max(0, counts[card]) for card in sorted_cards(deck_counter().keys())},
        "ranks": rank_rows,
    }


def build_scene(
    *,
    uid: str,
    turn: int,
    game: dict[str, Any],
    hand: list[str],
    current_trick: dict[str, Any] | None,
    finish_order: list[str],
    legal_candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    ids = player_ids(game.get("players") or DEFAULT_PLAYERS)
    return {
        "game": "guandan",
        "mode": game.get("mode", "classic"),
        "turn": turn,
        "agentUid": uid,
        "levelRank": str(game.get("levelRank", "2")),
        "levels": game.get("levels") or {},
        "hand": sorted_cards(hand),
        "previousPlay": previous_from_trick(current_trick),
        "players": game.get("players") or [],
        "remainingCounts": {player: len(game["_analysisHands"][player]) for player in ids},
        "finishOrder": list(finish_order),
        "legalCandidates": legal_candidates,
    }


def apply_round_state(
    *,
    players: list[str],
    teams: dict[str, str],
    hands: dict[str, list[str]],
    finish_order: list[str],
    current_trick: dict[str, Any] | None,
    round_item: dict[str, Any],
    level_rank: str,
) -> dict[str, Any] | None:
    uid = str(round_item.get("player", ""))
    action = str(round_item.get("action", "play")).lower()
    cards = card_list(round_item.get("cards"))
    if action == "play":
        for card in cards:
            hands[uid].remove(card)
        finished_now = not hands[uid] and uid not in finish_order
        if finished_now:
            finish_order.append(uid)
            return None
        declared_type = round_item.get("declaredType") or round_item.get("type") or analyze_play(cards, level_rank).kind
        return {"lastPlayer": uid, "cards": cards, "kind": declared_type, "passes": []}

    if current_trick is None:
        return None
    current_trick["passes"].append(uid)
    last_player = current_trick["lastPlayer"]
    active = active_players(players, hands, finish_order)
    required_passes = len([player for player in active if player != last_player])
    if last_player not in active:
        required_passes = len(active)
    if len(current_trick["passes"]) < required_passes:
        return current_trick
    if last_player in active:
        return None
    partner = partner_of(players, teams, last_player)
    _ = partner if partner in active else next_active_after(players, active, last_player)
    return None


def rate_round(
    *,
    game: dict[str, Any],
    focus_player: str,
    teams: dict[str, str],
    hands: dict[str, list[str]],
    current_trick: dict[str, Any] | None,
    finish_order: list[str],
    played_cards: Counter[str],
    round_item: dict[str, Any],
) -> dict[str, Any]:
    uid = str(round_item.get("player", ""))
    turn = int(round_item.get("turn", 0))
    level_rank = str(game.get("levelRank", "2"))
    previous = previous_from_trick(current_trick)
    hand = list(hands.get(uid, []))
    legal_candidates = legal_candidates_for_scene(hand, previous, level_rank)
    scene_game = dict(game)
    scene_game["_analysisHands"] = hands
    scene = build_scene(
        uid=uid,
        turn=turn,
        game=scene_game,
        hand=hand,
        current_trick=current_trick,
        finish_order=finish_order,
        legal_candidates=legal_candidates,
    )
    _, ranked = ranked_candidates(scene)
    ranked = rank_replay_candidates(ranked, level_rank, len(hand))
    legal_plays = [candidate for candidate in ranked if play_key(candidate["play"])[0] != "pass"]
    only_pass = previous is not None and not legal_plays

    actual = {
        "action": str(round_item.get("action", "play")).lower(),
        "cards": card_list(round_item.get("cards")),
        "declaredType": round_item.get("declaredType") or round_item.get("type"),
    }
    actual_candidate = matching_candidate(actual, ranked)
    best = ranked[0] if ranked else None
    best_play = best["play"] if best else {"action": "pass", "cards": []}
    alternatives = distinct_alternatives(actual, ranked)

    if only_pass and actual["action"] == "pass":
        rating = "unable"
        analysis = "当前牌型没有合法压制手段，只能过牌；这手不计为失误。"
    elif actual_candidate is None:
        rating = "bad"
        analysis = f"实际出牌不在合法候选中；更稳妥的选择是 {short_cards(best_play.get('cards') or [])}。"
    else:
        gap = float(best.get("score", 0.0) - actual_candidate.get("score", 0.0)) if best else 0.0
        rating = "good" if gap <= 20 else "bad"
        if rating == "good":
            analysis = f"这手接近当前最优，兼顾牌权和手数；理由：{actual_candidate.get('reason', '')}"
        else:
            analysis = (
                f"这手收益偏低，建议 {short_cards(best_play.get('cards') or [])}；"
                f"更能减少手数或控制牌权。"
            )

    result = {
        "turn": turn,
        "player": uid,
        "perspective": perspective_for(uid, focus_player, teams),
        "action": actual["action"],
        "cards": actual["cards"],
        "declaredType": actual["declaredType"],
        "rating": rating,
        "analysis": clamp_analysis(analysis),
        "actual": actual,
        "suggested": best_play,
        "alternatives": alternatives,
        "legalCount": len(ranked),
        "onlyPass": only_pass,
    }
    if uid == focus_player:
        result["snapshot"] = {
            "hand": sorted_cards(hand),
            "previousPlay": previous,
            "currentPlay": actual,
            "suggestedPlay": best_play,
            "remainingCounts": scene["remainingCounts"],
            "finishOrder": list(finish_order),
            "recorder": card_recorder_snapshot(hand, played_cards, level_rank),
        }
    return result


def summarize(turns: list[dict[str, Any]], focus_player: str) -> dict[str, Any]:
    stats = {"good": 0, "bad": 0, "unable": 0, "total": len(turns)}
    focus_stats = {"good": 0, "bad": 0, "unable": 0, "total": 0}
    for item in turns:
        rating = item["rating"]
        stats[rating] += 1
        if item["player"] == focus_player:
            focus_stats[rating] += 1
            focus_stats["total"] += 1
    bad_turns = [str(item["turn"]) for item in turns if item["rating"] == "bad"][:8]
    summary = f"本视角共复盘{stats['total']}次出手，判断好{stats['good']}次，需要复盘{stats['bad']}次，无法出手{stats['unable']}次。"
    if bad_turns:
        summary += f"重点看全局第{','.join(bad_turns)}手的牌权与手数选择。"
    return {"stats": stats, "focusStats": focus_stats, "summary": clamp_analysis(summary)}


def recompute_summary(report: dict[str, Any]) -> None:
    summary = summarize(report.get("turns") or [], str(report.get("focusPlayer")))
    report["stats"] = summary["stats"]
    report["focusStats"] = summary["focusStats"]
    report["summary"] = report.get("summary") or summary["summary"]
    report["focusTurns"] = [item for item in report.get("turns") or [] if item["player"] == report.get("focusPlayer")]


def actual_play_for_turn(turn: dict[str, Any]) -> dict[str, Any]:
    actual = turn.get("actual")
    if isinstance(actual, dict):
        return actual
    return {
        "action": turn.get("action", "play"),
        "cards": turn.get("cards") or [],
        "declaredType": turn.get("declaredType"),
    }


def set_suggested_play(turn: dict[str, Any], play: dict[str, Any]) -> None:
    turn["suggested"] = play
    snapshot = turn.get("snapshot")
    if isinstance(snapshot, dict):
        snapshot["suggestedPlay"] = play


def first_distinct_suggestion(turn: dict[str, Any]) -> dict[str, Any] | None:
    actual = actual_play_for_turn(turn)
    for item in turn.get("alternatives") or []:
        play = item.get("play") if isinstance(item, dict) else item
        if isinstance(play, dict) and not same_action_cards(actual, play):
            return play
    suggested = turn.get("suggested")
    if isinstance(suggested, dict) and not same_action_cards(actual, suggested):
        return suggested
    return None


def post_check_report(report: dict[str, Any]) -> dict[str, Any]:
    fixes: list[dict[str, Any]] = []
    rating_changed = False
    for turn in report.get("turns") or []:
        turn_no = turn.get("turn")
        rating = str(turn.get("rating") or "").strip()
        if rating not in VALID_RATINGS:
            turn["rating"] = "good"
            rating = "good"
            rating_changed = True
            fixes.append({"turn": turn_no, "issue": "invalid_rating", "fix": "rating_good"})

        if turn.get("onlyPass"):
            if turn.get("rating") != "unable":
                turn["rating"] = "unable"
                rating_changed = True
                fixes.append({"turn": turn_no, "issue": "only_pass_rating", "fix": "rating_unable"})
            set_suggested_play(turn, {"action": "pass", "cards": []})
            continue

        if turn.get("rating") != "bad":
            continue

        actual = actual_play_for_turn(turn)
        suggested = turn.get("suggested")
        if isinstance(suggested, dict) and not same_action_cards(actual, suggested):
            continue

        replacement = first_distinct_suggestion(turn)
        if replacement:
            set_suggested_play(turn, replacement)
            fixes.append({"turn": turn_no, "issue": "bad_same_suggestion", "fix": "replace_suggestion"})
            continue

        turn["rating"] = "good"
        turn["analysis"] = clamp_analysis(SELF_CHECK_NO_DISTINCT_TEXT)
        rating_changed = True
        fixes.append({"turn": turn_no, "issue": "bad_same_suggestion", "fix": "rating_good"})

    report["qualityCheck"] = {
        "ok": not fixes,
        "fixed": fixes,
    }
    if rating_changed:
        report["summary"] = summarize(report.get("turns") or [], str(report.get("focusPlayer")))["summary"]
    recompute_summary(report)
    return report


def compact_turn_for_llm(turn: dict[str, Any]) -> dict[str, Any]:
    item = {
        "turn": turn["turn"],
        "player": turn["player"],
        "perspective": turn["perspective"],
        "action": turn["action"],
        "cards": turn["cards"],
        "declaredType": turn.get("declaredType"),
        "ruleRating": turn["rating"],
        "ruleAnalysis": turn["analysis"],
        "suggested": turn.get("suggested"),
        "alternatives": turn.get("alternatives"),
        "legalCount": turn.get("legalCount"),
        "onlyPass": turn.get("onlyPass"),
    }
    snapshot = turn.get("snapshot")
    if snapshot:
        item["focusSnapshot"] = {
            "hand": snapshot.get("hand"),
            "previousPlay": snapshot.get("previousPlay"),
            "currentPlay": snapshot.get("currentPlay"),
            "suggestedPlay": snapshot.get("suggestedPlay"),
            "remainingCounts": snapshot.get("remainingCounts"),
            "recorderRanks": (snapshot.get("recorder") or {}).get("ranks"),
        }
    return item


def llm_refine_report(
    report: dict[str, Any],
    *,
    env_path: str | Path | None = ".env",
    provider: str = DEFAULT_REPLAY_PROVIDER,
    model_override: str | None = DEFAULT_REPLAY_MODEL,
) -> dict[str, Any]:
    config = load_llm_config(env_path, provider=provider, model_override=model_override)
    if not config.enabled:
        raise RuntimeError("LLM config is incomplete; check model, endpoint, and API key in .env")

    compact = {
        "game": "guandan",
        "gameId": report.get("gameId"),
        "focusPlayer": report.get("focusPlayer"),
        "focusTeam": report.get("focusTeam"),
        "levelRank": report.get("levelRank"),
        "result": report.get("result"),
        "strategyGuide": POKER_STRATEGY_GUIDE,
        "skillMarkdown": load_guandan_skill_markdown(),
        "focusTurns": [compact_turn_for_llm(turn) for turn in report.get("focusTurns") or report.get("turns") or []],
    }
    payload = {
        "model": config.model_id,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是掼蛋复盘分析师。基于输入的 referee 合法对局和规则引擎候选，"
                    "只从 focusPlayer 自己出手视角评价，不输出全局流水账。只输出 JSON 对象，不要 markdown。"
                    "输出格式: {\"summary\":\"200字以内中文总结\",\"turns\":[{\"turn\":1,"
                    "\"rating\":\"good|bad|unable\",\"analysis\":\"200字以内中文分析\"}]}。"
                    "如果 onlyPass=true，rating 必须保持 unable。不要编造牌，不要泄露非 focusPlayer 的隐藏手牌。"
                    "输出前必须自检：如果某手判为 bad，referee 给出的建议出牌必须和实际 action/cards 不同；"
                    "如果没有不同且更优的合法建议，就不能判为 bad。比较候选时，红桃级数牌按最高牌面资源计算。"
                    "analysis 可以自由一些，像教练复盘一样结合节奏、对家配合、牌权和心理压力来说，"
                    "不要机械照抄规则引擎措辞。"
                ),
            },
            {"role": "user", "content": json.dumps(compact, ensure_ascii=False)},
        ],
        "stream": False,
        "temperature": 0.55,
        "max_tokens": config.max_tokens,
    }
    request = urllib.request.Request(
        config.endpoint_url or "",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {config.api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=config.timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
    parsed = parse_json_object(content)
    if not isinstance(parsed, dict):
        raise RuntimeError("LLM returned no parseable JSON replay analysis")

    by_turn = {int(item["turn"]): item for item in report.get("turns") or []}
    for item in parsed.get("turns") or []:
        try:
            turn_no = int(item.get("turn"))
        except (TypeError, ValueError):
            continue
        target = by_turn.get(turn_no)
        if not target:
            continue
        if target.get("onlyPass"):
            target["rating"] = "unable"
        else:
            rating = str(item.get("rating") or "").strip()
            if rating in VALID_RATINGS:
                target["rating"] = rating
        analysis = str(item.get("analysis") or "").strip()
        if analysis:
            target["analysis"] = clamp_analysis(analysis)
    summary = str(parsed.get("summary") or "").strip()
    if summary:
        report["summary"] = clamp_analysis(summary)
    report["analysisProvider"] = {
        "type": "llm",
        "provider": config.provider,
        "model": config.model_id,
    }
    recompute_summary(report)
    return post_check_report(report)


def analyze_replay(
    game: dict[str, Any],
    focus_player: str,
    *,
    use_llm: bool = False,
    env_path: str | Path | None = ".env",
    provider: str = DEFAULT_REPLAY_PROVIDER,
    model_override: str | None = DEFAULT_REPLAY_MODEL,
) -> dict[str, Any]:
    validation = validate_game(game)
    legacy_repair: list[dict[str, Any]] = []
    ignored_turn_order: list[dict[str, Any]] = []
    if not validation["ok"]:
        repaired_game, repaired_validation, skipped = repair_legacy_invalid_pass_rounds(game)
        if repaired_validation["ok"] and skipped:
            game = repaired_game
            validation = repaired_validation
            legacy_repair = skipped
        elif skipped:
            turn_order_errors = legacy_turn_order_errors(repaired_validation)
            if turn_order_errors:
                game = repaired_game
                validation = repaired_validation
                legacy_repair = skipped
                ignored_turn_order = turn_order_errors
            else:
                round_errors = [item for item in validation.get("rounds", []) if item.get("errors")]
                raise ValueError(f"referee rejected replay: errors={validation['errors']} roundErrors={round_errors[:3]}")
        else:
            round_errors = [item for item in validation.get("rounds", []) if item.get("errors")]
            raise ValueError(f"referee rejected replay: errors={validation['errors']} roundErrors={round_errors[:3]}")
    players = player_ids(game.get("players") or DEFAULT_PLAYERS)
    if focus_player not in players:
        raise ValueError(f"focus player {focus_player!r} is not in game players")
    teams = team_map(game.get("players") or DEFAULT_PLAYERS)
    hands = {uid: sorted_cards(cards) for uid, cards in (game.get("initialHands") or {}).items()}
    finish_order: list[str] = []
    current_trick: dict[str, Any] | None = None
    played_cards: Counter[str] = Counter()
    turns: list[dict[str, Any]] = []
    for round_item in game.get("rounds") or []:
        turns.append(
            rate_round(
                game=game,
                focus_player=focus_player,
                teams=teams,
                hands=hands,
                current_trick=current_trick,
                finish_order=finish_order,
                played_cards=played_cards,
                round_item=round_item,
            )
        )
        if str(round_item.get("action", "play")).lower() == "play":
            played_cards.update(card_list(round_item.get("cards")))
        current_trick = apply_round_state(
            players=players,
            teams=teams,
            hands=hands,
            finish_order=finish_order,
            current_trick=current_trick,
            round_item=round_item,
            level_rank=str(game.get("levelRank", "2")),
        )

    focus_turns = [item for item in turns if item["player"] == focus_player]
    summary = summarize(focus_turns, focus_player)
    report = {
        "gameId": game.get("gameId"),
        "game": "guandan",
        "focusPlayer": focus_player,
        "focusTeam": teams.get(focus_player),
        "levelRank": game.get("levelRank", "2"),
        "summary": summary["summary"],
        "stats": summary["stats"],
        "focusStats": summary["focusStats"],
        "focusTurns": focus_turns,
        "turns": focus_turns,
        "analysisProvider": {"type": "rule"},
    }
    if legacy_repair:
        report["legacyRepair"] = {
            "skippedInvalidPasses": legacy_repair,
            "skippedCount": len(legacy_repair),
        }
        if ignored_turn_order:
            report["legacyRepair"]["ignoredTurnOrderErrors"] = ignored_turn_order
            report["legacyRepair"]["bestEffort"] = True
    report = post_check_report(report)
    if use_llm:
        report = llm_refine_report(report, env_path=env_path, provider=provider, model_override=model_override)
    return report


def asset_base_for_output(output_path: str | Path, asset_dir: str | Path = DEFAULT_CARD_ASSET_DIR) -> str:
    output_parent = Path(output_path).resolve().parent
    asset_path = Path(asset_dir).resolve()
    try:
        relative = os.path.relpath(asset_path, output_parent)
        return Path(relative).as_posix()
    except ValueError:
        return asset_path.as_uri()


def render_html(report: dict[str, Any], template_path: str | Path = DEFAULT_TEMPLATE, asset_base: str = "../assets/poker_cards") -> str:
    template = Path(template_path).read_text(encoding="utf-8")
    payload_report = {
        "game": report.get("game"),
        "gameId": report.get("gameId"),
        "focusPlayer": report.get("focusPlayer"),
        "focusTeam": report.get("focusTeam"),
        "levelRank": report.get("levelRank"),
        "summary": report.get("summary"),
        "stats": report.get("stats") or report.get("focusStats"),
        "focusStats": report.get("focusStats") or report.get("stats"),
        "focusTurns": report.get("focusTurns") or report.get("turns") or [],
        "turns": report.get("focusTurns") or report.get("turns") or [],
        "analysisProvider": report.get("analysisProvider"),
        "qualityCheck": report.get("qualityCheck"),
        "legacyRepair": report.get("legacyRepair"),
    }
    payload_report["assetBase"] = asset_base.rstrip("/")
    payload = json.dumps(payload_report, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return template.replace("__REPORT_JSON__", payload)


def write_html_report(report: dict[str, Any], output_path: str | Path, template_path: str | Path = DEFAULT_TEMPLATE) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_html(report, template_path, asset_base_for_output(output)), encoding="utf-8")
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze a Guandan hand replay and render an HTML report.")
    parser.add_argument("path", help="single-hand replay JSON")
    parser.add_argument("--focus", required=True, help="player uid used as the replay perspective")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="output HTML path")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="HTML template path")
    parser.add_argument("--use-llm", action="store_true", help="refine ratings and analysis with the configured LLM")
    parser.add_argument("--env", default=".env", help="env file containing DeepSeek/OpenAI-compatible config")
    parser.add_argument("--provider", choices=["llm", "deepseek", "deepseek-flash"], default=DEFAULT_REPLAY_PROVIDER)
    parser.add_argument("--model", default=DEFAULT_REPLAY_MODEL, help="model id override; defaults to DS_MODEL_PRO for deepseek")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.path).read_text(encoding="utf-8"))
    game = extract_game(data)
    report = analyze_replay(
        game,
        args.focus,
        use_llm=args.use_llm,
        env_path=args.env,
        provider=args.provider,
        model_override=args.model,
    )
    output = write_html_report(report, args.output, args.template)
    print(html.escape(str(output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
