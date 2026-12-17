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
from rice_poker.guandan_review_evidence import (
    after_play, check_turn_facts, comparison_facts, practice_picks, review_options, saved_coaching, teaching_point, trio_pair,
)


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

    def detailed_answer(self):
        answer = self.answer()
        for reply in answer["turns"]:
            reply.update(option=1, contrast="过牌可以保存炸弹，但让对手保留暂时的领先。",
                         lesson="接牌前先比较余牌能否连走。", highlight=reply["turn"] == 10)
        return answer

    @patch("urllib.request.urlopen")
    def test_evidence_precedes_request_and_response_cannot_rewrite_it(self, send):
        answer = self.detailed_answer()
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
        self.assertNotIn("EmotionalExpression", request["skillMarkdown"])
        self.assertNotIn("strategyGuide", request)
        self.assertIn("单座逐手教练指南", request["skillMarkdown"])
        self.assertTrue(request["priorityReviews"])
        self.assertEqual([x["turn"] for x in request["focusTurns"]], [t["turn"] for t in self.local["focusTurns"]])
        evidence = next(x for x in request["focusTurns"] if x["turn"] == 10)
        self.assertEqual(evidence["scoreNet"], evidence["actual"])
        self.assertEqual(evidence["rollout"]["move"]["action"], "pass")
        self.assertIn("同批2组", evidence["pairedEvidence"])
        self.assertEqual(evidence["options"][0]["move"], evidence["rollout"]["move"])
        self.assertTrue(evidence["options"][0]["sampled"])
        self.assertEqual(evidence["afterActual"]["count"], len(evidence["hand"]) - 4)
        self.assertEqual(evidence["options"][0]["after"]["count"], len(evidence["hand"]))
        self.assertEqual(report["analysisProvider"], {"type": "llm", "provider": "deepseek",
                         "model": "returned-model", "reviewed": 35, "reviewVersion": 2, "usage": {"total_tokens": 456}})
        self.assertEqual(report["summary"], answer["summary"])
        for t, base in zip(report["focusTurns"], self.local["focusTurns"], strict=True):
            self.assertEqual((t["ruleRating"], t["ruleAnalysis"]), (base["rating"], base["analysis"]))
            for key in ("actual", "shadow", "rollout"):
                self.assertEqual(t.get(key), base.get(key))
            if t["onlyPass"]:
                self.assertEqual(t["rating"], "unable")
                self.assertNotIn("coaching", t)
            if t["turn"] == 10:
                self.assertEqual((t["ruleRating"], t["rating"]), ("bad", "good"))
                self.assertTrue(t["coaching"]["highlight"])
                self.assertEqual(t["coaching"]["move"], t["rollout"]["move"])
        page = render_html(report)
        self.assertNotIn("先抢牌权。</script>", page)
        self.assertNotIn("fake-test-key", page)
        self.assertIn("returned-model", page)

    def test_after_play_counts_wilds_duplicate_cards_and_one_turn_finish(self):
        left = after_play(["KH", "KH", "2H", "5D"], {"cards": ["KH", "5D"]}, "2")
        self.assertEqual(left, {"count": 2, "ranks": {"K": 1}, "wild": 1, "oneLead": ["对子"]})
        self.assertEqual(after_play(["3S"], {"cards": ["3S"]}, "2")["oneLead"], [])
        turn = next(t for t in self.local["focusTurns"] if t["turn"] == 18)
        options = review_options(turn)
        self.assertEqual(options[0], turn["rollout"]["move"])
        facts = comparison_facts(turn, options[0], "2")
        self.assertIn("单张大小：级牌2 高于 Q", facts)
        self.assertIn("原有 2 张Q，实战留 2 张，对照留 1 张", facts)
        self.assertEqual(len(options), len({tuple(p["cards"]) for p in options}))

    def test_local_lesson_identifies_pair_split_and_single_card_danger(self):
        rows = {t["turn"]: t for t in self.local["focusTurns"]}
        def clue(number, move):
            return teaching_point(rows[number], move, "2", self.local["partner"])

        self.assertIn("保住一对 5", clue(90, {"cards": ["5H"]}))
        self.assertIn("只剩一张", clue(102, {"cards": ["3H", "3D"], "declaredType": "pair"}))
        self.assertEqual(clue(102, {"cards": ["8S"], "declaredType": "single"}), "")
        self.assertIn("搭档", clue(94, {"cards": ["KC"]}))

    def test_structured_reply_requires_distinct_option_and_complete_reasons(self):
        for field, value in (("option", True), ("option", 0), ("option", 99), ("lesson", " "),
                             ("contrast", None), ("lesson", "x" * 201), ("highlight", "false")):
            with self.subTest(field=field, value=value):
                report, answer = deepcopy(self.local), self.detailed_answer()
                answer["turns"][-1][field] = value
                with self.assertRaises(RuntimeError):
                    apply_coaching(report, answer, structured=True)
                self.assertEqual(report, self.local)

    def test_conflicting_opinions_and_wrong_facts_are_separate(self):
        report, answer = deepcopy(self.local), self.detailed_answer()
        replies = {r["turn"]: r for r in answer["turns"]}
        replies[2].update(option=2, contrast="这个动作模拟胜率更高。")
        replies[18].update(rating="good", highlight=True, analysis="2D不如QH，QH点数更高。")
        replies[74].update(rating="good", analysis="对手没有更大单张，7是安全牌。")
        replies[102].update(rating="bad", analysis="你打9拆散了对9。")
        replies[90].update(rating="good", highlight=True, contrast="改打单张5会拆对。")
        replies[98].update(rating="bad", highlight=True)
        apply_coaching(report, answer, structured=True)
        rows = {t["turn"]: t for t in report["focusTurns"]}
        for number in (2, 18, 74, 102):
            row = rows[number]
            self.assertIn("coaching", row["heldReview"])
            self.assertNotIn("coaching", row)
            self.assertEqual(row["rating"], row["ruleRating"])
        self.assertTrue(rows[90]["coaching"]["highlight"])
        self.assertFalse(rows[98]["coaching"]["highlight"])

    @patch("urllib.request.urlopen")
    def test_saved_coaching_rebuilds_selected_move_and_facts_from_local_evidence(self, send):
        report, answer = deepcopy(self.local), self.detailed_answer()
        row = report["focusTurns"][0]
        choices = review_options(row)
        reply = next(t for t in answer["turns"] if t["turn"] == row["turn"])
        reply.update(rating="bad", option=2, move={"cards": ["fake"]}, contrast="另一手可省下级牌。")
        apply_coaching(report, answer, structured=True)
        post_check_report(report)
        self.assertEqual(row["suggested"], choices[1])
        self.assertEqual(row["snapshot"]["suggestedPlay"], choices[1])
        self.assertNotEqual(row["suggested"], row["rollout"]["move"])
        self.assertEqual(row["rollout"], self.local["focusTurns"][0]["rollout"])
        report["analysisProvider"] = {"type": "llm", "model": "fixture", "provider": "deepseek", "reviewVersion": 2}
        row["coaching"]["facts"] = ["fake"]
        with TemporaryDirectory() as root:
            path = write_html_report(report, Path(root) / "new.html")
            reused = analyze_replay(self.replay, "u002", samples=2, reuse_review=path)
            note = reused["focusTurns"][0]["coaching"]
            self.assertEqual(note["move"], choices[1])
            self.assertEqual(note["contrast"], reply["contrast"])
            self.assertNotIn("fake", note["facts"])
            self.assertEqual(reused["analysisProvider"]["reviewVersion"], 2)
            row["coaching"]["move"] = {"cards": ["fake"]}
            write_html_report(report, path)
            with self.assertRaisesRegex(ValueError, "对照动作"):
                saved_coaching(self.local, path)
        send.assert_not_called()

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
        turns[1]["coaching"] = {"move": {"action": "pass", "cards": []}}
        turns[1]["rollout"]["move"] = {"action": "play", "cards": ["KC"], "declaredType": "single"}
        self.assertNotIn(2, [p["turn"] for p in practice_picks(turns)])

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
