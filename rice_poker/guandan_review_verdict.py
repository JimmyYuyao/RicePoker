"""Player-facing judgments. Preserve original engine/coach ratings for audit and reuse."""

from collections import Counter

from .guandan_review_evidence import lead_fact, teaching_point


LABELS = {
    "excellent": "精彩出牌", "reasonable": "合理出牌", "consider": "值得推敲",
    "improve": "建议改进", "disputed": "策略分歧", "forced": "无需评价",
}


def leaders(row: dict) -> set[int]:
    peak = max(row["values"])
    return {i for i, value in enumerate(row["values"]) if value == peak}


def verdict(turn: dict) -> dict:
    """Thresholds are presentation heuristics, never a claim of statistical significance."""
    def result(code, reason, strength=0):
        return {"code": code, "label": LABELS[code], "reason": reason, "strength": strength}

    if turn["legalCount"] < 2:
        return result("forced", "只能过牌。" if turn["onlyPass"] else "只有一种合法出法。")
    if not turn.get("study"):
        return result("consider", "没有可核对的不同出法。")
    study = turn["study"]
    target = study["target"]
    rows = study["rows"]
    exact = [r for r in rows if r["batch"] == "exact"]
    usable = exact or [r for r in rows if r["samples"] >= 32]
    # Each row compares the same candidates. Policy ranks can disagree even when
    # both policies prefer the coach's suggestion to the actual play.
    for batch in ("exact", "policyStudy"):
        pair = [r for r in usable if r["batch"] == batch]
        if len(pair) == 2 and not leaders(pair[0]) & leaders(pair[1]):
            return result("disputed", "同一批余牌换策略续打，领先的出法不同。")
    gaps = [(r["values"][target] - r["values"][0]) / r["samples"] for r in usable]
    if gaps and min(gaps) < 0 < max(gaps):
        return result("disputed", "各批结果方向相反，换法的收益不稳定。")
    if turn.get("heldReview"):
        return result("consider", "原点评有可核对的矛盾，请按本地牌谱与余牌判断。")
    note = turn.get("coaching", {})
    bad = turn["rating"] == "bad"
    margin = 0.05 if study["metric"] == "wins" else 0.1
    gap = min(map(abs, gaps), default=0)
    corroborated = bool(exact or len({r["batch"] for r in usable}) >= 2)
    if gaps and gap > 0 and (exact or gap >= margin) and bad != (gaps[0] > 0):
        return result("disputed", "试打倾向实战，原评倾向换法。" if bad else "原评认可实战，试打更偏向换法。", gap)
    if gaps and gap < margin and (bad or note.get("highlight") or gap == 0):
        return result("consider", "有一组结果持平或差距较小，保留两种选择。", gap)
    if turn["skippedFinish"]:
        return result("improve", "本手有一次出完的合法选择，实战未走完。", gap)
    a, b = study["leads"][0], study["leads"][target]
    shorter = a is not None and b is not None and a < b
    evidence = "枚举" if exact else "多批试打"
    if bad:
        if corroborated and gap >= margin:
            return result("improve", evidence + "支持改法，请同时考虑换牌代价。", gap)
        if not rows and note and a is not None and b is not None and a > b and not turn["snapshot"]["previousPlay"]:
            return result("improve", "改法可缩短连续领出时的收尾路线，尚未试打。")
        return result("consider", "已有其他合法选择，支持换法的证据仍有限。")
    if note.get("highlight") and ((corroborated and gap >= margin) or (not rows and shorter)):
        return result("excellent", evidence + "支持实战，这手值得保留。" if rows else "实战保留了更短的收尾路线。", gap)
    return result("reasonable", "这手有可解释的收益，可以结合对照再看。", gap)


def flagged(turn: dict) -> bool:
    """Keep offline rule flags as review leads, never count a dispute as a mistake."""
    code = turn.get("verdict", {}).get("code")
    return code == "improve" or (turn["rating"] == "bad" and code in (None, "consider")
                                 and "ruleRating" not in turn)


def assess_report(report: dict) -> None:
    turns = report["focusTurns"]
    for t in turns:
        t["verdict"] = verdict(t)
        study = t.get("study")
        if study:
            move = study["moves"][study["target"]]
            point = teaching_point(t, move, report["levelRank"], report["partner"])
            if point:
                t["tableRead"] = point
            study["leadFact"] = lead_fact(t, move)
    counts = Counter(t["verdict"]["code"] for t in turns)
    report["verdictCounts"] = dict(counts)
    d = report["decisions"]
    parts = [f"本副有 {d['choices']} 次可选决策。"]
    if d["partnerAhead"]:
        parts.append(f"{d['partnerAhead']} 次能接搭档的牌，实际压过 {d['partnerOvertakes']} 次。")
    picks = []
    for code, title in (("improve", "试试改法"), ("excellent", "保留打法"),
                        ("disputed", "策略分歧"), ("consider", "值得推敲")):
        cases = [t for t in turns if t["verdict"]["code"] == code]
        if not cases:
            continue
        # Never rank a net-level difference against a win-rate difference.
        best = max(cases, key=lambda t: (
            bool(t.get("study", {}).get("enumeration", {}).get("completed")),
            bool(t.get("tableRead")), not t["snapshot"]["finishOrder"],
            t["verdict"]["strength"], -t["turn"]))
        number = best["turn"]
        picks.append({"label": title, "turn": number})
        if code in ("improve", "excellent"):
            cue = best.get("tableRead") or best.get("study", {}).get("leadFact") or best["verdict"]["reason"]
            if cue:
                parts.append(f"第 {number} 手，{cue}")
    if counts["disputed"]:
        parts.append(f"有 {counts['disputed']} 手存在分歧，单列讨论。")
    report["reviewSummary"] = "".join(parts)
    report["reviewPicks"] = picks
