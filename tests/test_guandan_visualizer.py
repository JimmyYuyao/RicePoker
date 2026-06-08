import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rice_poker.guandan_referee import deal, point_value
from rice_poker.guandan_visualizer import (
    HandReplay,
    available_review_players,
    card_image_path,
    corner_for_position,
    emotional_expression,
    load_replays,
    player_labels,
    player_number_map,
    player_positions,
    rank_recorder_counts,
    replay_game_finished,
    replay_report_output_path,
    role_status_label,
    role_asset_paths,
    snapshot_for_step,
    transparent_role_png_bytes,
)


def single_value(card: str) -> int:
    return point_value(card if card in {"SJ", "BJ"} else card[:-1], "2")


def sample_game():
    return {
        "gameId": "visual_unit",
        "game": "guandan",
        "levelRank": "5",
        "levels": {"A": "5", "B": "2"},
        "players": [
            {"uid": "u001", "teamId": "A"},
            {"uid": "u002", "teamId": "B"},
            {"uid": "u003", "teamId": "A"},
            {"uid": "u004", "teamId": "B"},
        ],
        "starter": "u001",
        "initialHands": {
            "u001": ["3H", "4S", "5H"],
            "u002": ["6H"],
            "u003": ["7H"],
            "u004": ["8H"],
        },
        "rounds": [
            {"turn": 1, "player": "u001", "action": "play", "cards": ["3H"], "declaredType": "single"},
            {"turn": 2, "player": "u002", "action": "pass", "cards": []},
        ],
    }


