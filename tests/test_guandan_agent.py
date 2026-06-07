import unittest

from rice_poker.guandan_agent import (
    GuandanAgent,
    chat_endpoint_from_base,
    deepseek_chat_endpoint_from_base,
    leaks_private_emotion,
    load_llm_config,
    resolve_deepseek_endpoint,
    resolve_chat_endpoint,
    sanitize_emotion,
)


class GuandanAgentTest(unittest.TestCase):
    def make_agent(self):
        return GuandanAgent(env_path=None, use_llm=False)

    def test_agent_returns_required_english_keys_and_chinese_emotion(self):
        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["3H", "3S", "2H", "4C", "4D", "AH", "SJ", "BJ"],
            "previousPlay": {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "remainingCounts": {"u001": 8, "u002": 20, "u003": 18, "u004": 17},
        }

        result = self.make_agent().decide(scene)

        self.assertEqual(set(result.keys()), {"Analysis", "Play", "EmotionalExpression"})
        self.assertEqual(result["Play"]["action"], "play")
        self.assertEqual(result["Play"]["cards"], ["AH", "2H"])
        self.assertIsInstance(result["EmotionalExpression"], str)
        self.assertTrue(result["EmotionalExpression"])

    def test_agent_passes_when_previous_play_is_partner_and_not_finishing(self):
        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["3H", "3S", "2H", "4C", "4D", "AH"],
            "previousPlay": {"player": "u003", "cards": ["KH", "KS"], "declaredType": "pair"},
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "remainingCounts": {"u001": 6, "u002": 20, "u003": 18, "u004": 17},
        }

        result = self.make_agent().decide(scene)

        self.assertEqual(result["Play"], {"action": "pass", "cards": []})

    def test_agent_finishes_when_possible(self):
        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["AH", "AD"],
            "previousPlay": {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "remainingCounts": {"u001": 2, "u002": 7, "u003": 8, "u004": 9},
        }

        result = self.make_agent().decide(scene)

        self.assertEqual(result["Play"]["action"], "play")
        self.assertEqual(result["Play"]["cards"], ["AH", "AD"])
        self.assertEqual(result["EmotionalExpression"], "哈哈哈，我们快胜利了！")

    def test_chat_endpoint_resolution(self):
        self.assertEqual(
            chat_endpoint_from_base("https://llm.example/v1"),
            "https://llm.example/v1/chat/completions",
        )
        self.assertEqual(
            chat_endpoint_from_base("https://llm.example/v1/chat/completions"),
            "https://llm.example/v1/chat/completions",
        )
        self.assertEqual(
            chat_endpoint_from_base("https://llm.example"),
            "https://llm.example/v1/chat/completions",
        )

    def test_resolve_relative_endpoint_with_base_url(self):
        self.assertEqual(
            resolve_chat_endpoint("chat/completions", "https://llm.example/v1"),
            "https://llm.example/v1/chat/completions",
        )
        self.assertEqual(
            resolve_chat_endpoint("/v1/chat/completions", "https://llm.example"),
            "https://llm.example/v1/chat/completions",
        )

    def test_deepseek_endpoint_resolution(self):
        self.assertEqual(
            deepseek_chat_endpoint_from_base("https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            resolve_deepseek_endpoint(None, "https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            resolve_deepseek_endpoint("v1/chat/completions", "https://proxy.example"),
            "https://proxy.example/v1/chat/completions",
        )

    def test_load_llm_config_accepts_missing_env(self):
        config = load_llm_config(env_path=None)
        self.assertIsNotNone(config)
        self.assertEqual(config.max_tokens, 65536)

    def test_agent_taunts_tiny_pair(self):
        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["4H", "4S", "5C", "6D"],
            "previousPlay": {"player": "u002", "cards": ["3H", "3S"], "declaredType": "pair"},
            "players": [
                {"uid": "u001", "teamId": "A"},
                {"uid": "u002", "teamId": "B"},
                {"uid": "u003", "teamId": "A"},
                {"uid": "u004", "teamId": "B"},
            ],
            "remainingCounts": {"u001": 4, "u002": 20, "u003": 18, "u004": 17},
        }

        result = self.make_agent().decide(scene)

        self.assertEqual(result["Play"]["action"], "play")
        self.assertEqual(result["EmotionalExpression"], "小小对3也敢出？")

    def test_sanitize_emotion_accepts_free_llm_text(self):
        text = "这手接得刚好，牌权先归我了。"
        self.assertEqual(sanitize_emotion(text, "兜底"), text)
        self.assertEqual(sanitize_emotion("", "兜底"), "兜底")
        self.assertLessEqual(len(sanitize_emotion("哈" * 80, "兜底")), 36)

    def test_sanitize_emotion_blocks_private_hand_leak(self):
        self.assertTrue(leaks_private_emotion("I still have AH", ["AH", "AD"]))
        self.assertEqual(sanitize_emotion("I still have AH", "safe", ["AH", "AD"]), "safe")
        self.assertEqual(sanitize_emotion("tempo is mine", "safe", ["AH", "AD"]), "tempo is mine")

    def test_llm_free_emotion_is_not_replaced_by_fixed_phrase(self):
        class FreeEmotionAgent(GuandanAgent):
            def _try_llm(self, scene, candidates):
                return {
                    "CandidateIndex": candidates[0]["candidateIndex"],
                    "Analysis": "先把节奏踩稳。",
                    "EmotionalExpression": "这一口我先接住，别急着笑。",
                }

        scene = {
            "agentUid": "u001",
            "levelRank": "2",
            "hand": ["AH", "AD"],
            "previousPlay": {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            "players": [{"uid": "u001", "teamId": "A"}, {"uid": "u002", "teamId": "B"}],
            "remainingCounts": {"u001": 2, "u002": 7},
        }

        result = FreeEmotionAgent(env_path=None, use_llm=True).decide(scene)

        self.assertEqual(result["EmotionalExpression"], "这一口我先接住，别急着笑。")


if __name__ == "__main__":
    unittest.main()
