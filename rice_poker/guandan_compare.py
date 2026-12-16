"""Compare self-play on identical deals, with optional seat-swapped matches."""

from __future__ import annotations

import argparse
import json
import random
from copy import deepcopy
from pathlib import Path

from .guandan_human import PLAYERS, apply_candidate, local_scene
from .guandan_llm_match import new_hand_game, play_signature, verified_result, write_json
from .guandan_referee import TYPE_NAMES, GuandanReferee, GuandanRuleError
from .guandan_replay_agent import (
    PROJECT_ROOT, analyze_replay, asset_base_for_output, decision_metrics, write_html_report,
)
from .guandan_scorenet import ScoreNet
from .guandan_rollout import simulate_report
from .guandan_table import team_map

SEATS = dict(zip(team_map(PLAYERS), ("南", "东", "北", "西")))
DEFAULT_SEED = "rice-compare-001"
TEMPLATE = PROJECT_ROOT / "templates" / "guandan_replay_compare.html"


def move(play: dict) -> dict:
    action, cards, kind = play_signature(play)
    return {"action": action, "cards": list(cards), "declaredType": kind}


def simulate(seed: str, model, ai_teams: set[str], *, shadow: bool = False) -> dict:
    """Run one hand. Optional model suggestions never influence the random policy."""
    teams = team_map(PLAYERS)
    game = new_hand_game(hand_no=1, players=PLAYERS, levels={"A": "2", "B": "2"},
                         level_rank="2", starter=PLAYERS[0]["uid"], seed=seed)
    game["gameId"] = "compare_" + ("".join(sorted(ai_teams)) or "random")
    referee = GuandanReferee(game).start()
    if referee.errors:
        raise GuandanRuleError(str(referee.errors))
    streams = {uid: random.Random(f"{seed}:random:{uid}") for uid in teams}
    suggestions, terminal_results = {}, {}
    while not referee.finished:
        scene = local_scene(referee, 1, referee.snapshot())
        legal = scene["legalCandidates"]
        uid = scene["agentUid"]
        if len(legal) == 1:
            index, source = 0, "forced"
        elif teams[uid] in ai_teams:
            index, source = model.choose(scene), "scorenet"
        else:
            index, source = streams[uid].randrange(len(legal)), "random"
            if shadow:
                choice = model.choose(scene)
                if type(choice) is not int or not 0 <= choice < len(legal):
                    raise GuandanRuleError("ScoreNet 返回了无效的对照动作")
                key = str(scene["turn"])
                suggestions[key] = move(legal[choice])
                if choice != index and len(legal[choice]["cards"]) == len(scene["hand"]):
                    # Only claim an outcome when the substitute action ends the hand.
                    branch = deepcopy(referee)
                    apply_candidate(branch, scene, choice, "scorenet")
                    if branch.finished:
                        terminal_results[key] = verified_result(branch)
        apply_candidate(referee, scene, index, source)
    result = verified_result(referee)
    return {"handNo": 1, "seed": seed, "aiTeams": sorted(ai_teams), "game": game,
            "result": result, "validationOk": True, "shadow": suggestions,
            "terminalResults": terminal_results}


def check_deal(left: dict, right: dict) -> None:
    for key in ("initialHands", "players", "starter", "levelRank", "levels", "ruleset"):
        if left["game"][key] != right["game"][key]:
            raise ValueError(f"对局条件不一致：{key}")


def first_difference(left: dict, right: dict) -> int | None:
    check_deal(left, right)
    for a, b in zip(left["game"]["rounds"], right["game"]["rounds"], strict=True):
        if (a["turn"], a["player"]) != (b["turn"], b["player"]):
            raise ValueError("分歧前行动顺序不一致")
        if play_signature(a) != play_signature(b):
            return a["turn"]
    return None


def paired_matches(seed: str, model, count: int) -> dict:
    if count < 0:
        raise ValueError("换队组数不能为负数")
    pairs = []
    for number in range(1, count + 1):
        pair_seed = f"{seed}:pair:{number}"
        games = [simulate(pair_seed, model, {team}) for team in ("A", "B")]
        check_deal(*games)
        outcomes = [{"aiTeam": item["aiTeams"][0], "winnerTeam": item["result"]["winnerTeam"],
                     "upgrade": item["result"]["upgrade"]} for item in games]
        wins = sum(row["aiTeam"] == row["winnerTeam"] for row in outcomes)
        pairs.append({"seed": pair_seed, "aiWins": wins, "outcomes": outcomes})
    return {"games": 2 * count, "aiWins": sum(p["aiWins"] for p in pairs),
            "both": sum(p["aiWins"] == 2 for p in pairs),
            "split": sum(p["aiWins"] == 1 for p in pairs),
            "neither": sum(p["aiWins"] == 0 for p in pairs), "pairs": pairs}


