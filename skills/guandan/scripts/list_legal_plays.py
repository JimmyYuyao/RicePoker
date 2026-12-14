"""List every legal Guandan play from a hand, optionally against a previous play."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rice_poker.guandan_plays import list_legal_plays  # noqa: E402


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
