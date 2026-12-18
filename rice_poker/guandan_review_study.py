"""Compare locally validated actions on matched hidden-card allocations."""

from collections import Counter
from itertools import combinations
from math import comb
from random import Random

from .guandan_llm_match import play_signature
from .guandan_referee import GuandanReferee, deck_counter, extract_game
from .guandan_review_evidence import review_options, structure_for
from .guandan_rollout import play_out, sample_hands


def deal_count(ref: GuandanReferee) -> int:
    left = sum(h.total() for p, h in ref.remaining.items() if p != ref.next_player)
    total = 1
    for uid in ref.players:
        if uid != ref.next_player:
            size = ref.remaining[uid].total()
            total *= comb(left, size)
            left -= size
    return total


def allocations(ref: GuandanReferee):
    """Deal positions, not distinct faces. Equal cards still carry their physical weight."""
    actor = ref.next_player
    own = ref.remaining[actor]
    pool = list((deck_counter() - ref.played_cards - own).elements())
    others = sorted((u for u in ref.players if u != actor), key=lambda u: ref.remaining[u].total())
    if sum(ref.remaining[u].total() for u in others) != len(pool):
        raise ValueError("枚举余牌数与两副牌不符")

    def deal(index, remaining):
        uid = others[index]
        if index == len(others) - 1:
            yield {uid: Counter(remaining)}
            return
        for chosen in combinations(range(len(remaining)), ref.remaining[uid].total()):
            used = set(chosen)
            rest = [card for i, card in enumerate(remaining) if i not in used]
            for other in deal(index + 1, rest):
                yield {uid: Counter(remaining[i] for i in chosen), **other}

    for hands in deal(0, pool):
        yield {actor: own.copy(), **hands}


def study_actions(turn: dict, expand: bool) -> tuple[list[dict], int]:
    """Preserve the original pair and bind the coach to its exact local option."""
    options = review_options(turn)
    moves = [turn["actual"], options[0]]
    note = turn.get("coaching") or turn.get("heldReview", {}).get("coaching")
    if note and play_signature(note["move"]) != play_signature(options[0]):
        moves.append(note["move"])
    target = len(moves) - 1 if note else 1
    if expand and len(moves) == 2 and len(options) > 1:
        # Prefer a different shape over changing the suit of a single rank.
        different = next((m for m in options[1:] if m["declaredType"] != options[0]["declaredType"]), None)
        moves.append(different or options[1])
    return moves, target


def score_draws(ref, moves, metric, draws, models):
    """Reuse the same deal for every policy and every first action."""
    team = ref.team_map[ref.next_player]
    totals = {name: [0] * len(moves) for name in models}
    for hands in draws:
        for name, model in models.items():
            for i, move in enumerate(moves):
                result = play_out(ref, hands, move, model=model)
                won = result["winnerTeam"] == team
                totals[name][i] += int(won) if metric == "wins" else (1 if won else -1) * result["upgrade"]
    return totals


def study_report(game: dict, report: dict, exact_limit: int, study_turns: list[int] | None) -> None:
    """Keep rollout/verification/policyStudy immutable, including on report reuse."""
    turns = {t["turn"]: t for t in report["focusTurns"] if review_options(t)}
    selected = set(study_turns) if study_turns is not None else set(turns)
    if study_turns is not None and (not selected or selected - turns.keys()):
        raise ValueError(f"请选择有不同备选的手号，可选 {sorted(turns)}")
    source = extract_game(game)
    ref = GuandanReferee({**source, "ruleset": report["ruleset"]}).start()
    model = None
    for index, raw in enumerate(source["rounds"], 1):
        if index in turns:
            t = turns[index]
            if ref.next_player != t["player"] or ref.remaining[ref.next_player] != Counter(t["snapshot"]["hand"]):
                raise ValueError("追加试打与本座局面不一致")
            do_exact = bool(exact_limit and index in selected)
            expanded = index in selected and study_turns is not None
            moves, target = study_actions(t, expanded or do_exact)
            metric = "netLevels" if ref.finish_order else "wins"
            rows = []
            study = {"moves": moves, "target": target, "metric": metric, "rows": rows,
                     "leads": [structure_for(t, m).get("leads") for m in moves]}
            t["study"] = study
            exact = False
            if do_exact:
                count = deal_count(ref)
                exact = count <= exact_limit
                study["enumeration"] = {"deals": count, "limit": exact_limit, "completed": exact}
            policy = t.get("policyStudy")
            if expanded and not exact_limit and not (t.get("rollout") or policy):
                raise ValueError("--study-turns 需要试打样本或 --exact-limit")
            if policy and (exact or len(moves) > 2) and model is None:
                from .guandan_scorenet import ScoreNet
                model = ScoreNet()
            for key, stream in (("rollout", "rice-rollout-v1"), ("verification", "rice-verify-v1"),
                                ("policyStudy", "rice-policy-v1")):
                batch = t.get(key)
                if not batch:
                    continue
                if play_signature(batch["move"]) != play_signature(moves[1]):
                    raise ValueError("原试打动作与候选不一致")
                engines = {"rule": None}
                if key == "policyStudy":
                    engines["scoreNet"] = model
                n = batch["samples"]
                extra = {}
                if len(moves) > 2:
                    rng = Random(f"{stream}:{t['player']}:{index}")
                    draws = (sample_hands(ref, rng) for _ in range(n))
                    extra = score_draws(ref, moves[2:], metric, draws, engines)
                for name in engines:
                    pair = batch[name] if key == "policyStudy" else batch
                    values = [pair[k][metric] for k in ("actual", "alternative")]
                    rows.append({"batch": key, "policy": name, "samples": n,
                                 "values": values + extra.get(name, [])})
            if exact:
                engines = {"rule": None}
                if policy:
                    engines["scoreNet"] = model
                totals = score_draws(ref, moves, metric, allocations(ref), engines)
                for name, values in totals.items():
                    rows.append({"batch": "exact", "policy": name, "samples": count, "values": values})
        checked = ref.apply(raw)
        if not checked["accepted"]:
            raise ValueError(f"无法还原第 {index} 手 {checked['errors']}")
