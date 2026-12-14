import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from rice_poker.guandan_human import HUMAN, HumanMatch
from rice_poker.guandan_referee import GuandanRuleError, validate_game
from rice_poker.guandan_replay_agent import analyze_replay
from rice_poker.guandan_scorenet import LIMIT, MODEL, SHA256, ScoreNet, _features
from rice_poker.guandan_visualizer import load_replays, player_positions

SEED = "rice-human-test"
ROOT = Path(__file__).resolve().parents[1]
HAS_MODEL = importlib.util.find_spec("onnxruntime") and importlib.util.find_spec("numpy")


def play_hint(match):
    play = match.hint()
    if play["action"] == "pass":
        match.pass_turn()
    else:
        match.play(play["cards"], play["analysis"]["kind"])


class HumanMatchTests(unittest.TestCase):
    def test_human_waits_for_confirmation(self):
        match = HumanMatch(SEED)
        self.assertEqual(player_positions(match.game)[HUMAN], "bottom")
        self.assertEqual(player_positions(match.game)["u003"], "top")
        self.assertEqual(match.game["players"][0]["teamId"], match.game["players"][2]["teamId"])
        before = match.referee.snapshot()
        match.hint()
        for bad in (match.pass_turn, match.ai_turn, match.next_hand, lambda: match.play([]),
                    lambda: match.play(["3H", "4S"]), lambda: match.play(["BJ", "BJ"]),
                    lambda: match.play(["3H"], "pair"), lambda: match.save(ROOT)):
            with self.assertRaises(GuandanRuleError):
                bad()
            self.assertEqual(match.referee.snapshot(), before)
        self.assertFalse(match.game["rounds"])
        self.assertEqual(match.legal_types(["4S", "4S"]), ["pair"])
        match.play(["4S", "4S"])
        self.assertEqual(match.hand.count("4S"), 0)
        self.assertEqual(len(match.hand), 25)
        self.assertFalse(match.human_turn)
        with self.assertRaises(GuandanRuleError):
            match.play(["3H"])

    def test_ambiguous_wildcard_selection_requires_declaration(self):
        cards = ["2H", "3S", "4S", "5S", "6S"]
        match = HumanMatch(SEED)
        self.assertCountEqual(match.legal_types(cards), ["straight", "straight_flush"])
        with self.assertRaises(GuandanRuleError):
            match.play(cards)
        match.play(cards, "straight_flush")
        self.assertEqual(match.state["currentTrick"]["declaredType"], "straight_flush")

    def test_ai_only_gets_its_hand_and_public_state(self):
        match = HumanMatch(SEED)
        match.play(["3H"])
        scene = match.scene
        self.assertEqual(scene["agentUid"], "u002")
        self.assertEqual(Counter(scene["hand"]), match.referee.remaining["u002"])
        self.assertEqual(scene["playedCards"], {"3H": 1})
        self.assertEqual(set(scene), {
            "game", "mode", "handNo", "turn", "agentUid", "levelRank", "levels", "hand",
            "previousPlay", "players", "remainingCounts", "cardCounter", "legalCandidates",
            "tribute", "finishOrder", "playedCards", "passed", "tableAnalysis",
        })
        for player in scene["players"]:
            self.assertEqual(set(player), {"uid", "seat", "teamId"})
        for index in (True, -1, len(scene["legalCandidates"]), 1.5):
            with self.assertRaises(GuandanRuleError):
                match.ai_turn(index)
        self.assertEqual(len(match.game["rounds"]), 1)
        for _ in range(3):
            match.ai_turn(match.options[()][0])
        self.assertTrue(match.human_turn)
        self.assertFalse(match.may_pass)
        self.assertFalse(match.scene["passed"])

    def test_rules_only_match_with_saved_hands(self):
        match = HumanMatch(SEED)
        sources = Counter()
        with TemporaryDirectory() as directory:
            for _ in range(80):
                while not match.result:
                    if match.human_turn:
                        play_hint(match)
                    else:
                        match.ai_turn()
                    self.assertLess(len(match.game["rounds"]), 1000)
                path = match.save(Path(directory))
                data = json.loads(path.read_text("utf-8"))
                sources.update(row["decisionSource"] for row in data["game"]["rounds"])
                self.assertEqual(validate_game(data)["result"], match.result)
                self.assertEqual(analyze_replay(data, HUMAN)["focusPlayer"], HUMAN)
                if match.result.get("matchWinnerTeam"):
                    break
                previous = match.result
                match.next_hand()
                self.assertEqual(match.game["levels"], previous["nextLevels"])
                self.assertEqual(match.game["tribute"]["previousFinishOrder"], previous["finishOrder"])
                self.assertEqual(match.game["starter"], match.game["tribute"]["starter"])
            self.assertEqual(set(sources), {"rule", "human", "forced"})
            self.assertTrue(match.result.get("matchWinnerTeam"))
            self.assertEqual(len(load_replays(directory)), match.hand_no)
            with self.assertRaises(GuandanRuleError):
                match.next_hand()