def build_table(replay: dict, policy: str, directory: Path, samples: int = 0) -> tuple[dict, list[dict]]:
    scopes, all_turns = {}, []
    title = "ScoreNet 自对弈" if policy == "scorenet" else "随机自对弈"
    for uid, seat in SEATS.items():
        report = analyze_replay(replay, uid)
        turns = report["focusTurns"]
        for turn in turns:
            shadow = replay["shadow"].get(str(turn["turn"]))
            if shadow:
                turn["shadow"] = shadow
                result = replay["terminalResults"].get(str(turn["turn"]))
                if result:
                    turn["shadowResult"] = result
                    case = "双上" if result["finishCase"] == "partner_second" else ""
                    actual = replay["result"]
                    turn["impact"] = (
                        f"裁判重算第 {turn['turn']} 手，改出这手即结束本副。"
                        f"{result['winnerTeam']} 队{case}升 {result['upgrade']} 级，"
                        f"原局 {actual['winnerTeam']} 队升 {actual['upgrade']} 级。"
                    )
        report["comparison"] = {"title": title, "seat": seat, "policy": policy}
        simulate_report(replay, report, samples)
        path = write_html_report(report, directory / f"{policy}-{uid}.html")
        scopes[uid] = {**report["decisions"], "file": path.name}
        all_turns.extend(turns)
    all_turns.sort(key=lambda t: t["turn"])
    if len(all_turns) != len(replay["game"]["rounds"]):
        raise ValueError("复盘没有覆盖所有行动")
    scopes["all"] = decision_metrics(all_turns)
    write_json(directory / f"{policy}.json", replay)
    return {"result": replay["result"], "scopes": scopes}, all_turns


def compare_choices(turns: list[dict]) -> list[dict]:
    """Compare policies at the same information set on the random trajectory."""
    rows = []
    for t in turns:
        if t["legalCount"] <= 1:
            continue
        actual, shadow = move(t), t["shadow"]
        snapshot = t["snapshot"]
        hand_size = len(snapshot["hand"])
        if actual == shadow:
            label = "选择相同"
        elif (len(actual["cards"]) == hand_size) != (len(shadow["cards"]) == hand_size):
            label = "能否走完"
        elif t["partnerAhead"] and actual["action"] != shadow["action"]:
            label = "搭档在前"
        elif {actual["declaredType"], shadow["declaredType"]} & {"bomb", "straight_flush", "four_jokers"}:
            label = "炸牌取舍"
        elif actual["action"] != shadow["action"]:
            label = "跟牌取舍"
        else:
            label = "出牌不同"
        odds = None
        rollout = t.get("rollout")
        if rollout and (actual == shadow or rollout["source"] == "ScoreNet"):
            suggested = rollout["actual"] if actual == shadow else rollout["alternative"]
            odds = {"samples": rollout["samples"], "actual": rollout["actual"]["wins"],
                    "shadow": suggested["wins"]}
        rows.append({"turn": t["turn"], "player": t["player"], "size": hand_size, "odds": odds,
                     "previous": snapshot["previousPlay"], "partnerAhead": t["partnerAhead"],
                     "options": t["legalCount"], "actual": actual, "shadow": shadow, "label": label,
                     "impact": t.get("impact"), "shadowResult": t.get("shadowResult")})
    return rows


def generate(directory: Path, seed: str, model, pairs: int = 0, samples: int = 0) -> dict:
    if samples < 0:
        raise ValueError("每手样本数不能为负数")
    if pairs < 0:
        raise ValueError("换队组数不能为负数")
    ai = simulate(seed, model, {"A", "B"})
    baseline = simulate(seed, model, set(), shadow=True)
    first = first_difference(ai, baseline)
    direct = paired_matches(seed, model, pairs)
    tables = {}
    tables["scorenet"], ai_turns = build_table(ai, "scorenet", directory, samples)
    tables["random"], random_turns = build_table(baseline, "random", directory, samples)
    divergence = None
    if first is not None:
        a, b = ai_turns[first - 1], random_turns[first - 1]
        divergence = {"turn": first, "player": a["player"], "options": a["legalCount"],
                      "scorenet": move(a), "random": move(b)}
    data = {"seed": seed, "starter": ai["game"]["starter"], "level": ai["game"]["levelRank"],
            "seats": SEATS, "types": TYPE_NAMES, "tables": tables, "first": divergence,
            "choices": compare_choices(random_turns), "direct": direct}
    write_json(directory / "comparison.json", data)
    index = directory / "index.html"
    payload = json.dumps({**data, "assetBase": asset_base_for_output(index)}, ensure_ascii=False)
    template = TEMPLATE.read_text(encoding="utf-8")
    index.write_text(template.replace("__COMPARISON_JSON__", payload.replace("<", "\\u003c")), encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同牌对照 ScoreNet 和随机合法策略的掼蛋复盘。")
    parser.add_argument("--seed", default=DEFAULT_SEED, help="固定发牌与各座随机流")
    parser.add_argument("--pairs", type=int, default=0, help="额外直接对阵的换队组数，每组两局")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "out" / "replay-comparison")
    parser.add_argument("--samples", type=int, default=0, help="每手每个分支的未知手牌样本数，0 关闭模拟")
    args = parser.parse_args(argv)
    if args.samples < 0:
        parser.error("--samples 不能为负数")
    if args.pairs < 0:
        parser.error("--pairs 不能为负数")
    data = generate(args.output_dir, args.seed, ScoreNet(), args.pairs, args.samples)
    for name, table in data["tables"].items():
        print(name, table["scopes"]["all"])
    if args.pairs:
        print("ScoreNet wins:", data["direct"]["aiWins"], "/", data["direct"]["games"])
    print((args.output_dir / "index.html").resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
