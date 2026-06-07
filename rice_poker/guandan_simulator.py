"""Full-match Guandan simulator using the rule agent policy.

The simulator is intentionally deterministic by seed and does not call the LLM.
It uses fast candidate generation for play selection, then validates every
finished hand through the referee.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .guandan_agent import build_analysis, choose_emotion, normalize_play_for_output, normalize_scene, score_play
from .guandan_referee import (
    RANKS,
    SUITS,
    HandAnalysis,
    analyze_candidates,
    analyze_play,
    beats,
    choose_legal_analysis,
    deal,
    normalize_card,
    score_finish,
    validate_game,
)


DEFAULT_PLAYERS = [
    {"uid": "u001", "seat": "E", "teamId": "A"},
    {"uid": "u002", "seat": "S", "teamId": "B"},
    {"uid": "u003", "seat": "W", "teamId": "A"},
    {"uid": "u004", "seat": "N", "teamId": "B"},
]
EMOTION_PASS = "先忍一手，后面再清算。"


def card_sort_key(card: str) -> tuple[int, int, int, str]:
    if card == "SJ":
        return (2, 15, 0, card)
    if card == "BJ":
        return (2, 16, 0, card)
    rank, suit = card[:-1], card[-1]
    return (0, RANKS.index(rank), SUITS.index(suit), card)


def sorted_cards(cards: Iterable[str]) -> list[str]:
    return sorted((normalize_card(card) for card in cards), key=card_sort_key)


def player_ids(players: list[dict[str, Any]]) -> list[str]:
    return [str(player["uid"]) for player in players]


def team_map(players: list[dict[str, Any]]) -> dict[str, str]:
    return {str(player["uid"]): str(player.get("teamId") or ("A" if index % 2 == 0 else "B")) for index, player in enumerate(players)}


def next_active_after(players: list[str], active: set[str], uid: str) -> str | None:
    if not active:
        return None
    start = players.index(uid)
    for offset in range(1, len(players) + 1):
        candidate = players[(start + offset) % len(players)]
        if candidate in active:
            return candidate
    return None


def partner_of(players: list[str], teams: dict[str, str], uid: str) -> str | None:
    for candidate in players:
        if candidate != uid and teams[candidate] == teams[uid]:
            return candidate
    return None


def unique_combinations(cards: list[str], size: int, limit: int | None = None) -> list[list[str]]:
    seen: set[tuple[str, ...]] = set()
    results: list[list[str]] = []
    for combo in itertools.combinations(cards, size):
        key = tuple(sorted_cards(combo))
        if key in seen:
            continue
        seen.add(key)
        results.append(list(key))
        if limit is not None and len(results) >= limit:
            break
    return results


def rank_cards(counter: Counter[str], rank: str, level_rank: str) -> list[str]:
    cards: list[str] = []
    wildcard = f"{level_rank}H"
    for suit in SUITS:
        code = f"{rank}{suit}"
        if code == wildcard:
            continue
        cards.extend([code] * counter[code])
    cards.extend([wildcard] * counter[wildcard])
    return sorted_cards(cards)


def same_rank_groups(counter: Counter[str], rank: str, size: int, level_rank: str, limit: int = 4) -> list[list[str]]:
    return unique_combinations(rank_cards(counter, rank, level_rank), size, limit=limit)


def pair_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    for joker in ("SJ", "BJ"):
        if counter[joker] >= 2:
            groups.append([joker, joker])
    for rank in RANKS:
        groups.extend(same_rank_groups(counter, rank, 2, level_rank, limit=3))
    return groups


def trio_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    for rank in RANKS:
        groups.extend(same_rank_groups(counter, rank, 3, level_rank, limit=3))
    return groups


def bomb_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    if counter["SJ"] >= 2 and counter["BJ"] >= 2:
        groups.append(["SJ", "SJ", "BJ", "BJ"])
    for rank in RANKS:
        cards = rank_cards(counter, rank, level_rank)
        for size in range(4, min(len(cards), 8) + 1):
            groups.extend(unique_combinations(cards, size, limit=3))
    return groups


def take_one_for_rank(counter: Counter[str], rank: str, level_rank: str, *, suit: str | None = None) -> str | None:
    wildcard = f"{level_rank}H"
    if suit is not None:
        code = f"{rank}{suit}"
        if code != wildcard and counter[code] > 0:
            return code
        return None
    for candidate_suit in SUITS:
        code = f"{rank}{candidate_suit}"
        if code != wildcard and counter[code] > 0:
            return code
    return None


def sequence_windows(length: int) -> list[tuple[str, ...]]:
    points = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")
    return [tuple(points[i : i + length]) for i in range(len(points) - length + 1)]


def sequence_group(counter: Counter[str], sequence: tuple[str, ...], level_rank: str, *, suit: str | None = None) -> list[str] | None:
    working = counter.copy()
    wildcards = [f"{level_rank}H"] * working[f"{level_rank}H"]
    cards: list[str] = []
    for rank in sequence:
        card = take_one_for_rank(working, rank, level_rank, suit=suit)
        if card:
            working[card] -= 1
            cards.append(card)
        elif wildcards:
            wildcard = wildcards.pop()
            working[wildcard] -= 1
            cards.append(wildcard)
        else:
            return None
    return sorted_cards(cards)


def straight_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    for sequence in sequence_windows(5):
        group = sequence_group(counter, sequence, level_rank)
        if group:
            groups.append(group)
        for suit in SUITS:
            flush = sequence_group(counter, sequence, level_rank, suit=suit)
            if flush:
                groups.append(flush)
    return groups


def chain_pair_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    for sequence in sequence_windows(3):
        working = counter.copy()
        cards: list[str] = []
        ok = True
        for rank in sequence:
            options = same_rank_groups(working, rank, 2, level_rank, limit=1)
            if not options:
                ok = False
                break
            choice = options[0]
            cards.extend(choice)
            for card in choice:
                working[card] -= 1
        if ok:
            groups.append(sorted_cards(cards))
    return groups


def chain_trio_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    for sequence in sequence_windows(2):
        working = counter.copy()
        cards: list[str] = []
        ok = True
        for rank in sequence:
            options = same_rank_groups(working, rank, 3, level_rank, limit=1)
            if not options:
                ok = False
                break
            choice = options[0]
            cards.extend(choice)
            for card in choice:
                working[card] -= 1
        if ok:
            groups.append(sorted_cards(cards))
    return groups


def trio_pair_groups(counter: Counter[str], level_rank: str) -> list[list[str]]:
    groups: list[list[str]] = []
    trios = trio_groups(counter, level_rank)
    pairs = pair_groups(counter, level_rank)
    for trio in trios:
        remaining = counter.copy()
        for card in trio:
            remaining[card] -= 1
        for pair in pairs:
            if all(remaining[card] >= count for card, count in Counter(pair).items()):
                groups.append(sorted_cards(trio + pair))
                break
    return groups


def raw_candidate_groups(hand: list[str], level_rank: str) -> list[list[str]]:
    counter = Counter(sorted_cards(hand))
    groups: list[list[str]] = []
    groups.extend([[card] for card in sorted(counter)])
    groups.extend(pair_groups(counter, level_rank))
    groups.extend(trio_groups(counter, level_rank))
    groups.extend(straight_groups(counter, level_rank))
    groups.extend(trio_pair_groups(counter, level_rank))
    groups.extend(chain_pair_groups(counter, level_rank))
    groups.extend(chain_trio_groups(counter, level_rank))
    groups.extend(bomb_groups(counter, level_rank))
    unique: dict[tuple[str, ...], list[str]] = {}
    for group in groups:
        key = tuple(sorted_cards(group))
        if all(counter[card] >= count for card, count in Counter(key).items()):
            unique[key] = list(key)
    return list(unique.values())


def previous_analysis(previous_play: dict[str, Any] | None, level_rank: str) -> HandAnalysis | None:
    if not previous_play:
        return None
    declared_type = previous_play.get("declaredType") or previous_play.get("type")
    if declared_type:
        analysis, errors = choose_legal_analysis(
            previous_play["cards"],
            level_rank,
            declared_type=declared_type,
        )
        if analysis is not None and not errors:
            return analysis
    return analyze_play(previous_play["cards"], level_rank)


def fast_legal_plays(hand: list[str], previous_play: dict[str, Any] | None, level_rank: str) -> list[dict[str, Any]]:
    previous = previous_analysis(previous_play, level_rank)
    seen: set[tuple[Any, ...]] = set()
    plays: list[dict[str, Any]] = []
    for group in raw_candidate_groups(hand, level_rank):
        for analysis in analyze_candidates(group, level_rank):
            if previous is not None and not beats(analysis, previous):
                continue
            key = (tuple(group), analysis.kind, analysis.primary_rank, analysis.size, analysis.bomb_size, analysis.sequence, analysis.suit)
            if key in seen:
                continue
            seen.add(key)
            plays.append({"action": "play", "cards": group, "analysis": analysis.to_dict()})
    return plays


def pass_play() -> dict[str, Any]:
    return {"action": "pass", "cards": [], "analysis": {"kind": "pass", "name": "过牌", "size": 0}}


def agent_decide(scene: dict[str, Any], legal_plays: list[dict[str, Any]]) -> dict[str, Any]:
    context = normalize_scene(scene)
    candidates = list(legal_plays)
    if context.previous_play not in (None, {}, []):
        candidates.append(pass_play())
    if not candidates:
        return {
            "Analysis": "当前没有可出的合法牌型，只能过牌。",
            "Play": {"action": "pass", "cards": []},
            "EmotionalExpression": EMOTION_PASS,
        }
    scored = []
    for play in candidates:
        score, reason = score_play(play, context)
        output_play = normalize_play_for_output(play)
        scored.append({"score": score, "reason": reason, "play": output_play})
    scored.sort(key=lambda item: item["score"], reverse=True)
    chosen = scored[0]
    return {
        "Analysis": build_analysis(chosen, context),
        "Play": chosen["play"],
        "EmotionalExpression": choose_emotion(chosen, context),
    }


def remove_cards(hand: list[str], cards: list[str]) -> None:
    for card in cards:
        hand.remove(card)


def complete_finish_order(players: list[str], finish_order: list[str]) -> list[str]:
    order = list(finish_order)
    for uid in players:
        if uid not in order:
            order.append(uid)
    return order


def simulate_hand(
    *,
    hand_no: int,
    players: list[dict[str, Any]],
    levels: dict[str, str],
    level_rank: str,
    starter: str,
    seed: str,
) -> dict[str, Any]:
    ids = player_ids(players)
    teams = team_map(players)
    initial_hands = deal(ids, seed=f"{seed}:hand:{hand_no}", starter=starter)
    hands = {uid: sorted_cards(cards) for uid, cards in initial_hands.items()}
    rounds: list[dict[str, Any]] = []
    finish_order: list[str] = []
    current_trick: dict[str, Any] | None = None
    next_player = starter
    turn = 1

    while True:
        active = {uid for uid in ids if uid not in finish_order and hands[uid]}
        if len(finish_order) >= 2 and teams[finish_order[0]] == teams[finish_order[1]]:
            break
        if len(finish_order) >= 3:
            break

        previous = None
        if current_trick is not None:
            previous = {
                "player": current_trick["lastPlayer"],
                "cards": current_trick["cards"],
                "declaredType": current_trick["kind"],
            }
        scene = {
            "agentUid": next_player,
            "levelRank": level_rank,
            "levels": levels,
            "hand": hands[next_player],
            "previousPlay": previous,
            "players": players,
            "remainingCounts": {uid: len(hands[uid]) for uid in ids},
            "finishOrder": list(finish_order),
        }
        legal = fast_legal_plays(hands[next_player], previous, level_rank)
        decision = agent_decide(scene, legal)
        play = decision["Play"]
        action = play["action"]
        cards = list(play.get("cards") or [])

        if action == "pass":
            if current_trick is None:
                raise RuntimeError(f"leader {next_player} attempted to pass")
            current_trick["passes"].append(next_player)
            rounds.append(
                {
                    "turn": turn,
                    "player": next_player,
                    "action": "pass",
                    "cards": [],
                    "remainCount": len(hands[next_player]),
                    "agentOutput": decision,
                }
            )
            last_player = current_trick["lastPlayer"]
            active = {uid for uid in ids if uid not in finish_order and hands[uid]}
            required_passes = len([uid for uid in active if uid != last_player])
            if last_player not in active:
                required_passes = len(active)
            if len(current_trick["passes"]) >= required_passes:
                if last_player in active:
                    next_player = last_player
                else:
                    partner = partner_of(ids, teams, last_player)
                    next_player = partner if partner in active else next_active_after(ids, active, last_player)
                current_trick = None
            else:
                next_player = next_active_after(ids, active, next_player)
        else:
            acting_player = next_player
            remove_cards(hands[next_player], cards)
            finished_now = not hands[next_player] and next_player not in finish_order
            if finished_now:
                finish_order.append(next_player)
            declared_type = play.get("type") or analyze_play(cards, level_rank).kind
            rounds.append(
                {
                    "turn": turn,
                    "player": next_player,
                    "action": "play",
                    "cards": cards,
                    "declaredType": declared_type,
                    "remainCount": len(hands[next_player]),
                    "agentOutput": decision,
                }
            )
            if len(finish_order) >= 2 and teams[finish_order[0]] == teams[finish_order[1]]:
                break
            if len(finish_order) >= 3:
                break
            active = {uid for uid in ids if uid not in finish_order and hands[uid]}
            if finished_now:
                partner = partner_of(ids, teams, acting_player)
                current_trick = None
                next_player = partner if partner in active else next_active_after(ids, active, acting_player)
            else:
                current_trick = {
                    "lastPlayer": acting_player,
                    "cards": cards,
                    "kind": declared_type,
                    "passes": [],
                }
                next_player = next_active_after(ids, active, acting_player)

        turn += 1
        if turn > 1000:
            raise RuntimeError(f"hand {hand_no} exceeded 1000 turns")

    full_order = complete_finish_order(ids, finish_order)
    result = score_finish(ids, teams, finish_order, levels)
    game = {
        "gameId": f"sim_{hand_no:03d}",
        "game": "guandan",
        "mode": "classic-simulation",
        "levelRank": level_rank,
        "levels": levels,
        "players": players,
        "starter": starter,
        "initialHands": initial_hands,
        "rounds": rounds,
        "result": {
            "winnerTeam": result.get("winnerTeam"),
            "finishOrder": full_order,
            "upgrade": result.get("upgrade"),
        },
    }
    validation = validate_game(game)
    return {
        "handNo": hand_no,
        "levelRank": level_rank,
        "starter": starter,
        "game": game,
        "finishOrder": full_order,
        "result": result,
        "validationOk": validation["ok"],
        "validationErrors": validation["errors"],
    }


def simulate_match(seed: str = "demo", max_hands: int = 80) -> dict[str, Any]:
    players = list(DEFAULT_PLAYERS)
    ids = player_ids(players)
    levels = {"A": "2", "B": "2"}
    level_rank = "2"
    starter = ids[0]
    hands: list[dict[str, Any]] = []
    match_winner = None

    for hand_no in range(1, max_hands + 1):
        hand = simulate_hand(
            hand_no=hand_no,
            players=players,
            levels=dict(levels),
            level_rank=level_rank,
            starter=starter,
            seed=seed,
        )
        hands.append(hand)
        result = hand["result"]
        levels = dict(result["nextLevels"])
        level_rank = result["rankResult"]["toLevel"]
        starter = hand["finishOrder"][-1]
        if result["rankResult"].get("passedA"):
            match_winner = result["winnerTeam"]
            break

    return {
        "ok": match_winner is not None and all(hand["validationOk"] for hand in hands),
        "seed": seed,
        "players": players,
        "handsPlayed": len(hands),
        "matchWinnerTeam": match_winner,
        "finalLevels": levels,
        "hands": hands,
        "summary": [
            {
                "handNo": hand["handNo"],
                "levelRank": hand["levelRank"],
                "winnerTeam": hand["result"]["winnerTeam"],
                "finishOrder": hand["finishOrder"],
                "upgrade": hand["result"]["upgrade"],
                "nextLevels": hand["result"]["nextLevels"],
                "passedA": hand["result"]["rankResult"]["passedA"],
                "turns": len(hand["game"]["rounds"]),
                "validationOk": hand["validationOk"],
            }
            for hand in hands
        ],
    }


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate a Guandan match from level 2 until passing A.")
    parser.add_argument("--seed", default="demo", help="deterministic simulation seed")
    parser.add_argument("--max-hands", type=int, default=80, help="safety cap")
    parser.add_argument("--output", help="write full match JSON to this path")
    parser.add_argument("--summary-only", action="store_true", help="print only compact summary")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    result = simulate_match(seed=args.seed, max_hands=args.max_hands)
    if args.output:
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    printable = {
        key: result[key]
        for key in ("ok", "seed", "handsPlayed", "matchWinnerTeam", "finalLevels", "summary")
    } if args.summary_only else result
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
