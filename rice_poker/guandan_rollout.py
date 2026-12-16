"""Paired playouts from a seat's information at the time of each action."""

from __future__ import annotations

from collections import Counter
from copy import copy, deepcopy
from random import Random

from .guandan_agent import normalize_scene, score_play
from .guandan_llm_match import legal_candidates_for_scene, play_signature
from .guandan_referee import GuandanReferee, deck_counter, extract_game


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


def policy(ref: GuandanReferee) -> dict:
    uid = ref.next_player
    trick = ref.current_trick
    previous = None
    if trick:
        previous = {"player": trick["lastPlayer"], "cards": trick["cards"],
                    "declaredType": trick["analysis"].kind}
    hand = list(ref.remaining[uid].elements())
    legal = legal_candidates_for_scene(hand, previous, ref.level_rank)
    if len(legal) == 1:
        return legal[0]
    context = normalize_scene({
        "levelRank": ref.level_rank, "hand": hand, "agentUid": uid,
        "teamMap": ref.team_map, "previousPlay": previous,
        "remainingCounts": {u: c.total() for u, c in ref.remaining.items()},
    })
    return max(legal, key=lambda play: score_play(play, context)[0])


def play_out(ref: GuandanReferee, hands: dict, first: dict) -> dict:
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
        play = policy(branch)


def evaluate_turn(ref: GuandanReferee, turn: dict, samples: int) -> dict:
    other, source = alternative(turn)
    team = ref.team_map[turn["player"]]
    rng = Random(f"rice-rollout-v1:{turn['player']}:{turn['turn']}")
    actions = [turn["actual"]] + ([other] if other else [])
    stats = [{"wins": 0, "netLevels": 0} for _ in actions]
    for _ in range(samples):
        hands = sample_hands(ref, rng)
        for item, play in zip(stats, actions, strict=True):
            result = play_out(ref, hands, play)
            won = result["winnerTeam"] == team
            item["wins"] += int(won)
            item["netLevels"] += result["upgrade"] if won else -result["upgrade"]
    return {"samples": samples, "actual": stats[0], "alternative": stats[1] if other else None,
            "move": other, "source": source}


def simulate_report(replay: dict, report: dict, samples: int) -> dict:
    """Replay the original prefix in order. No branch is ever committed to it."""
    if samples < 0:
        raise ValueError("每手样本数不能为负数")
    if not samples:
        return report
    game = extract_game(replay)
    ref = GuandanReferee({**game, "ruleset": report["ruleset"]}).start()
    turns = {t["turn"]: t for t in report["focusTurns"]}
    for index, row in enumerate(game["rounds"], 1):
        if index in turns:
            turn = turns[index]
            if ref.next_player != turn["player"] or Counter(turn["snapshot"]["hand"]) != ref.remaining[ref.next_player]:
                raise ValueError("模拟局面与复盘视角不一致")
            turn["rollout"] = evaluate_turn(ref, turn, samples)
        checked = ref.apply(row)
        if not checked["accepted"]:
            raise ValueError(f"无法还原第 {index} 手 {checked['errors']}")
    return report
