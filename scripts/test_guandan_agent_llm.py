"""Smoke-test the Guandan agent LLM connector with random legal scenes."""

from __future__ import annotations

import argparse
import dataclasses
import json
import random
import sys
import urllib.parse
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rice_poker.guandan_agent import (  # noqa: E402
    MAX_EMOTION_LENGTH,
    leaks_private_emotion,
    LLM_CANDIDATE_LIMIT,
    GuandanAgent,
    LLMClient,
    load_llm_config,
    ranked_candidates,
)
from rice_poker.guandan_referee import full_deck  # noqa: E402


PLAYERS = [
    {"uid": "u001", "teamId": "A"},
    {"uid": "u002", "teamId": "B"},
    {"uid": "u003", "teamId": "A"},
    {"uid": "u004", "teamId": "B"},
]


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def remove_cards_once(deck: list[str], cards: list[str]) -> None:
    for card in cards:
        try:
            deck.remove(card)
        except ValueError:
            pass


def make_hand(rng: random.Random, required: list[str], size: int) -> list[str]:
    deck = full_deck()
    remove_cards_once(deck, required)
    rng.shuffle(deck)
    hand = list(required)
    for card in deck:
        if len(hand) >= size:
            break
        hand.append(card)
    rng.shuffle(hand)
    return hand


def base_scene(case_name: str, level_rank: str, hand: list[str], previous_play: Any, remaining_counts: dict[str, int]) -> dict[str, Any]:
    return {
        "caseName": case_name,
        "agentUid": "u001",
        "levelRank": level_rank,
        "hand": hand,
        "previousPlay": previous_play,
        "players": PLAYERS,
        "remainingCounts": remaining_counts,
    }


