"""Regression cases shared by the referee, both match runners and replay consumers."""

import hashlib
import itertools
import json
import random
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker import guandan_llm_match as match
from rice_poker.guandan_agent import GuandanAgent, LLMConfig, LLM_CANDIDATE_LIMIT, ranked_candidates
from rice_poker.guandan_plays import list_legal_plays
from rice_poker.guandan_referee import (
    CLASSIC, IMMEDIATE, RANKS, GuandanReferee, analyze_candidates,
    beats, build_tribute, deal, deck_counter, score_finish, validate_game,
)
from rice_poker.guandan_replay_agent import analyze_replay, rate_round, render_html
from rice_poker.guandan_simulator import simulate_hand, simulate_match
from rice_poker.guandan_table import DEFAULT_PLAYERS, endgame_costs, player_ids, team_map
from rice_poker.guandan_visualizer import load_replays, snapshot_for_step


IDS = player_ids(DEFAULT_PLAYERS)
TEAMS = team_map(DEFAULT_PLAYERS)
BASE = dict(hand_no=1, players=DEFAULT_PLAYERS, level_rank="2", levels={"A": "2", "B": "2"},
            starter=IDS[0], seed="four-agent-full-001")


def game(seed="bad-count"):
    return dict(players=DEFAULT_PLAYERS, initialHands=deal(IDS, seed), rounds=[], ruleset=CLASSIC)


def after_first_finisher(ruleset=CLASSIC):
    sample = game("wind-check")
    sample["ruleset"] = ruleset
    cards = list(sample["initialHands"][IDS[0]])
    low = next(c for c in cards if c.startswith("3"))
    cards.remove(low)
    for card in cards:
        sample["rounds"].append(dict(player=IDS[0], cards=[card]))
        sample["rounds"].extend(dict(player=uid, action="pass") for uid in IDS[1:])
    sample["rounds"].append(dict(player=IDS[0], cards=[low]))
    return sample


class RefereeTests(unittest.TestCase):
    def test_atomic_rejections(self):
        data = game()
        engine = GuandanReferee(data).start()
        card = data["initialHands"][IDS[0]][0]
        valid = dict(player=IDS[0], cards=[card], remainCount=26)
        for invalid in (
            dict(valid, remainCount=25), dict(valid, remainCount="x"), dict(valid, player=IDS[1]),
            dict(valid, cards=["--"]), dict(valid, cards=[card] * 3), dict(valid, action="pass"),
            dict(valid, declaredType="pair"), dict(valid, turn=2), None,
        ):
            before = engine.snapshot(), deepcopy(engine.remaining)
            self.assertFalse(engine.apply(invalid)["accepted"])
            self.assertEqual((engine.snapshot(), engine.remaining), before)
            self.assertEqual(engine.round_results, [])
            report = validate_game(dict(data, rounds=[invalid]))
            self.assertIn("turn 1" if not invalid or "turn" not in invalid else "turn 2", report["errors"][0])
        self.assertTrue(engine.apply(valid)["accepted"])
        before = engine.snapshot()
        self.assertFalse(engine.apply(dict(player=IDS[1], action="pass", remainCount=25))["accepted"])
        self.assertEqual(engine.snapshot(), before)

    def test_import_formats_and_reproducible_deals(self):
        raw = game()
        self.assertEqual(validate_game(raw), validate_game({"game": raw}))
        self.assertEqual(validate_game(raw), validate_game(dict(players=DEFAULT_PLAYERS, ruleset=CLASSIC,
                                                                  dealSeed="bad-count")))
        for malformed in ({"players": DEFAULT_PLAYERS}, {"handFiles": []}, {"hands": []},
                          dict(raw, schemaVersion=99), dict(raw, ruleset="unknown"),
                          dict(raw, initialHands={}, dealSeed="bad-count"), dict(raw, schemaVersion=2)):
            self.assertFalse(validate_game(malformed)["ok"])

    def test_classic_allows_a_response_or_all_pass(self):
        data = after_first_finisher()
        state = validate_game(data)["state"]
        self.assertEqual(state["nextPlayer"], IDS[1])
        self.assertIsNotNone(state["currentTrick"])
        high = next(c for c in data["initialHands"][IDS[1]] if c.startswith(("A", "K", "Q")))
        response = dict(data, rounds=data["rounds"] + [dict(player=IDS[1], cards=[high])])
        self.assertTrue(validate_game(response)["ok"])
        self.assertEqual(validate_game(response)["state"]["currentTrick"]["lastPlayer"], IDS[1])
        data["rounds"].extend(dict(player=uid, action="pass") for uid in IDS[1:])
        checked = validate_game(data)
        self.assertTrue(checked["ok"])
        self.assertIsNone(checked["state"]["currentTrick"])
        self.assertEqual(checked["state"]["nextPlayer"], IDS[2])

    def test_ambiguous_partial_hand_needs_a_ruleset(self):
        data = after_first_finisher(IMMEDIATE)
        self.assertEqual(validate_game(data)["state"]["nextPlayer"], IDS[2])
        del data["ruleset"]
        self.assertIn("ambiguous", validate_game(data)["errors"][0])
        data["rounds"].append(dict(player=IDS[2], cards=[data["initialHands"][IDS[2]][0]]))
        self.assertEqual(validate_game(data)["ruleset"], IMMEDIATE)
        self.assertFalse(validate_game(dict(data, ruleset=CLASSIC))["ok"])

    def test_double_tribute_highest_tie_and_anti(self):
        for left, right, leader in (("KD", "AC", 3), ("AS", "KC", 1), ("KS", "KC", 1), ("BJ", "BJ", 0)):
            hands = dict(zip(IDS, [["3H"], [left, "2H"], ["10D"], [right]]))
            order = [IDS[i] for i in (0, 2, 3, 1)]
            before = Counter(itertools.chain.from_iterable(hands.values()))
            result = build_tribute(hands=hands, players=IDS, teams=TEAMS, level_rank="2",
                                   previous_finish_order=order)
            self.assertEqual(result["starter"], IDS[leader])
            self.assertEqual(before, Counter(itertools.chain.from_iterable(hands.values())))
            if leader:
                self.assertEqual(result["gives"][0]["to"], IDS[0])
                self.assertEqual(result["gives"][0]["from"], IDS[leader])
                self.assertEqual(result["returns"][1]["card"], "10D")
            else:
                self.assertTrue(result["antiTribute"])
                self.assertFalse(result["gives"])

    def test_new_logs_cannot_forge_exchanges(self):
        hand = simulate_hand(**BASE, previous_finish_order=IDS)
        data = hand["game"]
        self.assertTrue(validate_game(hand)["ok"])
        self.assertTrue(data["tribute"]["gives"])
        for field in ("starter", "dealStarter"):
            self.assertFalse(validate_game(dict(data, **{field: IDS[0]}))["ok"])
        data["tribute"]["returns"][0]["card"] = "BJ"
        self.assertFalse(validate_game(data)["ok"])
        engine = GuandanReferee(data).start()
        self.assertTrue(engine.errors)
        self.assertFalse(engine.apply(data["rounds"][0])["accepted"])

    def test_pass_a_uses_own_level_and_partner_position(self):
        for order, passed in (([1, 3], True), ([1, 0, 3], True), ([1, 0, 2], False)):
            result = score_finish(IDS, TEAMS, [IDS[i] for i in order], {"A": "3", "B": "A"})
            self.assertEqual(result["rankResult"]["passedA"], passed)


