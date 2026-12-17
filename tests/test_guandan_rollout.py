import json
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from random import Random
from unittest.mock import Mock, patch

from rice_poker.guandan_referee import GuandanReferee, deck_counter, extract_game
from rice_poker.guandan_replay_agent import analyze_replay, render_html
from rice_poker.guandan_rollout import (
    alternative, compare_batches, compare_policies, evaluate_turn, play_out, policy, sample_hands, simulate_report,
)


class RolloutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "tests/fixtures/guandan/classic.json"
        cls.game = extract_game(json.loads(path.read_text(encoding="utf-8")))
        cls.uid = cls.game["rounds"][0]["player"]
        cls.report = analyze_replay(cls.game, cls.uid)

    def setUp(self):
        self.ref = GuandanReferee(self.game).start()

    def test_unknown_cards_use_only_public_information(self):
        for row in self.game["rounds"][:6]:
            self.assertTrue(self.ref.apply(row)["accepted"])
        actor = self.ref.next_player
        sample = sample_hands(self.ref, Random(7))
        self.assertEqual(sample[actor], self.ref.remaining[actor])
        self.assertEqual({u: c.total() for u, c in sample.items()}, self.ref.snapshot()["remainingCounts"])
        self.assertEqual(sum(sample.values(), self.ref.played_cards.copy()), deck_counter())
        # Exchange hidden cards between two seats without changing publicly visible counts.
        left, right = [u for u in self.ref.players if u != actor][:2]
        a = next(iter(self.ref.remaining[left]))
        b = next(c for c in self.ref.remaining[right] if c != a)
        for u, take, give in [(left, a, b), (right, b, a)]:
            self.ref.remaining[u][take] -= 1
            self.ref.remaining[u][give] += 1
        self.assertEqual(sample_hands(self.ref, Random(7)), sample)

    def test_paired_branches_share_draws_and_preserve_prefix(self):
        turn = self.report["focusTurns"][0]
        state = deepcopy(self.ref.__dict__)
        with patch("rice_poker.guandan_rollout.play_out", wraps=play_out) as play:
            estimate = evaluate_turn(self.ref, turn, 2)
        self.assertEqual(play.call_count, 4)
        draws = [call.args[1] for call in play.call_args_list]
        self.assertEqual(draws[0], draws[1])
        self.assertEqual(draws[2], draws[3])
        self.assertNotEqual(draws[0], draws[2])
        self.assertEqual(state, self.ref.__dict__)
        self.assertEqual(estimate, evaluate_turn(self.ref, turn, 2))
        self.assertNotEqual(Counter(estimate["move"]["cards"]), Counter(turn["cards"]))

    def test_compare_policies_crosses_same_draws_with_same_moves(self):
        turn = self.report["focusTurns"][0]
        state = deepcopy(self.ref.__dict__)
        team = self.ref.team_map[turn["player"]]
        other = next(t for t in self.ref.team_map.values() if t != team)
        model = object()
        outcomes = [{"winnerTeam": t, "upgrade": 2} for t in [team, other, other, team]] * 2
        with patch("rice_poker.guandan_rollout.play_out", side_effect=outcomes) as play:
            result = compare_policies(self.ref, turn, 2, model)
        calls = play.call_args_list
        self.assertEqual(len(calls), 8)
        for group in [calls[:4], calls[4:]]:
            self.assertTrue(all(c.args[1] is group[0].args[1] for c in group))
            self.assertEqual([c.kwargs["model"] for c in group], [None, None, model, model])
            self.assertEqual([c.args[2] for c in group], [turn["actual"], result["move"]] * 2)
        self.assertNotEqual(calls[0].args[1], calls[4].args[1])
        self.assertEqual(result["direction"], "reversed")
        self.assertEqual(result["scoreNet"]["alternative"], {"wins": 2, "netLevels": 4})
        self.assertEqual(state, self.ref.__dict__)

    def test_policy_observes_only_accepted_branch_actions(self):
        model = Mock()
        model.choose.return_value = 0
        # Make the original replay unusable for inferring passes.
        self.ref.game_data = {**self.ref.game_data, "rounds": [{"private": "future"}]}
        source = self.game["rounds"]
        for row in source:
            action = policy(self.ref, model)
            self.assertIn(action["action"], ["play", "pass"])
            if model.choose.called:
                view = model.choose.call_args.args[0]
                self.assertFalse({"rounds", "game", "initialHands", "tribute", "result"} & set(view))
                self.assertEqual(Counter(view["hand"]), self.ref.remaining[view["agentUid"]])
                self.assertEqual(view["turn"], row["turn"])
                self.assertEqual(view["playedCards"], dict(self.ref.played_cards))
                if view["passed"]:
                    self.assertIn(self.ref.round_results[-1]["player"], view["passed"])
                    break
            self.assertTrue(self.ref.apply(row)["accepted"])
            model.reset_mock()
        else:
            self.fail("no observable pass in test fixture")
        model.choose.return_value = -1
        with self.assertRaisesRegex(ValueError, "非法"):
            policy(self.ref, model)

    @patch("rice_poker.guandan_scorenet.ScoreNet")
    def test_model_is_opt_in_and_never_silently_falls_back(self, model):
        first = self.report["focusTurns"][0]["turn"]
        analyze_replay(self.game, self.uid)
        for options in ({"scorenet_samples": -1}, {"scorenet_turns": [first]},
                        {"scorenet_samples": 2, "scorenet_turns": [9999]}):
            with self.assertRaises(ValueError):
                analyze_replay(self.game, self.uid, **options)
        model.assert_not_called()
        model.return_value.choose.return_value = 0
        report = analyze_replay(self.game, self.uid, scorenet_samples=1, scorenet_turns=[first])
        self.assertEqual([t["turn"] for t in report["focusTurns"] if t.get("policyStudy")], [first])
        self.assertNotIn("rollout", report["focusTurns"][0])
        model.side_effect = ImportError("missing")
        with self.assertRaisesRegex(RuntimeError, "加载失败"):
            analyze_replay(self.game, self.uid, scorenet_samples=1, scorenet_turns=[first])

    def test_verification_has_fresh_pairs_and_never_replaces_initial_batch(self):
        first = self.report["focusTurns"][0]
        with patch("rice_poker.guandan_rollout.play_out", wraps=play_out) as play:
            initial = evaluate_turn(self.ref, first, 2)
            second = evaluate_turn(self.ref, first, 2, verification=True)
        draws = [call.args[1] for call in play.call_args_list]
        self.assertEqual(draws[4], draws[5])
        self.assertNotEqual(draws[0], draws[4])
        self.assertEqual(second, evaluate_turn(self.ref, first, 2, verification=True))
        result = simulate_report(self.game, deepcopy(self.report), 2, verify_samples=2)
        self.assertEqual(result["focusTurns"][0]["rollout"], initial)
        for t in result["focusTurns"]:
            if t["rollout"]["alternative"] is None:
                self.assertNotIn("verification", t)
                continue
            check = t["verification"]
            counts = check["onlyWins"]
            self.assertLessEqual(counts["actual"] + counts["alternative"], check["samples"])
            self.assertEqual(counts["actual"] - counts["alternative"],
                             check["actual"]["wins"] - check["alternative"]["wins"])
            self.assertEqual(check["move"], t["rollout"]["move"])
        for a, b in ((0, 1), (1, -1)):
            with self.assertRaises(ValueError):
                simulate_report(self.game, self.report, a, verify_samples=b)

    def test_batch_direction_uses_net_levels_after_first_finish(self):
        def batch(wins, net):
            return {"move": {"action": "pass"}, "actual": {"wins": 0, "netLevels": -8},
                    "alternative": {"wins": wins, "netLevels": net}}

        turn = {"rollout": batch(1, -7), "snapshot": {"finishOrder": []}}
        self.assertEqual(compare_batches(turn, batch(0, -9))["direction"], "one_tied")
        turn["snapshot"]["finishOrder"].append("u004")
        turn["rollout"] = batch(0, -7)
        check = compare_batches(turn, batch(0, -9))
        self.assertEqual((check["metric"], check["direction"]), ("netLevels", "reversed"))
        self.assertEqual(compare_batches(turn, batch(0, -6))["direction"], "same")
        turn["rollout"] = batch(0, -8)
        self.assertEqual(compare_batches(turn, batch(0, -8))["direction"], "tied")
        with self.assertRaises(ValueError):
            compare_batches(turn, {**batch(0, -7), "move": {"action": "play"}})

    def test_same_model_action_uses_distinct_rule_backup(self):
        turn = deepcopy(self.report["focusTurns"][0])
        turn["shadow"] = turn["suggested"] = turn["actual"]
        other, source = alternative(turn)
        self.assertEqual(source, "规则备选")
        self.assertNotEqual(other["cards"], turn["actual"]["cards"])
        turn["shadow"] = other
        self.assertEqual(alternative(turn), (other, "ScoreNet"))

    def test_replay_curve_and_forced_turns(self):
        original = deepcopy(self.game)
        report = simulate_report(self.game, deepcopy(self.report), 2)
        self.assertEqual(self.game, original)
        self.assertIn('"rollout"', render_html(report))
        self.assertTrue(any(t["onlyPass"] for t in report["focusTurns"]))
        for t in report["focusTurns"]:
            r = t["rollout"]
            self.assertEqual(r["samples"], 2)
            if t["legalCount"] == 1:
                self.assertIsNone(r["move"])
                self.assertIsNone(r["alternative"])
            for stat in [r["actual"], r["alternative"]]:
                if stat:
                    self.assertIn(stat["wins"], range(3))
                    self.assertLessEqual(abs(stat["netLevels"]), 6)

    def test_reject_bad_moves_and_invalid_settings(self):
        ref = self.ref
        with self.assertRaisesRegex(ValueError, "裁判"):
            play_out(ref, sample_hands(ref, Random(4)), {"action": "pass", "cards": []})
        self.assertFalse(ref.round_results)
        with self.assertRaises(ValueError):
            simulate_report(self.game, self.report, -1)
        self.assertNotIn('"rollout"', render_html(simulate_report(self.game, self.report, 0)))

    def test_result_is_exact_if_move_ends_hand(self):
        for row in self.game["rounds"][:-1]:
            self.assertTrue(self.ref.apply(row)["accepted"])
        last = self.game["rounds"][-1]
        expected = self.report["result"]
        for seed in range(3):
            outcome = play_out(self.ref, sample_hands(self.ref, Random(seed)), last)
            self.assertEqual(outcome, expected)