class GuandanVisualizerTest(unittest.TestCase):
    def test_snapshot_for_step_removes_played_cards(self):
        snapshot = snapshot_for_step(sample_game(), 1)
        self.assertEqual(snapshot.hands["u001"], ["4S", "5H"])
        self.assertEqual(snapshot.played_cards["3H"], 1)
        self.assertEqual(snapshot.current_round["turn"], 1)
        self.assertEqual(snapshot.next_round["turn"], 2)
        self.assertEqual(snapshot.visible_trick_index, 1)
        self.assertEqual([item["turn"] for item in snapshot.visible_trick_rounds], [1])

    def test_snapshot_keeps_current_trick_plays_on_table(self):
        game = sample_game()
        game["initialHands"] = {
            "u001": ["3H", "4S", "5H"],
            "u002": ["6H", "7H"],
            "u003": ["8H"],
            "u004": ["9H"],
        }
        game["rounds"] = [
            {"turn": 1, "player": "u001", "action": "play", "cards": ["3H"], "declaredType": "single"},
            {"turn": 2, "player": "u002", "action": "play", "cards": ["6H"], "declaredType": "single"},
            {"turn": 3, "player": "u003", "action": "pass", "cards": []},
            {"turn": 4, "player": "u004", "action": "pass", "cards": []},
            {"turn": 5, "player": "u001", "action": "pass", "cards": []},
            {"turn": 6, "player": "u002", "action": "play", "cards": ["7H"], "declaredType": "single"},
        ]

        ended_trick = snapshot_for_step(game, 5)
        self.assertEqual(ended_trick.visible_trick_index, 1)
        self.assertEqual([item["turn"] for item in ended_trick.visible_trick_rounds], [1, 2, 3, 4, 5])

        next_trick = snapshot_for_step(game, 6)
        self.assertEqual(next_trick.visible_trick_index, 2)
        self.assertEqual([item["turn"] for item in next_trick.visible_trick_rounds], [6])

    def test_rank_recorder_counts_aggregates_suits_and_marks_level(self):
        rows = rank_recorder_counts({"3H": 1, "3S": 1, "5C": 1, "BJ": 1}, "5")
        by_rank = {row["rank"]: row for row in rows}
        self.assertEqual(by_rank["3"]["count"], 6)
        self.assertEqual(by_rank["5"]["count"], 7)
        self.assertTrue(by_rank["5"]["isLevel"])
        self.assertEqual(by_rank["5H"]["label"], "红桃5")
        self.assertEqual(by_rank["5H"]["count"], 2)
        self.assertTrue(by_rank["5H"]["isHeartLevel"])
        self.assertEqual(by_rank["BJ"]["count"], 1)
        self.assertEqual(by_rank["SJ"]["label"], "小王")
        self.assertEqual(by_rank["BJ"]["label"], "大王")

    def test_load_replays_from_match_summary(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            hand_path = root / "hand.json"
            hand_path.write_text(json.dumps({"handNo": 1, "game": sample_game()}), encoding="utf-8")
            summary_path = root / "match_summary.json"
            summary_path.write_text(json.dumps({"handFiles": [str(hand_path)]}), encoding="utf-8")
            replays = load_replays(summary_path)
            self.assertEqual(len(replays), 1)
            self.assertEqual(replays[0].game["gameId"], "visual_unit")

    def test_load_replays_from_directory_without_match_summary(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            hand_path = root / "hand_001_team-A-level-2_team-B-level-2_current-2.json"
            hand_path.write_text(json.dumps({"handNo": 1, "game": sample_game()}), encoding="utf-8")

            replays = load_replays(root)

        self.assertEqual(len(replays), 1)
        self.assertEqual(replays[0].label, hand_path.stem)
        self.assertEqual(replays[0].game["gameId"], "visual_unit")

    def test_review_players_follow_current_game_players(self):
        self.assertEqual(available_review_players(sample_game()), ["u001", "u002", "u003", "u004"])

    def test_unfinished_game_is_not_postgame_finished(self):
        self.assertFalse(replay_game_finished(sample_game()))

    def test_legacy_finished_game_with_repairable_turn_order_is_finished(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="visual-legacy-finished", starter="u001")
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
            "gameId": "visual_legacy_finished",
            "game": "guandan",
            "levelRank": "2",
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "starter": "u001",
            "initialHands": hands,
            "rounds": rounds,
            "result": {"winnerTeam": "B", "finishOrder": ["u001", "u002", "u003", "u004"], "upgrade": 1},
        }

        self.assertTrue(replay_game_finished(game))

    def test_replay_report_output_path_includes_mode_and_focus(self):
        replay = HandReplay("visual_unit", None, sample_game())
        with TemporaryDirectory() as tmpdir:
            path = replay_report_output_path(replay, "u003", mode="postgame", output_dir=tmpdir)

        self.assertEqual(path.parent.name, Path(tmpdir).name)
        self.assertIn("visual_unit_postgame_focus-u003", path.name)
        self.assertEqual(path.suffix, ".html")

    def test_card_image_path_uses_assets(self):
        self.assertTrue(card_image_path("AH").name == "AH.jpg")
        self.assertTrue(card_image_path("AH").exists())

    def test_role_assets_are_available(self):
        paths = role_asset_paths()
        self.assertGreaterEqual(len(paths), 4)
        self.assertTrue(paths[0].name.startswith("player"))

    def test_role_background_can_be_made_transparent(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not available")
        data = transparent_role_png_bytes(role_asset_paths()[0])
        self.assertIsNotNone(data)
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.mode, "RGBA")
        self.assertLess(image.getchannel("A").getextrema()[0], 255)

    def test_emotional_expression_reads_agent_output(self):
        self.assertEqual(
            emotional_expression({"agentOutput": {"EmotionalExpression": "小小对3也敢出？"}}),
            "小小对3也敢出？",
        )
        self.assertEqual(emotional_expression({"agentOutput": {}}), "")

    def test_emotional_expression_hides_private_hand_leak(self):
        self.assertEqual(
            emotional_expression(
                {
                    "agentInput": {"hand": ["AH", "AD"]},
                    "agentOutput": {"EmotionalExpression": "I still have AH"},
                }
            ),
            "",
        )

    def test_corner_for_position_maps_table_corners(self):
        self.assertEqual(corner_for_position("top"), "top_left")
        self.assertEqual(corner_for_position("right"), "top_right")
        self.assertEqual(corner_for_position("bottom"), "bottom_right")
        self.assertEqual(corner_for_position("left"), "bottom_left")

    def test_player_positions_prefer_cardinal_seats(self):
        game = sample_game()
        game["players"] = [
            {"uid": "u001", "seat": "E", "teamId": "A"},
            {"uid": "u002", "seat": "S", "teamId": "B"},
            {"uid": "u003", "seat": "W", "teamId": "A"},
            {"uid": "u004", "seat": "N", "teamId": "B"},
        ]
        self.assertEqual(
            player_positions(game),
            {"u001": "right", "u002": "bottom", "u003": "left", "u004": "top"},
        )

    def test_player_labels_use_uid_number_and_chinese_seat(self):
        game = sample_game()
        game["players"] = [
            {"uid": "u003", "seat": "W", "teamId": "A"},
            {"uid": "u001", "seat": "E", "teamId": "A"},
        ]
        self.assertEqual(player_number_map(game), {"u003": 3, "u001": 1})
        self.assertEqual(player_labels(game)["u003"], "3号 A队 西位")
        self.assertEqual(role_status_label(game, "u003", 17), "3号 A队 西位 剩17")


if __name__ == "__main__":
    unittest.main()
