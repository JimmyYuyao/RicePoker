"""Local checks for claims in a single-seat review. Never infer an opponent's cards."""

import json
import re
from collections import Counter
from pathlib import Path

from .guandan_referee import split_cards


def trio_pair(play: dict, level: str) -> tuple[str, str] | None:
    """Return the unambiguous groups only. A wild card can change the assignment."""
    if play.get("declaredType") != "trio_pair":
        return None
    cards, wild = split_cards(play["cards"], level)
    counts = Counter(c.rank for c in cards)
    if wild or sorted(counts.values()) != [2, 3]:
        return None
    names = {"BJ": "大王", "SJ": "小王"}
    trio, pair = (rank for rank, _ in counts.most_common())
    return names.get(trio, trio), names.get(pair, pair)


def check_turn_facts(turn: dict, analysis: str, level: str) -> list[str]:
    """Hold only explicit conflicts. Differences in strategy are not factual errors."""
    issues = []
    groups = trio_pair(turn["actual"], level)
    if groups:
        trio, pair = groups
        # Anchor to the actual play so a suggestion to keep or play a pair is allowed.
        text = re.sub(r"\s+", "", analysis)
        wrong_pair = rf"(?:三带对|实战|这手)(?:用掉|消耗|打出|用了|带出|带)(?:了)?(?:一对{trio}|对{trio}|{trio}对)"
        swapped = rf"(?:实战|实际|这手)(?:打出|用|是|为)?(?:三张|三个){pair}带(?:一对|对){trio}"
        if re.search(wrong_pair, text) or re.search(swapped, text):
            issues.append(f"实战是三张 {trio} 带一对 {pair}，原点评混淆了三张和对子。")

    sim = turn.get("rollout")
    if sim and sim["alternative"]:
        actual, other = sim["actual"]["wins"], sim["alternative"]["wins"]
        # The prompt defines the order of the compact pair as actual, alternative.
        pairs = re.findall(r"胜场(?:数)?\s*(?:为|是)?\s*(\d+)\s*[对比]\s*(\d+)", analysis)
        pairs += re.findall(r"实战\s*(\d+)\s*胜[，,、\s]*备选\s*(\d+)\s*胜", analysis)
        if any((int(a), int(b)) != (actual, other) for a, b in pairs):
            issues.append(f"初测共 {sim['samples']} 组，实战 {actual} 胜，备选 {other} 胜，原点评胜场有误。")
    return issues


def saved_coaching(report: dict, path: str | Path) -> tuple[dict, dict]:
    """Read only the report JSON. Validate against recalculated local evidence."""
    page = Path(path).read_text(encoding="utf-8-sig")
    tag = '<script id="analysis-data" type="application/json">'
    _, sep, tail = page.partition(tag)
    if not sep:
        raise ValueError("复用报告缺少单座复盘数据")
    data = json.loads(tail.partition("</script>")[0])
    if not isinstance(data, dict):
        raise ValueError("复用报告格式错误")
    provider = data.get("analysisProvider")
    if not isinstance(provider, dict) or provider.get("type") != "llm" or not all(
        isinstance(provider.get(key), str) and provider[key] for key in ("provider", "model")
    ):
        raise ValueError("复用报告缺少在线模型来源")
    for key in ("gameId", "focusPlayer", "focusTeam", "seatNames", "levelRank", "ruleset"):
        if data.get(key) != report.get(key):
            raise ValueError(f"复用报告的 {key} 不一致")
    old, new = data.get("focusTurns"), report["focusTurns"]
    if not isinstance(old, list) or not new or len(old) != len(new):
        raise ValueError("复用报告与本座回合数不一致")
    updates = []
    for before, now in zip(old, new, strict=True):
        # Verification is deliberately excluded. Only the initial batch informed the model.
        if isinstance(before, dict) and "ruleSuggested" in before and isinstance(before.get("snapshot"), dict):
            original = before["ruleSuggested"]
            before = {**before, "suggested": original,
                      "snapshot": {**before["snapshot"], "suggestedPlay": original}}
        keys = ("turn", "player", "actual", "snapshot", "suggested", "alternatives", "legalCount",
                "onlyPass", "partnerAhead", "skippedFinish", "shadow", "rollout")
        if (not isinstance(before, dict) or any(before.get(k) != now.get(k) for k in keys)
                or before.get("ruleRating") != now["rating"] or before.get("ruleAnalysis") != now["analysis"]):
            raise ValueError(f"复用报告第 {now['turn']} 手的局面或初测不一致，请检查牌谱和 --samples")
        review = before.get("heldReview", before)
        if not isinstance(review, dict):
            raise ValueError("复用报告缺少原点评")
        updates.append({"turn": now["turn"], "rating": review.get("rating"), "analysis": review.get("analysis")})
    metadata = {"type": "llm", "model": provider["model"], "provider": provider["provider"],
                "reviewed": len(updates), "reused": True}
    return {"summary": data.get("summary"), "turns": updates}, metadata


def practice_picks(turns: list[dict]) -> list[dict]:
    """One distinct example per lesson, ranked by the smaller observed gap."""
    groups = {"试试备选": [], "保留打法": [], "意见分歧": [], "两批相反": []}
    for t in turns:
        check = t.get("verification")
        if not check or check["metric"] != "wins" or t.get("heldReview"):
            continue
        first = t["rollout"]
        if min(first["samples"], check["samples"]) < 32:
            continue
        a, b = ((r["alternative"]["wins"] - r["actual"]["wins"]) / r["samples"] for r in (first, check))
        if a * b < 0:
            group = "两批相反"
        elif min(abs(a), abs(b)) < 0.05:
            continue
        elif (t["rating"] == "bad") != (a > 0):
            group = "意见分歧"
        else:
            group = "试试备选" if a > 0 else "保留打法"
        groups[group].append((min(abs(a), abs(b)), abs(a), -t["turn"]))
    return [{"label": label, "turn": -max(candidates)[2]} for label, candidates in groups.items() if candidates]
