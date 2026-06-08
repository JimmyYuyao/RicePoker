import unittest
from collections import Counter

from rice_poker.guandan_referee import (
    analyze_play,
    beats,
    deal,
    deck_counter,
    point_value,
    score_finish,
    validate_game,
)
from skills.guandan.scripts.list_legal_plays import list_legal_plays


class GuandanRefereeTest(unittest.TestCase):
    def test_deal_uses_full_two_deck_counter(self):
        hands = deal(["u001", "u002", "u003", "u004"], seed="demo")
        self.assertEqual({uid: len(cards) for uid, cards in hands.items()}, {
            "u001": 27,
            "u002": 27,
            "u003": 27,
            "u004": 27,
        })
        all_cards = Counter(card for cards in hands.values() for card in cards)
        self.assertEqual(all_cards, deck_counter())

    def test_card_type_hierarchy(self):
        level = "2"
        four_bomb = analyze_play(["3H", "3S", "3C", "3D"], level)
        five_bomb = analyze_play(["4H", "4S", "4C", "4D", "2H"], level)
        straight_flush = analyze_play(["5H", "6H", "7H", "8H", "9H"], level)
        six_bomb = analyze_play(["6H", "6S", "6C", "6D", "6H", "6S"], level)
        four_jokers = analyze_play(["SJ", "SJ", "BJ", "BJ"], level)

        self.assertEqual(four_bomb.kind, "bomb")
        self.assertTrue(beats(five_bomb, four_bomb))
        self.assertTrue(beats(straight_flush, five_bomb))
        self.assertTrue(beats(six_bomb, straight_flush))
        self.assertTrue(beats(four_jokers, six_bomb))

    def test_wild_heart_level_card_can_complete_trio_pair(self):
        analysis = analyze_play(["3H", "3S", "3C", "4C", "2H"], "2")
        self.assertEqual(analysis.kind, "trio_pair")
        self.assertEqual(analysis.primary_rank, "3")

    def test_score_finish_upgrades_first_team_by_partner_position(self):
        players = ["u001", "u002", "u003", "u004"]
        team_map = {"u001": "A", "u002": "B", "u003": "A", "u004": "B"}
        result = score_finish(players, team_map, ["u001", "u002", "u003"], {"A": "2", "B": "2"})
        self.assertEqual(result["winnerTeam"], "A")
        self.assertEqual(result["upgrade"], 2)
        self.assertEqual(result["nextLevels"]["A"], "4")

    def test_score_finish_marks_match_winner_after_passing_a(self):
        players = ["u001", "u002", "u003", "u004"]
        team_map = {"u001": "A", "u002": "B", "u003": "A", "u004": "B"}
        result = score_finish(players, team_map, ["u001", "u002", "u003"], {"A": "A", "B": "K"})
        self.assertTrue(result["rankResult"]["passedA"])
        self.assertEqual(result["matchWinnerTeam"], "A")

    def test_validate_simple_replay_and_reject_out_of_turn(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="turn-order")
        first_card = hands["u001"][0]
        game = {
            "gameId": "g_test",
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
            "rounds": [
                {"turn": 1, "player": "u001", "action": "play", "cards": [first_card], "remainCount": 26},
                {"turn": 2, "player": "u003", "action": "pass", "cards": [], "remainCount": 27},
            ],
        }
        result = validate_game(game)
        self.assertFalse(result["ok"])
        self.assertIn("out of turn", result["rounds"][1]["errors"][0])

    def test_validate_exposes_current_trick_until_all_others_pass(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="current-trick-state")
        first_card = hands["u001"][0]
        game = {
            "gameId": "current_trick_state",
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
            "rounds": [
                {"turn": 1, "player": "u001", "action": "play", "cards": [first_card], "remainCount": 26},
            ],
        }

        result = validate_game(game)

        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["state"]["currentTrick"]["lastPlayer"], "u001")
        self.assertEqual(result["state"]["currentTrick"]["cards"], [first_card])

        game["rounds"].extend(
            [
                {"turn": 2, "player": "u002", "action": "pass", "cards": [], "remainCount": 27},
                {"turn": 3, "player": "u003", "action": "pass", "cards": [], "remainCount": 27},
                {"turn": 4, "player": "u004", "action": "pass", "cards": [], "remainCount": 27},
            ]
        )
        result = validate_game(game)

        self.assertTrue(result["ok"], result["errors"])
        self.assertIsNone(result["state"]["currentTrick"])
        self.assertEqual(result["state"]["nextPlayer"], "u001")

    def test_finished_player_immediately_borrows_wind_to_partner(self):
        players = ["u001", "u002", "u003", "u004"]
        hands = deal(players, seed="borrow-wind")

        def single_value(card: str) -> int:
            return point_value(card if card in {"SJ", "BJ"} else card[:-1], "2")

        u001_cards = sorted(hands["u001"], key=single_value)
        final_card = u001_cards[-1]
        lead_card = min(hands["u003"], key=single_value)
        rounds = []
        turn = 1
        for play_index, card in enumerate(u001_cards[:-1], start=1):
            rounds.append({"turn": turn, "player": "u001", "action": "play", "cards": [card], "remainCount": 27 - play_index})
            turn += 1
            for uid in ["u002", "u003", "u004"]:
                rounds.append({"turn": turn, "player": uid, "action": "pass", "cards": [], "remainCount": 27})
                turn += 1
        rounds.append({"turn": turn, "player": "u001", "action": "play", "cards": [final_card], "remainCount": 0})
        turn += 1
        rounds.append({"turn": turn, "player": "u003", "action": "play", "cards": [lead_card], "remainCount": 26})

        game = {
            "gameId": "borrow_wind",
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
        }
        result = validate_game(game)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["state"]["finishOrder"], ["u001"])
        self.assertEqual(result["rounds"][-1]["player"], "u003")
        self.assertTrue(result["rounds"][-1]["accepted"])

    def test_list_legal_plays_filters_by_previous_pair(self):
        result = list_legal_plays(
            ["3H", "3S", "2H", "4C", "4D", "AH", "SJ", "BJ"],
            {"cards": ["KH", "KS"], "declaredType": "pair"},
            level_rank="2",
            include_pass=True,
        )
        playable_pairs = [
            play for play in result["plays"]
            if play["analysis"]["kind"] == "pair"
        ]
        self.assertTrue(result["pass"]["legal"])
        self.assertTrue(playable_pairs)
        self.assertTrue(all(play["analysis"]["primaryValue"] > 12 for play in playable_pairs))

    def test_list_legal_plays_includes_bombs_against_single(self):
        result = list_legal_plays(
            ["3H", "3S", "3C", "3D", "4H", "5H"],
            {"cards": ["AH"], "declaredType": "single"},
            level_rank="2",
        )
        kinds = {play["analysis"]["kind"] for play in result["plays"]}
        self.assertIn("bomb", kinds)


if __name__ == "__main__":
    unittest.main()