class EnumerationTests(unittest.TestCase):
    def test_wildcard_finishes_the_last_pair(self):
        hand = "2H 3S 3C 4H 4C 5H".split()
        previous = "2S 2C 3D 3H 4S 4D".split()
        choices = match.legal_candidates_for_scene(hand, previous, "2")
        self.assertEqual(choices[0]["analysis"]["sequence"], ["3", "4", "5"])
        self.assertCountEqual(choices[0]["cards"], hand)
        self.assertEqual(endgame_costs(hand, choices, "2"), [0, 1])
        self.assertEqual(len(match.legal_candidates_for_scene(["2H", "2H"], ["3S", "3C"], "2")), 2)

    def test_extreme_shapes(self):
        for cards, kind in (("SJ SJ BJ BJ", "four_jokers"), ("AS 2S 3S 4S 5S", "straight_flush"),
                            ("3D 3D 3C 3C 3H 3H 3S 3S 2H", "bomb"),
                            ("3D 3D 3C 3C 3H 3H 3S 3S 2H 2H", "bomb")):
            plays = list_legal_plays(cards.split())["plays"]
            self.assertTrue(any(len(p["cards"]) == len(cards.split()) and p["analysis"]["kind"] == kind
                                for p in plays))

    def test_differential_against_all_subsets(self):
        def key(cards, analysis):
            return tuple(sorted(cards)), json.dumps(analysis, sort_keys=True)

        rng = random.Random(481)
        for index in range(1000):
            level = rng.choice(RANKS)
            deck = list(deck_counter().elements())
            for _ in range(2):
                deck.remove(level + "H")
            hand = rng.sample(deck, rng.randint(3, 6)) + [level + "H"] * (index % 3)
            prev = rng.choice([None, None, ["4S"], ["3D", "3H"], ["7C", "7S", "7D"]])
            before = analyze_candidates(prev, level)[0] if prev else None
            expected = {
                key(cards, analysis.to_dict())
                for n in range(1, len(hand) + 1)
                for cards in set(itertools.combinations(sorted(hand), n))
                for analysis in analyze_candidates(cards, level)
                if before is None or beats(analysis, before)
            }
            actual = list_legal_plays(hand, prev, level_rank=level)["plays"]
            self.assertEqual(expected, {key(p["cards"], p["analysis"]) for p in actual},
                             (index, hand, prev, level))
            self.assertEqual(len(expected), len(actual))


