import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker.guandan_agent import LLMConfig
from rice_poker.guandan_compare import DEFAULT_SEED, move, simulate
from rice_poker.guandan_replay_agent import (
    analyze_replay, apply_coaching, compact_turn_for_llm, llm_refine_report, post_check_report, render_html, write_html_report,
)
from rice_poker.guandan_review_evidence import check_turn_facts, practice_picks, saved_coaching, trio_pair


class ReplayCoachingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.replay = simulate(DEFAULT_SEED, None, set())
        bomb = move(cls.replay["game"]["rounds"][9])
        cls.replay["shadow"] = {"1": {"private": "opponent-only"}, "10": {**bomb, "private": "internal-only"}}
        cls.local = analyze_replay(cls.replay, "u002", samples=2)
        cls.config = LLMConfig(model_id="deepseek-v4-pro", api_key="fake-test-key",
                               endpoint_url="https://example.test/chat/completions", provider="deepseek")

    def answer(self):
        return {"summary": "第10手值得回看。", "turns": [
            {"turn": t["turn"], "analysis": f"复核第{t['turn']}手", "rating": "good" if t["turn"] == 10 else t["rating"]}
            for t in reversed(self.local["focusTurns"])
        ]}

    @patch("urllib.request.urlopen")
    def test_evidence_precedes_request_and_response_cannot_rewrite_it(self, send):
        answer = self.answer()
        next(t for t in answer["turns"] if t["turn"] == 10).update(
            actual={"action": "pass"}, rollout={"samples": 500}, analysis="先抢牌权。</script>")
        next(t for t in answer["turns"] if t["rating"] == "unable")["rating"] = "bad"
        response = {"model": "returned-model", "usage": {"total_tokens": 456, "metadata": "private"},
                    "choices": [{"message": {"content": json.dumps(answer)}}]}
        send.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
        replay = deepcopy(self.replay)
        with patch("rice_poker.guandan_replay_agent.load_llm_config", return_value=self.config):
            report = analyze_replay(replay, "u002", samples=2, use_llm=True, provider="deepseek")
        self.assertEqual(replay, self.replay)
        send.assert_called_once()
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        body = payload["messages"][1]["content"]
        for secret in ("internal-only", "opponent-only", "fake-test-key"):
            self.assertNotIn(secret, body)
        request = json.loads(body)
        for private in ("initialHands", "dealtHands", "gameId", "rounds", "result", "seed"):
            self.assertNotIn(private, request)
        self.assertEqual(request["partner"], "u004")
        self.assertTrue(request["priorityReviews"])
        self.assertEqual([x["turn"] for x in request["focusTurns"]], [t["turn"] for t in self.local["focusTurns"]])
        evidence = next(x for x in request["focusTurns"] if x["turn"] == 10)
        self.assertEqual(evidence["scoreNet"], evidence["actual"])
        self.assertEqual(evidence["rollout"]["move"]["action"], "pass")
        self.assertIn("同批2组", evidence["pairedEvidence"])
        self.assertEqual(report["analysisProvider"], {"type": "llm", "provider": "deepseek",
                         "model": "returned-model", "reviewed": 35, "usage": {"total_tokens": 456}})
        self.assertEqual(report["summary"], answer["summary"])
        for t, base in zip(report["focusTurns"], self.local["focusTurns"], strict=True):
            self.assertEqual((t["ruleRating"], t["ruleAnalysis"]), (base["rating"], base["analysis"]))
            for key in ("actual", "shadow", "rollout"):
                self.assertEqual(t.get(key), base.get(key))
            if t["onlyPass"]:
                self.assertEqual(t["rating"], "unable")
            if t["turn"] == 10:
                self.assertEqual((t["ruleRating"], t["rating"]), ("bad", "good"))
        page = render_html(report)
        self.assertNotIn("先抢牌权。</script>", page)
        self.assertNotIn("fake-test-key", page)
        self.assertIn("returned-model", page)

    def test_hold_factual_errors_without_overriding_strategy_disagreements(self):
        report, answer = deepcopy(self.local), self.answer()
        turns = {t["turn"]: t for t in report["focusTurns"]}
        replies = {t["turn"]: t for t in answer["turns"]}
        replies[2].update(rating="bad", analysis="实战三带对消耗了K对。")
        replies[18].update(rating="bad", analysis="胜场98对88。")
        replies[10].update(rating="good", analysis="实战可以抢牌权。")
        apply_coaching(report, answer)
        self.assertEqual(compact_turn_for_llm(turns[2])["actualStructure"], "三张 K 带一对 2")
        self.assertEqual(turns[2]["rating"], turns[2]["ruleRating"])
        self.assertEqual(turns[2]["heldReview"]["analysis"], replies[2]["analysis"])
        self.assertIn("三张 K", turns[2]["heldReview"]["issues"][0])
        self.assertIn("胜场有误", turns[18]["heldReview"]["issues"][0])
        self.assertEqual(turns[10]["rating"], "good")
        self.assertNotIn("heldReview", turns[10])
        self.assertEqual(check_turn_facts(turns[2], "三张K带一对2，也能选择保留K对。", "2"), [])
        self.assertIsNone(trio_pair({"declaredType": "trio_pair", "cards": ["2H", "3H", "3D", "KD", "KS"]}, "2"))

    @patch("urllib.request.urlopen")
    def test_reuse_rechecks_saved_text_and_rejects_mismatched_evidence(self, send):
        report, answer = deepcopy(self.local), self.answer()
        apply_coaching(report, answer)
        report["analysisProvider"] = {"type": "llm", "model": "fixture", "provider": "deepseek", "reviewed": 35}
        report["focusTurns"][0]["analysis"] = "三带对消耗了K对。"
        with TemporaryDirectory() as root:
            path = write_html_report(report, Path(root) / "previous.html")
            new = analyze_replay(self.replay, "u002", samples=2, verify_samples=1, reuse_review=path)
            self.assertTrue(new["analysisProvider"]["reused"])
            self.assertNotIn("usage", new["analysisProvider"])
            self.assertIn("heldReview", new["focusTurns"][0])
            self.assertIn("verification", new["focusTurns"][0])
            self.assertNotIn("verification", compact_turn_for_llm(new["focusTurns"][0]))
            write_html_report(new, path)
            restored, _ = saved_coaching(self.local, path)
            self.assertEqual(restored["turns"][0]["analysis"], "三带对消耗了K对。")
            for key in ("focusPlayer", "levelRank"):
                with self.assertRaisesRegex(ValueError, key):
                    saved_coaching({**self.local, key: "different"}, path)
            for key in ("rollout", "actual", "snapshot", "shadow"):
                altered = deepcopy(self.local)
                altered["focusTurns"][0][key] = {"wrong": 1}
                with self.assertRaisesRegex(ValueError, "不一致"):
                    saved_coaching(altered, path)
            with self.assertRaises(ValueError):
                analyze_replay(self.replay, "u002", reuse_review=path, use_llm=True)
        send.assert_not_called()

    def test_reuse_after_model_changes_rating_and_displayed_alternative(self):
        report, answer = deepcopy(self.local), self.answer()
        row = next(t for t in report["focusTurns"] if t["turn"] == 30)
        next(t for t in answer["turns"] if t["turn"] == 30)["rating"] = "bad"
        initial = deepcopy(row["suggested"])
        apply_coaching(report, answer)
        post_check_report(report)
        self.assertNotEqual(row["suggested"], initial)
        self.assertEqual(row["ruleSuggested"], initial)
        report["analysisProvider"] = {"type": "llm", "model": "fixture", "provider": "deepseek"}
        with TemporaryDirectory() as root:
            path = write_html_report(report, Path(root) / "replay.html")
            restored, _ = saved_coaching(self.local, path)
        self.assertEqual(next(t for t in restored["turns"] if t["turn"] == 30)["rating"], "bad")

    def test_practice_uses_both_batches_and_only_eligible_turns(self):
        def sample(n):
            return {"samples": 100, "actual": {"wins": 50}, "alternative": {"wins": 50 + n}, "metric": "wins"}

        def turn(number, a, b, rating="bad"):
            return {"turn": number, "rating": rating, "rollout": sample(a), "verification": sample(b)}

        turns = [turn(1, 30, 2), turn(2, 12, 12), turn(3, 28, 8), turn(4, -12, -15, "good"),
                 turn(5, -8, -11), turn(6, 8, -5), turn(7, 30, 20), turn(8, 20, 20), turn(9, 25, 25)]
        turns[6]["heldReview"] = {"issues": ["conflict"]}
        turns[7]["verification"]["metric"] = "netLevels"
        turns[8]["verification"]["samples"] = 10
        self.assertEqual([p["turn"] for p in practice_picks(turns)], [2, 4, 5, 6])
        self.assertEqual(practice_picks(self.local["focusTurns"]), [])

    def test_invalid_answer_cannot_partially_modify_local_data(self):
        for problem in ("missing", "duplicate", "foreign", "empty", "wildcard", "rating", "summary"):
            with self.subTest(problem=problem):
                report, answer = deepcopy(self.local), self.answer()
                last = answer["turns"][-1]
                if problem == "missing":
                    answer["turns"].pop()
                elif problem == "duplicate":
                    answer["turns"].append(last)
                elif problem == "foreign":
                    last["turn"] = 1
                elif problem == "empty":
                    last["analysis"] = "  "
                elif problem == "wildcard":
                    last["analysis"] = "保留3H红桃级牌。"
                elif problem == "rating":
                    last["rating"] = "unable"
                else:
                    answer["summary"] = ""
                with self.assertRaises(RuntimeError):
                    apply_coaching(report, answer)
                self.assertEqual(report, self.local)

    @patch("urllib.request.urlopen", side_effect=TimeoutError("timeout"))
    def test_timeout_leaves_local_report_untouched(self, send):
        report = deepcopy(self.local)
        with patch("rice_poker.guandan_replay_agent.load_llm_config", return_value=self.config):
            with self.assertRaises(TimeoutError):
                llm_refine_report(report)
        send.assert_called_once()
        self.assertEqual(report, self.local)

    @patch("urllib.request.urlopen")
    def test_truncated_response_not_reported_as_success(self, send):
        send.return_value.__enter__.return_value.read.return_value = b'{"choices":[{"finish_reason":"length"}]}'
        with patch("rice_poker.guandan_replay_agent.load_llm_config", return_value=self.config):
            with self.assertRaisesRegex(RuntimeError, "截断"):
                llm_refine_report(deepcopy(self.local))

    @patch("urllib.request.urlopen")
    def test_local_only_and_invalid_model_move_both_skip_network(self, send):
        self.assertEqual(analyze_replay(self.replay, "u002")["analysisProvider"], {"type": "rule"})
        replay = deepcopy(self.replay)
        replay["shadow"]["10"] = {"action": "play", "cards": ["3H"], "declaredType": "single"}
        with self.assertRaisesRegex(ValueError, "ScoreNet"):
            analyze_replay(replay, "u002", use_llm=True)
        send.assert_not_called()
