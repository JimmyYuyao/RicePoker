"""Offline ScoreNet worker. Adapted from guandan-arena (MIT, see models/scorenet/LICENSE).

Only the current seat's information is accepted. Import ONNX in this worker, never in Qt.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import sys
from collections import Counter
from functools import cache
from pathlib import Path

from .guandan_referee import RANKS, point_value
from .guandan_table import fast_legal_plays

MODEL = Path(__file__).resolve().parents[1] / "models" / "scorenet" / "scorenet.onnx"
SHA256 = "3bf965cc30660de4c6a82d7f64daabc2e7651fac5d5d570cfc74f1aad615ed17"
LIMIT = 200
KINDS = ("pass", "single", "pair", "trio", "trio_pair", "straight",
         "chain_pair", "chain_trio", "bomb", "straight_flush", "four_jokers")
SPECIAL = set(KINDS[-3:])
PLAN_BONUS = dict(zip(KINDS, (0, 0, 18, 28, 52, 48, 66, 82, 34, 38, 42)))
LEAD_BONUS = dict(zip(KINDS, (0, -15, -2, 16, 36, 30, 40, 48, 12, 18, 20)))
REMAINDER_BONUS = dict(zip(KINDS, (0, -26, 10, 16, 22, 20, 28, 34, 22, 26, 30)))


def _rank(card):
    return card if card in ("SJ", "BJ") else card[:-1]


def _one(index, length):
    return [int(i == index) for i in range(length)]


def _power(analysis, level):
    kind = analysis["kind"]
    if kind == "pass":
        return 0
    if kind == "four_jokers":
        return 1_000_000  # Upstream SPECIAL_TYPE_ORDER
    if analysis.get("sequence"):
        return 2 + RANKS.index(analysis["sequence"][-1])
    rank = analysis["primaryRank"]
    value = point_value(rank, level)
    if rank not in (level, "SJ", "BJ") and RANKS.index(rank) < RANKS.index(level):
        value += 1
    return value


def _counts(cards, level, divisor):
    # The upstream policy plays at A. Put the current level in its highest ordinary slot.
    ranks = [rank for rank in RANKS if rank != level] + [level, "SJ", "BJ"]
    counts = Counter(_rank(c) for c in cards)
    suits = Counter("X" if c in ("SJ", "BJ") else c[-1] for c in cards)
    return [counts[r] / divisor for r in ranks] + [suits[s] / 8 for s in "CDHSX"]


def _state(scene, n):
    ids = [p["uid"] for p in scene["players"]]
    seat = ids.index(scene["agentUid"])
    owner = ids.index(scene["previousPlay"]["player"]) if scene["previousPlay"] else -1
    level = scene["levelRank"]
    hand = scene["hand"]
    finish = scene["finishOrder"]
    passes = [int(p in scene["passed"]) for p in ids]
    table = scene.get("tableAnalysis") or {"kind": "pass"}
    wilds = scene["previousPlay"]["cards"].count(level + "H") if owner >= 0 else 0
    seen = list(Counter(scene["playedCards"]).elements())
    return [
        *_counts(hand, level, 8), hand.count(level + "H") / 4, len(hand) / 27,
        *(scene["remainingCounts"][p] / 27 for p in ids),
        *_one(seat, 4), *_one(seat, 4), *_one(owner + 1, 5), *_one(KINDS.index(table["kind"]), 11),
        table.get("size", 0) / 8, _power(table, level) / 16, table.get("bombSize", 0) / 8,
        int(wilds > 0), wilds / 4, *(int(p in finish) for p in ids),
        *((finish.index(p) + 1) / 4 if p in finish else 0 for p in ids),
        *passes, *_counts(seen, level, 8)[:15], int(owner >= 0 and owner % 2 == seat % 2),
        passes[seat], n / LIMIT,
    ]


def _plan(hand, level, leads):
    """Reuse the full hand's possible groups for all subhands, including duplicate cards."""
    wild = level + "H"
    rank_counts = Counter(_rank(c) for c in hand if c != wild)
    potential = {r for r in RANKS if rank_counts[r] + hand.count(wild) >= 4}

    def breaks(play):
        return play["analysis"]["kind"] not in SPECIAL and any(
            c != wild and _rank(c) in potential for c in play["cards"]
        )

    def priority(play):
        a, cards = play["analysis"], play["cards"]
        kind = a["kind"]
        cost = 24 * cards.count(wild) + 55 * breaks(play) + 85 * (kind in SPECIAL)
        if kind == "single":
            cost += 90 + 3 * _power(a, level)
        elif kind == "pair":
            cost += 30 + 2 * _power(a, level)
        return len(cards) * 90 + PLAN_BONUS[kind] - cost

    groups = [(tuple(Counter(p["cards"]).items()), p["analysis"]["kind"])
              for p in sorted(leads, key=priority, reverse=True)]

    @cache
    def greedy(cards):
        if not cards:
            return 0, 0, 0, 0
        held = Counter(cards)
        for group, kind in groups:
            if all(held[c] >= n for c, n in group):
                for c, n in group:
                    held[c] -= n
                turns, bombs, singles, bonus = greedy(tuple(held.elements()))
                return turns + 1, bombs + (kind in SPECIAL), singles + (kind == "single"), bonus + REMAINDER_BONUS[kind]
        raise ValueError("incomplete lead groups")

    return greedy, breaks