class IntegrationTests(unittest.TestCase):
    def test_historical_ruleset_fixtures(self):
        fixtures = Path(__file__).parent / "fixtures" / "guandan"
        for ruleset in (CLASSIC, IMMEDIATE):
            record = json.loads((fixtures / f"{ruleset}.json").read_text("utf-8"))
            checked = validate_game(record)
            self.assertTrue(checked["ok"], checked["errors"])
            self.assertEqual(checked["ruleset"], ruleset)
            self.assertEqual(len(checked["rounds"]), len(record["rounds"]))
            other = IMMEDIATE if ruleset == CLASSIC else CLASSIC
            self.assertFalse(validate_game(dict(record, ruleset=other))["ok"])
            self.assertEqual(analyze_replay(record, IDS[0])["ruleset"], ruleset)

    def test_historical_record_fingerprints_and_focus_turns(self):
        root = Path(__file__).resolve().parents[1]
        manifest = root / "tests/fixtures/guandan/history.sha256"
        counts = Counter()
        for line in manifest.read_text("utf-8").splitlines():
            ruleset, digest, path = line.split(" ", 2)
            record = json.loads((root / path).read_text("utf-8"))["game"]
            raw = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            self.assertEqual(hashlib.sha256(raw.encode()).hexdigest(), digest, path)
            report = analyze_replay(record, IDS[0])
            self.assertEqual(report["ruleset"], ruleset, path)
            self.assertEqual([t["turn"] for t in report["focusTurns"]],
                             [t["turn"] for t in record["rounds"] if t["player"] == IDS[0]], path)
            counts[ruleset] += 1
        self.assertEqual(counts, {CLASSIC: 86, IMMEDIATE: 2})

    def test_event_stream_matches_lightweight_and_audited_records(self):
        with patch.object(match, "validate_game", wraps=validate_game) as validate:
            events = list(match.iter_four_agent_hand_events(**BASE, use_llm=False, agents={}))
            self.assertEqual(validate.call_count, 1)
        light = events[-1]["game"]
        self.assertEqual(light["rounds"], simulate_hand(**BASE)["game"]["rounds"])
        self.assertEqual(events[0]["game"]["rounds"], [])
        self.assertTrue(all("game" not in e and "agentInput" not in e["round"] for e in events[1:-1]))
        self.assertEqual([e["round"] for e in events[1:-1]], light["rounds"])
        audit, _ = match.simulate_four_agent_hand(**BASE, use_llm=False, agents={}, record_inputs=True)
        self.assertTrue(all("agentInput" in r for r in audit["game"]["rounds"]))
        for uid in IDS:
            with patch("rice_poker.guandan_replay_agent.rate_round",
                       wraps=rate_round) as rate:
                report = analyze_replay(light, uid)
                self.assertEqual(rate.call_count, sum(r["player"] == uid for r in light["rounds"]))
            self.assertEqual(report, analyze_replay(audit, uid))
        report["focusTurns"][0]["analysis"] = "</script><b>test</b>"
        html = render_html(report)
        self.assertNotIn("</script><b>test</b>", html)
        self.assertNotIn('getElementById("focusAnalysis").innerHTML', html)
        self.assertNotIn("agentInput", html)

    def test_seeded_matches_and_seek(self):
        sim = simulate_match("full-match-001", max_hands=120)
        self.assertEqual((sim["ok"], sim["handsPlayed"], sim["matchWinnerTeam"]), (True, 11, "B"))
        with TemporaryDirectory() as folder:
            combined = Path(folder) / "simulation.json"
            combined.write_text(json.dumps(sim), encoding="utf-8")
            self.assertEqual(len(load_replays(combined)), sim["handsPlayed"])
            result = match.simulate_four_agent_match(seed=BASE["seed"], output_dir=folder,
                                                      use_llm=False, env_path=None)
            self.assertEqual((result["ok"], result["handsPlayed"], result["matchWinnerTeam"]), (True, 12, "A"))
            replays = load_replays(folder)
        self.assertEqual(len(replays), 12)
        early_finishes = 0
        for replay in replays:
            engine = GuandanReferee(replay.game).start()
            previous = None
            for i, item in enumerate(replay.game["rounds"], 1):
                row = engine.apply(item)
                self.assertTrue(row["accepted"])
                current = snapshot_for_step(replay.game, i, previous)
                self.assertEqual(current.visible_trick_index, row["trickIndex"])
                self.assertEqual(current.played_cards, engine.played_cards)
                self.assertEqual({uid: Counter(cards) for uid, cards in current.hands.items()}, engine.remaining)
                previous = current
            self.assertEqual(snapshot_for_step(replay.game, 4, previous), snapshot_for_step(replay.game, 4))
            self.assertIsNone(engine.snapshot()["nextPlayer"])
            if len(engine.finish_order) == 2:
                early_finishes += 1
                self.assertEqual(TEAMS[engine.finish_order[0]], TEAMS[engine.finish_order[1]])
            self.assertFalse(engine.apply({"player": IDS[0], "action": "pass"})["accepted"])
        self.assertGreater(early_finishes, 0)


