import base64
import json
import re
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker.guandan_history import events, generate
from rice_poker.guandan_human import HUMAN, HumanMatch


def finished(seed):
    match = HumanMatch(seed)
    while not match.result:
        if match.human_turn:
            play = match.hint()
            if play["action"] == "play":
                match.play(play["cards"], play["analysis"]["kind"])
            else:
                match.pass_turn()
        else:
            match.ai_turn()
    return match.game


class HistoryTests(unittest.TestCase):
    def test_standalone_history_with_and_without_court_cards(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "history"
            for demo in (False, True):
                with self.subTest(demo=demo):
                    result = generate(root, dest, demo=demo)
                    page = (dest / "index.html").read_text(encoding="utf-8")
                    payload = page.split('type="application/json">', 1)[1].split("</script>", 1)[0]
                    self.assertEqual(result, {"hands": [], "excluded": {}, "demo": demo})
                    self.assertEqual(json.loads(payload), result)
                    images = re.findall(r'<img [^>]*src="([^"]*)"', page)
                    self.assertEqual(len(images), 3)
                    for src in images:
                        self.assertTrue(src.startswith("data:image/jpeg;base64,"))
                        content = base64.b64decode(src.split(",", 1)[1], validate=True)
                        self.assertTrue(content.startswith(b"\xff\xd8"))
                    self.assertNotIn(folder, page)
            with patch("rice_poker.guandan_history.PROJECT_ROOT", root):
                self.assertEqual(generate(root, dest)["hands"], [])
                page = (dest / "index.html").read_text(encoding="utf-8")
                self.assertNotIn("__CARD_", page)
                self.assertNotIn("data:image/jpeg", page)

    def test_opportunities_ignore_forced_pass_and_forced_finish(self):
        def turn(n, *, count=2, partner=False, missed=False, action="play", left=3):
            return {"legalCount": count, "turn": n, "partnerAhead": partner,
                    "skippedFinish": missed, "action": action, "cards": ["3H"] if action == "play" else [],
                    "rating": "good", "snapshot": {"hand": ["3H"] * left, "previousPlay": {"player": "u002"}}}
        results = events([turn(1, count=1, action="pass"), turn(2, action="pass", missed=True),
                          turn(3, partner=True), turn(4, count=1, left=1), turn(5, partner=True, left=1)])
        self.assertEqual(results["pass"], {"chances": 3, "turns": [2]})
        self.assertEqual(results["partner"], {"chances": 2, "turns": [3, 5]})
        self.assertEqual(results["finish"], {"chances": 2, "turns": [2]})
        self.assertEqual(events([])["pass"], {"chances": 0, "turns": []})

    @patch("urllib.request.urlopen")
    def test_finished_human_games_only_dedup_and_local_links(self, network):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "history"
            self.assertEqual(generate(root, dest)["hands"], [])
            first, second = finished("history-one"), finished("history-two")
            self.assertEqual(first["gameId"], second["gameId"])
            duplicate = deepcopy(first)
            duplicate["gameId"] = "different-id"
            for cards in duplicate["initialHands"].values():
                cards.reverse()
            unfinished = deepcopy(first)
            unfinished.pop("result")
            unfinished["rounds"] = unfinished["rounds"][:1]
            bot = deepcopy(first)
            bot["rounds"][0]["decisionSource"] = "random"
            games = [first, second, duplicate, {**first, "mode": "classic"}, unfinished, bot]
            for i, game in enumerate(games):
                directory = root / f"20261217_12000{i}_000000"
                directory.mkdir()
                (directory / "hand_001.json").write_text(json.dumps({"game": game}), encoding="utf-8")
            (root / "hand_999.json").write_text("{")
            result = generate(root, dest, demo=True)
            self.assertEqual(result["excluded"], {"duplicate": 1, "invalid": 1, "other": 2, "unfinished": 1})
            self.assertEqual(len(result["hands"]), 2)
            self.assertTrue(result["demo"])
            self.assertEqual(result, generate(root, dest, demo=True))
            page = (dest / "index.html").read_text(encoding="utf-8")
            self.assertNotIn(folder, page)
            for row in result["hands"]:
                detail = (dest / row["file"]).read_text(encoding="utf-8")
                self.assertIn('"focusPlayer": "' + HUMAN + '"', detail)
                self.assertNotIn("initialHands", detail)
                self.assertEqual(row["events"]["flag"]["chances"], row["choices"])
                for item in row["events"].values():
                    for turn in item["turns"]:
                        self.assertIn(f'"turn": {turn},', detail)
            network.assert_not_called()
