import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rice_poker.guandan_agent import (
    GuandanAgent,
    LLMClient,
    LLMConfig,
    chat_endpoint_from_base,
    deepseek_chat_endpoint_from_base,
    leaks_private_emotion,
    load_guandan_skill_markdown,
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

    def test_load_llm_config_accepts_current_deepseek_env_names(self):
        with TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "DS_URL=https://api.deepseek.com",
                        "DS_API_KEY_1=key-one",
                        "DS_MODEL_PRO=deepseek-pro-test",
                        "DS_MODEL_FLASH=deepseek-flash-test",
                    ]
                ),
                encoding="utf-8",
            )

            pro = load_llm_config(env_path, provider="deepseek")
            flash = load_llm_config(env_path, provider="deepseek-flash")

        self.assertEqual(pro.api_key, "key-one")
        self.assertEqual(pro.model_id, "deepseek-pro-test")
        self.assertEqual(flash.api_key, "key-one")
        self.assertEqual(flash.model_id, "deepseek-flash-test")

    def test_load_guandan_skill_markdown_reads_repo_skill(self):
        markdown = load_guandan_skill_markdown()

        self.assertIn("name: guandan", markdown)
        self.assertIn("## Poker", markdown)
        self.assertIn("list_legal_plays.py", markdown)

    def test_llm_request_includes_full_skill_markdown(self):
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
                                            "CandidateIndex": 0,
                                            "Analysis": "ok",
                                            "EmotionalExpression": "ok",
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
        candidates = [
            {
                "candidateIndex": 0,
                "play": {"action": "pass", "cards": []},
                "reason": "unit",
                "score": 1.0,
            }
        ]

        with patch("rice_poker.guandan_agent.urllib.request.urlopen", fake_urlopen):
            result = LLMClient(config).choose_candidate({"agentUid": "u001"}, candidates)

        payload = json.loads(captured["body"].decode("utf-8"))
        system_prompt = payload["messages"][0]["content"]
        self.assertEqual(result["CandidateIndex"], 0)
        self.assertIn("Full Guandan skill markdown", system_prompt)
        self.assertIn("name: guandan", system_prompt)
        self.assertIn("list_legal_plays.py", system_prompt)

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
