import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker.guandan_compare import DEFAULT_SEED, simulate
from rice_poker.guandan_history import events
from rice_poker.guandan_referee import GuandanReferee, deck_counter
from rice_poker.guandan_replay_agent import (
    analyze_replay, apply_coaching, compact_turn_for_llm, decision_metrics, render_html, write_html_report,
)
from rice_poker.guandan_review_evidence import checked_explanation, prepare_structure, single_risk
from rice_poker.guandan_review_study import allocations, deal_count, study_report
from rice_poker.guandan_review_verdict import assess_report, verdict
from rice_poker.guandan_rollout import sample_hands
from rice_poker.guandan_table import endgame_costs


def reply(option=1, analysis="你先打出了散张。", contrast="保留对子有利于下次领牌。"):
    return dict(option=option, analysis=analysis, contrast=contrast, lesson="接牌前检查搭档的位置。")


class ReviewStudyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = simulate(DEFAULT_SEED, None, set())
        cls.game["shadow"]["26"] = {"action": "play", "cards": ["3H", "3D"], "declaredType": "pair"}
        cls.game["shadow"]["42"] = {"action": "play", "cards": ["6H", "7S", "8S", "9C", "10C"],
                                  "declaredType": "straight"}
        cls.local = analyze_replay(cls.game, "u002")
        cls.turns = {t["turn"]: t for t in cls.local["focusTurns"]}

    def state(self, number):
        ref = GuandanReferee(self.game["game"]).start()
        for row in self.game["game"]["rounds"][:number - 1]:
            self.assertTrue(ref.apply(row)["accepted"])
        return ref

    def test_costs_and_alternative_straight_are_local(self):
        t = self.turns[26]
        req = compact_turn_for_llm(t)
        self.assertEqual(req["afterActual"]["minLeads"], 6)
        self.assertEqual([o["after"]["minLeads"] for o in req["options"][:2]], [6, 6])
        self.assertIn("顺子 5–9", t["structure"][0]["kept"])
        self.assertIn("顺子 5–9", t["structure"][2]["lost"])
        _, issues = checked_explanation(t, reply(2, "出顺子能减少手数。", "实战拆散顺子。"), "bad", "2")
        self.assertEqual(len(issues), 2)
        for n, expected in ((42, [6, 5]), (90, [5, 6]), (102, [3, 3])):
            self.assertEqual(self.turns[n]["study"]["leads"][:2], expected)
        _, issues = checked_explanation(self.turns[102], reply(1, "出对子能减少手数。"), "bad", "2")
        self.assertIn("3 手", issues[0])
        _, issues = checked_explanation(self.turns[42], reply(1, "出顺子能减少手数。"), "bad", "2")
        self.assertEqual(issues, [])

    def test_budget_does_not_invent_costs(self):
        t = deepcopy(self.turns[90])
        with self.assertRaises(TimeoutError):
            endgame_costs(t["snapshot"]["hand"], [t["actual"]], "2", max_states=0)
        with patch("rice_poker.guandan_review_evidence.endgame_costs", side_effect=TimeoutError):
            prepare_structure(t, "2", list(t["snapshot"]["remainingCounts"]), "u004")
        self.assertIsNone(compact_turn_for_llm(t)["afterActual"]["minLeads"])
        _, issues = checked_explanation(t, reply(1, "实战少一手。"), "good", "2")
        self.assertIn("未完成", issues[0])

    def test_next_opponent_single(self):
        t = self.turns[114]
        risk = single_risk(t, t["study"]["moves"][1], "2")
        self.assertIn("下家对手只剩一张", risk)
        self.assertIn("剩的是 8", risk)
        self.assertIn("剩的是 10", risk)
        self.assertEqual(single_risk({**t, "nextOpponentSingle": False}, t["study"]["moves"][1], "2"), "")

    def test_live_wording_cannot_invent_a_higher_card_or_cost(self):
        for n, data in (
            (98, reply(1, "下家对手只剩一张，K可能被其接走。")),
            (94, reply(1, contrast="出K，若他剩的是K或更大，可能接走。")),
            (102, reply(1, contrast="余牌手数从3手减至2手。")),
        ):
            with self.subTest(n=n):
                _, issues = checked_explanation(self.turns[n], data, "good", "2")
                self.assertTrue(issues)
        _, issues = checked_explanation(self.turns[26], reply(2, contrast="对照拆散顺子。"), "good", "2")
        self.assertFalse(issues)

    def test_allocation_weights_and_unknown_cards(self):
        ref = self.state(114)
        self.assertEqual(deal_count(ref), 2310)
        pool = deck_counter() - ref.played_cards
        seen = Counter()
        for hands in allocations(ref):
            self.assertEqual(sum(hands.values(), Counter()), pool)
            self.assertEqual(hands["u002"], ref.remaining["u002"])
            self.assertEqual([hands[u].total() for u in ref.players], [4, 5, 1, 6])
            seen.update(hands["u003"])
        self.assertEqual(seen.total(), 2310)
        self.assertEqual(seen["7H"], 420)
        self.assertEqual(seen["8H"], 210)
        original = next(allocations(ref))
        # Change hidden owners only, keeping the same public counts.
        a, b = ref.remaining["u001"], ref.remaining["u004"]
        x, y = next(iter(a)), next(iter(b))
        a[x] -= 1
        b[y] -= 1
        a[y] += 1
        b[x] += 1
        self.assertEqual(next(allocations(ref)), original)

    def test_exact_limit_and_invalid_selections(self):
        with patch("rice_poker.guandan_review_study.score_draws") as score:
            report = analyze_replay(self.game, "u002", exact_limit=2309, study_turns=[114])
            score.assert_not_called()
            t = next(t for t in report["focusTurns"] if t["turn"] == 114)
            self.assertFalse(t["study"]["enumeration"]["completed"])
            self.assertFalse(t["study"]["rows"])
        for args in ({"exact_limit": -1}, {"study_turns": [114]}, {"study_turns": [134], "exact_limit": 20}):
            with self.assertRaises(ValueError):
                analyze_replay(self.game, "u002", **args)

    def test_exact_real_referee_and_net_levels(self):
        report = analyze_replay(self.game, "u002", exact_limit=2310, study_turns=[114, 125])
        turns = {t["turn"]: t for t in report["focusTurns"]}
        self.assertEqual(turns[114]["study"]["rows"][0]["values"], [1044, 936])
        self.assertEqual(turns[125]["study"]["metric"], "netLevels")
        self.assertTrue(all(v < 0 for v in turns[125]["study"]["rows"][0]["values"]))
        self.assertNotIn("study", turns[134])
        self.assertEqual(turns[134]["verdict"]["code"], "forced")

    def test_held_choice_is_retested_without_accepting_its_claims(self):
        base = analyze_replay(self.game, "u002", samples=1, verify_samples=1)
        answers = [dict(turn=t["turn"], rating=t["rating"], **reply()) for t in base["focusTurns"]]
        next(t for t in answers if t["turn"] == 26).update(option=2, analysis="实战拆散顺子。")
        apply_coaching(base, {"summary": "凭空编造的长期评价", "turns": answers}, structured=True)
        base["analysisProvider"] = {"type": "llm", "provider": "deepseek", "model": "sample", "reviewVersion": 2}
        row = next(t for t in base["focusTurns"] if t["turn"] == 26)
        self.assertIn("heldReview", row)
        row["study"]["rows"][0]["values"] = [999]
        with TemporaryDirectory() as tmp, patch("urllib.request.urlopen") as network:
            path = write_html_report(base, Path(tmp) / "source.html")
            fresh = analyze_replay(self.game, "u002", samples=1, verify_samples=1, reuse_review=path)
            network.assert_not_called()
        t = next(t for t in fresh["focusTurns"] if t["turn"] == 26)
        self.assertEqual(t["study"]["target"], 2)
        self.assertEqual(t["study"]["moves"][2]["declaredType"], "straight")
        self.assertEqual(t["verdict"]["code"], "consider")
        self.assertNotIn("凭空编造", fresh["reviewSummary"])
        for r in t["study"]["rows"]:
            self.assertEqual(len(r["values"]), 3)
            self.assertNotIn(999, r["values"])
        self.assertIn("策略分歧", render_html(fresh))

    def test_expansion_replays_original_draws_and_compares_policies(self):
        ref = self.state(26)
        report = deepcopy(self.local)
        row = next(t for t in report["focusTurns"] if t["turn"] == 26)
        stats = {"actual": {"wins": 1}, "alternative": {"wins": 0}}
        pair = {"samples": 1, "move": row["study"]["moves"][1]}
        row.update(rollout={**pair, **stats}, verification={**pair, **stats},
                   policyStudy={**pair, "rule": stats, "scoreNet": stats})
        frozen = deepcopy(row)
        model = object()
        with patch("rice_poker.guandan_scorenet.ScoreNet", return_value=model), patch(
                "rice_poker.guandan_review_study.play_out", return_value={"winnerTeam": "B"}) as play:
            study_report(self.game, report, 0, [26])
        calls = play.call_args_list
        self.assertEqual(len(calls), 4)
        for call, stream in zip(calls, ("rollout", "verify", "policy", "policy"), strict=True):
            expected = sample_hands(ref, Random(f"rice-{stream}-v1:u002:26"))
            self.assertEqual(call.args[1], expected)
            self.assertEqual(call.args[2], row["study"]["moves"][2])
        self.assertIs(calls[-1].kwargs["model"], model)
        self.assertIs(calls[-2].args[1], calls[-1].args[1])
        for key in ("rollout", "verification", "policyStudy"):
            self.assertEqual(row[key], frozen[key])

    def test_verdict_accounts_for_ties_cross_policy_and_held_reviews(self):
        t = deepcopy(self.turns[26])
        t["rating"] = "bad"
        study = t["study"]
        study["target"] = 2
        study["leads"] = [6, 6, 6]
        study["rows"] = [
            {"batch": "policyStudy", "policy": "rule", "samples": 128, "values": [44, 37, 70]},
            {"batch": "policyStudy", "policy": "scoreNet", "samples": 128, "values": [29, 49, 40]},
        ]
        t["verdict"] = verdict(t)
        self.assertEqual(t["verdict"]["code"], "disputed")
        self.assertEqual(events([t])["flag"]["turns"], [])
        self.assertEqual(decision_metrics([t])["flagged"], 0)
        study["rows"][1].update(batch="verification", values=[29, 20, 30])
        self.assertEqual(verdict(t)["code"], "consider")
        study["rows"][1].update(values=[29, 20, 45])
        self.assertEqual(verdict(t)["code"], "improve")
        t["heldReview"] = {"issues": ["冲突"]}
        self.assertEqual(verdict(t)["code"], "consider")

    def test_excellent_and_disagreement_with_exact_evidence(self):
        report = deepcopy(self.local)
        for t in report["focusTurns"]:
            if t["turn"] not in (90, 114):
                continue
            t["rating"] = "good" if t["turn"] == 90 else "bad"
            t["coaching"] = {"highlight": t["turn"] == 90}
            t["study"]["rows"] = [{"batch": "exact", "values": [90, 70], "samples": 100}] if t["turn"] == 90 else [
                {"batch": "exact", "values": [1044, 936], "samples": 2310},
                {"batch": "exact", "values": [1455, 1273], "samples": 2310},
            ]
        assess_report(report)
        rows = {t["turn"]: t for t in report["focusTurns"]}
        self.assertEqual(rows[90]["verdict"]["code"], "excellent")
        self.assertEqual(rows[114]["verdict"]["code"], "disputed")
        self.assertIn("第 90 手", report["reviewSummary"])
        self.assertIn("策略分歧", [p["label"] for p in report["reviewPicks"]])
