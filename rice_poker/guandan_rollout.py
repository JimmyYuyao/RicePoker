"""Paired playouts from a seat's information at the time of each action."""

from __future__ import annotations

from collections import Counter
from copy import copy, deepcopy
from random import Random

from .guandan_agent import normalize_scene, score_play
from .guandan_llm_match import legal_candidates_for_scene, play_signature
from .guandan_referee import GuandanReferee, deck_counter, extract_game
from .guandan_table import sorted_cards


def alternative(turn: dict) -> tuple[dict | None, str | None]:
    """Prefer the same-position model choice, then the highest distinct rule option."""
    if turn["legalCount"] < 2:
        return None, None
    options = [(turn.get("shadow"), "ScoreNet"), (turn["suggested"], "规则")]
    options.extend((item["play"], "规则备选") for item in turn["alternatives"])
    for play, source in options:
        if play and play_signature(play) != play_signature(turn["actual"]):
            action, cards, kind = play_signature(play)
            return {"action": action, "cards": list(cards), "declaredType": kind}, source
    return None, None


def sample_hands(ref: GuandanReferee, rng: Random) -> dict[str, Counter]:
    """Randomize unseen cards, preserving the actor's hand and all public counts."""
    actor = ref.next_player
    own = ref.remaining[actor]
    pool = list((deck_counter() - ref.played_cards - own).elements())
    rng.shuffle(pool)
    hands = {actor: own.copy()}
    offset = 0
    for uid in ref.players:
        if uid == actor:
            continue
        end = offset + ref.remaining[uid].total()
        hands[uid] = Counter(pool[offset:end])
        offset = end
    if offset != len(pool):
        raise ValueError("模拟余牌数与两副牌不符")
    return hands


def policy(ref: GuandanReferee, model=None) -> dict:
    uid = ref.next_player
    trick = ref.current_trick
    previous = None
    if trick:
        previous = {"player": trick["lastPlayer"], "cards": trick["cards"],
                    "declaredType": trick["analysis"].kind}
    hand = list(ref.remaining[uid].elements())
    if model is not None:
        hand = sorted_cards(hand)
    legal = legal_candidates_for_scene(hand, previous, ref.level_rank)
    if len(legal) == 1:
        return legal[0]
    if model is not None:
        # game_data contains future rounds from the original replay. Only use accepted
        # rows from this branch to reconstruct pass flags for the current trick.
        latest = {}
        if trick:
            for row in reversed(ref.round_results):
                if row["trickIndex"] != ref.trick_index:
                    break
                latest.setdefault(row["player"], row["action"])
        index = model.choose({
            "agentUid": uid, "players": [{"uid": p} for p in ref.players],
            "turn": len(ref.round_results) + 1, "levelRank": ref.level_rank,
            "hand": hand, "previousPlay": previous, "legalCandidates": legal,
            "tableAnalysis": trick["analysis"].to_dict() if trick else None,
            "remainingCounts": {u: c.total() for u, c in ref.remaining.items()},
            "finishOrder": list(ref.finish_order), "playedCards": dict(ref.played_cards),
            "passed": [p for p, action in latest.items() if action == "pass"],
        })
        if type(index) is not int or not 0 <= index < len(legal):
            raise ValueError("ScoreNet 续局返回非法候选编号")
        return legal[index]
    context = normalize_scene({
        "levelRank": ref.level_rank, "hand": hand, "agentUid": uid,
        "teamMap": ref.team_map, "previousPlay": previous,
        "remainingCounts": {u: c.total() for u, c in ref.remaining.items()},
    })
    return max(legal, key=lambda play: score_play(play, context)[0])


def play_out(ref: GuandanReferee, hands: dict, first: dict, *, model=None) -> dict:
    # Copy only mutable play state. The referee has already validated the prefix.
    branch = copy(ref)
    branch.remaining = {uid: cards.copy() for uid, cards in hands.items()}
    branch.played_cards = ref.played_cards.copy()
    branch.round_results = ref.round_results.copy()
    branch.finish_order = ref.finish_order.copy()
    branch.current_trick = deepcopy(ref.current_trick)
    play = first
    while True:
        checked = branch.apply({
            "player": branch.next_player, "action": play["action"], "cards": play["cards"],
            "declaredType": play.get("declaredType") or play.get("analysis", {}).get("kind"),
        })
        if not checked["accepted"]:
            raise ValueError(f"模拟动作未通过裁判校验 {checked['errors']}")
        if branch.finished:
            return branch.finish()
        play = policy(branch, model)


def evaluate_turn(ref: GuandanReferee, turn: dict, samples: int, *, verification: bool = False) -> dict:
    other, source = alternative(turn)
    team = ref.team_map[turn["player"]]
    stream = "rice-verify-v1" if verification else "rice-rollout-v1"
    rng = Random(f"{stream}:{turn['player']}:{turn['turn']}")
    only_wins = [0, 0]
    actions = [turn["actual"]] + ([other] if other else [])
    stats = [{"wins": 0, "netLevels": 0} for _ in actions]
    for _ in range(samples):
        hands = sample_hands(ref, rng)
        winners = []
        for item, play in zip(stats, actions, strict=True):
            result = play_out(ref, hands, play)
            won = result["winnerTeam"] == team
            winners.append(won)
            item["wins"] += int(won)
            item["netLevels"] += result["upgrade"] if won else -result["upgrade"]
        if verification and other and winners[0] != winners[1]:
            only_wins[winners.index(True)] += 1
    estimate = {"samples": samples, "actual": stats[0], "alternative": stats[1] if other else None,
                "move": other, "source": source}
    if verification and other:
        estimate["onlyWins"] = {"actual": only_wins[0], "alternative": only_wins[1]}
    return estimate


