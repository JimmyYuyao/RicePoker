"""Build an offline, single-player history from finished human table saves."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
from collections import Counter
from pathlib import Path

from .guandan_human import HUMAN
from .guandan_referee import GuandanRuleError, extract_game
from .guandan_review_verdict import flagged
from .guandan_replay_agent import PROJECT_ROOT, analyze_replay, play_key, write_html_report

TEMPLATE = PROJECT_ROOT / "templates" / "guandan_history.html"


def events(turns: list[dict]) -> dict:
    """Store a denominator and the matching global turn numbers for each habit."""
    choices = [t for t in turns if t["legalCount"] > 1]
    facing = [t for t in choices if t["snapshot"]["previousPlay"] is not None]
    partner = [t for t in facing if t["partnerAhead"]]
    finish = [t for t in choices if t["skippedFinish"] or len(t["cards"]) == len(t["snapshot"]["hand"])]

    def count(opportunities, match):
        return {"chances": len(opportunities), "turns": [t["turn"] for t in opportunities if match(t)]}

    return {
        "pass": count(facing, lambda t: t["action"] == "pass"),
        "partner": count(partner, lambda t: t["action"] == "play"),
        "finish": count(finish, lambda t: t["skippedFinish"]),
        "flag": count(choices, flagged),
    }


def fingerprint(game: dict, ruleset: str) -> str:
    # Hand numbers and game IDs repeat when a new match starts.
    data = [ruleset, game["levelRank"], game["humanSeat"],
            [(p["uid"], p.get("teamId") or p.get("side")) for p in game["players"]],
            {p: sorted(cards) for p, cards in game["initialHands"].items()},
            [(row["player"], play_key(row)) for row in game["rounds"]]]
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def saved_at(path: Path) -> dt.datetime:
    try:
        return dt.datetime.strptime(path.parent.name, "%Y%m%d_%H%M%S_%f")
    except ValueError:
        return dt.datetime.fromtimestamp(path.stat().st_mtime)


def generate(source: Path, output: Path, *, demo: bool = False) -> dict:
    """Read only the human table's filenames. Publish summaries without source paths."""
    if not source.is_dir():
        raise ValueError("找不到人机记录目录，请先完成人机对局")
    records, seen = [], set()
    excluded = Counter()
    files = sorted((saved_at(p), p) for p in source.rglob("hand_*.json") if p.is_file() and not p.is_symlink())
    output.mkdir(parents=True, exist_ok=True)
    for date, path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            game = extract_game(raw)
            if game.get("mode") != "classic-human" or game.get("humanSeat") != HUMAN:
                excluded["other"] += 1
                continue
            own = [row for row in game["rounds"] if row["player"] == HUMAN]
            if not own or any(row.get("decisionSource") != "human" for row in own):
                excluded["other"] += 1
                continue
            report = analyze_replay(game, HUMAN)
            if report["result"].get("status") != "finished":
                excluded["unfinished"] += 1
                continue
            key = fingerprint(game, report["ruleset"])
            if key in seen:
                excluded["duplicate"] += 1
                continue
            metrics = report["decisions"]
            entry = {
                "day": date.strftime("%Y.%m.%d"), "level": report["levelRank"],
                "file": f"replay-{key}.html", "choices": metrics["choices"],
                "forced": metrics["forcedPass"], "events": events(report["focusTurns"]),
            }
        except (GuandanRuleError, ValueError, TypeError, KeyError, AttributeError, IndexError, OSError):
            excluded["invalid"] += 1
            continue
        write_html_report(report, output / entry["file"])
        seen.add(key)
        records.append(entry)
    data = {"hands": records, "excluded": dict(excluded), "demo": demo}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__HISTORY_JSON__", payload)
    # Embed only the decorative court cards so a copied index stays self-contained.
    for card in ("AS", "QH", "KS"):
        face = PROJECT_ROOT / "assets" / "poker_cards" / f"{card}.jpg"
        try:
            encoded = base64.b64encode(face.read_bytes()).decode("ascii")
        except OSError:
            attr = "hidden"
        else:
            attr = f'src="data:image/jpeg;base64,{encoded}"'
        html = html.replace(f'src="__CARD_{card}__"', attr)
    (output / "index.html").write_text(html, encoding="utf-8")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="从已保存的人机对局生成个人复盘，全程离线")
    parser.add_argument("source", nargs="?", type=Path, default=PROJECT_ROOT / "out" / "human")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--demo", action="store_true", help="明确标注示例，避免误认为个人记录")
    args = parser.parse_args(argv)
    target = args.output_dir or args.source / ("history-demo" if args.demo else "history")
    try:
        data = generate(args.source, target, demo=args.demo)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({"hands": len(data["hands"]), "excluded": data["excluded"], "index": str(target / "index.html")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
