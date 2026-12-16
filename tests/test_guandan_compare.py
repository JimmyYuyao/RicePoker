import json
import re
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from rice_poker.guandan_compare import (
    DEFAULT_SEED, SEATS, check_deal, compare_choices, first_difference, generate, move, paired_matches, simulate,
)
from rice_poker.guandan_referee import GuandanRuleError, validate_game
from rice_poker.guandan_replay_agent import decision_metrics


class LongestPlay:
    """Exercise the policy boundary without loading ONNX inside the Qt test process."""

    def __init__(self):
        self.chosen = {}

    def choose(self, scene):
        if any(key in scene for key in ("initialHands", "dealtHands", "rounds", "seed", "result")):
            raise AssertionError("policy received private state")
        legal = scene["legalCandidates"]
        index = max(range(len(legal)), key=lambda i: len(legal[i]["cards"]))
        self.chosen[scene["turn"]] = move(legal[index])
        return index


class ComparisonTest(unittest.TestCase):
    def test_model_suggestions_do_not_change_random_trajectory(self):
        model = LongestPlay()
        random_game = simulate(DEFAULT_SEED, None, set())
        observed = simulate(DEFAULT_SEED, model, set(), shadow=True)
        self.assertEqual(random_game["game"], observed["game"])
        self.assertEqual(observed["shadow"], {str(k): v for k, v in model.chosen.items()})
        self.assertEqual(validate_game(observed)["result"], observed["result"])
        self.assertTrue(observed["terminalResults"])
        for key, result in observed["terminalResults"].items():
            branch = deepcopy(observed["game"])
            del branch["result"]
            branch["rounds"] = branch["rounds"][:int(key)]
            branch["rounds"][-1].update(observed["shadow"][key], remainCount=0)
            validation = validate_game(branch)
            self.assertTrue(validation["ok"])
            self.assertEqual(validation["result"], result)
            self.assertEqual(result["status"], "finished")

    def test_first_difference_ignores_metadata_and_card_order(self):
        left = simulate("diff", None, set())
        right = deepcopy(left)
        rows = right["game"]["rounds"]
        rows[0]["cards"].reverse()
        rows[0]["decisionSource"] = "scorenet"
        self.assertIsNone(first_difference(left, right))
        rows[0]["declaredType"] = "different"
        self.assertEqual(first_difference(left, right), 1)
        right["game"]["starter"] = "u002"
        with self.assertRaisesRegex(ValueError, "starter"):
            check_deal(left, right)

    def test_count_only_real_choices(self):
        turns = [
            {"action": "pass", "onlyPass": True, "rating": "unable", "legalCount": 1},
            {"action": "play", "cards": ["8H"], "rating": "good", "legalCount": 1},
            {"action": "pass", "rating": "bad", "legalCount": 2, "partnerAhead": True,
             "snapshot": {"previousPlay": {"player": "u003"}}, "skippedFinish": True},
        ]
        self.assertEqual(decision_metrics(turns), {
            "turns": 3, "choices": 1, "plays": 1, "cards": 1, "forcedPass": 1, "optionalPass": 1,
            "canRespond": 1, "partnerAhead": 1, "partnerOvertakes": 0, "bombs": 0,
            "skippedFinish": 1, "flagged": 1,
        })
        self.assertEqual(decision_metrics([])["choices"], 0)

    def test_reports_cover_four_seats_and_link_to_valid_turns(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = generate(root, "a</script>", LongestPlay())
            self.assertEqual(data["direct"]["games"], 0)
            html = (root / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("a</script>", html)
            self.assertEqual(json.loads((root / "comparison.json").read_text(encoding="utf-8")), data)
            for name, table in data["tables"].items():
                replay = json.loads((root / f"{name}.json").read_text(encoding="utf-8"))
                self.assertTrue(validate_game(replay)["ok"])
                totals = table["scopes"]["all"]
                self.assertEqual(totals["turns"], len(replay["game"]["rounds"]))
                self.assertEqual(totals["turns"], totals["plays"] + totals["forcedPass"] + totals["optionalPass"])
                for uid in SEATS:
                    scope = table["scopes"][uid]
                    report = (root / scope["file"]).read_text(encoding="utf-8")
                    payload = json.loads(re.search(r'application/json">(.+?)</script>', report, re.S)[1])
                    self.assertTrue(all(t["player"] == uid for t in payload["focusTurns"]))
                    self.assertEqual(len(payload["focusTurns"]), scope["turns"])
                    if name == "random":
                        turns = {t["turn"]: t for t in payload["focusTurns"]}
                        for c in data["choices"]:
                            if c["player"] == uid:
                                self.assertEqual(turns[c["turn"]]["shadow"], c["shadow"])
            self.assertEqual(len(data["choices"]), data["tables"]["random"]["scopes"]["all"]["choices"])

    def test_dashboard_never_attributes_rule_backup_to_the_model(self):
        play = {"action": "play", "cards": ["5H"], "declaredType": "single"}
        t = {**play, "shadow": play, "player": "u001", "turn": 1, "legalCount": 2,
             "partnerAhead": False, "snapshot": {"hand": ["5H", "8S"], "previousPlay": None},
             "rollout": {"source": "规则备选", "samples": 8, "actual": {"wins": 3}, "alternative": {"wins": 6}}}
        self.assertEqual(compare_choices([t])[0]["odds"], {"samples": 8, "actual": 3, "shadow": 3})
        t["shadow"] = {**play, "cards": ["8S"]}
        t["rollout"]["source"] = "ScoreNet"
        self.assertEqual(compare_choices([t])[0]["odds"]["shadow"], 6)

    def test_exchange_teams_and_account_for_every_game(self):
        direct = paired_matches("paired", LongestPlay(), 2)
        self.assertEqual(direct["games"], 4)
        self.assertEqual(direct["both"] + direct["split"] + direct["neither"], 2)
        self.assertEqual(direct["aiWins"], 2 * direct["both"] + direct["split"])
        for pair in direct["pairs"]:
            self.assertEqual([g["aiTeam"] for g in pair["outcomes"]], ["A", "B"])
            self.assertEqual(pair["aiWins"], sum(g["aiTeam"] == g["winnerTeam"] for g in pair["outcomes"]))
        with self.assertRaises(ValueError):
            paired_matches("paired", LongestPlay(), -1)

    def test_invalid_model_never_falls_back(self):
        class Invalid:
            def choose(self, scene):
                return -1

        for teams in (set(), {"A", "B"}):
            with self.assertRaises(GuandanRuleError):
                simulate(DEFAULT_SEED, Invalid(), teams, shadow=True)
