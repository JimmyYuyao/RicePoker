"""Four-agent Guandan match runner.

This module wires four per-player agents to the referee loop.  Each turn sends
the acting agent a complete scene: hand, level, previous play, legal candidates,
remaining card counts, and a card recorder that excludes the acting player's
own hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Iterator

from .guandan_agent import GuandanAgent, LLMConfig, load_env_values, load_llm_config
from .guandan_referee import RANKS, analyze_play, deal, deck_counter, normalize_card, point_value, validate_game
from .guandan_simulator import (
    DEFAULT_PLAYERS,
    agent_decide,
    complete_finish_order,
    fast_legal_plays,
    partner_of,
    pass_play,
    player_ids,
    remove_cards,
    sorted_cards,
    team_map,
)


DEFAULT_OUTPUT_DIR = Path("out") / "guandan_four_agent_match"
DEFAULT_FLASH_MODEL = "deepseek-v4-flash"
Logger = Callable[[str], None]


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def ensure_stderr_utf8() -> None:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def stderr_logger(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def level_text(levels: dict[str, str]) -> str:
    return " ".join(f"{team}:{level}" for team, level in sorted(levels.items(), key=lambda item: str(item[0])))


def read_env_values(env_path: str | Path | None) -> dict[str, str]:
    return load_env_values(env_path)


def get_env_value(values: dict[str, str], name: str) -> str | None:
    return os.environ.get(name) or values.get(name)


def safe_filename_token(value: Any) -> str:
    token = re.sub(r"[^A-Za-z0-9]+", "-", str(value)).strip("-")
    return token or "unknown"


def hand_filename(hand_no: int, levels: dict[str, str], level_rank: str) -> str:
    level_parts = [
        f"team-{safe_filename_token(team)}-level-{safe_filename_token(level)}"
        for team, level in sorted(levels.items(), key=lambda item: str(item[0]))
    ]
    return f"hand_{hand_no:03d}_{'_'.join(level_parts)}_current-{safe_filename_token(level_rank)}.json"


def card_power_key(card: str, level_rank: str) -> tuple[int, int, str]:
    code = normalize_card(card)
    if code == "BJ":
        return (16, 0, code)
    if code == "SJ":
        return (15, 0, code)
    rank, suit = code[:-1], code[-1]
    return (point_value(rank, level_rank), "H S C D".split().index(suit), code)


def choose_tribute_card(hand: list[str], level_rank: str) -> str:
    wildcard = f"{level_rank}H"
    candidates = [card for card in hand if normalize_card(card) != wildcard]
    if not candidates:
        candidates = list(hand)
    return max(candidates, key=lambda card: card_power_key(card, level_rank))


def is_returnable_card(card: str) -> bool:
    code = normalize_card(card)
    if code in {"SJ", "BJ"}:
        return False
    return code[:-1] in set(RANKS[:9])


def choose_return_card(hand: list[str], level_rank: str) -> str:
    candidates = [card for card in hand if is_returnable_card(card)]
    if not candidates:
        candidates = list(hand)
    return min(candidates, key=lambda card: card_power_key(card, level_rank))


def tribute_pairs(previous_finish_order: list[str], teams: dict[str, str]) -> list[dict[str, str]]:
    if len(previous_finish_order) < 4:
        return []
    order = list(previous_finish_order)
    if teams[order[0]] == teams[order[1]]:
        return [
            {"from": order[3], "to": order[0], "reason": "double_tribute_last_to_first"},
            {"from": order[2], "to": order[1], "reason": "double_tribute_third_to_second"},
        ]
    return [{"from": order[-1], "to": order[0], "reason": "single_tribute_last_to_first"}]


def build_tribute(
    *,
    hands: dict[str, list[str]],
    players: list[str],
    teams: dict[str, str],
    level_rank: str,
    previous_finish_order: list[str] | None,
) -> dict[str, Any]:
    if not previous_finish_order:
        return {
            "enabled": False,
            "antiTribute": False,
            "reason": "first_hand",
            "previousFinishOrder": [],
            "gives": [],
            "returns": [],
        }

    full_order = complete_finish_order(players, list(previous_finish_order))
    pairs = tribute_pairs(full_order, teams)
    giver_ids = [pair["from"] for pair in pairs]
    big_jokers = sum(Counter(hands[uid])["BJ"] for uid in giver_ids)
    anti = bool(pairs and big_jokers >= 2)
    tribute: dict[str, Any] = {
        "enabled": True,
        "antiTribute": anti,
        "reason": "anti_tribute" if anti else ("double_tribute" if len(pairs) == 2 else "single_tribute"),
        "previousFinishOrder": full_order,
        "gives": [],
        "returns": [],
    }
    if anti:
        tribute["antiPlayers"] = giver_ids
        tribute["antiTributeBigJokers"] = big_jokers
        return tribute

    transactions: list[tuple[str, str, str, str]] = []
    for pair in pairs:
        giver = pair["from"]
        recipient = pair["to"]
        give_card = choose_tribute_card(hands[giver], level_rank)
        return_card = choose_return_card(hands[recipient], level_rank)
        transactions.append((giver, recipient, give_card, return_card))
        tribute["gives"].append(
            {"from": giver, "to": recipient, "card": give_card, "reason": pair["reason"]}
        )
        tribute["returns"].append(
            {"from": recipient, "to": giver, "card": return_card, "reason": "return_under_or_equal_10"}
        )

    for giver, recipient, give_card, return_card in transactions:
        hands[giver].remove(give_card)
        hands[recipient].remove(return_card)
        hands[recipient].append(give_card)
        hands[giver].append(return_card)
        hands[giver] = sorted_cards(hands[giver])
        hands[recipient] = sorted_cards(hands[recipient])
    return tribute


def tribute_text(tribute: dict[str, Any]) -> str:
    if not tribute.get("enabled"):
        return f"disabled reason={tribute.get('reason')}"
    if tribute.get("antiTribute"):
        players = ",".join(tribute.get("antiPlayers") or [])
        return f"antiTribute players={players} bigJokers={tribute.get('antiTributeBigJokers')}"
    gives = " ".join(f"{item['from']}->{item['to']}:{item['card']}" for item in tribute.get("gives") or [])
    returns = " ".join(f"{item['from']}->{item['to']}:{item['card']}" for item in tribute.get("returns") or [])
    return f"{tribute.get('reason')} gives=[{gives}] returns=[{returns}]"


def default_key_names(provider: str) -> list[str]:
    provider_name = provider.lower()
    if provider_name in {"deepseek", "ds", "deepseek-flash", "deepseek_flash", "ds-flash", "flash"}:
        return ["DS_API_KEY", "DS_API_KEY_1", "DS_API_KEY_2", "DS_API_KEY_3", "DS_API_KEY_4"]
    return ["LLM_API_KEY", "LLM_API_KEY_1", "LLM_API_KEY_2", "LLM_API_KEY_3", "LLM_API_KEY_4"]


def load_agent_configs(
    *,
    env_path: str | Path | None,
    provider: str,
    model_override: str | None,
    key_names: list[str] | None = None,
    count: int = 4,
    require_keys: bool = True,
) -> tuple[list[LLMConfig], list[str | None]]:
    values = read_env_values(env_path)
    names = key_names or default_key_names(provider)
    keyed_values = [(name, get_env_value(values, name)) for name in names]
    keyed_values = [(name, value) for name, value in keyed_values if value]

    if require_keys and len(keyed_values) < count:
        available = [name for name, _ in keyed_values]
        raise RuntimeError(f"need {count} API keys, found {len(keyed_values)}: {available}")

    base = load_llm_config(env_path, provider=provider, model_override=model_override)
    configs: list[LLMConfig] = []
    used_names: list[str | None] = []
    for index in range(count):
        if index < len(keyed_values):
            key_name, key_value = keyed_values[index]
        else:
            key_name, key_value = None, base.api_key
        configs.append(replace(base, api_key=key_value))
        used_names.append(key_name)
    return configs, used_names


def build_agents(
    *,
    players: list[dict[str, Any]],
    env_path: str | Path | None,
    provider: str,
    model_override: str | None,
    use_llm: bool,
    key_names: list[str] | None = None,
) -> tuple[dict[str, GuandanAgent], dict[str, dict[str, Any]]]:
    ids = player_ids(players)
    configs, used_names = load_agent_configs(
        env_path=env_path,
        provider=provider,
        model_override=model_override,
        key_names=key_names,
        count=len(ids),
        require_keys=use_llm,
    )
    agents: dict[str, GuandanAgent] = {}
    meta: dict[str, dict[str, Any]] = {}
    for uid, config, key_name in zip(ids, configs, used_names):
        agents[uid] = GuandanAgent(env_path, use_llm=use_llm, config=config)
        meta[uid] = {
            "provider": config.provider,
            "model": config.model_id,
            "apiKeyEnv": key_name,
            "llmEnabled": bool(use_llm and config.enabled),
        }
    return agents, meta


def card_recorder_for_player(hand: list[str], played_cards: Counter[str]) -> dict[str, int]:
    counts = deck_counter()
    counts.subtract(played_cards)
    counts.subtract(Counter(hand))
    return {card: max(0, counts[card]) for card in sorted_cards(deck_counter().keys())}


def previous_from_trick(current_trick: dict[str, Any] | None) -> dict[str, Any] | None:
    if current_trick is None:
        return None
    declared_type = current_trick.get("kind") or current_trick.get("declaredType")
    analysis = current_trick.get("analysis")
    if declared_type is None and isinstance(analysis, dict):
        declared_type = analysis.get("kind")
    return {
        "player": current_trick["lastPlayer"],
        "cards": current_trick["cards"],
        "declaredType": declared_type,
    }


def current_trick_from_referee_state(state: dict[str, Any]) -> dict[str, Any] | None:
    raw = state.get("currentTrick")
    if not isinstance(raw, dict):
        return None
    analysis = raw.get("analysis") if isinstance(raw.get("analysis"), dict) else {}
    declared_type = raw.get("declaredType") or analysis.get("kind")
    last_player = raw.get("lastPlayer")
    cards = list(raw.get("cards") or [])
    if not last_player or not cards or not declared_type:
        return None
    return {
        "lastPlayer": str(last_player),
        "cards": cards,
        "kind": str(declared_type),
        "analysis": analysis,
        "passes": list(raw.get("passes") or []),
    }


def legal_candidates_for_scene(hand: list[str], previous: dict[str, Any] | None, level_rank: str) -> list[dict[str, Any]]:
    candidates = fast_legal_plays(hand, previous, level_rank)
    if previous is not None:
        candidates = list(candidates) + [pass_play()]
    return candidates


def build_agent_scene(
    *,
    uid: str,
    hand_no: int,
    turn: int,
    players: list[dict[str, Any]],
    levels: dict[str, str],
    level_rank: str,
    hand: list[str],
    current_trick: dict[str, Any] | None,
    remaining_counts: dict[str, int],
    finish_order: list[str],
    played_cards: Counter[str],
    legal_candidates: list[dict[str, Any]],
    tribute: dict[str, Any],
) -> dict[str, Any]:
    previous = previous_from_trick(current_trick)
    recorder = card_recorder_for_player(hand, played_cards)
    return {
        "game": "guandan",
        "mode": "classic-four-agent",
        "handNo": hand_no,
        "turn": turn,
        "agentUid": uid,
        "levelRank": level_rank,
        "levels": levels,
        "hand": sorted_cards(hand),
        "previousPlay": previous,
        "players": players,
        "remainingCounts": remaining_counts,
        "cardCounter": recorder,
        "unseenCardCounts": recorder,
        "legalCandidates": legal_candidates,
        "tribute": tribute,
        "finishOrder": list(finish_order),
    }


def play_signature(play: dict[str, Any]) -> tuple[str, tuple[str, ...], str | None]:
    action = str(play.get("action", "play")).lower()
    if action == "pass":
        return ("pass", (), None)
    cards = tuple(sorted_cards(play.get("cards") or []))
    declared_type = play.get("type") or play.get("declaredType")
    if declared_type is None and isinstance(play.get("analysis"), dict):
        declared_type = play["analysis"].get("kind")
    return ("play", cards, str(declared_type) if declared_type else None)


def is_legal_decision(play: dict[str, Any], legal_candidates: list[dict[str, Any]]) -> bool:
    signature = play_signature(play)
    if signature[0] == "pass":
        return any(play_signature(candidate)[0] == "pass" for candidate in legal_candidates)
    action, cards, declared_type = signature
    for candidate in legal_candidates:
        candidate_action, candidate_cards, candidate_type = play_signature(candidate)
        if action != candidate_action or cards != candidate_cards:
            continue
        if declared_type is None or candidate_type is None or declared_type == candidate_type:
            return True
    return False


def guarded_decide(
    *,
    agent: GuandanAgent,
    scene: dict[str, Any],
    legal_candidates: list[dict[str, Any]],
    use_llm_for_turn: bool,
    strict_llm: bool = False,
) -> dict[str, Any]:
    if use_llm_for_turn:
        decision = agent.decide(scene)
        decision["llmAttempted"] = agent.last_llm_attempted
        decision["llmUsed"] = agent.last_llm_valid
        decision["llmValid"] = agent.last_llm_valid
        if agent.last_llm_error:
            decision["llmError"] = agent.last_llm_error

        if strict_llm:
            if not agent.last_llm_attempted:
                raise RuntimeError("strict LLM mode requires an enabled LLM config")
            if not agent.last_llm_valid:
                raise RuntimeError(f"strict LLM mode rejected model decision: {agent.last_llm_error}")
            if not is_legal_decision(decision.get("Play") or {}, legal_candidates):
                raise RuntimeError(f"strict LLM mode produced an illegal play: {decision.get('Play')}")
            return decision

        if agent.last_llm_valid and is_legal_decision(decision.get("Play") or {}, legal_candidates):
            return decision

    fallback = agent_decide(scene, [item for item in legal_candidates if play_signature(item)[0] != "pass"])
    fallback["llmAttempted"] = bool(use_llm_for_turn and agent.last_llm_attempted)
    fallback["llmUsed"] = False
    fallback["llmValid"] = False
    if agent.last_llm_error:
        fallback["llmError"] = agent.last_llm_error
    fallback["fallbackReason"] = "rule_engine_guard"
    return fallback


def round_from_decision(turn: int, uid: str, decision: dict[str, Any], hand_size: int, scene: dict[str, Any]) -> dict[str, Any]:
    play = decision.get("Play") or {}
    action = str(play.get("action", "play")).lower()
    cards = list(play.get("cards") or [])
    item: dict[str, Any] = {
        "turn": turn,
        "player": uid,
        "action": action,
        "cards": cards,
        "remainCount": hand_size - len(cards) if action == "play" else hand_size,
        "agentInput": scene,
        "agentOutput": decision,
    }
    if action == "play":
        item["declaredType"] = play.get("type") or analyze_play(cards, scene["levelRank"]).kind
    return item


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def iter_four_agent_hand_events(
    *,
    hand_no: int,
    players: list[dict[str, Any]],
    levels: dict[str, str],
    level_rank: str,
    starter: str,
    seed: str,
    agents: dict[str, GuandanAgent],
    use_llm: bool,
    strict_llm: bool = False,
    llm_call_limit: int | None = None,
    llm_calls_used: int = 0,
    previous_finish_order: list[str] | None = None,
    logger: Logger | None = None,
) -> Iterator[dict[str, Any]]:
    ids = player_ids(players)
    teams = team_map(players)
    dealt_hands = deal(ids, seed=f"{seed}:hand:{hand_no}", starter=starter)
    hands = {uid: sorted_cards(cards) for uid, cards in dealt_hands.items()}
    tribute = build_tribute(
        hands=hands,
        players=ids,
        teams=teams,
        level_rank=level_rank,
        previous_finish_order=previous_finish_order,
    )
    initial_hands = {uid: list(cards) for uid, cards in hands.items()}
    rounds: list[dict[str, Any]] = []
    finish_order: list[str] = []
    current_trick: dict[str, Any] | None = None
    turn = 1

    game = {
        "gameId": f"four_agent_{hand_no:03d}",
        "game": "guandan",
        "mode": "classic-four-agent",
        "levelRank": level_rank,
        "levels": levels,
        "players": players,
        "starter": starter,
        "dealtHands": dealt_hands,
        "initialHands": initial_hands,
        "tribute": tribute,
        "rounds": rounds,
    }
    if logger:
        logger(
            f"[hand {hand_no:03d}] start levels={level_text(levels)} "
            f"current={level_rank} starter={starter}"
        )
        logger(f"[hand {hand_no:03d}] tribute {tribute_text(tribute)}")
    yield {
        "event": "start",
        "handNo": hand_no,
        "game": game,
        "levelRank": level_rank,
        "levels": levels,
        "starter": starter,
        "tribute": tribute,
        "llmCallsUsed": llm_calls_used,
    }

    while True:
        validation = validate_game(game)
        if not validation["ok"]:
            raise RuntimeError(f"referee rejected hand {hand_no}: {validation['errors']}")
        if validation["result"].get("status") == "finished":
            break

        state = validation["state"]
        next_player = state["nextPlayer"]
        if not next_player:
            break
        finish_order = list(state["finishOrder"])
        remaining_counts = {uid: int(count) for uid, count in state["remainingCounts"].items()}
        played_cards = Counter(state["playedCards"])
        current_trick = current_trick_from_referee_state(state)
        previous = previous_from_trick(current_trick)
        legal = legal_candidates_for_scene(hands[next_player], previous, level_rank)
        scene = build_agent_scene(
            uid=next_player,
            hand_no=hand_no,
            turn=turn,
            players=players,
            levels=levels,
            level_rank=level_rank,
            hand=hands[next_player],
            current_trick=current_trick,
            remaining_counts=remaining_counts,
            finish_order=finish_order,
            played_cards=played_cards,
            legal_candidates=legal,
            tribute=tribute,
        )

        allow_llm = use_llm and (llm_call_limit is None or llm_calls_used < llm_call_limit)
        if strict_llm and not allow_llm:
            raise RuntimeError("strict LLM mode cannot continue without an LLM call")
        decision = guarded_decide(
            agent=agents[next_player],
            scene=scene,
            legal_candidates=legal,
            use_llm_for_turn=allow_llm,
            strict_llm=strict_llm,
        )
        if allow_llm and decision.get("llmAttempted"):
            llm_calls_used += 1

        play = decision["Play"]
        action = str(play.get("action", "play")).lower()
        cards = list(play.get("cards") or [])
        round_item = round_from_decision(turn, next_player, decision, len(hands[next_player]), scene)

        if action == "play":
            remove_cards(hands[next_player], cards)
            finished_now = not hands[next_player] and next_player not in finish_order
            if finished_now:
                finish_order.append(next_player)
            declared_type = round_item["declaredType"]
            if finished_now:
                current_trick = None
            else:
                current_trick = {
                    "lastPlayer": next_player,
                    "cards": cards,
                    "kind": declared_type,
                    "passes": [],
                }
        else:
            if current_trick is None:
                raise RuntimeError(f"leader {next_player} attempted to pass")
            current_trick["passes"].append(next_player)
            last_player = current_trick["lastPlayer"]
            active = {uid for uid in ids if uid not in finish_order and hands[uid]}
            required_passes = len([uid for uid in active if uid != last_player])
            if last_player not in active:
                required_passes = len(active)
            if len(current_trick["passes"]) >= required_passes:
                if last_player in active:
                    current_trick = None
                else:
                    partner = partner_of(ids, teams, last_player)
                    current_trick = None

        rounds.append(round_item)
        post_validation = validate_game(game)
        if not post_validation["ok"]:
            round_errors = [item for item in post_validation["rounds"] if item.get("errors")]
            raise RuntimeError(
                f"referee rejected turn {turn} in hand {hand_no}: "
                f"errors={post_validation['errors']} roundErrors={round_errors[-3:]} "
                f"previous={previous} decisionPlay={play} legalCount={len(legal)}"
            )
        if logger:
            play_text = "PASS" if action == "pass" else f"{round_item.get('declaredType')} {','.join(cards)}"
            llm_text = "off"
            if decision.get("llmAttempted"):
                llm_text = "used" if decision.get("llmUsed") else "error"
            logger(
                f"[hand {hand_no:03d} turn {turn:03d}] {next_player} {play_text} "
                f"remain={round_item['remainCount']} legal={len(legal)} llm={llm_text} "
                f"emotion={decision.get('EmotionalExpression', '')}"
            )
        yield {
            "event": "turn",
            "handNo": hand_no,
            "turn": turn,
            "player": next_player,
            "action": action,
            "cards": cards,
            "round": round_item,
            "game": game,
            "legalCount": len(legal),
            "llmCallsUsed": llm_calls_used,
        }

        turn += 1
        if turn > 1000:
            raise RuntimeError(f"hand {hand_no} exceeded 1000 turns")

    final_validation = validate_game(game)
    result = final_validation["result"]
    full_order = complete_finish_order(ids, final_validation["state"]["finishOrder"])
    game["result"] = {
        "winnerTeam": result.get("winnerTeam"),
        "finishOrder": full_order,
        "upgrade": result.get("upgrade"),
    }
    validation = validate_game(game)
    if logger:
        logger(
            f"[hand {hand_no:03d}] finish winner={result.get('winnerTeam')} "
            f"order={','.join(full_order)} upgrade={result.get('upgrade')} "
            f"nextLevels={level_text(result.get('nextLevels') or {})} "
            f"passedA={result.get('rankResult', {}).get('passedA')} "
            f"validationOk={validation['ok']}"
        )
    hand = {
        "handNo": hand_no,
        "levelRank": level_rank,
        "starter": starter,
        "game": game,
        "tribute": tribute,
        "finishOrder": full_order,
        "result": result,
        "validationOk": validation["ok"],
        "validationErrors": validation["errors"],
        "llmCallsUsed": llm_calls_used,
    }
    yield {
        "event": "finish",
        "handNo": hand_no,
        "game": game,
        "hand": hand,
        "result": result,
        "finishOrder": full_order,
        "llmCallsUsed": llm_calls_used,
    }


def simulate_four_agent_hand(
    *,
    hand_no: int,
    players: list[dict[str, Any]],
    levels: dict[str, str],
    level_rank: str,
    starter: str,
    seed: str,
    agents: dict[str, GuandanAgent],
    use_llm: bool,
    strict_llm: bool = False,
    llm_call_limit: int | None = None,
    llm_calls_used: int = 0,
    previous_finish_order: list[str] | None = None,
    logger: Logger | None = None,
) -> tuple[dict[str, Any], int]:
    finished_hand: dict[str, Any] | None = None
    final_llm_calls = llm_calls_used
    for event in iter_four_agent_hand_events(
        hand_no=hand_no,
        players=players,
        levels=levels,
        level_rank=level_rank,
        starter=starter,
        seed=seed,
        agents=agents,
        use_llm=use_llm,
        strict_llm=strict_llm,
        llm_call_limit=llm_call_limit,
        llm_calls_used=llm_calls_used,
        previous_finish_order=previous_finish_order,
        logger=logger,
    ):
        final_llm_calls = int(event.get("llmCallsUsed", final_llm_calls))
        if event.get("event") == "finish":
            finished_hand = event["hand"]
    if finished_hand is None:
        raise RuntimeError(f"hand {hand_no} did not finish")
    return finished_hand, final_llm_calls


def simulate_four_agent_match(
    *,
    seed: str = "four-agent-demo",
    max_hands: int = 120,
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    env_path: str | Path | None = ".env",
    provider: str = "deepseek-flash",
    model_override: str | None = DEFAULT_FLASH_MODEL,
    use_llm: bool = True,
    strict_llm: bool = False,
    llm_call_limit: int | None = None,
    players: list[dict[str, Any]] | None = None,
    key_names: list[str] | None = None,
    logger: Logger | None = None,
) -> dict[str, Any]:
    players = list(players or DEFAULT_PLAYERS)
    ids = player_ids(players)
    agents, agent_meta = build_agents(
        players=players,
        env_path=env_path,
        provider=provider,
        model_override=model_override,
        use_llm=use_llm,
        key_names=key_names,
    )

    output_path = Path(output_dir)
    levels = {"A": "2", "B": "2"}
    level_rank = "2"
    starter = ids[0]
    hand_summaries: list[dict[str, Any]] = []
    hand_files: list[str] = []
    match_winner = None
    llm_calls_used = 0
    previous_finish_order: list[str] | None = None
    if logger:
        logger(
            f"[match] start seed={seed} provider={provider} model={model_override} "
            f"useLlm={use_llm} strictLlm={strict_llm} maxHands={max_hands}"
        )
        for uid in ids:
            meta = agent_meta[uid]
            logger(
                f"[agent] {uid} provider={meta['provider']} model={meta['model']} "
                f"keyEnv={meta['apiKeyEnv']} llmEnabled={meta['llmEnabled']}"
            )

    for hand_no in range(1, max_hands + 1):
        planned_file = output_path / hand_filename(hand_no, levels, level_rank)
        if logger:
            logger(f"[hand {hand_no:03d}] file={planned_file}")
        hand, llm_calls_used = simulate_four_agent_hand(
            hand_no=hand_no,
            players=players,
            levels=dict(levels),
            level_rank=level_rank,
            starter=starter,
            seed=seed,
            agents=agents,
            use_llm=use_llm,
            strict_llm=strict_llm,
            llm_call_limit=llm_call_limit,
            llm_calls_used=llm_calls_used,
            previous_finish_order=previous_finish_order,
            logger=logger,
        )
        result = hand["result"]
        hand_file = output_path / hand_filename(hand_no, levels, level_rank)
        write_json(hand_file, hand)
        if logger:
            logger(f"[hand {hand_no:03d}] wrote {hand_file}")
        hand_files.append(str(hand_file))
        hand_summaries.append(
            {
                "handNo": hand_no,
                "file": str(hand_file),
                "levelRank": hand["levelRank"],
                "starter": hand["starter"],
                "winnerTeam": result.get("winnerTeam"),
                "finishOrder": hand["finishOrder"],
                "upgrade": result.get("upgrade"),
                "nextLevels": result.get("nextLevels"),
                "passedA": result.get("rankResult", {}).get("passedA"),
                "turns": len(hand["game"]["rounds"]),
                "validationOk": hand["validationOk"],
                "tribute": hand["tribute"],
            }
        )

        levels = dict(result["nextLevels"])
        level_rank = result["rankResult"]["toLevel"]
        starter = hand["finishOrder"][-1]
        previous_finish_order = list(hand["finishOrder"])
        if result["rankResult"].get("passedA"):
            match_winner = result["winnerTeam"]
            break

    summary = {
        "ok": match_winner is not None and all(item["validationOk"] for item in hand_summaries),
        "seed": seed,
        "players": players,
        "agents": agent_meta,
        "provider": provider,
        "model": model_override,
        "useLlm": use_llm,
        "strictLlm": strict_llm,
        "llmCallLimit": llm_call_limit,
        "llmCallsUsed": llm_calls_used,
        "handsPlayed": len(hand_summaries),
        "matchWinnerTeam": match_winner,
        "finalLevels": levels,
        "handFiles": hand_files,
        "summary": hand_summaries,
    }
    write_json(output_path / "match_summary.json", summary)
    if logger:
        logger(
            f"[match] finish ok={summary['ok']} hands={summary['handsPlayed']} "
            f"winner={summary['matchWinnerTeam']} finalLevels={level_text(summary['finalLevels'])} "
            f"llmCalls={summary['llmCallsUsed']}"
        )
        logger(f"[match] wrote {output_path / 'match_summary.json'}")
    return summary


def parse_key_names(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a four-agent Guandan match and write one JSON file per hand.")
    parser.add_argument("--seed", default="four-agent-demo", help="deterministic deal seed")
    parser.add_argument("--max-hands", type=int, default=120, help="safety cap while climbing from 2 to passed A")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="directory for hand_XXX JSON files")
    parser.add_argument("--env", default=".env", help="env file containing DS_API_KEY_1..4 or DS_API_KEY plus numbered keys")
    parser.add_argument("--provider", choices=["llm", "deepseek", "deepseek-flash"], default="deepseek-flash")
    parser.add_argument("--model", help="model id override; defaults to deepseek-v4-flash for flash provider")
    parser.add_argument("--key-names", help="comma-separated key env names mapped to player order")
    parser.add_argument("--llm-call-limit", type=int, help="cap LLM calls, then continue with rule engine")
    parser.add_argument("--strict-llm", action="store_true", help="require every decision to be a valid LLM decision; never fall back")
    parser.add_argument("--no-llm", action="store_true", help="disable LLM calls and use rule agents only")
    parser.add_argument("--quiet", action="store_true", help="disable progress logs on stderr")
    parser.add_argument("--summary-only", action="store_true", help="print compact match summary")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    ensure_stderr_utf8()
    model = args.model
    if model is None and args.provider == "deepseek-flash":
        model = DEFAULT_FLASH_MODEL
    result = simulate_four_agent_match(
        seed=args.seed,
        max_hands=args.max_hands,
        output_dir=args.output_dir,
        env_path=args.env,
        provider=args.provider,
        model_override=model,
        use_llm=not args.no_llm,
        strict_llm=args.strict_llm,
        llm_call_limit=args.llm_call_limit,
        key_names=parse_key_names(args.key_names),
        logger=None if args.quiet else stderr_logger,
    )
    printable = {
        key: result[key]
        for key in (
            "ok",
            "seed",
            "provider",
            "model",
            "useLlm",
            "strictLlm",
            "llmCallsUsed",
            "handsPlayed",
            "matchWinnerTeam",
            "finalLevels",
            "handFiles",
            "summary",
        )
    } if args.summary_only else result
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
