"""Guandan playing agent.

The agent receives one referee scene, enumerates legal plays, and returns a
strict three-field JSON decision:

{"Analysis": "...", "Play": {...}, "EmotionalExpression": "..."}
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .guandan_plays import decision_plays, list_legal_plays
from .guandan_referee import GuandanRuleError, analyze_play


EMOTIONAL_EXPRESSIONS = (
    "小小对3也敢出？",
    "这点小牌，也敢拦我？",
    "你这手牌，有点不够看。",
    "哈哈哈，我们快胜利了！",
    "漂亮，胜利就在眼前。",
    "一把出清，牌桌见分晓。",
    "别急，先让你高兴一手。",
    "先忍一手，后面再清算。",
    "这炸弹先收着，关键时刻再响。",
    "抓住机会，直接压上！",
    "搭档别慌，我来接住。",
    "牌权到手，节奏归我。",
)
LLM_CANDIDATE_LIMIT = 8
MAX_EMOTION_LENGTH = 36
PRIVATE_EMOTION_HINTS = ("手牌", "我手里", "手里有", "我还有", "我有", "我留", "还剩", "藏着", "攥着", "拿着")
CARD_CODE_PATTERN = re.compile(r"(?<![A-Z0-9])(?:10|[2-9JQKA])[HSCD](?![A-Z0-9])|(?<![A-Z0-9])[SB]J(?![A-Z0-9])", re.IGNORECASE)
POKER_PERSONA = (
    "Poker 是一个自信、嘴硬、会算牌的掼蛋牌手。决策必须冷静，"
    "但 EmotionalExpression 要像牌桌上的情绪化短句：可以轻微嘲讽弱牌，"
    "可以在快赢时兴奋，不能辱骂真人或输出脏话。"
)
POKER_STRATEGY_GUIDE = (
    "核心策略：团队优先，牌权优先，先判断这轮谁拿牌权以及对家是否受益。"
    "记牌必盯大王、小王、级牌、A、K，选盯5、10、J。"
    "开局定位看主牌数量：主牌≥5可争头游，主牌≤2优先助攻。"
    "红桃级牌优先补同花顺、长炸或关键清手牌型，不要无意义空耗。"
    "先出可用3到7小单试探；对家出小单可用K或A接，少用级牌。"
    "对手出对子时有对子先跟，无对子再考虑拆三带二以减少手数。"
    "牌强可炸弹抢权后打最少牌型，牌弱应顶一轮后传牌给对家。"
    "同花顺能压四张或五张炸弹，不能压六张及以上炸弹。"
    "三带二尽量带小对子，钢板/木板中后期清手更好。"
    "对家剩1到2张时必须顶牌防守，不让对手拿牌权。"
    "炸弹多于对手可主动炸，炸弹相等等关键轮，炸弹少时留炸救对家。"
    "残局算清王和级牌位置，避免最后一手留单张。"
)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GUANDAN_SKILL_PATH = PROJECT_ROOT / "skills" / "guandan" / "SKILL.md"


@lru_cache(maxsize=4)
def load_guandan_skill_markdown(skill_path: str | Path | None = None) -> str:
    path = Path(skill_path) if skill_path else DEFAULT_GUANDAN_SKILL_PATH
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


@dataclass(frozen=True)
class LLMConfig:
    model_id: str | None
    api_key: str | None
    endpoint_url: str | None
    timeout: float = 20.0
    max_tokens: int = 65536
    provider: str = "llm"

    @property
    def enabled(self) -> bool:
        return bool(self.model_id and self.api_key and self.endpoint_url)


@dataclass(frozen=True)
class AgentContext:
    level_rank: str
    hand: list[str]
    previous_play: dict[str, Any] | list[str] | None
    agent_uid: str | None
    previous_player: str | None
    previous_is_partner: bool
    opponent_urgent: bool
    own_remaining: int
    remaining_counts: dict[str, int]


def load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def load_env_values(env_path: str | Path | None = ".env") -> dict[str, str]:
    """Load env-style config, accepting either .env or .ENV as the local file."""

    if not env_path:
        return {}
    path = Path(env_path)
    paths = [path]
    if path.name.lower() == ".env":
        for name in (".env", ".ENV"):
            alternate = path.with_name(name)
            if alternate not in paths:
                paths.append(alternate)

    values: dict[str, str] = {}
    for candidate in paths:
        for key, value in load_env_file(candidate).items():
            values.setdefault(key, value)
    return values


def chat_endpoint_from_base(base_url: str | None) -> str | None:
    if not base_url:
        return None
    base = base_url.rstrip("/")
    if not base.startswith(("http://", "https://")):
        return None
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def resolve_chat_endpoint(endpoint_url: str | None, base_url: str | None) -> str | None:
    if endpoint_url and endpoint_url.startswith(("http://", "https://")):
        return chat_endpoint_from_base(endpoint_url)
    if base_url and endpoint_url:
        base = base_url.rstrip("/") + "/"
        return urllib.parse.urljoin(base, endpoint_url.lstrip("/"))
    if base_url:
        return chat_endpoint_from_base(base_url)
    return chat_endpoint_from_base(endpoint_url)


def deepseek_chat_endpoint_from_base(base_url: str | None) -> str | None:
    if not base_url:
        return None
    base = base_url.rstrip("/")
    if not base.startswith(("http://", "https://")):
        return None
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/chat/completions"


def resolve_deepseek_endpoint(endpoint_url: str | None, base_url: str | None) -> str | None:
    if endpoint_url and endpoint_url.startswith(("http://", "https://")):
        return deepseek_chat_endpoint_from_base(endpoint_url)
    if base_url and endpoint_url:
        base = base_url.rstrip("/") + "/"
        return urllib.parse.urljoin(base, endpoint_url.lstrip("/"))
    if base_url:
        return deepseek_chat_endpoint_from_base(base_url)
    return deepseek_chat_endpoint_from_base(endpoint_url)


def load_llm_config(
    env_path: str | Path | None = ".env",
    provider: str | None = None,
    model_override: str | None = None,
    api_key_override: str | None = None,
) -> LLMConfig:
    file_values = load_env_values(env_path)

    def get(name: str, default: str | None = None) -> str | None:
        return os.environ.get(name) or file_values.get(name) or default

    def first(*names: str, default: str | None = None) -> str | None:
        for name in names:
            value = get(name)
            if value:
                return value
        return default

    provider_name = (provider or get("LLM_PROVIDER") or "llm").strip().lower()
    timeout_text = get("LLM_TIMEOUT", "20")
    try:
        timeout = float(timeout_text or "20")
    except ValueError:
        timeout = 20.0

    if provider_name in {"deepseek", "ds", "deepseek-flash", "deepseek_flash", "ds-flash", "flash"}:
        endpoint = resolve_deepseek_endpoint(get("DS_ENDPOINT_URL"), get("DS_URL"))
        max_tokens_text = get("DS_MAX_TOKENS") or get("LLM_MAX_TOKENS", "65536")
        try:
            max_tokens = int(max_tokens_text or "65536")
        except ValueError:
            max_tokens = 65536
        is_flash = provider_name in {"deepseek-flash", "deepseek_flash", "ds-flash", "flash"}
        model_id = model_override or (
            first("DS_MODEL_FLASH", "DS_FLASH_MODEL", "DS_MODEL") if is_flash else first("DS_MODEL_PRO", "DS_MODEL")
        )
        return LLMConfig(
            model_id=model_id,
            api_key=api_key_override or first("DS_API_KEY", "DS_API_KEY_1"),
            endpoint_url=endpoint,
            timeout=timeout,
            max_tokens=max_tokens,
            provider="deepseek-flash" if is_flash else "deepseek",
        )

    endpoint = resolve_chat_endpoint(get("ENDPOINT_URL") or get("LLM_ENDPOINT_URL"), get("LLM_BASE_URL"))
    max_tokens_text = get("LLM_MAX_TOKENS", "65536")
    try:
        max_tokens = int(max_tokens_text or "65536")
    except ValueError:
        max_tokens = 65536

    return LLMConfig(
        model_id=model_override or get("LLM_MODEL_ID"),
        api_key=api_key_override or get("LLM_API_KEY"),
        endpoint_url=endpoint,
        timeout=timeout,
        max_tokens=max_tokens,
        provider="llm",
    )


class LLMClient:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.last_content: Any = None
        self.usage: dict[str, int] = {}

    def choose_candidate(self, scene: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not self.config.enabled:
            return None

        self.last_content = None
        self.usage = {}
        visible_scene = {k: v for k, v in scene.items() if k not in ("legalCandidates", "legalPlays")}
        if "cardCounter" in visible_scene:
            visible_scene.pop("unseenCardCounts", None)
        skill_markdown = load_guandan_skill_markdown()
        compact_candidates = [
            {
                "CandidateIndex": item["candidateIndex"],
                "Play": item["play"],
                "ReasonHint": item["reason"],
                "ScoreHint": round(item["score"], 2),
            }
            for item in candidates[:LLM_CANDIDATE_LIMIT]
        ]
        payload = {
            "model": self.config.model_id,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are Poker, a Guandan playing agent. "
                        f"Persona: {POKER_PERSONA} "
                        f"Strategy guide: {POKER_STRATEGY_GUIDE} "
                        f"Full Guandan skill markdown:\n{skill_markdown}\n"
                        "Choose exactly one candidate from the provided "
                        "legal candidates. Do not invent cards. Return JSON only with keys "
                        "CandidateIndex, Analysis, EmotionalExpression. The response must start with { and end "
                        "with }. Do not use markdown, code fences, commentary, or extra text. "
                        "Analysis must be one short Chinese sentence under 40 Chinese characters. "
                        "EmotionalExpression must be a fresh Chinese table-talk line under "
                        f"{MAX_EMOTION_LENGTH} Chinese characters. Generate it freely from the current situation; "
                        "do not reuse a fixed template list. It can be confident, excited, sarcastic, or restrained, "
                        "but must not contain profanity, slurs, or real-person abuse. "
                        "EmotionalExpression must not reveal private hand contents, exact cards still in hand, "
                        "remaining hand combinations, candidate indexes, or legal-candidate internals; comment only "
                        "on public tempo, the visible play, or table attitude. "
                        'Example: {"CandidateIndex":0,"Analysis":"对A可压对K并收回牌权。","EmotionalExpression":"小小对3也敢出？"} '
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "scene": visible_scene,
                            "legalCandidates": compact_candidates,
                            "outputSchema": {
                                "CandidateIndex": "integer from legalCandidates",
                                "Analysis": "short Chinese explanation",
                                "EmotionalExpression": "free short Chinese emotional table-talk, not a fixed phrase",
                            },
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "stream": False,
            "temperature": 0.85,
            "max_tokens": self.config.max_tokens,
        }
        request = urllib.request.Request(
            self.config.endpoint_url or "",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        if not isinstance(data, dict):
            return None
        usage = data.get("usage")
        if isinstance(usage, dict):
            self.usage = {k: usage[k] for k in (
                "prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens", "total_tokens"
            ) if type(usage.get(k)) is int}
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return None
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            return None
        content = message.get("content", "")
        self.last_content = content if content is not None else {
            "messageKeys": sorted(message.keys()),
            "finishReason": choice.get("finish_reason"),
        }
        return parse_json_object(content)


def parse_json_object(text: Any) -> dict[str, Any] | None:
    if isinstance(text, dict):
        return text
    if isinstance(text, list):
        parts: list[str] = []
        for item in text:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        text = "".join(parts)
    if not isinstance(text, str):
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def normalize_scene(scene: dict[str, Any]) -> AgentContext:
    level_rank = str(scene.get("levelRank") or scene.get("level") or "2")
    hand = list(scene.get("hand") or scene.get("currentHand") or scene.get("self", {}).get("hand") or [])
    previous_play = scene.get("previousPlay", scene.get("lastPlay"))
    if previous_play is None:
        previous_play = (scene.get("currentTrick") or {}).get("lastPlay")

    agent_uid = scene.get("agentUid") or scene.get("uid") or scene.get("player") or scene.get("focusPlayer")
    previous_player = previous_play.get("player") if isinstance(previous_play, dict) else None
    remaining_counts = scene.get("remainingCounts") or scene.get("state", {}).get("remainingCounts") or {}
    remaining_counts = {str(uid): int(count) for uid, count in remaining_counts.items()}

    team_map = read_team_map(scene)
    previous_is_partner = bool(
        agent_uid
        and previous_player
        and agent_uid in team_map
        and previous_player in team_map
        and team_map[agent_uid] == team_map[previous_player]
        and agent_uid != previous_player
    )
    opponent_counts = [
        count
        for uid, count in remaining_counts.items()
        if not agent_uid or uid not in team_map or team_map.get(uid) != team_map.get(agent_uid)
    ]
    opponent_urgent = bool(opponent_counts and min(opponent_counts) <= 5)

    return AgentContext(
        level_rank=level_rank,
        hand=hand,
        previous_play=previous_play,
        agent_uid=str(agent_uid) if agent_uid is not None else None,
        previous_player=str(previous_player) if previous_player is not None else None,
        previous_is_partner=previous_is_partner,
        opponent_urgent=opponent_urgent,
        own_remaining=len(hand),
        remaining_counts=remaining_counts,
    )


def read_team_map(scene: dict[str, Any]) -> dict[str, str]:
    if isinstance(scene.get("teamMap"), dict):
        return {str(uid): str(team) for uid, team in scene["teamMap"].items()}

    team_map: dict[str, str] = {}
    for index, player in enumerate(scene.get("players") or []):
        uid = str(player.get("uid", "")).strip()
        if not uid:
            continue
        team = player.get("teamId") or player.get("side")
        if team is None:
            team = "A" if index % 2 == 0 else "B"
        team_map[uid] = str(team)
    return team_map


def count_wildcards(cards: list[str], level_rank: str) -> int:
    return sum(1 for card in cards if str(card).upper() == f"{level_rank.upper()}H")


def score_play(play: dict[str, Any], context: AgentContext) -> tuple[float, str]:
    action = play.get("action", "play")
    previous_exists = context.previous_play not in (None, {}, [])
    if action == "pass":
        score = 5.0
        reason = "上一手可不压，选择过牌保留牌力。"
        if context.previous_is_partner:
            score += 45
            reason = "上一手来自搭档，过牌让搭档继续保留主动权。"
        if context.opponent_urgent:
            score -= 40
            reason = "对手余牌较少，单纯过牌风险偏高。"
        return score, reason

    cards = list(play.get("cards") or [])
    analysis = play.get("analysis") or {}
    kind = analysis.get("kind", "")
    size = int(analysis.get("size") or len(cards))
    primary_value = int(analysis.get("primaryValue") or 0)
    remaining_after = max(context.own_remaining - len(cards), 0)
    score = len(cards) * 10.0

    kind_weights = {
        "chain_trio": 34,
        "chain_pair": 30,
        "straight": 28,
        "trio_pair": 26,
        "trio": 15,
        "pair": 12,
        "single": 5,
        "straight_flush": 18,
        "bomb": -35,
        "four_jokers": -75,
    }
    score += kind_weights.get(kind, 0)

    if remaining_after == 0:
        score += 1000
    elif remaining_after <= 2:
        score += 130
    elif remaining_after <= 5:
        score += 65

    if previous_exists:
        score += 20
        score -= primary_value * 1.5
    else:
        score -= primary_value * 1.2
        if kind in {"bomb", "straight_flush", "four_jokers"} and remaining_after > 0:
            score -= 35

    if kind in {"bomb", "straight_flush", "four_jokers"}:
        if context.opponent_urgent:
            score += 65
        elif previous_exists and remaining_after > 0:
            score -= 45

    if context.previous_is_partner and remaining_after > 0:
        score -= 75

    wildcard_count = count_wildcards(cards, context.level_rank)
    if wildcard_count and remaining_after > 0:
        score -= 14 * wildcard_count

    if len(cards) == context.own_remaining:
        reason = "这手可以直接出清，优先结束本家手牌。"
    elif context.previous_is_partner and remaining_after > 0:
        reason = "可以压过搭档，但会抢走搭档牌权，除非收尾否则价值不高。"
    elif kind in {"bomb", "straight_flush", "four_jokers"} and not context.opponent_urgent and remaining_after > 0:
        reason = "这是高价值压制牌，当前不宜轻易消耗。"
    elif previous_exists:
        reason = "用较低成本压过上一手，争取拿回牌权。"
    else:
        reason = "领出时优先打出较顺的组合，减少手牌碎片。"

    return score, reason


def make_pass_candidate() -> dict[str, Any]:
    return {
        "action": "pass",
        "cards": [],
        "analysis": {"kind": "pass", "name": "过牌", "size": 0},
    }


def ranked_candidates(scene: dict[str, Any]) -> tuple[AgentContext, list[dict[str, Any]]]:
    context = normalize_scene(scene)
    provided_candidates = scene.get("legalCandidates") or scene.get("legalPlays")
    if isinstance(provided_candidates, list):
        raw_plays = list(provided_candidates)
        has_pass = any(str(play.get("action", "play")).lower() == "pass" for play in raw_plays if isinstance(play, dict))
        if context.previous_play not in (None, {}, []) and not has_pass:
            raw_plays.append(make_pass_candidate())
    else:
        legal = list_legal_plays(
            context.hand,
            context.previous_play,
            level_rank=context.level_rank,
            include_pass=context.previous_play not in (None, {}, []),
        )
        raw_plays = decision_plays(legal.get("plays") or [])
        if legal.get("pass", {}).get("legal"):
            raw_plays.append(make_pass_candidate())

    candidates: list[dict[str, Any]] = []
    for index, play in enumerate(raw_plays):
        score, reason = score_play(play, context)
        candidates.append(
            {
                "candidateIndex": index,
                "score": score,
                "reason": reason,
                "play": normalize_play_for_output(play),
            }
        )
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return context, candidates


def normalize_play_for_output(play: dict[str, Any]) -> dict[str, Any]:
    action = play.get("action", "play")
    cards = list(play.get("cards") or [])
    analysis = play.get("analysis") or {}
    output = {
        "action": action,
        "cards": cards,
    }
    if action == "play":
        output["type"] = analysis.get("kind")
        output["typeName"] = analysis.get("name")
    return output


def previous_play_label(context: AgentContext) -> str:
    previous = context.previous_play
    if not isinstance(previous, dict) or not previous.get("cards"):
        return "小牌"
    try:
        analysis = analyze_play(previous["cards"], context.level_rank)
    except (GuandanRuleError, ValueError):
        return "小牌"
    rank = analysis.primary_rank
    if analysis.kind == "single":
        return f"单{rank}"
    if analysis.kind == "pair":
        return f"对{rank}"
    if analysis.kind == "trio":
        return f"三张{rank}"
    return analysis.name


def previous_play_is_tiny(context: AgentContext) -> bool:
    previous = context.previous_play
    if not isinstance(previous, dict) or not previous.get("cards"):
        return False
    try:
        analysis = analyze_play(previous["cards"], context.level_rank)
    except (GuandanRuleError, ValueError):
        return False
    return analysis.kind in {"single", "pair"} and analysis.primary_value <= 4


def choose_emotion(chosen: dict[str, Any], context: AgentContext) -> str:
    play = chosen["play"]
    if play["action"] == "pass":
        return "别急，先让你高兴一手。" if context.previous_is_partner else "先忍一手，后面再清算。"
    if len(play["cards"]) == context.own_remaining:
        return "哈哈哈，我们快胜利了！"
    if play.get("type") in {"bomb", "straight_flush", "four_jokers"}:
        return "抓住机会，直接压上！" if context.opponent_urgent else "这炸弹先收着，关键时刻再响。"
    if previous_play_is_tiny(context):
        label = previous_play_label(context)
        return "小小对3也敢出？" if label == "对3" else "这点小牌，也敢拦我？"
    if context.opponent_urgent:
        return "搭档别慌，我来接住。"
    if context.previous_play not in (None, {}, []):
        return "牌权到手，节奏归我。"
    return "你这手牌，有点不够看。"


def build_analysis(chosen: dict[str, Any], context: AgentContext) -> str:
    play = chosen["play"]
    if play["action"] == "pass":
        return chosen["reason"]
    cards = ",".join(play["cards"])
    type_name = play.get("typeName") or play.get("type") or "unknown"
    return f"选择 {cards}（{type_name}）。{chosen['reason']}"


def leaks_private_emotion(text: str, private_cards: list[str] | None = None) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return False
    if any(hint in normalized for hint in PRIVATE_EMOTION_HINTS):
        return True
    if CARD_CODE_PATTERN.search(normalized):
        return True
    if private_cards:
        upper_text = normalized.upper()
        for card in private_cards:
            if str(card).upper() in upper_text:
                return True
    return False


def sanitize_emotion(value: Any, fallback: str, private_cards: list[str] | None = None) -> str:
    text = str(value or "").strip().strip('"“”')
    text = re.sub(r"\s+", " ", text)
    if not text:
        return fallback
    if leaks_private_emotion(text, private_cards):
        return fallback
    return text[:MAX_EMOTION_LENGTH]


class GuandanAgent:
    def __init__(
        self,
        env_path: str | Path | None = ".env",
        *,
        use_llm: bool | None = None,
        provider: str | None = None,
        model_override: str | None = None,
        config: LLMConfig | None = None,
    ):
        self.config = config or load_llm_config(
            env_path,
            provider=provider,
            model_override=model_override,
        )
        self.use_llm = self.config.enabled if use_llm is None else use_llm
        self.last_llm_metrics: dict[str, Any] = {}
        self.last_llm_error: str | None = None
        self.last_llm_attempted = False
        self.last_llm_valid = False

    def decide(self, scene: dict[str, Any]) -> dict[str, Any]:
        self.last_llm_metrics = {}
        self.last_llm_error = None
        self.last_llm_attempted = False
        self.last_llm_valid = False
        context, candidates = ranked_candidates(scene)
        if not candidates:
            return {
                "Analysis": "当前没有可出的合法牌型，只能过牌。",
                "Play": {"action": "pass", "cards": []},
                "EmotionalExpression": "先忍一手，后面再清算。",
            }

        chosen = candidates[0]
        llm_result = self._try_llm(scene, candidates)
        if llm_result:
            llm_choice = self._candidate_from_llm(llm_result, candidates)
            if llm_choice:
                chosen = llm_choice
                self.last_llm_valid = True
                self.last_llm_metrics["candidateIndex"] = llm_choice["candidateIndex"]
            else:
                self.last_llm_error = "LLM CandidateIndex was not one of the legal candidates"
        elif self.last_llm_attempted and not self.last_llm_error:
            self.last_llm_error = "LLM returned no parseable JSON decision"

        fallback_emotion = choose_emotion(chosen, context)
        analysis = build_analysis(chosen, context)
        emotion = fallback_emotion
        if llm_result and self.last_llm_valid:
            analysis = str(llm_result.get("Analysis") or analysis).strip() or analysis
            emotion = sanitize_emotion(llm_result.get("EmotionalExpression"), fallback_emotion, context.hand)

        return {
            "Analysis": analysis,
            "Play": chosen["play"],
            "EmotionalExpression": emotion,
        }

    def _try_llm(self, scene: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not self.use_llm or not self.config.enabled:
            return None
        self.last_llm_attempted = True
        client = LLMClient(self.config)
        start = time.perf_counter()
        try:
            return client.choose_candidate(scene, candidates)
        except (OSError, ValueError) as exc:
            self.last_llm_error = str(exc) or type(exc).__name__
            return None
        finally:
            self.last_llm_metrics = {
                "elapsedMs": round((time.perf_counter() - start) * 1000, 2),
                "usage": client.usage,
                "shownIndices": [item["candidateIndex"] for item in candidates[:LLM_CANDIDATE_LIMIT]],
            }

    @staticmethod
    def _candidate_from_llm(llm_result: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        candidate_index = llm_result.get("CandidateIndex")
        if type(candidate_index) is not int:
            return None
        for candidate in candidates[:LLM_CANDIDATE_LIMIT]:
            if candidate["candidateIndex"] == candidate_index:
                return candidate
        return None


def load_scene(path: str | None) -> dict[str, Any]:
    if path:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    text = sys.stdin.read().strip()
    if not text:
        raise ValueError("provide a scene JSON file or pipe scene JSON through stdin")
    return json.loads(text)


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Choose a Guandan play for one referee scene.")
    parser.add_argument("path", nargs="?", help="scene JSON path. Reads stdin when omitted.")
    parser.add_argument("--env", default=".env", help="env file containing LLM_MODEL_ID/LLM_API_KEY/LLM_BASE_URL")
    parser.add_argument("--provider", choices=["llm", "deepseek", "deepseek-flash"], help="LLM provider config group to use")
    parser.add_argument("--model", help="temporarily override model id")
    parser.add_argument("--no-llm", action="store_true", help="disable LLM and use deterministic rules only")
    parser.add_argument("--show-llm-error", action="store_true", help="include LLM fallback error on stderr")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    try:
        scene = load_scene(args.path)
        agent = GuandanAgent(args.env, use_llm=False if args.no_llm else None, provider=args.provider, model_override=args.model)
        result = agent.decide(scene)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.show_llm_error and agent.last_llm_error:
        print(f"LLM fallback: {agent.last_llm_error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