class ScoreNetTests(unittest.TestCase):
    def test_pinned_model_and_bad_digest(self):
        self.assertEqual(hashlib.sha256(MODEL.read_bytes()).hexdigest(), SHA256)
        self.assertIn("shef-wang", (MODEL.parent / "LICENSE").read_text("utf-8"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ScoreNet(MODEL.parent / "meta.json")

    def test_codec_and_legal_mapping(self):
        match = HumanMatch(SEED)
        self.assertGreater(len(match.scene["legalCandidates"]), LIMIT)
        state, actions, indices = _features(match.scene)
        self.assertEqual(len(state), 85)
        self.assertEqual(state[12], 2 / 8)  # 2 is the level rank, remapped to the A slot.
        self.assertEqual(state[20], 1 / 4)
        self.assertTrue(all(len(row) == 65 for row in actions))
        self.assertEqual(len(set(indices)), len(actions))
        self.assertLessEqual(len(indices), LIMIT)
        match.play(["3H"])
        _, actions, indices = _features(match.scene)
        self.assertIn(match.options[()][0], indices)
        self.assertEqual(sum(r[0] for r in actions), 1)
        for features, index in zip(actions, indices):
            move = match.scene["legalCandidates"][index]
            self.assertEqual(features[12], len(move["cards"]) / 8)

    @unittest.skipUnless(HAS_MODEL, "install the ONNX Runtime dependencies for live inference")
    def test_real_onnx_worker_scores_leads_and_responses(self):
        match = HumanMatch(SEED)
        scenes = [match.scene]
        match.play(["3H"])
        scenes.append(match.scene)
        requests = "".join(json.dumps({"id": i, "scene": scene}) + "\n" for i, scene in enumerate(scenes))
        process = subprocess.run([sys.executable, "-B", "-m", "rice_poker.guandan_scorenet"],
                                 input=requests, capture_output=True, text=True, cwd=ROOT, timeout=30)
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [0, 1])
        for reply, scene in zip(replies, scenes):
            self.assertIn(reply["index"], _features(scene)[2])
        match.ai_turn(replies[1]["index"])
        self.assertEqual(match.game["rounds"][-1]["decisionSource"], "scorenet")


@unittest.skipUnless(importlib.util.find_spec("PyQt5"), "PyQt5 needed for offscreen table tests")
class HumanWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtCore import QPoint, Qt
        from PyQt5.QtTest import QTest
        from rice_poker.guandan_visualizer import import_qt
        from rice_poker.guandan_play import build_human_window_class
        qt = import_qt()
        cls.app = qt["QApplication"].instance() or qt["QApplication"](["test"])
        cls.window = build_human_window_class(qt)
        cls.QTest, cls.Qt, cls.QPoint = QTest, Qt, QPoint

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.w = self.window(seed=SEED, output=folder.name, delay_ms=1)
        self.addCleanup(self.w.close)
        self.w.show()
        self.app.processEvents()

    def click(self, button):
        self.assertTrue(button.isEnabled())
        self.QTest.mouseClick(button, self.Qt.LeftButton)

    def test_card_clicks_and_keyboard(self):
        w = self.w
        w.engine.setCurrentIndex(1)
        self.assertFalse(w.pass_button.isEnabled())
        for i in (4, 5):
            pos = w.felt.card_rects()[i].topLeft().toPoint() + self.QPoint(8, 18)
            self.QTest.mouseClick(w.felt, self.Qt.LeftButton, pos=pos)
        self.assertEqual(w.felt.selected_cards(), ["4S", "4S"])
        self.QTest.keyClick(w, self.Qt.Key_Escape)
        self.assertFalse(w.play_button.isEnabled())
        w.felt.select_cards(["2H", "3S", "4S", "5S", "6S"])
        self.assertTrue(w.kind.isVisible())
        w.kind.setCurrentIndex(w.kind.findData("straight_flush"))
        self.QTest.keyClick(w, self.Qt.Key_Return)
        self.assertEqual(w.match.game["rounds"][0]["declaredType"], "straight_flush")
        self.assertFalse(w.hint_button.isEnabled())

    def test_broken_worker_falls_back_without_replaying_turn(self):
        w = self.w
        self.click(w.hint_button)
        self.click(w.play_button)
        w.timer.stop()
        w._advance_ai()
        self.assertIsNotNone(w.pending)
        w.process.kill()
        for _ in range(500):
            if w.failed:
                break
            self.QTest.qWait(5)
        self.assertTrue(w.failed)
        self.assertTrue(w.notice.isVisible())
        self.assertEqual(w.engine.currentData(), "rule")
        self.assertEqual(w.match.game["rounds"][1]["decisionSource"], "rule")
        self.assertTrue(validate_game(w.match.game)["ok"])

    @unittest.skipUnless(HAS_MODEL, "ONNX Runtime needed for a real match")
    def test_play_to_result_and_open_next_hand(self):
        w = self.w
        for _ in range(4000):
            if w.match.result:
                break
            if w.match.human_turn:
                self.click(w.hint_button)
                self.click(w.play_button if w.play_button.isEnabled() else w.pass_button)
            self.QTest.qWait(5)
        self.assertTrue(w.match.result)
        self.assertFalse(w.failed)
        sources = Counter(row["decisionSource"] for row in w.match.game["rounds"])
        self.assertGreater(sources["scorenet"], 0)
        self.assertNotIn("rule", sources)
        self.assertEqual(load_replays(w.saved)[0].game["result"], w.match.game["result"])
        self.click(w.review)
        self.addCleanup(w.viewer.close)
        self.assertEqual(len(w.viewer.replays), 1)
        self.click(w.next_button)
        self.assertEqual(w.match.hand_no, 2)
        self.assertTrue(w.match.game["tribute"]["enabled"])
