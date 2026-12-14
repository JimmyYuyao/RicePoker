"""Core referee logic for classic four-player Guandan.

The module intentionally has no third-party dependencies so it can be used both
inside a backend service and as a local validation CLI.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable


SUITS = ("H", "S", "C", "D")
RANKS = ("2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")
RANK_ALIASES = {"T": "10"}
JOKER_ALIASES = {
    "SJ": "SJ",
    "XJ": "SJ",
    "LJ": "SJ",
    "SMALLJOKER": "SJ",
    "BJ": "BJ",
    "DJ": "BJ",
    "RJ": "BJ",
    "BIGJOKER": "BJ",
}
TYPE_NAMES = {
    "single": "单张",
    "pair": "对子",
    "chain_pair": "三连对",
    "trio": "三同张",
    "chain_trio": "三同连张",
    "trio_pair": "三带对",
    "straight": "顺子",
    "bomb": "炸弹",
    "straight_flush": "同花顺",
    "four_jokers": "四大天王",
}
TYPE_ALIASES = {
    "单张": "single",
    "单牌": "single",
    "single": "single",
    "对子": "pair",
    "pair": "pair",
    "三连对": "chain_pair",
    "连对": "chain_pair",
    "chain_pair": "chain_pair",
    "三同张": "trio",
    "三张": "trio",
    "trio": "trio",
    "三同连张": "chain_trio",
    "钢板": "chain_trio",
    "chain_trio": "chain_trio",
    "三带对": "trio_pair",
    "三带二": "trio_pair",
    "trio_pair": "trio_pair",
    "顺子": "straight",
    "straight": "straight",
    "炸弹": "bomb",
    "bomb": "bomb",
    "同花顺": "straight_flush",
    "straight_flush": "straight_flush",
    "四大天王": "four_jokers",
    "天王炸": "four_jokers",
    "four_jokers": "four_jokers",
}
SEQUENCE_POINTS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")


class GuandanRuleError(ValueError):
    """Raised when a card or rule value cannot be interpreted."""


@dataclass(frozen=True)
class Card:
    rank: str
    suit: str | None = None

    @property
    def code(self) -> str:
        return self.rank if self.suit is None else f"{self.rank}{self.suit}"


@dataclass(frozen=True)
class HandAnalysis:
    kind: str
    name: str
    primary_rank: str
    primary_value: int
    size: int
    tier: int
    bomb_size: int = 0
    sequence: tuple[str, ...] = ()
    suit: str | None = None

    def power_key(self) -> tuple[int, int, int]:
        if self.kind == "four_jokers":
            return (100, 4, self.primary_value)
        if self.kind == "bomb":
            return (self.tier, self.bomb_size, self.primary_value)
        return (self.tier, 0, self.primary_value)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "kind": self.kind,
            "name": self.name,
            "primaryRank": self.primary_rank,
            "primaryValue": self.primary_value,
            "size": self.size,
        }
        if self.bomb_size:
            data["bombSize"] = self.bomb_size
        if self.sequence:
            data["sequence"] = list(self.sequence)
        if self.suit:
            data["suit"] = self.suit
        return data


def normalize_rank(rank: str) -> str:
    value = str(rank).strip().upper()
    value = RANK_ALIASES.get(value, value)
    if value not in RANKS:
        raise GuandanRuleError(f"unknown rank: {rank}")
    return value


def normalize_card(card: str) -> str:
    value = str(card).strip().upper()
    if not value:
        raise GuandanRuleError("empty card code")
    compact = value.replace(" ", "").replace("-", "")
    if compact in JOKER_ALIASES:
        return JOKER_ALIASES[compact]
    if not compact:
        raise GuandanRuleError("empty card code")
    suit = compact[-1]
    rank = compact[:-1]
    if suit not in SUITS:
        raise GuandanRuleError(f"unknown suit in card: {card}")
    rank = RANK_ALIASES.get(rank, rank)
    if rank not in RANKS:
        raise GuandanRuleError(f"unknown rank in card: {card}")
    return f"{rank}{suit}"


def parse_card(card: str) -> Card:
    code = normalize_card(card)
    if code in ("SJ", "BJ"):
        return Card(code)
    return Card(code[:-1], code[-1])


def full_deck() -> list[str]:
    cards: list[str] = []
    for _ in range(2):
        for rank in RANKS:
            for suit in SUITS:
                cards.append(f"{rank}{suit}")
        cards.extend(["SJ", "BJ"])
    return cards


def deck_counter() -> Counter[str]:
    return Counter(full_deck())


def deal(players: Iterable[str], seed: str | int | None = None, starter: str | None = None) -> dict[str, list[str]]:
    """Shuffle and deal two decks to four players.

    The player order is the counter-clockwise dealing order. If `starter` is
    given, dealing starts from that player in the same order.
    """

    player_list = list(players)
    if len(player_list) != 4:
        raise GuandanRuleError("Guandan deal requires exactly four players")
    if len(set(player_list)) != 4:
        raise GuandanRuleError("players must be unique")

    deck = full_deck()
    rng = random.Random(seed)
    rng.shuffle(deck)

    if starter and starter not in player_list:
        raise GuandanRuleError("dealStarter must be a player")
    start_index = player_list.index(starter) if starter else 0
    hands = {uid: [] for uid in player_list}
    for index, card in enumerate(deck):
        uid = player_list[(start_index + index) % 4]
        hands[uid].append(card)
    return hands


def is_wildcard(card: Card, level_rank: str) -> bool:
    return card.rank == level_rank and card.suit == "H"


def point_value(rank: str, level_rank: str) -> int:
    if rank == "BJ":
        return 16
    if rank == "SJ":
        return 15
    if rank == level_rank:
        return 14
    return RANKS.index(rank) + 1


def sequence_windows(length: int) -> list[tuple[str, ...]]:
    return [tuple(SEQUENCE_POINTS[i : i + length]) for i in range(len(SEQUENCE_POINTS) - length + 1)]


def sequence_primary_value(sequence: tuple[str, ...], level_rank: str) -> int:
    if sequence[0] == "A" and len(sequence) > 1 and sequence[1] == "2":
        return RANKS.index(sequence[-1]) + 1
    return point_value(sequence[-1], level_rank)


def split_cards(cards: Iterable[str], level_rank: str) -> tuple[list[Card], int]:
    normal_cards: list[Card] = []
    wildcards = 0
    for item in cards:
        card = parse_card(item)
        if is_wildcard(card, level_rank):
            wildcards += 1
        else:
            normal_cards.append(card)
    return normal_cards, wildcards


def can_cover_requirements(
    normal_cards: list[Card],
    wildcards: int,
    requirements: Counter[str],
    *,
    suit: str | None = None,
    allow_jokers: bool = False,
) -> bool:
    used = Counter()
    for card in normal_cards:
        if card.suit is None:
            if not allow_jokers:
                return False
            used[card.rank] += 1
            continue
        if suit is not None and card.suit != suit:
            return False
        if card.rank not in requirements:
            return False
        used[card.rank] += 1

    missing = 0
    for rank, count in requirements.items():
        if used[rank] > count:
            return False
        missing += count - used[rank]

    return missing <= wildcards and sum(requirements.values()) == len(normal_cards) + wildcards


def can_make_same_rank(normal_cards: list[Card], wildcards: int, rank: str, size: int) -> bool:
    if len(normal_cards) + wildcards != size:
        return False
    for card in normal_cards:
        if card.suit is None or card.rank != rank:
            return False
    return len(normal_cards) <= size


def bomb_tier(size: int) -> int:
    if size == 4:
        return 1
    if size == 5:
        return 2
    return 4


def build_analysis(
    kind: str,
    primary_rank: str,
    level_rank: str,
    size: int,
    *,
    tier: int = 0,
    bomb_size: int = 0,
    sequence: tuple[str, ...] = (),
    suit: str | None = None,
) -> HandAnalysis:
    primary = sequence_primary_value(sequence, level_rank) if sequence else point_value(primary_rank, level_rank)
    return HandAnalysis(
        kind=kind,
        name=TYPE_NAMES[kind],
        primary_rank=primary_rank,
        primary_value=primary,
        size=size,
        tier=tier,
        bomb_size=bomb_size,
        sequence=sequence,
        suit=suit,
    )


def analyze_candidates(cards: Iterable[str], level_rank: str = "2") -> list[HandAnalysis]:
    """Return every legal interpretation of a play under Guandan rules."""

    level = normalize_rank(level_rank)
    codes = [normalize_card(card) for card in cards]
    if not codes:
        return []
    normal_cards, wildcards = split_cards(codes, level)
    size = len(codes)
    candidates: list[HandAnalysis] = []
    normal_counter = Counter(card.rank for card in normal_cards)

    if size == 4 and wildcards == 0 and normal_counter == Counter({"SJ": 2, "BJ": 2}):
        candidates.append(build_analysis("four_jokers", "BJ", level, size, tier=100))

    if size >= 4:
        for rank in RANKS:
            if can_make_same_rank(normal_cards, wildcards, rank, size):
                candidates.append(
                    build_analysis("bomb", rank, level, size, tier=bomb_tier(size), bomb_size=size)
                )

    if size == 1:
        card = parse_card(codes[0])
        rank = level if is_wildcard(card, level) else card.rank
        candidates.append(build_analysis("single", rank, level, size))

    if size == 2:
        for joker in ("SJ", "BJ"):
            if wildcards == 0 and normal_counter == Counter({joker: 2}):
                candidates.append(build_analysis("pair", joker, level, size))
        for rank in RANKS:
            if can_make_same_rank(normal_cards, wildcards, rank, 2):
                candidates.append(build_analysis("pair", rank, level, size))

    if size == 3:
        for rank in RANKS:
            if can_make_same_rank(normal_cards, wildcards, rank, 3):
                candidates.append(build_analysis("trio", rank, level, size))

    if size == 5:
        for sequence in sequence_windows(5):
            req = Counter(sequence)
            if can_cover_requirements(normal_cards, wildcards, req):
                candidates.append(
                    build_analysis("straight", sequence[-1], level, size, sequence=sequence)
                )
            for suit in SUITS:
                if can_cover_requirements(normal_cards, wildcards, req, suit=suit):
                    candidates.append(
                        build_analysis(
                            "straight_flush",
                            sequence[-1],
                            level,
                            size,
                            tier=3,
                            sequence=sequence,
                            suit=suit,
                        )
                    )

        for trio_rank in RANKS:
            for pair_rank in RANKS:
                if pair_rank == trio_rank:
                    continue
                req = Counter({trio_rank: 3, pair_rank: 2})
                if can_cover_requirements(normal_cards, wildcards, req):
                    candidates.append(build_analysis("trio_pair", trio_rank, level, size))
            for joker in ("SJ", "BJ"):
                joker_count = sum(1 for card in normal_cards if card.rank == joker)
                if joker_count != 2:
                    continue
                trio_cards = [card for card in normal_cards if card.rank != joker]
                if can_make_same_rank(trio_cards, wildcards, trio_rank, 3):
                    candidates.append(build_analysis("trio_pair", trio_rank, level, size))

    if size == 6:
        for sequence in sequence_windows(3):
            req = Counter()
            for rank in sequence:
                req[rank] += 2
            if can_cover_requirements(normal_cards, wildcards, req):
                candidates.append(
                    build_analysis("chain_pair", sequence[-1], level, size, sequence=sequence)
                )

        for sequence in sequence_windows(2):
            req = Counter()
            for rank in sequence:
                req[rank] += 3
            if can_cover_requirements(normal_cards, wildcards, req):
                candidates.append(
                    build_analysis("chain_trio", sequence[-1], level, size, sequence=sequence)
                )

    unique: dict[tuple[Any, ...], HandAnalysis] = {}
    for candidate in candidates:
        key = (
            candidate.kind,
            candidate.primary_rank,
            candidate.primary_value,
            candidate.size,
            candidate.tier,
            candidate.bomb_size,
            candidate.sequence,
            candidate.suit,
        )
        unique[key] = candidate
    return sorted(unique.values(), key=lambda item: item.power_key(), reverse=True)


def analyze_play(cards: Iterable[str], level_rank: str = "2") -> HandAnalysis:
    candidates = analyze_candidates(cards, level_rank)
    if not candidates:
        raise GuandanRuleError("cards do not form a legal Guandan hand type")
    return candidates[0]


def beats(candidate: HandAnalysis, previous: HandAnalysis) -> bool:
    if candidate.kind == "four_jokers":
        return previous.kind != "four_jokers"
    if previous.kind == "four_jokers":
        return False

    if candidate.tier == 0 and previous.tier == 0:
        return (
            candidate.kind == previous.kind
            and candidate.size == previous.size
            and candidate.primary_value > previous.primary_value
        )

    if candidate.tier != previous.tier:
        return candidate.tier > previous.tier

    if candidate.kind == "bomb" and previous.kind == "bomb":
        if candidate.bomb_size != previous.bomb_size:
            return candidate.bomb_size > previous.bomb_size
        return candidate.primary_value > previous.primary_value

    if candidate.kind == previous.kind:
        return candidate.primary_value > previous.primary_value

    return False


def choose_legal_analysis(
    cards: Iterable[str],
    level_rank: str,
    *,
    previous: HandAnalysis | None = None,
    declared_type: str | None = None,
) -> tuple[HandAnalysis | None, list[str]]:
    errors: list[str] = []
    try:
        candidates = analyze_candidates(cards, level_rank)
    except GuandanRuleError as exc:
        return None, [str(exc)]
    if not candidates:
        return None, ["cards do not form a legal Guandan hand type"]

    if declared_type:
        declared_key = TYPE_ALIASES.get(str(declared_type).strip(), TYPE_ALIASES.get(str(declared_type).strip().lower()))
        if declared_key is None:
            errors.append(f"unknown declaredType: {declared_type}")
        else:
            declared_candidates = [candidate for candidate in candidates if candidate.kind == declared_key]
            if not declared_candidates:
                errors.append(f"cards do not match declaredType: {declared_type}")
            else:
                candidates = declared_candidates

    if previous is not None:
        candidates = [candidate for candidate in candidates if beats(candidate, previous)]
        if not candidates:
            errors.append("play does not beat the previous non-pass play")

    return (candidates[0] if candidates else None), errors


def advance_level(current: str, steps: int) -> str:
    rank = normalize_rank(current)
    index = RANKS.index(rank)
    return RANKS[min(index + steps, len(RANKS) - 1)]


def complete_finish_order(players: list[str], finish_order: list[str]) -> list[str]:
    result = list(finish_order)
    for uid in players:
        if uid not in result:
            result.append(uid)
    return result


def score_finish(
    players: list[str],
    team_map: dict[str, str],
    finish_order: list[str],
    levels: dict[str, str],
) -> dict[str, Any]:
    if not finish_order:
        return {"status": "in_progress"}

    full_order = complete_finish_order(players, finish_order)
    first = full_order[0]
    winner_team = team_map[first]
    partner = next(uid for uid in players if uid != first and team_map[uid] == winner_team)
    partner_position = full_order.index(partner) + 1
    if partner_position == 2:
        upgrade = 3
        finish_case = "partner_second"
    elif partner_position == 3:
        upgrade = 2
        finish_case = "partner_third"
    else:
        upgrade = 1
        finish_case = "partner_last"

    from_level = normalize_rank(levels.get(winner_team, "2"))
    passed_a = from_level == "A" and partner_position in (2, 3)
    to_level = from_level if from_level == "A" else advance_level(from_level, upgrade)
    next_levels = dict(levels)
    next_levels[winner_team] = to_level

    result = {
        "status": "finished",
        "winnerTeam": winner_team,
        "finishOrder": full_order,
        "finishCase": finish_case,
        "upgrade": upgrade,
        "rankResult": {
            "team": winner_team,
            "fromLevel": from_level,
            "toLevel": to_level,
            "passedA": passed_a,
        },
        "nextLevels": next_levels,
    }
    if passed_a:
        result["matchWinnerTeam"] = winner_team
    return result


CLASSIC = "classic"
IMMEDIATE = "immediate"


def extract_game(data: dict[str, Any]) -> dict[str, Any]:
    """Resolve a single hand, never synthesize a random deal for an imported replay."""
    if not isinstance(data, dict):
        raise GuandanRuleError("expected a game object")
    if "handFiles" in data or "hands" in data:
        raise GuandanRuleError("match index supplied; select one hand file")
    game = data["game"] if isinstance(data.get("game"), dict) else data
    if "initialHands" not in game and game.get("dealSeed") is not None:
        players = [str(p["uid"]) for p in game["players"]]
        game = {**game, "initialHands": deal(players, game["dealSeed"], game.get("dealStarter"))}
    if not isinstance(game.get("initialHands"), dict) or not game["initialHands"]:
        raise GuandanRuleError("initialHands or dealSeed is required")
    if not isinstance(game.get("rounds", []), list):
        raise GuandanRuleError("rounds must be an array")
    return game


def tribute_power(card: str, level_rank: str) -> int:
    return point_value(card if card in ("SJ", "BJ") else card[:-1], level_rank)


def choose_tribute_card(hand: list[str], level_rank: str) -> str:
    return max((c for c in hand if c != level_rank + "H"),
               key=lambda c: (tribute_power(c, level_rank), c))


def is_returnable_card(card: str) -> bool:
    return card[:-1] in RANKS[:9]


def choose_return_card(hand: list[str], level_rank: str) -> str:
    choices = [c for c in hand if is_returnable_card(c)]
    if not choices:
        raise GuandanRuleError("no return card at or below 10")
    return min(choices, key=lambda c: (tribute_power(c, level_rank), c))


def deal_starter(players: list[str], teams: dict[str, str], order: list[str]) -> str:
    if teams[order[0]] == teams[order[1]]:
        return players[(players.index(order[0]) + 1) % 4]
    return order[-1]


def build_tribute(*, hands: dict[str, list[str]], players: list[str],
                  teams: dict[str, str], level_rank: str,
                  previous_finish_order: list[str] | None,
                  recorded: dict[str, Any] | None = None) -> dict[str, Any]:
    """Plan both exchanges before mutating hands. A replay can choose any lawful return."""
    order = list(previous_finish_order or [])
    result = {"enabled": bool(order), "antiTribute": False, "reason": "first_hand",
              "previousFinishOrder": order, "gives": [], "returns": []}
    if not order:
        return result
    if len(order) == 2 and teams[order[0]] == teams[order[1]]:
        order = complete_finish_order(players, order)
        result["previousFinishOrder"] = order
    if len(order) != 4 or set(order) != set(players):
        raise GuandanRuleError("invalid previousFinishOrder")
    double = teams[order[0]] == teams[order[1]]
    givers = order[2:] if double else order[-1:]
    if sum(hands[uid].count("BJ") for uid in givers) == 2:
        result.update(antiTribute=True, reason="anti_tribute", antiPlayers=givers,
                      antiTributeBigJokers=2, starter=order[0])
        return result

    result["reason"] = "double_tribute" if double else "single_tribute"
    offers = {uid: choose_tribute_card(hands[uid], level_rank) for uid in givers}
    if double:
        # Seats are counter-clockwise. In a tie each giver passes clockwise.
        clockwise_giver = players[(players.index(order[0]) + 1) % 4]
        givers.sort(key=lambda uid: (tribute_power(offers[uid], level_rank),
                                     uid == clockwise_giver), reverse=True)
    result["starter"] = givers[0]
    for giver, recipient in zip(givers, order):
        give = offers[giver]
        if recorded is not None:
            def transfer(field, src, dst):
                cards = [r["card"] for r in recorded.get(field, [])
                         if r["from"] == src and r["to"] == dst]
                if len(cards) != 1 or cards[0] not in hands[src]:
                    raise GuandanRuleError(f"invalid tribute {field}: {src} to {dst}")
                return cards[0]

            offer = transfer("gives", giver, recipient)
            if offer == level_rank + "H" or tribute_power(offer, level_rank) != tribute_power(give, level_rank):
                raise GuandanRuleError("tribute must give a highest non-wild card")
            give = offer
            back = transfer("returns", recipient, giver)
            if not is_returnable_card(back):
                raise GuandanRuleError("tribute return exceeds 10")
        else:
            back = choose_return_card(hands[recipient], level_rank)
        result["gives"].append({"from": giver, "to": recipient, "card": give,
                                "reason": "double_tribute" if double else "single_tribute_last_to_first"})
        result["returns"].append({"from": recipient, "to": giver, "card": back,
                                  "reason": "return_under_or_equal_10"})
    for move in result["gives"] + result["returns"]:
        hands[move["from"]].remove(move["card"])
        hands[move["to"]].append(move["card"])
    return result


class GuandanReferee:
    """Validate and score a Guandan replay record."""

    def __init__(self, game_data: dict[str, Any]):
        if isinstance(game_data.get("game"), dict):
            game_data = extract_game(game_data)
        self.game_data = game_data
        self.ruleset = game_data.get("ruleset", CLASSIC)
        if self.ruleset not in (CLASSIC, IMMEDIATE):
            raise GuandanRuleError("unknown ruleset")
        version = game_data.get("schemaVersion", 1)
        if type(version) is not int or version not in (1, 2):
            raise GuandanRuleError("unsupported schemaVersion")
        if version == 2 and "ruleset" not in game_data:
            raise GuandanRuleError("schemaVersion 2 requires ruleset")
        self.started = False
        self.trick_index = 0
        self.errors: list[str] = []
        self.round_results: list[dict[str, Any]] = []
        self.level_rank = normalize_rank(game_data.get("levelRank", "2"))
        self.players = self._read_players()
        self.team_map = self._read_team_map()
        team_ids = sorted(set(self.team_map.values()))
        raw_levels = game_data.get("levels") or {team_id: self.level_rank for team_id in team_ids}
        self.levels = {team_id: normalize_rank(raw_levels.get(team_id, self.level_rank)) for team_id in team_ids}
        self.remaining: dict[str, Counter[str]] = {}
        self.played_cards: Counter[str] = Counter()
        self.finish_order: list[str] = []
        self.next_player = game_data.get("starter") or game_data.get("firstPlayer") or (self.players[0] if self.players else None)
        self.current_trick: dict[str, Any] | None = None
        self.finished = False

    def _read_players(self) -> list[str]:
        players = self.game_data.get("players", [])
        if len(players) != 4:
            self.errors.append("players must contain exactly four players")
            return []
        uids = [str(player.get("uid", "")).strip() for player in players]
        if any(not uid for uid in uids):
            self.errors.append("each player must have uid")
        if len(set(uids)) != len(uids):
            self.errors.append("player uid must be unique")
        return uids

    def _read_team_map(self) -> dict[str, str]:
        team_map: dict[str, str] = {}
        for index, player in enumerate(self.game_data.get("players", [])):
            uid = str(player.get("uid", "")).strip()
            team = player.get("teamId") or player.get("side")
            if team is None:
                team = "A" if index % 2 == 0 else "B"
            team_map[uid] = str(team)

        counts = Counter(team_map.values())
        if sorted(counts.values()) != [2, 2]:
            self.errors.append("Guandan requires two teams with two players each")
        return team_map

    def _active_players(self) -> list[str]:
        return [uid for uid in self.players if uid not in self.finish_order and sum(self.remaining.get(uid, Counter()).values()) > 0]

    def _next_active_after(self, uid: str) -> str | None:
        active = set(self._active_players())
        if not active:
            return None
        start = self.players.index(uid) if uid in self.players else 0
        for offset in range(1, len(self.players) + 1):
            candidate = self.players[(start + offset) % len(self.players)]
            if candidate in active:
                return candidate
        return None

    def _partner_of(self, uid: str) -> str | None:
        team = self.team_map.get(uid)
        for candidate in self.players:
            if candidate != uid and self.team_map.get(candidate) == team:
                return candidate
        return None

    def _borrow_wind_leader_after(self, uid: str) -> str | None:
        active = set(self._active_players())
        partner = self._partner_of(uid)
        return partner if partner in active else self._next_active_after(uid)

    def _load_initial_hands(self) -> None:
        hands = self.game_data.get("initialHands")
        if not hands:
            hands = extract_game(self.game_data)["initialHands"]
        if set(hands) != set(self.players) or any(not isinstance(v, list) for v in hands.values()):
            raise GuandanRuleError("initialHands must contain a list for each player")

        deck_counts = deck_counter()
        all_cards: Counter[str] = Counter()
        for uid in self.players:
            cards = hands.get(uid, [])
            normalized: list[str] = []
            for card in cards:
                try:
                    normalized.append(normalize_card(card))
                except GuandanRuleError as exc:
                    self.errors.append(f"{uid}: {exc}")
            hand_counter = Counter(normalized)
            self.remaining[uid] = hand_counter
            all_cards.update(hand_counter)
            if len(normalized) != 27:
                self.errors.append(f"{uid} initial hand must contain 27 cards, got {len(normalized)}")

        for card, count in all_cards.items():
            if count > deck_counts[card]:
                self.errors.append(f"card {card} appears {count} times, exceeds two-deck limit {deck_counts[card]}")
        if sum(all_cards.values()) != 108:
            self.errors.append(f"initialHands must contain 108 total cards, got {sum(all_cards.values())}")

    def _record_finish_if_needed(self, uid: str) -> None:
        if uid not in self.finish_order and sum(self.remaining[uid].values()) == 0:
            self.finish_order.append(uid)

    def _has_finished_hand(self) -> bool:
        if len(self.finish_order) >= 2:
            first_two = self.finish_order[:2]
            if self.team_map[first_two[0]] == self.team_map[first_two[1]]:
                return True
        return len(self.finish_order) >= 3

    def _finish_trick_after_passes(self) -> None:
        if self.current_trick is None:
            return
        last_player = self.current_trick["lastPlayer"]
        active = self._active_players()
        required_passes = sum(uid != last_player for uid in active)
        if len(self.current_trick["passes"]) >= required_passes:
            self.current_trick = None
            self.next_player = last_player if last_player in active else self._borrow_wind_leader_after(last_player)

    def _current_trick_data(self) -> dict[str, Any] | None:
        if self.current_trick is None:
            return None
        analysis = self.current_trick.get("analysis")
        data: dict[str, Any] = {
            "lastPlayer": self.current_trick.get("lastPlayer"),
            "cards": list(self.current_trick.get("cards") or []),
            "passes": list(self.current_trick.get("passes") or []),
        }
        if isinstance(analysis, HandAnalysis):
            data["analysis"] = analysis.to_dict()
            data["declaredType"] = analysis.kind
        return data

    def _validate_play_cards(self, uid: str, cards: list[str]) -> list[str]:
        errors: list[str] = []
        card_counts = Counter(cards)
        for card, count in card_counts.items():
            if self.remaining[uid][card] < count:
                errors.append(f"{uid} does not have enough {card}: wants {count}, has {self.remaining[uid][card]}")
        return errors

    def _apply_play(self, uid: str, cards: list[str]) -> None:
        for card in cards:
            self.remaining[uid][card] -= 1
            if self.remaining[uid][card] <= 0:
                del self.remaining[uid][card]
            self.played_cards[card] += 1

    def _check_tribute(self) -> None:
        game = self.game_data
        if game.get("schemaVersion", 1) < 2:
            return  # Earlier logs did not consistently preserve pre-exchange information.
        dealt = game.get("dealtHands", {})
        record = game.get("tribute")
        if not isinstance(record, dict) or not isinstance(dealt, dict) or set(dealt) != set(self.players):
            raise GuandanRuleError("dealtHands and tribute are required together")
        if any(not isinstance(cards, list) or len(cards) != 27 for cards in dealt.values()):
            raise GuandanRuleError("dealtHands must contain 27 cards for each player")
        if game.get("dealStarter") not in self.players:
            raise GuandanRuleError("invalid dealStarter")
        hands = {uid: [normalize_card(c) for c in cards] for uid, cards in dealt.items()}
        order = record.get("previousFinishOrder")
        expected = build_tribute(hands=hands, players=self.players, teams=self.team_map,
                                 level_rank=self.level_rank, previous_finish_order=order, recorded=record)
        for key in ("enabled", "antiTribute", "starter", "reason", "previousFinishOrder",
                    "antiPlayers", "antiTributeBigJokers"):
            if record.get(key) != expected.get(key):
                raise GuandanRuleError(f"invalid tribute {key}")
        for field in ("gives", "returns"):
            if len(record.get(field, [])) != len(expected[field]):
                raise GuandanRuleError(f"invalid number of tribute {field}")
        if order and self.next_player != expected["starter"]:
            raise GuandanRuleError("wrong starter after tribute")
        if order and game.get("dealStarter") != deal_starter(self.players, self.team_map, order):
            raise GuandanRuleError("wrong dealStarter")
        if any(Counter(cards) != self.remaining[uid] for uid, cards in hands.items()):
            raise GuandanRuleError("tribute exchanges do not match initialHands")

    def start(self) -> GuandanReferee:
        if self.started:
            return self
        try:
            if not self.errors:
                self._load_initial_hands()
            if self.next_player not in self.players:
                self.errors.append(f"starter/firstPlayer is not in players: {self.next_player}")
            if not self.errors:
                self._check_tribute()
        except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            self.errors.append(f"invalid initial state: {exc}")
        self.started = True
        return self

    def snapshot(self) -> dict[str, Any]:
        return {
            "nextPlayer": self.next_player,
            "finishOrder": list(self.finish_order),
            "remainingCounts": {uid: sum(cards.values()) for uid, cards in self.remaining.items()},
            "playedCards": dict(sorted(self.played_cards.items())),
            "currentTrick": self._current_trick_data(),
            "trickIndex": self.trick_index,
        }

    def apply(self, round_item: dict[str, Any]) -> dict[str, Any]:
        """Validate before committing. Rejected actions leave the playable state unchanged."""
        self.start()
        if not isinstance(round_item, dict):
            return {"turn": len(self.round_results) + 1, "accepted": False,
                    "errors": ["each round must be an object"], "trickIndex": self.trick_index}
        row = self._validate_round(round_item)
        row["trickIndex"] = self.trick_index
        if row["accepted"]:
            self.round_results.append(row)
        return row

    def finish(self) -> dict[str, Any]:
        if not self.finished:
            return {"status": "in_progress"}
        return score_finish(self.players, self.team_map, self.finish_order, self.levels)

    def validate(self) -> dict[str, Any]:
        self.start()
        rows = []
        if not self.errors:
            for item in self.game_data.get("rounds", []):
                row = self.apply(item)
                rows.append(row)
                if not row["accepted"]:
                    self.errors.extend(f"turn {row['turn']}: {e}" for e in row["errors"])
                    break
        result = self.finish()
        self._validate_declared_result(result)
        return {
            "ok": not self.errors,
            "gameId": self.game_data.get("gameId"),
            "game": self.game_data.get("game", "guandan"),
            "mode": self.game_data.get("mode", "classic"),
            "ruleset": self.ruleset,
            "levelRank": self.level_rank,
            "rounds": rows,
            "state": self.snapshot(),
            "result": result,
            "errors": self.errors,
        }

    def _validate_round(self, round_item: dict[str, Any]) -> dict[str, Any]:
        turn = round_item.get("turn", len(self.round_results) + 1)
        uid = str(round_item.get("player", "")).strip()
        action = str(round_item.get("action", "play")).strip().lower()
        errors: list[str] = []
        accepted = False
        analysis: HandAnalysis | None = None

        if type(turn) is not int or turn != len(self.round_results) + 1:
            errors.append(f"expected turn {len(self.round_results) + 1}")
        if self.finished:
            errors.append("hand has already finished")
        if self.errors:
            errors.append("invalid initial state")
        if uid not in self.players:
            errors.append(f"unknown player: {uid}")
        elif uid in self.finish_order:
            errors.append(f"player already finished: {uid}")

        if uid in self.players and self.next_player and uid != self.next_player:
            errors.append(f"out of turn: expected {self.next_player}, got {uid}")

        raw_cards = round_item.get("cards", [])
        if not isinstance(raw_cards, list):
            errors.append("cards must be an array")
            raw_cards = []
        try:
            cards = [normalize_card(card) for card in raw_cards]
        except GuandanRuleError as exc:
            cards = []
            errors.append(str(exc))

        if "remainCount" in round_item and uid in self.remaining:
            reported = round_item["remainCount"]
            expected = sum(self.remaining[uid].values()) - (len(cards) if action == "play" else 0)
            if str(reported) != str(expected):
                errors.append(f"remainCount mismatch for {uid}: expected {expected}, got {reported}")

        if action == "play":
            if not cards:
                errors.append("play action must include cards")
            if uid in self.remaining:
                errors.extend(self._validate_play_cards(uid, cards))
            previous = self.current_trick["analysis"] if self.current_trick else None
            analysis, analysis_errors = choose_legal_analysis(
                cards,
                self.level_rank,
                previous=previous,
                declared_type=round_item.get("declaredType") or round_item.get("type"),
            )
            errors.extend(analysis_errors)
            if not errors and uid in self.players and analysis is not None:
                if self.current_trick is None:
                    self.trick_index += 1
                self._apply_play(uid, cards)
                self._record_finish_if_needed(uid)
                self.finished = self._has_finished_hand()
                if self.finished:
                    self.current_trick = None
                    self.next_player = None
                elif uid in self.finish_order and self.ruleset == IMMEDIATE:
                    self.current_trick = None
                    self.next_player = self._borrow_wind_leader_after(uid)
                else:
                    self.current_trick = {"lastPlayer": uid, "cards": cards, "analysis": analysis, "passes": []}
                    self.next_player = self._next_active_after(uid)
                accepted = True

        elif action == "pass":
            if cards:
                errors.append("pass action must not include cards")
            if self.current_trick is None:
                errors.append("leading player cannot pass")
            if not errors and uid in self.players:
                self.current_trick["passes"].append(uid)
                self.next_player = self._next_active_after(uid)
                self._finish_trick_after_passes()
                accepted = True
        else:
            errors.append(f"unknown action: {action}")

        data: dict[str, Any] = {
            "turn": turn,
            "player": uid,
            "accepted": accepted,
            "action": action,
            "errors": errors,
        }
        if analysis is not None:
            data["analysis"] = analysis.to_dict()
        return data

    def _validate_declared_result(self, computed: dict[str, Any]) -> None:
        declared = self.game_data.get("result")
        if not declared:
            return
        if computed.get("status") != "finished":
            if isinstance(declared, str) or declared.get("winnerTeam") or declared.get("status") == "finished":
                self.errors.append("declared result for an unfinished hand")
            return
        if isinstance(declared, str):
            expected = f"{computed.get('winnerTeam')}_win"
            if declared != expected:
                self.errors.append(f"declared result {declared!r} does not match computed {expected!r}")
            return
        order = declared.get("finishOrder")
        if order is not None and order not in (self.finish_order, computed["finishOrder"]):
            self.errors.append("declared finishOrder does not match recorded play")
        winner = declared.get("winnerTeam")
        if winner is not None and str(winner) != str(computed.get("winnerTeam")):
            self.errors.append(f"declared winnerTeam {winner!r} does not match computed {computed.get('winnerTeam')!r}")
        upgrade = declared.get("upgrade")
        if upgrade is not None and str(upgrade) != str(computed.get("upgrade", 0)):
            self.errors.append(f"declared upgrade {upgrade!r} does not match computed {computed.get('upgrade')!r}")


def validate_game(game_data: dict[str, Any]) -> dict[str, Any]:
    try:
        game = extract_game(game_data)
        report = GuandanReferee(game).validate()
        inferred = "ruleset" not in game and "schemaVersion" not in game
        if inferred and report["state"]["finishOrder"]:
            legacy = GuandanReferee({**game, "ruleset": IMMEDIATE}).validate()
            if not report["ok"] and legacy["ok"]:
                failed_turn = report["rounds"][-1]["turn"]
                report = legacy
                report["rulesetEvidence"] = f"classic rejected turn {failed_turn}"
            elif report["ok"] and not legacy["ok"]:
                report["rulesetEvidence"] = f"immediate rejected turn {legacy['rounds'][-1]['turn']}"
            elif report["ok"]:
                if report["state"] != legacy["state"] or report["rounds"] != legacy["rounds"]:
                    report["ok"] = False
                    report["errors"].append(
                        f"ambiguous ruleset at turn {len(report['rounds'])}, specify classic or immediate"
                    )
                else:
                    report["rulesetEvidence"] = "both rulesets agree"
        elif inferred and report["ok"]:
            report["rulesetEvidence"] = "both rulesets agree before the first finisher"
        report["rulesetInferred"] = inferred
        return report
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
        return {"ok": False, "errors": [f"invalid game: {exc}"], "rounds": [],
                "state": {}, "result": {"status": "invalid"}}


def _run_deal(args: argparse.Namespace) -> int:
    players = [item.strip() for item in args.deal.split(",") if item.strip()]
    hands = deal(players, seed=args.seed, starter=args.starter)
    print(json.dumps(hands, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _run_validate(args: argparse.Namespace) -> int:
    try:
        with open(args.path, "r", encoding="utf-8-sig") as handle:
            game_data = json.load(handle)
        result = validate_game(game_data)
    except (OSError, ValueError) as exc:
        result = {"ok": False, "errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Validate or deal classic Guandan game data.")
    parser.add_argument("path", nargs="?", help="JSON replay file to validate")
    parser.add_argument("--deal", help="comma-separated player ids for a fresh deal")
    parser.add_argument("--seed", help="deterministic shuffle seed")
    parser.add_argument("--starter", help="player id that receives the first dealt card")
    args = parser.parse_args(argv)

    if args.deal:
        return _run_deal(args)
    if not args.path:
        parser.error("provide a replay JSON path or --deal")
    return _run_validate(args)


if __name__ == "__main__":
    raise SystemExit(main())