def compare_batches(turn: dict, second: dict) -> dict:
    """Report what changed under the second draw, without pooling either sample."""
    first = turn["rollout"]
    if first["move"] != second["move"] or not first["alternative"] or not second["alternative"]:
        raise ValueError("复验必须与初测使用同一备选动作")
    metric = "netLevels" if turn["snapshot"]["finishOrder"] else "wins"
    a, b = (s["alternative"][metric] - s["actual"][metric] for s in (first, second))
    return {**second, "metric": metric, "direction": direction(a, b)}


def direction(a: int, b: int) -> str:
    if not a and not b:
        return "tied"
    if not a or not b:
        return "one_tied"
    return "same" if a * b > 0 else "reversed"


def compare_policies(ref: GuandanReferee, turn: dict, samples: int, model) -> dict:
    """Cross two fixed actions with two continuations on identical draws."""
    other, source = alternative(turn)
    if not other or samples <= 0 or model is None:
        raise ValueError("策略对照需要实战、备选、正样本数及 ScoreNet")
    team = ref.team_map[turn["player"]]
    if any(ref.team_map[ref.players[(i + 2) % 4]] != ref.team_map[p] for i, p in enumerate(ref.players)):
        raise ValueError("ScoreNet 要求搭档坐对门")
    rng = Random(f"rice-policy-v1:{turn['player']}:{turn['turn']}")
    metric = "netLevels" if ref.finish_order else "wins"
    result = {"samples": samples, "move": other, "source": source, "metric": metric}
    engines = (("rule", None), ("scoreNet", model))
    for name, _ in engines:
        result[name] = {k: {"wins": 0, "netLevels": 0} for k in ("actual", "alternative")}
    for _ in range(samples):
        hands = sample_hands(ref, rng)
        for name, engine in engines:
            for key, action in (("actual", turn["actual"]), ("alternative", other)):
                outcome = play_out(ref, hands, action, model=engine)
                won = outcome["winnerTeam"] == team
                stat = result[name][key]
                stat["wins"] += int(won)
                stat["netLevels"] += outcome["upgrade"] if won else -outcome["upgrade"]
    a, b = (result[key]["alternative"][metric] - result[key]["actual"][metric] for key, _ in engines)
    result["direction"] = direction(a, b)
    return result


def simulate_report(replay: dict, report: dict, samples: int, *, verify_samples: int = 0,
                    scorenet_samples: int = 0, scorenet_turns: list[int] | None = None) -> dict:
    """Replay the original prefix in order. No branch is ever committed to it."""
    if min(samples, verify_samples, scorenet_samples) < 0:
        raise ValueError("每手样本数不能为负数")
    if verify_samples and not samples:
        raise ValueError("--verify-samples 需要正数 --samples")
    if scorenet_turns is not None and not scorenet_samples:
        raise ValueError("--scorenet-turns 需要正数 --scorenet-samples")
    if not samples and not scorenet_samples:
        return report
    game = extract_game(replay)
    ref = GuandanReferee({**game, "ruleset": report["ruleset"]}).start()
    turns = {t["turn"]: t for t in report["focusTurns"]}
    selected = set()
    if scorenet_samples:
        eligible = {i for i, t in turns.items() if alternative(t)[0] is not None}
        selected = eligible if scorenet_turns is None else set(scorenet_turns)
        if not selected or selected - eligible:
            raise ValueError(f"请选择本座有不同备选的手号，可选 {sorted(eligible)}")
        try:
            from .guandan_scorenet import ScoreNet
            model = ScoreNet()
        except Exception as exc:
            raise RuntimeError(f"ScoreNet 续局加载失败，请检查本地模型和依赖。{exc}") from exc
    for index, row in enumerate(game["rounds"], 1):
        if index in turns:
            turn = turns[index]
            if ref.next_player != turn["player"] or Counter(turn["snapshot"]["hand"]) != ref.remaining[ref.next_player]:
                raise ValueError("模拟局面与复盘视角不一致")
            if samples:
                turn["rollout"] = evaluate_turn(ref, turn, samples)
                turn.pop("verification", None)
                if verify_samples and turn["rollout"]["alternative"]:
                    second = evaluate_turn(ref, turn, verify_samples, verification=True)
                    turn["verification"] = compare_batches(turn, second)
            if index in selected:
                try:
                    turn["policyStudy"] = compare_policies(ref, turn, scorenet_samples, model)
                except Exception as exc:
                    raise RuntimeError(f"第 {index} 手 ScoreNet 续局失败。{exc}") from exc
        checked = ref.apply(row)
        if not checked["accepted"]:
            raise ValueError(f"无法还原第 {index} 手 {checked['errors']}")
    return report
