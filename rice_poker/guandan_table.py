"""Common seats, hand ordering and deterministic rule choices."""

from __future__ import annotations

from collections import Counter
from functools import cache
from typing import Any, Iterable

from .guandan_agent import build_analysis, choose_emotion, normalize_play_for_output, normalize_scene, score_play
from .guandan_referee import RANKS, SUITS, normalize_card
from .guandan_plays import list_legal_plays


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
    return {str(player["uid"]): str(player.get("teamId") or player.get("side") or ("A" if index % 2 == 0 else "B")) for index, player in enumerate(players)}


def fast_legal_plays(hand: list[str], previous_play: dict[str, Any] | None, level_rank: str) -> list[dict[str, Any]]:
    return list_legal_plays(hand, previous_play, level_rank=level_rank)["plays"]


def pass_play() -> dict[str, Any]:
    return {"action": "pass", "cards": [], "analysis": {"kind": "pass", "name": "过牌", "size": 0}}


def endgame_costs(hand: list[str], candidates: list[dict[str, Any]], level: str, *,
                  max_states: int | None = None) -> list[int]:
    """Minimum future leads, assuming we keep control. Identical cards share a state."""
    groups = {tuple(sorted(play["cards"])) for play in fast_legal_plays(hand, None, level)}
    by_first = {card: [Counter(group) for group in groups if group[0] == card] for card in hand}

    @cache
    def leads(cards: tuple[str, ...]) -> int:
        if not cards:
            return 0
        if max_states is not None and leads.cache_info().misses > max_states:
            raise TimeoutError("余牌分组超过状态预算")
        held = Counter(cards)
        # Every partition has a group containing the smallest card. Try that group first.
        return 1 + min(
            leads(tuple((held - group).elements()))
            for group in by_first[cards[0]] if group <= held
        )

    held = Counter(hand)
    return [leads(tuple(sorted((held - Counter(play["cards"])).elements()))) for play in candidates]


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
    costs = None
    if scene.get("strategy") == "endgame" and len(context.hand) <= 8 and len(candidates) > 1:
        costs = endgame_costs(context.hand, candidates, context.level_rank)
    scored = []
    for index, play in enumerate(candidates):
        score, reason = score_play(play, context)
        if costs is not None:
            score -= costs[index] * 30
            reason += f"若之后能连续领出，余牌最少还需{costs[index]}手。"
        output_play = normalize_play_for_output(play)
        scored.append({"score": score, "reason": reason, "play": output_play})
    scored.sort(key=lambda item: item["score"], reverse=True)
    chosen = scored[0]
    return {
        "Analysis": build_analysis(chosen, context),
        "Play": chosen["play"],
        "EmotionalExpression": choose_emotion(chosen, context),
    }
