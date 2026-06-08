import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker.guandan_agent import LLMConfig
from rice_poker.guandan_referee import deal, point_value
from rice_poker.guandan_replay_agent import (
    analyze_replay,
    asset_base_for_output,
    extract_game,
    llm_refine_report,
    post_check_report,
    replay_candidate_score,
    repair_legacy_invalid_pass_rounds,
    write_html_report,
)
from rice_poker.guandan_simulator import fast_legal_plays


def single_value(card: str) -> int:
    return point_value(card if card in {"SJ", "BJ"} else card[:-1], "2")


def sample_unable_replay():
    players = ["u001", "u002", "u003", "u004"]
    hands = None
    for seed in range(1000):
        candidate = deal(players, seed=f"replay-agent-{seed}", starter="u001")
        legal = fast_legal_plays(candidate["u002"], {"player": "u001", "cards": ["BJ"], "declaredType": "single"}, "2")
        if "BJ" in candidate["u001"] and not legal:
            hands = candidate
            break
    if hands is None:
        raise AssertionError("test setup could not find BJ in u001 hand")
    return {
        "gameId": "replay_agent_unit",
        "game": "guandan",
        "mode": "unit",
        "levelRank": "2",
        "players": [
            {"uid": "u001", "seat": "E", "teamId": "A"},
            {"uid": "u002", "seat": "S", "teamId": "B"},
            {"uid": "u003", "seat": "W", "teamId": "A"},
            {"uid": "u004", "seat": "N", "teamId": "B"},
        ],
        "starter": "u001",
        "initialHands": hands,
        "rounds": [
            {"turn": 1, "player": "u001", "action": "play", "cards": ["BJ"], "declaredType": "single", "remainCount": 26},
            {"turn": 2, "player": "u002", "action": "pass", "cards": [], "remainCount": 27},
        ],
    }