def random_scene(rng: random.Random, index: int, forced_case: str | None = None) -> dict[str, Any]:
    level_rank = rng.choice(["2", "3", "5", "8", "J"])
    case = forced_case or rng.choice(["lead", "single", "pair", "partner_pair", "urgent_bomb", "finish_pair", "straight"])

    if case == "lead":
        hand = make_hand(rng, [], rng.randint(9, 13))
        return base_scene(
            f"{index}:lead",
            level_rank,
            hand,
            None,
            {"u001": len(hand), "u002": rng.randint(8, 20), "u003": rng.randint(8, 20), "u004": rng.randint(8, 20)},
        )

    if case == "single":
        hand = make_hand(rng, ["AH", "5S", "6C"], rng.randint(9, 13))
        return base_scene(
            f"{index}:respond_single",
            level_rank,
            hand,
            {"player": "u002", "cards": ["KH"], "declaredType": "single"},
            {"u001": len(hand), "u002": rng.randint(8, 20), "u003": rng.randint(8, 20), "u004": rng.randint(8, 20)},
        )

    if case == "pair":
        hand = make_hand(rng, ["AH", "AD", "4C", "4D"], rng.randint(9, 13))
        return base_scene(
            f"{index}:respond_pair",
            level_rank,
            hand,
            {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            {"u001": len(hand), "u002": rng.randint(8, 20), "u003": rng.randint(8, 20), "u004": rng.randint(8, 20)},
        )

    if case == "partner_pair":
        hand = make_hand(rng, ["AH", "AD", "3C", "4D"], rng.randint(9, 13))
        return base_scene(
            f"{index}:partner_pair",
            level_rank,
            hand,
            {"player": "u003", "cards": ["KH", "KS"], "declaredType": "pair"},
            {"u001": len(hand), "u002": rng.randint(8, 20), "u003": rng.randint(8, 20), "u004": rng.randint(8, 20)},
        )

    if case == "urgent_bomb":
        hand = make_hand(rng, ["3H", "3S", "3C", "3D", "6H"], rng.randint(9, 13))
        return base_scene(
            f"{index}:urgent_bomb",
            level_rank,
            hand,
            {"player": "u002", "cards": ["AH"], "declaredType": "single"},
            {"u001": len(hand), "u002": rng.randint(1, 4), "u003": rng.randint(6, 12), "u004": rng.randint(6, 12)},
        )

    if case == "finish_pair":
        hand = ["AH", "AD"]
        return base_scene(
            f"{index}:finish_pair",
            level_rank,
            hand,
            {"player": "u002", "cards": ["KH", "KS"], "declaredType": "pair"},
            {"u001": len(hand), "u002": rng.randint(3, 10), "u003": rng.randint(3, 10), "u004": rng.randint(3, 10)},
        )

    hand = make_hand(rng, ["8H", "9S", "10C", "JD", "QH", "4C"], rng.randint(9, 13))
    return base_scene(
        f"{index}:respond_straight",
        level_rank,
        hand,
        {"player": "u002", "cards": ["3H", "4S", "5C", "6D", "7H"], "declaredType": "straight"},
        {"u001": len(hand), "u002": rng.randint(8, 20), "u003": rng.randint(8, 20), "u004": rng.randint(8, 20)},
    )


def valid_emotion(value: Any) -> bool:
    return (isinstance(value, str) and 0 < len(value.strip()) <= MAX_EMOTION_LENGTH
            and not leaks_private_emotion(value))


def validate_raw_llm(raw: dict[str, Any] | None, candidates: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["LLM did not return a JSON object"]

    allowed_indices = {item["candidateIndex"] for item in candidates[:LLM_CANDIDATE_LIMIT]}
    candidate_index = raw.get("CandidateIndex")
    if type(candidate_index) is not int:
        errors.append("CandidateIndex is missing or not an integer")
    else:
        if candidate_index not in allowed_indices:
            errors.append(f"CandidateIndex {candidate_index} is not in provided candidates")

    if not isinstance(raw.get("Analysis"), str) or not raw["Analysis"].strip():
        errors.append("Analysis is missing or empty")
    if not valid_emotion(raw.get("EmotionalExpression")):
        errors.append("EmotionalExpression is missing, too long, or reveals private information")
    return errors


def validate_agent_output(output: dict[str, Any], candidates: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if set(output.keys()) != {"Analysis", "Play", "EmotionalExpression"}:
        errors.append("agent output keys must be exactly Analysis, Play, EmotionalExpression")
    if not isinstance(output.get("Analysis"), str) or not output["Analysis"].strip():
        errors.append("agent Analysis is missing or empty")
    if not valid_emotion(output.get("EmotionalExpression")):
        errors.append("agent EmotionalExpression is missing, too long, or reveals private information")

    play = output.get("Play")
    if not isinstance(play, dict):
        errors.append("agent Play must be an object")
        return errors

    allowed_plays = [
        candidate["play"]
        for candidate in candidates
    ]
    if play not in allowed_plays:
        errors.append("agent Play is not one of the legal candidate plays")
    return errors


def run_case(scene: dict[str, Any], *, env_path: str, call_final_agent: bool) -> dict[str, Any]:
    _, candidates = ranked_candidates(scene)
    if not candidates:
        return {
            "caseName": scene["caseName"],
            "ok": False,
            "errors": ["no legal candidates generated for scene"],
        }

    config = load_llm_config(env_path)
    raw_errors: list[str] = []
    raw_summary: dict[str, Any] | None = None
    try:
        raw = LLMClient(config).choose_candidate(scene, candidates)
        raw_errors = validate_raw_llm(raw, candidates)
        if raw:
            raw_summary = {
                "CandidateIndex": raw.get("CandidateIndex"),
                "AnalysisLength": len(str(raw.get("Analysis") or "")),
                "EmotionalExpression": raw.get("EmotionalExpression"),
            }
    except Exception as exc:
        raw_errors = [f"LLM call failed: {exc}"]

    agent_errors: list[str] = []
    agent_output: dict[str, Any] | None = None
    if call_final_agent:
        agent_output = GuandanAgent(env_path=env_path, use_llm=True).decide(scene)
        agent_errors = validate_agent_output(agent_output, candidates)

    return {
        "caseName": scene["caseName"],
        "candidateCount": len(candidates),
        "rawLlm": raw_summary,
        "rawErrors": raw_errors,
        "agentOutput": agent_output,
        "agentErrors": agent_errors,
        "ok": not raw_errors and not agent_errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Random smoke-test Guandan agent LLM input/output compliance.")
    parser.add_argument("--env", default=".env", help="env file with LLM connection settings")
    parser.add_argument("--provider", choices=["llm", "deepseek", "deepseek-flash"], default="llm", help="provider config group")
    parser.add_argument("--model", help="temporarily override model id")
    parser.add_argument("--cases", type=int, default=5, help="number of random scenes")
    parser.add_argument("--seed", default="llm-smoke", help="random seed")
    parser.add_argument(
        "--case",
        choices=["lead", "single", "pair", "partner_pair", "urgent_bomb", "finish_pair", "straight"],
        help="force a specific generated case shape",
    )
    parser.add_argument("--timeout", type=float, help="override LLM_TIMEOUT for this smoke test")
    parser.add_argument("--max-tokens", type=int, help="override LLM_MAX_TOKENS for this smoke test")
    parser.add_argument("--final-agent", action="store_true", help="also call the final agent path; this doubles LLM calls")
    parser.add_argument("--output", help="write full test JSON to this path")
    parser.add_argument("--summary-only", action="store_true", help="print compact summary only")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    config = load_llm_config(args.env, provider=args.provider, model_override=args.model)
    if args.timeout is not None:
        config = dataclasses.replace(config, timeout=args.timeout)
    if args.max_tokens is not None:
        config = dataclasses.replace(config, max_tokens=args.max_tokens)
    if not config.enabled:
        result = {
            "ok": False,
            "error": (
                "LLM config is incomplete. For DeepSeek, set DS_URL, DS_API_KEY_1 "
                "or DS_API_KEY, and DS_MODEL_PRO/DS_MODEL_FLASH. For generic LLM, "
                "set LLM_MODEL_ID, LLM_API_KEY, and ENDPOINT_URL or LLM_BASE_URL."
            ),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    rng = random.Random(args.seed)
    cases = [random_scene(rng, index + 1, args.case) for index in range(args.cases)]
    results = []
    for scene in cases:
        # Use the resolved timeout for the raw LLM check. The final-agent path,
        # when requested, still exercises production env loading.
        context, candidates = ranked_candidates(scene)
        if not candidates:
            results.append({
                "caseName": scene["caseName"],
                "ok": False,
                "errors": ["no legal candidates generated for scene"],
            })
            continue

        raw_errors: list[str] = []
        raw_summary: dict[str, Any] | None = None
        try:
            client = LLMClient(config)
            raw = client.choose_candidate(scene, candidates)
            raw_errors = validate_raw_llm(raw, candidates)
            if raw:
                raw_summary = {
                    "CandidateIndex": raw.get("CandidateIndex"),
                    "AnalysisLength": len(str(raw.get("Analysis") or "")),
                    "EmotionalExpression": raw.get("EmotionalExpression"),
                }
            elif client.last_content is not None:
                text = str(client.last_content)
                raw_summary = {
                    "contentLength": len(text),
                    "contentExcerpt": text.replace("\n", " ")[:240],
                }
        except Exception as exc:
            raw_errors = [f"LLM call failed: {exc}"]

        agent_errors: list[str] = []
        agent_output: dict[str, Any] | None = None
        if args.final_agent:
            agent_output = GuandanAgent(
                env_path=args.env,
                use_llm=True,
                provider=args.provider,
                model_override=args.model,
            ).decide(scene)
            agent_errors = validate_agent_output(agent_output, candidates)

        results.append({
            "caseName": scene["caseName"],
            "candidateCount": len(candidates),
            "rawLlm": raw_summary,
            "rawErrors": raw_errors,
            "agentOutput": agent_output,
            "agentErrors": agent_errors,
            "ok": not raw_errors and not agent_errors,
        })
    summary = {
        "ok": all(item["ok"] for item in results),
        "model": config.model_id,
        "provider": config.provider,
        "endpointHost": urllib.parse.urlsplit(config.endpoint_url).netloc if config.endpoint_url else None,
        "maxTokens": config.max_tokens,
        "cases": len(results),
        "passed": sum(1 for item in results if item["ok"]),
        "failed": sum(1 for item in results if not item["ok"]),
        "results": results,
    }
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    printable = {
        key: summary[key]
        for key in ("ok", "model", "provider", "endpointHost", "maxTokens", "cases", "passed", "failed")
    } if args.summary_only else summary
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
