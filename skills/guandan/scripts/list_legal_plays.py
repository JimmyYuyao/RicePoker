"""List every legal Guandan play from a hand, optionally against a previous play."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator


REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rice_poker.guandan_referee import (  # noqa: E402
    RANKS,
    SUITS,
    TYPE_ALIASES,
    HandAnalysis,
    GuandanRuleError,
    analyze_candidates,
    beats,
    normalize_card,
    normalize_rank,
    point_value,
)


FIXED_SIZE_TYPES = (1, 2, 3, 5, 6)


def card_sort_key(card: str, level_rank: str) -> tuple[int, int, int, str]:
    if card == "SJ":
        return (2, 15, 0, card)
    if card == "BJ":
        return (2, 16, 0, card)
    rank, suit = card[:-1], card[-1]
    return (0, point_value(rank, level_rank), SUITS.index(suit), card)


def sorted_cards(cards: Iterable[str], level_rank: str) -> list[str]:
    return sorted(cards, key=lambda card: card_sort_key(card, level_rank))


def multiset_combinations(counter: Counter[str], size: int, level_rank: str) -> Iterator[list[str]]:
    items = sorted(counter.items(), key=lambda item: card_sort_key(item[0], level_rank))
    suffix_totals: list[int] = [0] * (len(items) + 1)
    for index in range(len(items) - 1, -1, -1):
        suffix_totals[index] = suffix_totals[index + 1] + items[index][1]

    def walk(index: int, remaining: int, chosen: list[str]) -> Iterator[list[str]]:
        if remaining == 0:
            yield list(chosen)
            return
        if index >= len(items) or suffix_totals[index] < remaining:
            return

        code, count = items[index]
        max_take = min(count, remaining)
        for take in range(max_take + 1):
            if take:
                chosen.extend([code] * take)
            yield from walk(index + 1, remaining - take, chosen)
            if take:
                del chosen[-take:]

    yield from walk(0, size, [])


def target_rank_subsets(counter: Counter[str], rank: str, level_rank: str) -> Iterator[list[str]]:
    wildcard_code = f"{level_rank}H"
    rank_counter = Counter()
    for suit in SUITS:
        code = f"{rank}{suit}"
        if code != wildcard_code and counter[code]:
            rank_counter[code] = counter[code]

    rank_items = sorted(rank_counter.items(), key=lambda item: card_sort_key(item[0], level_rank))
    wildcard_count = counter[wildcard_code]

    def walk(index: int, chosen: list[str]) -> Iterator[list[str]]:
        if index == len(rank_items):
            for wildcards in range(wildcard_count + 1):
                combo = chosen + [wildcard_code] * wildcards
                if len(combo) >= 4:
                    yield combo
            return

        code, count = rank_items[index]
        for take in range(count + 1):
            if take:
                chosen.extend([code] * take)
            yield from walk(index + 1, chosen)
            if take:
                del chosen[-take:]

    yield from walk(0, [])


def bomb_combinations(counter: Counter[str], level_rank: str) -> Iterator[list[str]]:
    for rank in RANKS:
        yield from target_rank_subsets(counter, rank, level_rank)
    if counter["SJ"] >= 2 and counter["BJ"] >= 2:
        yield ["SJ", "SJ", "BJ", "BJ"]


def analysis_key(analysis: HandAnalysis) -> tuple[Any, ...]:
    return (
        analysis.kind,
        analysis.primary_rank,
        analysis.primary_value,
        analysis.size,
        analysis.tier,
        analysis.bomb_size,
        analysis.sequence,
        analysis.suit,
    )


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


def candidate_card_groups(hand: Iterable[str], level_rank: str) -> Iterator[list[str]]:
    hand_counter = Counter(normalize_card(card) for card in hand)
    hand_size = sum(hand_counter.values())

    for size in FIXED_SIZE_TYPES:
        if hand_size >= size:
            yield from multiset_combinations(hand_counter, size, level_rank)
    yield from bomb_combinations(hand_counter, level_rank)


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
    seen: set[tuple[Any, ...]] = set()
    plays: list[dict[str, Any]] = []

    for cards in candidate_card_groups(normalized_hand, level):
        canonical_cards = sorted_cards(cards, level)
        for analysis in analyze_candidates(canonical_cards, level):
            if previous is not None and not beats(analysis, previous):
                continue
            key = (tuple(canonical_cards), analysis_key(analysis))
            if key in seen:
                continue
            seen.add(key)
            plays.append(
                {
                    "action": "play",
                    "cards": canonical_cards,
                    "analysis": analysis.to_dict(),
                }
            )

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


def load_request(path: str | None) -> dict[str, Any]:
    if path:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    if not sys.stdin.isatty():
        text = sys.stdin.read().strip()
        if text:
            return json.loads(text)
    return {}


def split_cards_arg(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def print_json(data: dict[str, Any]) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List legal Guandan plays from a hand.")
    parser.add_argument("path", nargs="?", help="JSON request file. Reads stdin when omitted.")
    parser.add_argument("--level", dest="level_rank", help="current level rank, defaults to request.levelRank or 2")
    parser.add_argument("--hand", help="comma-separated current hand cards")
    parser.add_argument("--previous", help="comma-separated previous play cards")
    parser.add_argument("--previous-type", help="declared type/kind for --previous")
    parser.add_argument("--include-pass", action="store_true", help="include pass as a legal action when responding")
    args = parser.parse_args(argv)

    try:
        request = load_request(args.path)
        hand = split_cards_arg(args.hand) or request.get("hand") or request.get("currentHand") or []
        previous: Any = request.get("previousPlay", request.get("lastPlay", request.get("previous")))
        if args.previous:
            previous = {"cards": split_cards_arg(args.previous)}
            if args.previous_type:
                previous["declaredType"] = args.previous_type
        level_rank = args.level_rank or request.get("levelRank", "2")
        include_pass = args.include_pass or bool(request.get("includePass", False))
        result = list_legal_plays(hand, previous, level_rank=level_rank, include_pass=include_pass)
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
        print_json(result)
        return 1

    print_json(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
