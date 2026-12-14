"""Complete, rank-directed Guandan enumeration shared by play, replay and the CLI."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from typing import Any, Iterable, Iterator

from .guandan_referee import (
    RANKS, SUITS, TYPE_ALIASES, GuandanRuleError, HandAnalysis,
    analyze_candidates, beats, bomb_tier, build_analysis, normalize_card,
    normalize_rank, point_value, sequence_windows,
)


def card_sort_key(card: str, level_rank: str) -> tuple[int, int, int, str]:
    if card == "SJ":
        return (2, 15, 0, card)
    if card == "BJ":
        return (2, 16, 0, card)
    rank, suit = card[:-1], card[-1]
    return (0, point_value(rank, level_rank), SUITS.index(suit), card)


def sorted_cards(cards: Iterable[str], level_rank: str) -> list[str]:
    return sorted(cards, key=lambda card: card_sort_key(card, level_rank))


def play_sort_key(play: dict[str, Any]) -> tuple[Any, ...]:
    analysis = play["analysis"]
    return (
        analysis.get("kind", ""),
        analysis.get("size", 0),
        analysis.get("primaryValue", 0),
        analysis.get("bombSize", 0),
        tuple(play["cards"]),
    )


def resolve_previous_play(previous_play: Any, level_rank: str) -> HandAnalysis | None:
    if previous_play in (None, {}, []):
        return None
    if isinstance(previous_play, list):
        cards = previous_play
        declared_type = None
    elif isinstance(previous_play, dict):
        cards = previous_play.get("cards") or previous_play.get("play") or []
        declared_type = previous_play.get("declaredType") or previous_play.get("type") or previous_play.get("kind")
    else:
        raise GuandanRuleError("previousPlay must be null, a card list, or an object with cards")

    candidates = analyze_candidates(cards, level_rank)
    if declared_type:
        declared_key = TYPE_ALIASES.get(str(declared_type).strip())
        declared_key = declared_key or TYPE_ALIASES.get(str(declared_type).strip().lower())
        if declared_key is None:
            raise GuandanRuleError(f"unknown previous declaredType: {declared_type}")
        candidates = [candidate for candidate in candidates if candidate.kind == declared_key]
    if not candidates:
        raise GuandanRuleError("previousPlay does not form a legal Guandan hand type")
    return candidates[0]


def _patterns(hand: list[str], level: str, previous: HandAnalysis | None
              ) -> Iterator[tuple[tuple[str, ...], HandAnalysis]]:
    """Build only feasible shapes. Wildcards are a shared budget across all ranks."""
    counts = Counter(hand)
    wild = level + "H"
    budget = counts[wild]
    by_rank: dict[str, list[str]] = defaultdict(list)
    for card in sorted(counts):
        if card != wild and card not in ("SJ", "BJ"):
            by_rank[card[:-1]].extend([card] * counts[card])

    options: dict[tuple[str, int], list[tuple[tuple[str, ...], int]]] = {}

    def choices(rank: str, size: int):
        key = (rank, size)
        if key not in options:
            pool = by_rank[rank]
            options[key] = [
                (cards, used)
                for used in range(max(0, size - len(pool)), min(size, budget) + 1)
                for cards in dict.fromkeys(combinations(pool, size - used))
            ]
        return options[key]

    def allocate(ranks: tuple[str, ...], copies: int, left: int = budget):
        if not ranks:
            yield ()
            return
        for cards, used in choices(ranks[0], copies):
            if used <= left:
                for tail in allocate(ranks[1:], copies, left - used):
                    yield cards + (wild,) * used + tail

    def needed(kind: str) -> bool:
        return previous is None or previous.kind == kind

    if needed("single"):
        for card in counts:
            rank = card if card in ("SJ", "BJ") else card[:-1]
            yield (card,), build_analysis("single", rank, level, 1)

    jokers = [j for j in ("SJ", "BJ") if counts[j] >= 2]
    if len(jokers) == 2:
        yield ("SJ", "SJ", "BJ", "BJ"), build_analysis("four_jokers", "BJ", level, 4, tier=100)
    if needed("pair"):
        for joker in jokers:
            yield (joker, joker), build_analysis("pair", joker, level, 2)

    for rank in RANKS:
        capacity = len(by_rank[rank]) + budget
        for size in range(2, capacity + 1):
            kind = "pair" if size == 2 else "trio" if size == 3 else "bomb"
            if kind != "bomb" and not needed(kind):
                continue
            power = {"tier": bomb_tier(size), "bomb_size": size} if kind == "bomb" else {}
            analysis = build_analysis(kind, rank, level, size, **power)
            for cards, used in choices(rank, size):
                yield cards + (wild,) * used, analysis

    if needed("trio_pair") and len(hand) >= 5:
        for rank in RANKS:
            if not choices(rank, 3):
                continue
            analysis = build_analysis("trio_pair", rank, level, 5)
            for cards, used in choices(rank, 3):
                trio = cards + (wild,) * used
                for joker in jokers:
                    yield trio + (joker, joker), analysis
                for other in RANKS:
                    if rank == other:
                        continue
                    for pair, extra in choices(other, 2):
                        if used + extra <= budget:
                            yield trio + pair + (wild,) * extra, analysis

    for kind, length, copies in (("chain_pair", 3, 2), ("chain_trio", 2, 3), ("straight", 5, 1)):
        if len(hand) < length * copies or (copies > 1 and not needed(kind)):
            continue
        for window in sequence_windows(length):
            if sum(max(0, copies - len(by_rank[r])) for r in window) > budget:
                continue
            analysis = build_analysis(kind, window[-1], level, length * copies, sequence=window)
            for cards in allocate(window, copies):
                if needed(kind):
                    yield cards, analysis
                if copies == 1:
                    suits = {c[-1] for c in cards if c != wild}
                    if len(suits) == 1:
                        yield cards, build_analysis("straight_flush", window[-1], level, 5,
                                                    tier=3, sequence=window, suit=next(iter(suits)))


def decision_plays(plays: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """One action per card multiset and declared type, as interpreted by the referee."""
    actions = {}
    for play in plays:
        analysis = play["analysis"]
        key = (tuple(play["cards"]), analysis["kind"])
        if key not in actions or analysis["primaryValue"] > actions[key]["analysis"]["primaryValue"]:
            actions[key] = play
    return list(actions.values())


def list_legal_plays(
    hand: Iterable[str],
    previous_play: Any = None,
    *,
    level_rank: str = "2",
    include_pass: bool = False,
) -> dict[str, Any]:
    level = normalize_rank(level_rank)
    normalized_hand = [normalize_card(card) for card in hand]
    previous = resolve_previous_play(previous_play, level)
    if any(n > 2 for n in Counter(normalized_hand).values()):
        raise GuandanRuleError("hand exceeds two-deck limit")
    seen = set()
    plays = []
    for cards, analysis in _patterns(normalized_hand, level, previous):
        if previous is not None and not beats(analysis, previous):
            continue
        ordered = sorted_cards(cards, level)
        signature = (tuple(ordered), analysis)
        if signature not in seen:
            seen.add(signature)
            plays.append({"action": "play", "cards": ordered, "analysis": analysis.to_dict()})

    plays.sort(key=play_sort_key)
    result: dict[str, Any] = {
        "ok": True,
        "levelRank": level,
        "previous": previous.to_dict() if previous else None,
        "handCount": len(normalized_hand),
        "count": len(plays),
        "plays": plays,
    }
    if include_pass and previous is not None:
        result["pass"] = {"action": "pass", "legal": True}
    return result
