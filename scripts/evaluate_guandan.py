"""Offline paired evaluation. Each seed is one independent unit, played on both sides."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rice_poker.guandan_referee import CLASSIC
from rice_poker.guandan_simulator import DEFAULT_PLAYERS, simulate_hand


def evaluate(seed: str, pairs: int) -> dict:
    if pairs < 1:
        raise ValueError("pairs must be positive")
    scores = []
    failures = []
    upgrades = doubles = base_upgrades = base_doubles = 0
    for index in range(pairs):
        pair = []
        for team in ("A", "B"):
            try:
                hand = simulate_hand(
                    hand_no=1, players=DEFAULT_PLAYERS, levels={"A": "2", "B": "2"},
                    level_rank="2", starter="u001", seed=f"{seed}:{index}", endgame_team=team,
                )
                if not hand["validationOk"]:
                    raise RuntimeError("failed replay verification")
                pair.append(hand["result"]["upgrade"] if hand["result"]["winnerTeam"] == team
                            else -hand["result"]["upgrade"])
            except (RuntimeError, TimeoutError) as exc:
                failures.append({"index": index, "team": team, "type": type(exc).__name__, "error": str(exc)})
        if len(pair) == 2:
            scores.append(sum(x > 0 for x in pair) / 2)
            upgrades += sum(max(0, x) for x in pair)
            doubles += pair.count(3)
            base_upgrades += sum(max(0, -x) for x in pair)
            base_doubles += pair.count(-3)
    stats = {
        "seed": seed, "ruleset": CLASSIC, "level": "2", "pairs": pairs,
        "completePairs": len(scores), "failures": failures,
        "timeouts": sum(f["type"] == "TimeoutError" for f in failures),
        "rejectedRuns": sum(f["type"] != "TimeoutError" for f in failures),
    }
    if scores:
        games = 2 * len(scores)
        win = statistics.mean(scores)
        # A conservative two-sided Hoeffding interval for independent pair means in [0, 1].
        radius = math.sqrt(math.log(40) / (2 * len(scores)))
        stats["endgame-v1"] = {
            "wins": round(win * games), "winRate": win, "averageUpgrade": upgrades / games,
            "doubleRate": doubles / games, "pairedHoeffding95": [max(0, win - radius), min(1, win + radius)],
        }
        stats["rule-v1"] = {
            "wins": games - round(win * games), "winRate": 1 - win,
            "averageUpgrade": base_upgrades / games, "doubleRate": base_doubles / games,
        }
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=20)
    parser.add_argument("--seed", default="rice-paired")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("pairs must be positive")
    report = evaluate(args.seed, args.pairs)
    print(json.dumps(report, indent=2))
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