class GuandanReplayAgentTest(unittest.TestCase):
    def test_analyze_replay_counts_unable_pass(self):
        report = analyze_replay(sample_unable_replay(), "u002")

        self.assertEqual(report["focusPlayer"], "u002")
        self.assertEqual(report["stats"]["total"], 1)
        self.assertEqual(report["stats"]["unable"], 1)
        self.assertEqual(report["turns"][0]["rating"], "unable")
        self.assertLessEqual(len(report["turns"][0]["analysis"]), 200)
        self.assertEqual(len(report["focusTurns"]), 1)
        self.assertIn("hand", report["focusTurns"][0]["snapshot"])
        self.assertIn("recorder", report["focusTurns"][0]["snapshot"])
        self.assertTrue(all(item["player"] == "u002" for item in report["turns"]))

    def test_extract_game_accepts_nested_hand(self):
        game = sample_unable_replay()
        self.assertEqual(extract_game({"game": game})["gameId"], "replay_agent_unit")

    def test_analyze_replay_repairs_legacy_invalid_passes_after_borrow_wind(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="legacy-pass-repair", starter="u001")
        u001_cards = sorted(hands["u001"], key=single_value)
        rounds = []
        turn = 1
        for index, card in enumerate(u001_cards, start=1):
            rounds.append({"turn": turn, "player": "u001", "action": "play", "cards": [card], "declaredType": "single", "remainCount": 27 - index})
            turn += 1
            if index < len(u001_cards):
                for uid in ["u002", "u003", "u004"]:
                    rounds.append({"turn": turn, "player": uid, "action": "pass", "cards": [], "remainCount": 27})
                    turn += 1

        for uid in ["u002", "u003", "u004"]:
            rounds.append({"turn": turn, "player": uid, "action": "pass", "cards": [], "remainCount": 27})
            turn += 1
        rounds.append({"turn": turn, "player": "u003", "action": "play", "cards": [hands["u003"][0]], "declaredType": "single", "remainCount": 26})
        game = {
            "gameId": "legacy_invalid_passes",
            "game": "guandan",
            "mode": "unit",
            "levelRank": "2",
            "players": [
                {"uid": "u001", "seat": "E", "teamId": "A"},
                {"uid": "u002", "seat": "S", "teamId": "B"},
                {"uid": "u003", "seat": "W", "teamId": "A"},
                {"uid": "u004", "seat": "N", "teamId": "B"},
            ],
            "starter": "u001",
            "initialHands": hands,
            "rounds": rounds,
        }

        repaired, validation, skipped = repair_legacy_invalid_pass_rounds(game)
        report = analyze_replay(game, "u003")

        self.assertTrue(validation["ok"], validation["errors"])
        self.assertEqual(len(skipped), 3)
        self.assertEqual(len(repaired["rounds"]), len(game["rounds"]) - 3)
        self.assertEqual(report["legacyRepair"]["skippedCount"], 3)
        self.assertEqual(report["focusTurns"][-1]["turn"], turn)

    def test_analyze_replay_best_effort_for_legacy_borrow_wind_turn_order(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="legacy-borrow-wind-order", starter="u001")
        u001_cards = sorted(hands["u001"], key=single_value)
        rounds = []
        turn = 1
        for index, card in enumerate(u001_cards, start=1):
            rounds.append({"turn": turn, "player": "u001", "action": "play", "cards": [card], "declaredType": "single", "remainCount": 27 - index})
            turn += 1
            if index < len(u001_cards):
                for uid in ["u002", "u003", "u004"]:
                    rounds.append({"turn": turn, "player": uid, "action": "pass", "cards": [], "remainCount": 27})
                    turn += 1

        rounds.append({"turn": turn, "player": "u002", "action": "pass", "cards": [], "remainCount": 27})
        turn += 1
        rounds.append({"turn": turn, "player": "u002", "action": "play", "cards": [hands["u002"][0]], "declaredType": "single", "remainCount": 26})
        game = {
            "gameId": "legacy_borrow_wind_order",
            "game": "guandan",
            "mode": "unit",
            "levelRank": "2",
            "players": [
                {"uid": "u001", "seat": "E", "teamId": "A"},
                {"uid": "u002", "seat": "S", "teamId": "B"},
                {"uid": "u003", "seat": "W", "teamId": "A"},
                {"uid": "u004", "seat": "N", "teamId": "B"},
            ],
            "starter": "u001",
            "initialHands": hands,
            "rounds": rounds,
        }

        report = analyze_replay(game, "u002")

        self.assertTrue(report["legacyRepair"]["bestEffort"])
        self.assertEqual(report["legacyRepair"]["skippedCount"], 1)
        self.assertEqual(report["legacyRepair"]["ignoredTurnOrderErrors"][0]["turn"], turn)
        self.assertEqual(report["focusTurns"][-1]["turn"], turn)

    def test_write_html_report_injects_json_into_template_script(self):
        report = analyze_replay(sample_unable_replay(), "u001")
        with TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "report.html"
            write_html_report(report, output)
            html = output.read_text(encoding="utf-8")

        self.assertIn('<script id="analysis-data" type="application/json">', html)
        self.assertIn('id="focusTurnSelect"', html)
        self.assertIn('id="prevFocusTurn"', html)
        self.assertIn('id="recorderGrid"', html)
        self.assertIn('class="card-img"', html)
        self.assertIn('"assetBase"', html)
        self.assertIn('"focusPlayer": "u001"', html)
        self.assertIn('"focusTurns"', html)
        self.assertIn('"qualityCheck"', html)
        self.assertIn("自己的出手列表", html)
        self.assertIn("renderRows();", html)

    def test_llm_refine_report_payload_includes_skill_markdown(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self):
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "summary": "ok",
                                            "turns": [
                                                {
                                                    "turn": 2,
                                                    "rating": "unable",
                                                    "analysis": "ok",
                                                }
                                            ],
                                        }
                                    )
                                }
                            }
                        ]
                    }
                ).encode("utf-8")

        captured = {}

        def fake_urlopen(request, timeout):
            captured["body"] = request.data
            return FakeResponse()

        config = LLMConfig(
            model_id="test-model",
            api_key="test-key",
            endpoint_url="https://example.test/v1/chat/completions",
        )
        report = analyze_replay(sample_unable_replay(), "u002")

        with patch("rice_poker.guandan_replay_agent.load_llm_config", return_value=config):
            with patch("rice_poker.guandan_replay_agent.urllib.request.urlopen", fake_urlopen):
                refined = llm_refine_report(report, env_path=None)

        payload = json.loads(captured["body"].decode("utf-8"))
        compact = json.loads(payload["messages"][1]["content"])
        self.assertEqual(refined["analysisProvider"]["type"], "llm")
        self.assertIn("skillMarkdown", compact)
        self.assertIn("name: guandan", compact["skillMarkdown"])
        self.assertIn("list_legal_plays.py", compact["skillMarkdown"])

    def test_asset_base_points_from_output_to_card_assets(self):
        base = asset_base_for_output(Path("out") / "report.html")
        self.assertEqual(base, "../assets/poker_cards")

    def test_post_check_replaces_bad_same_suggestion_with_distinct_alternative(self):
        actual = {"action": "play", "cards": ["3H"], "declaredType": "single"}
        alternative = {"action": "play", "cards": ["4H"], "type": "single"}
        report = {
            "focusPlayer": "u001",
            "turns": [
                {
                    "turn": 1,
                    "player": "u001",
                    "action": "play",
                    "cards": ["3H"],
                    "declaredType": "single",
                    "actual": actual,
                    "suggested": {"action": "play", "cards": ["3H"], "type": "single"},
                    "alternatives": [{"play": alternative}],
                    "rating": "bad",
                    "analysis": "same suggestion",
                    "onlyPass": False,
                    "snapshot": {"suggestedPlay": {"action": "play", "cards": ["3H"], "type": "single"}},
                }
            ],
        }

        checked = post_check_report(report)

        self.assertEqual(checked["turns"][0]["rating"], "bad")
        self.assertEqual(checked["turns"][0]["suggested"]["cards"], ["4H"])
        self.assertEqual(checked["turns"][0]["snapshot"]["suggestedPlay"]["cards"], ["4H"])
        self.assertFalse(checked["qualityCheck"]["ok"])

    def test_post_check_does_not_allow_bad_without_distinct_suggestion(self):
        report = {
            "focusPlayer": "u001",
            "turns": [
                {
                    "turn": 1,
                    "player": "u001",
                    "action": "play",
                    "cards": ["3H"],
                    "actual": {"action": "play", "cards": ["3H"], "declaredType": "single"},
                    "suggested": {"action": "play", "cards": ["3H"], "type": "single"},
                    "alternatives": [],
                    "rating": "bad",
                    "analysis": "same suggestion",
                    "onlyPass": False,
                }
            ],
        }

        checked = post_check_report(report)

        self.assertEqual(checked["turns"][0]["rating"], "good")
        self.assertIn("自检修正", checked["turns"][0]["analysis"])
        self.assertEqual(checked["stats"]["good"], 1)

    def test_replay_score_counts_red_heart_level_as_max_face_resource(self):
        normal = {"score": 100.0, "play": {"action": "play", "cards": ["3H"]}}
        heart_level = {"score": 100.0, "play": {"action": "play", "cards": ["2H"]}}

        normal_score = replay_candidate_score(normal, "2", hand_size=5)
        heart_level_score = replay_candidate_score(heart_level, "2", hand_size=5)

        self.assertLess(heart_level_score, normal_score)
        self.assertEqual(heart_level_score, 100.0 - point_value("BJ", "2") * 3.0)


if __name__ == "__main__":
    unittest.main()