class ModelContractTests(unittest.TestCase):
    def setUp(self):
        self.agent = GuandanAgent(config=LLMConfig("mock", "unused", "https://example.invalid"))
        self.hand = "3H 3D 4C 4S 5D 5C 6D 7S 8C".split()
        self.legal = match.legal_candidates_for_scene(self.hand, None, "2")
        self.scene = dict(hand=self.hand, legalCandidates=self.legal, legalPlays=self.legal,
                          cardCounter={}, unseenCardCounts={})
        _, ranked = ranked_candidates(self.scene)
        self.shown = [p["candidateIndex"] for p in ranked[:LLM_CANDIDATE_LIMIT]]
        self.hidden = ranked[LLM_CANDIDATE_LIMIT]["candidateIndex"]

    def choose(self, strict=False):
        return match.guarded_decide(agent=self.agent, scene=self.scene, legal_candidates=self.legal,
                                    use_llm_for_turn=True, strict_llm=strict)

    @patch("urllib.request.urlopen")
    def test_one_candidate_table_usage_and_integer_selection(self, request):
        response = request.return_value.__enter__.return_value
        response.read.return_value = json.dumps({
            "choices": [{"message": {"content": json.dumps({"CandidateIndex": self.shown[0]})}}],
            "usage": {"prompt_tokens": 100, "prompt_cache_hit_tokens": 50, "extra": "ignored"},
        }).encode()
        choice = self.choose(strict=True)
        message = json.loads(request.call_args.args[0].data)["messages"][-1]
        payload = json.loads(message["content"])
        self.assertEqual([p["CandidateIndex"] for p in payload["legalCandidates"]], self.shown)
        self.assertEqual(set(payload["scene"]), {"hand", "cardCounter"})
        self.assertIn("legalCandidates", self.scene)
        metrics = choice["llmMetrics"]
        self.assertEqual(metrics["usage"], {"prompt_tokens": 100, "prompt_cache_hit_tokens": 50})
        self.assertEqual(metrics["candidateIndex"], self.shown[0])
        self.assertGreaterEqual(metrics["elapsedMs"], 0)

    @patch("urllib.request.urlopen")
    def test_bad_returns_fallback_without_model_text_or_raise(self, request):
        response = request.return_value.__enter__.return_value
        for index in [self.hidden, str(self.shown[0]), True, float(self.shown[0]), None, -1]:
            body = dict(CandidateIndex=index, Analysis="错误说明", EmotionalExpression="错误台词")
            response.read.return_value = json.dumps({"choices": [{"message": {"content": body}}]}).encode()
            result = self.choose()
            self.assertFalse(result["llmUsed"])
            self.assertNotIn("错误", result["Analysis"] + result["EmotionalExpression"])
            with self.assertRaisesRegex(RuntimeError, "CandidateIndex"):
                self.choose(strict=True)
        response.read.return_value = b'{"choices":[]}'
        self.assertIn("parseable", self.choose()["llmError"])
        request.side_effect = TimeoutError("timed out")
        self.assertIn("timed out", self.choose()["llmError"])

    def test_strict_mode_never_skips_forced_options(self):
        def choose_first(scene, candidates):
            return {"CandidateIndex": candidates[0]["candidateIndex"]}

        agents = dict.fromkeys(IDS, self.agent)
        with patch("rice_poker.guandan_agent.LLMClient.choose_candidate", side_effect=choose_first):
            strict, n = match.simulate_four_agent_hand(**BASE, agents=agents, use_llm=True,
                                                       skip_forced=True, strict_llm=True)
            normal, m = match.simulate_four_agent_hand(**BASE, agents=agents, use_llm=True, skip_forced=True)
        self.assertEqual(n, len(strict["game"]["rounds"]))
        self.assertLess(m, n)
        self.assertEqual(n - m, sum(r["agentOutput"].get("forced", False) for r in normal["game"]["rounds"]))
        self.assertEqual(normal["result"], strict["result"])
