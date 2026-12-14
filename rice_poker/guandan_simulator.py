"""Full-match Guandan simulator using the rule agent policy.

The simulator is intentionally deterministic by seed and does not call the LLM.
It uses fast candidate generation for play selection, then validates every
finished hand through the referee.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .guandan_table import DEFAULT_PLAYERS, fast_legal_plays, player_ids, sorted_cards, team_map
from .guandan_llm_match import simulate_four_agent_hand


def simulate_hand(
    *,
    hand_no: int,
    players: list[dict[str, Any]],
    levels: dict[str, str],
    level_rank: str,
    starter: str,
    seed: str,
    previous_finish_order: list[str] | None = None,
    endgame_team: str | None = None,
) -> dict[str, Any]:
    hand, _ = simulate_four_agent_hand(
        hand_no=hand_no, players=players, levels=levels, level_rank=level_rank,
        starter=starter, seed=seed, agents={}, use_llm=False,
        previous_finish_order=previous_finish_order, endgame_team=endgame_team,
    )
    hand["game"].update(gameId=f"sim_{hand_no:03d}", mode="classic-simulation")
    return hand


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
            previous_finish_order=hands[-1]["finishOrder"] if hands else None,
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
