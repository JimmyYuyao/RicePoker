import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from rice_poker.guandan_referee import deal
from rice_poker.guandan_agent import GuandanAgent
from rice_poker.guandan_llm_match import (
    build_agents,
    build_tribute,
    card_recorder_for_player,
    current_trick_from_referee_state,
    guarded_decide,
    hand_filename,
    iter_four_agent_hand_events,
    simulate_four_agent_match,
)
from rice_poker.guandan_simulator import fast_legal_plays, simulate_hand


class GuandanSimulatorTest(unittest.TestCase):
    def test_fast_legal_plays_can_respond_with_pair(self):
        plays = fast_legal_plays(
            ["AH", "AD", "3C", "4D"],
            {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            "2",
        )
        self.assertTrue(any(play["cards"] == ["AH", "AD"] for play in plays))

    def test_fast_legal_plays_respects_previous_declared_type(self):
        plays = fast_legal_plays(
            ["10H", "10D", "JH", "JH", "QS", "QC"],
            {"player": "u002", "cards": ["9H", "9D", "10S", "10C", "AH", "AH"], "declaredType": "chain_trio"},
            "A",
        )
        self.assertFalse(any(play["analysis"]["kind"] == "chain_pair" for play in plays))

    def test_simulate_one_hand_validates_with_referee(self):
        players = [
            {"uid": "u001", "teamId": "A"},
            {"uid": "u002", "teamId": "B"},
            {"uid": "u003", "teamId": "A"},
            {"uid": "u004", "teamId": "B"},
        ]
        hand = simulate_hand(
            hand_no=1,
            players=players,
            levels={"A": "2", "B": "2"},
            level_rank="2",
            starter="u001",
            seed="unit",
        )
        self.assertTrue(hand["validationOk"], hand["validationErrors"])
        self.assertEqual(hand["result"]["status"], "finished")

    def test_deal_import_still_available(self):
        self.assertEqual(len(deal(["u001", "u002", "u003", "u004"], seed="sim")["u001"]), 27)

    def test_card_recorder_excludes_own_hand_and_played_cards(self):
        recorder = card_recorder_for_player(["3H", "4S", "BJ"], Counter({"3H": 1}))
        self.assertEqual(recorder["3H"], 0)
        self.assertEqual(recorder["4S"], 1)
        self.assertEqual(recorder["BJ"], 1)

    def test_current_trick_from_referee_state_normalizes_previous_play(self):
        state = {
            "currentTrick": {
                "lastPlayer": "u002",
                "cards": ["KH", "KS"],
                "declaredType": "pair",
                "analysis": {"kind": "pair", "name": "对子"},
                "passes": ["u003"],
            }
        }

        trick = current_trick_from_referee_state(state)

        self.assertEqual(trick["lastPlayer"], "u002")
        self.assertEqual(trick["cards"], ["KH", "KS"])
        self.assertEqual(trick["kind"], "pair")
        self.assertEqual(trick["passes"], ["u003"])

    def test_four_agent_match_writes_one_file_per_hand_without_llm(self):
        with TemporaryDirectory() as tmpdir:
            result = simulate_four_agent_match(
                seed="unit-four-agent",
                max_hands=1,
                output_dir=tmpdir,
                use_llm=False,
            )
            self.assertEqual(result["handsPlayed"], 1)
            self.assertEqual(len(result["handFiles"]), 1)
            self.assertIn("team-A-level-2_team-B-level-2_current-2", result["handFiles"][0])
            self.assertFalse(result["summary"][0]["tribute"]["enabled"])
            self.assertTrue(result["summary"][0]["validationOk"])

    def test_four_agent_hand_events_stream_turns_without_llm(self):
        players = [
            {"uid": "u001", "seat": "E", "teamId": "A"},
            {"uid": "u002", "seat": "S", "teamId": "B"},
            {"uid": "u003", "seat": "W", "teamId": "A"},
            {"uid": "u004", "seat": "N", "teamId": "B"},
        ]
        agents, _ = build_agents(
            players=players,
            env_path=None,
            provider="deepseek-flash",
            model_override=None,
            use_llm=False,
        )

        events = list(
            iter_four_agent_hand_events(
                hand_no=1,
                players=players,
                levels={"A": "2", "B": "2"},
                level_rank="2",
                starter="u001",
                seed="unit-live-events",
                agents=agents,
                use_llm=False,
            )
        )

        self.assertEqual(events[0]["event"], "start")
        self.assertEqual(events[-1]["event"], "finish")
        turn_events = [event for event in events if event["event"] == "turn"]
        self.assertGreater(len(turn_events), 0)
        self.assertEqual(len(turn_events), len(events[-1]["game"]["rounds"]))
        self.assertTrue(events[-1]["hand"]["validationOk"])

    def test_build_agents_accepts_current_numbered_deepseek_keys(self):
        players = [
            {"uid": "u001", "seat": "E", "teamId": "A"},
            {"uid": "u002", "seat": "S", "teamId": "B"},
            {"uid": "u003", "seat": "W", "teamId": "A"},
            {"uid": "u004", "seat": "N", "teamId": "B"},
        ]
        with TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "DS_URL=https://api.deepseek.com",
                        "DS_MODEL_FLASH=deepseek-flash-test",
                        "DS_API_KEY_1=key-one",
                        "DS_API_KEY_2=key-two",
                        "DS_API_KEY_3=key-three",
                        "DS_API_KEY_4=key-four",
                    ]
                ),
                encoding="utf-8",
            )

            agents, meta = build_agents(
                players=players,
                env_path=env_path,
                provider="deepseek-flash",
                model_override=None,
                use_llm=True,
            )

        self.assertEqual(set(agents), {"u001", "u002", "u003", "u004"})
        self.assertEqual(meta["u001"]["apiKeyEnv"], "DS_API_KEY_1")
        self.assertEqual(meta["u004"]["apiKeyEnv"], "DS_API_KEY_4")
        self.assertEqual(meta["u001"]["model"], "deepseek-flash-test")

    def test_hand_filename_includes_both_team_levels(self):
        self.assertEqual(
            hand_filename(7, {"A": "10", "B": "Q"}, "10"),
            "hand_007_team-A-level-10_team-B-level-Q_current-10.json",
        )

    def test_tribute_single_exchange_is_recorded_and_applied(self):
        players = ["u001", "u002", "u003", "u004"]
        teams = {"u001": "A", "u002": "B", "u003": "A", "u004": "B"}
        hands = {
            "u001": ["3H", "4S", "9C"],
            "u002": ["5H"],
            "u003": ["6H"],
            "u004": ["BJ", "SJ", "2H"],
        }
        tribute = build_tribute(
            hands=hands,
            players=players,
            teams=teams,
            level_rank="2",
            previous_finish_order=["u001", "u002", "u003", "u004"],
        )
        self.assertTrue(tribute["enabled"])
        self.assertFalse(tribute["antiTribute"])
        self.assertEqual(tribute["gives"], [{"from": "u004", "to": "u001", "card": "BJ", "reason": "single_tribute_last_to_first"}])
        self.assertEqual(tribute["returns"][0]["card"], "3H")
        self.assertIn("BJ", hands["u001"])
        self.assertIn("3H", hands["u004"])

    def test_tribute_anti_does_not_exchange(self):
        players = ["u001", "u002", "u003", "u004"]
        teams = {"u001": "A", "u002": "B", "u003": "A", "u004": "B"}
        hands = {
            "u001": ["3H", "4S", "9C"],
            "u002": ["5H"],
            "u003": ["6H"],
            "u004": ["BJ", "BJ", "2H"],
        }
        before = {uid: list(cards) for uid, cards in hands.items()}
        tribute = build_tribute(
            hands=hands,
            players=players,
            teams=teams,
            level_rank="2",
            previous_finish_order=["u001", "u002", "u003", "u004"],
        )
        self.assertTrue(tribute["antiTribute"])
        self.assertEqual(tribute["gives"], [])
        self.assertEqual(before, hands)

    def test_strict_llm_does_not_fall_back_to_rule_engine(self):
        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["AH", "AD", "3C", "4D"],
            "previousPlay": {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "remainingCounts": {"u001": 4, "u002": 20, "u003": 20, "u004": 20},
        }
        legal = fast_legal_plays(scene["hand"], scene["previousPlay"], scene["levelRank"])
        with self.assertRaises(RuntimeError):
            guarded_decide(
                agent=GuandanAgent(env_path=None, use_llm=False),
                scene=scene,
                legal_candidates=legal,
                use_llm_for_turn=True,
                strict_llm=True,
            )


if __name__ == "__main__":
    unittest.main()
