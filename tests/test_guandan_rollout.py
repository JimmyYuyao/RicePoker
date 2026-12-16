import json
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from random import Random
from unittest.mock import patch

from rice_poker.guandan_referee import GuandanReferee, deck_counter, extract_game
from rice_poker.guandan_replay_agent import analyze_replay, render_html
from rice_poker.guandan_rollout import alternative, evaluate_turn, play_out, sample_hands, simulate_report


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