def _features(scene):
    legal = scene["legalCandidates"]
    level, hand = scene["levelRank"], scene["hand"]
    wild = level + "H"
    previous = scene["previousPlay"]
    leads = fast_legal_plays(hand, None, level) if previous else legal
    greedy, breaks = _plan(hand, level, leads)
    # The policy has one slot per shape. Pick a low-cost concrete, legal realization.
    representatives = {}
    for index, play in enumerate(legal):
        a = play["analysis"]
        key = (a["kind"], a.get("primaryRank"), a.get("bombSize"), a.get("suit"))
        cost = (play["cards"].count(wild), breaks(play), index)
        if key not in representatives or cost < representatives[key]:
            representatives[key] = cost
    ids = [p["uid"] for p in scene["players"]]
    seat = ids.index(scene["agentUid"])
    counts = scene["remainingCounts"]
    after = next(ids[(seat + i) % 4] for i in range(1, 5) if counts[ids[(seat + i) % 4]])
    next_partner = ids.index(after) % 2 == seat % 2
    rows = []
    for _, broken, index in representatives.values():
        play = legal[index]
        a, cards = play["analysis"], play["cards"]
        kind, power = a["kind"], _power(a, level)
        remain = tuple(sorted((Counter(hand) - Counter(cards)).elements()))
        turns, bombs, singles, bonus = greedy(remain)
        # Greedy residual estimate replaces the upstream search heuristic, not policy inference.
        score = -235 * turns + bonus + 10 * remain.count(wild) - 3 * len(remain)
        if turns == 1:
            score = 2600 + 24 * len(remain)
        if not remain:
            score = 128000
        elif previous is None:
            pressure = 5 if kind in ("single", "pair") else 2 if kind == "trio" else 1
            score += 30 * len(cards) + LEAD_BONUS[kind] - pressure * power
            score -= 28 * cards.count(wild) + 65 * broken
            if kind in SPECIAL:
                score -= 165 + 16 * a.get("bombSize", 0)
                if not next_partner and counts[after] <= 3:
                    score += 110
        else:
            owner = previous["player"]
            urgent = counts[owner] <= 3
            if kind == "pass":
                score += -35 - 230 * urgent - 110 * (counts[owner] == 1) + (55 if next_partner else -25)
            else:
                score += 18 * len(cards) - 32 * cards.count(wild) - 70 * broken
                score += 150 * urgent + 90 * (counts[owner] == 1)
                if kind in SPECIAL:
                    score -= 150 + 20 * a.get("bombSize", 0)
                    if min(counts[owner], counts[after]) <= 2 or len(hand) <= 6:
                        score += 130
                else:
                    score += 135 - 11 * (power - _power(scene["tableAnalysis"], level))
            if ids.index(owner) % 2 == seat % 2:
                score = 120000 if kind == "pass" else 0
        row = [
            int(kind == "pass"), *_one(KINDS.index(kind), 11),
            len(cards) / 8, power / 16, a.get("bombSize", 0) / 8, cards.count(wild) / 4,
            int(wild in cards), *_counts(cards, level, 4), *_counts(remain, level, 8),
            remain.count(wild) / 4, len(remain) / 27,
        ]
        rows.append((score, index, row, [min(turns, 16) / 16, min(bombs, 6) / 6, min(singles, 12) / 12]))
    rows.sort(key=lambda row: -row[0])
    if len(rows) > LIMIT:
        # Always retain pass if available, even in an unusually broad response set.
        end = next((r for r in rows[LIMIT:] if r[2][0]), None)
        rows = rows[:LIMIT] if end is None else rows[:LIMIT - 1] + [end]
    scores = [r[0] for r in rows]
    mean, std = statistics.mean(scores), max(statistics.pstdev(scores), 1e-6)

    def norm(score):
        return max(-1, min(1, (score - mean) / std / 5))

    pass_score = next((norm(s) for s, _, row, _ in rows if row[0]), 0)
    features = [row + [norm(s), pass_score, i / max(len(rows) - 1, 1)] + stats
                for i, (s, _, row, stats) in enumerate(rows)]
    return _state(scene, len(rows)), features, [r[1] for r in rows]


class ScoreNet:
    def __init__(self, path: Path = MODEL):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("ScoreNet SHA-256 mismatch")
        import onnxruntime as ort
        config = ort.SessionOptions()
        config.intra_op_num_threads = 1
        config.inter_op_num_threads = 1
        self.session = ort.InferenceSession(data, sess_options=config, providers=["CPUExecutionProvider"])

    def choose(self, scene):
        import numpy as np
        state, rows, indices = _features(scene)
        count = len(rows)
        if not 0 < count <= LIMIT:
            raise ValueError("invalid number of moves")
        actions = np.zeros((1, LIMIT, 65), dtype=np.float32)
        mask = np.zeros((1, LIMIT), dtype=np.int64)
        actions[0, :count] = rows
        mask[0, :count] = 1
        logits = self.session.run(["logits"], {
            "state_features": np.array([state], dtype=np.float32),
            "action_features": actions, "legal_mask": mask,
        })[0][0, :count]
        if not np.isfinite(logits).all():
            raise ValueError("invalid ScoreNet output")
        return indices[int(logits.argmax())]


def main():
    # The parent uses one outstanding request and replaces this worker on a new match.
    model = ScoreNet()
    for line in sys.stdin.buffer:
        request = json.loads(line)
        index = model.choose(request["scene"])
        print(json.dumps({"id": request["id"], "index": index}), flush=True)


if __name__ == "__main__":
    main()
