"""Local checks for claims in a single-seat review. Never infer an opponent's cards."""

import json
import re
from collections import Counter
from pathlib import Path

from .guandan_llm_match import play_signature
from .guandan_referee import TYPE_NAMES, analyze_candidates, parse_card, point_value, split_cards
from .guandan_table import endgame_costs, fast_legal_plays


COACHING_VERSION = 2


def review_options(turn: dict) -> list[dict]:
    """Stable IDs refer to local moves only, including the sampled move when available."""
    if turn["legalCount"] < 2:
        return []
    actual = play_signature(turn["actual"])
    candidates = [(turn.get("rollout") or {}).get("move"), turn.get("shadow"),
                  turn.get("ruleSuggested", turn["suggested"])]
    candidates.extend(item["play"] for item in turn["alternatives"])
    options = []
    seen = {actual[:2]}
    for play in candidates:
        if not play:
            continue
        action, cards, kind = play_signature(play)
        if (action, cards) in seen:
            continue
        seen.add((action, cards))
        options.append({"action": action, "cards": list(cards), "declaredType": kind})
    return options


def after_play(hand: list[str], move: dict, level: str) -> dict:
    """Count duplicates and wilds exactly once. Leading out still requires the lead."""
    left = list(hand)
    for card in move["cards"]:
        left.remove(card)
    plain, wild = split_cards(left, level)
    kinds = sorted({TYPE_NAMES[item.kind] for item in analyze_candidates(left, level)})
    return {"count": len(left), "ranks": dict(Counter(c.rank for c in plain)), "wild": wild,
            "oneLead": kinds}


def count_higher(snap: dict, value: int, level: str) -> int:
    return sum(r["count"] for r in snap["recorder"]["ranks"]
               if not r.get("isHeartLevel") and point_value(r["rank"], level) > value)


def prepare_structure(turn: dict, level: str, players: list[str], partner: str | None) -> None:
    """Describe each legal remainder before the coach chooses a comparison."""
    options = review_options(turn)
    if not options:
        return
    snap = turn["snapshot"]
    counts = snap["remainingCounts"]
    seat = players.index(turn["player"])
    following = players[seat + 1:] + players[:seat]
    next_uid = next((p for p in following if counts[p]), None)
    turn["nextOpponentSingle"] = bool(next_uid and next_uid != partner and counts[next_uid] == 1)
    hand = snap["hand"]
    if len(hand) > 16:
        return
    moves = [turn["actual"], *options]
    try:
        costs = endgame_costs(hand, moves, level, max_states=4096)
    except TimeoutError:
        costs = [None] * len(moves)
    # Group by the actual sequence, not by suits. A second copy may keep a run intact.
    shapes = []
    for lead in fast_legal_plays(hand, None, level):
        a = lead["analysis"]
        kind = a["kind"]
        if kind in ("straight", "straight_flush"):
            name = TYPE_NAMES[kind] + " " + "–".join((a["sequence"][0], a["sequence"][-1]))
        elif kind in ("bomb", "four_jokers"):
            name = TYPE_NAMES[kind] + " " + str(a.get("primaryRank") or "")
        else:
            continue
        shapes.append((name.strip(), Counter(lead["cards"])))
    original = {name for name, _ in shapes}
    turn["structure"] = []
    for move, cost in zip(moves, costs, strict=True):
        left = Counter(hand) - Counter(move["cards"])
        kept = {name for name, group in shapes if group <= left}
        turn["structure"].append({"move": move, "leads": cost, "kept": sorted(kept),
                                  "lost": sorted(original - kept)})


def structure_for(turn: dict, move: dict) -> dict:
    return next((row for row in turn.get("structure", [])
                 if play_signature(row["move"]) == play_signature(move)), {})


def lead_fact(turn: dict, move: dict) -> str:
    a = structure_for(turn, turn["actual"]).get("leads")
    b = structure_for(turn, move).get("leads")
    if a is None or b is None:
        return ""
    result = f"两种走法最少都还需 {a} 手" if a == b else f"实战最少还需 {a} 手，对照 {b} 手"
    return "若此后能连续领牌，" + result + "。"


def single_risk(turn: dict, move: dict, level: str) -> str:
    """Only the next active seat can go out immediately without intervening actions."""
    snap = turn["snapshot"]
    previous = snap["previousPlay"]
    if not turn.get("nextOpponentSingle") or not previous or len(previous["cards"]) != 1:
        return ""
    if sorted((len(turn["cards"]), len(move["cards"]))) != [0, 1]:
        return ""
    rank = parse_card((turn["cards"] or move["cards"])[0]).rank
    low = point_value(parse_card(previous["cards"][0]).rank, level)
    high = point_value(rank, level)
    blocked = [r["rank"] for r in snap["recorder"]["ranks"] if r["count"] and not r.get("isHeartLevel")
               and low < point_value(r["rank"], level) <= high]
    larger = [r["rank"] for r in snap["recorder"]["ranks"] if r["count"] and not r.get("isHeartLevel")
              and point_value(r["rank"], level) > high]
    def name(r):
        return {"BJ": "大王", "SJ": "小王", level: "级牌" + level}.get(r, r)
    if len(blocked) == 1:
        detail = f"只有他剩的是 {name(blocked[0])}，出 {name(rank)} 才能比过牌多挡这一手。"
    elif blocked:
        detail = f"相比过牌，出 {name(rank)} 能多挡住 " + "、".join(map(name, blocked)) + "。"
    else:
        detail = f"相比过牌，出 {name(rank)} 没有多挡住任何未见点数。"
    if len(larger) == 1:
        detail += f"若他剩的是 {name(larger[0])}，出 {name(rank)} 也挡不住。"
    elif larger:
        detail += f"未见牌里仍有 {count_higher(snap, high, level)} 张单牌能压过它。"
    return "下家对手只剩一张。" + detail


def comparison_facts(turn: dict, move: dict, level: str) -> list[str]:
    """Derive contrasts from this seat's snapshot, without assuming who holds unseen cards."""
    snap, actual = turn["snapshot"], turn["actual"]
    hand = snap["hand"]
    first = after_play(hand, actual, level)
    other = after_play(hand, move, level)
    names = {"BJ": "大王", "SJ": "小王", level: f"级牌{level}"}
    facts = [s for s in (lead_fact(turn, move), single_risk(turn, move, level)) if s]
    for label, play in (("实战", actual), ("对照", move)):
        profile = structure_for(turn, play)
        for key, word in (("kept", "仍可组成"), ("lost", "余牌无法再组成")):
            if profile.get(key):
                facts.append(label + word + "、".join(profile[key]))
    for label, after in (("实战", first), ("对照", other)):
        if not after["count"]:
            facts.append(f"{label}可直接出完")
        elif after["oneLead"]:
            facts.append(f"{label}余牌可一次领出（{'或'.join(after['oneLead'])}）")
    if first["wild"] != other["wild"]:
        facts.append(f"逢人配剩余张数：实战 {first['wild']}，对照 {other['wild']}")
    plain, _ = split_cards(hand, level)
    groups = Counter(c.rank for c in plain)
    for rank, count in groups.most_common():
        a, b = first["ranks"].get(rank, 0), other["ranks"].get(rank, 0)
        if count < 2 or a == b or max(a, b) < 2:
            continue
        name = names.get(rank, rank)
        facts.append(f"原有 {count} 张{name}，实战留 {a} 张，对照留 {b} 张")
    singles = []
    for play in (actual, move):
        if len(play["cards"]) != 1:
            continue
        rank = parse_card(play["cards"][0]).rank
        value = point_value(rank, level)
        singles.append((value, names.get(rank, rank)))
    if len(singles) == 2 and singles[0][0] != singles[1][0]:
        low, high = sorted(singles)
        facts.append(f"单张大小：{high[1]} 高于 {low[1]}")
    for value, rank in sorted(set(singles), reverse=True):
        higher = count_higher(snap, value, level)
        facts.append(f"未见牌中比{rank}大的单张有 {higher} 张（未计炸弹）")
    if turn["partnerAhead"] and (actual["action"] == "pass" or move["action"] == "pass"):
        left = snap["remainingCounts"][snap["previousPlay"]["player"]]
        facts.append(f"搭档暂时领先，还剩 {left} 张")
    if first["count"] != other["count"] and not facts:
        facts.append(f"实战余 {first['count']} 张，对照余 {other['count']} 张")
    return facts


def teaching_point(turn: dict, move: dict, level: str, partner: str | None) -> str:
    """A concrete, reproducible consequence of this pair, even when the prose is held."""
    snap = turn["snapshot"]
    left = snap["remainingCounts"]
    opponents = [n for uid, n in left.items() if uid not in (turn["player"], partner) and n]
    actual, other = turn["cards"], move["cards"]
    risk = single_risk(turn, move, level)
    if risk and not turn["partnerAhead"]:
        return risk
    if move.get("declaredType") == "straight" and len(actual) == 1:
        profile = structure_for(turn, turn["actual"])
        runs = [name for name in profile.get("kept", []) if name.startswith("顺子")]
        if runs:
            return f"实战后还能组成{'、'.join(runs)}。领顺子能一次送走五张，也要看会拆开哪些对子。"
    if not snap["previousPlay"] and 1 in opponents and min(len(actual), len(other)) == 1 < max(len(actual), len(other)):
        group = turn["actual"] if len(actual) > 1 else move
        kind = TYPE_NAMES[group["declaredType"]]
        higher = count_higher(snap, point_value(parse_card((actual if len(actual) == 1 else other)[0]).rank, level), level)
        risk = "领单可能让他接走" if higher else "未见牌中已没有更大的单张"
        return f"有对手只剩一张。{risk}，领{kind}则能让他这一轮接不上。"
    if turn["partnerAhead"] and (not actual or not other):
        count = left[snap["previousPlay"]["player"]]
        return f"搭档暂时领先，手里还有 {count} 张。你过牌后，若其他人也都过，下一轮由搭档领出。"
    def name(rank):
        return {"BJ": "大王", "SJ": "小王", level: f"级牌 {level}"}.get(rank, rank)

    if len(actual) == len(other) == 1:
        a, b = (parse_card(cards[0]).rank for cards in (actual, other))
        if a == b:
            return ""
        plain, _ = split_cards(snap["hand"], level)
        ranks = Counter(c.rank for c in plain)
        for pair, single in ((a, b), (b, a)):
            if ranks[pair] == 2 and ranks[single] == 1 and f"{level}H" not in actual + other:
                return (f"出 {name(single)} 可保住一对 {name(pair)}，出 {name(pair)} 则拆对。"
                        "再拿到领出权时，保留的对子可以一起走。")
        low, high = sorted((a, b), key=lambda rank: point_value(rank, level))
        higher = count_higher(snap, point_value(high, level), level)
        if not higher:
            return f"未见牌里已没有比 {name(high)} 更大的单张。出 {name(low)} 可以把它留到下一轮，但这轮可能被接走。"
    return ""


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
        if actual == other and re.search(r"(?:胜率|胜场)(?:明显|显著|更|较|略|有)?(?:高于|低于|更高|更低|占优|领先|落后|提升|下降|高出)", analysis):
            issues.append("初测双方胜场相同，不能据此判断哪一手胜率更高。")
    return issues


def check_remainders(turn: dict, move: dict, analysis: str, contrast: str, level: str) -> list[str]:
    """Check explicit consequences against the appropriate branch, including Chinese card names."""
    issues = []
    snap = turn["snapshot"]
    for label, action, text in (("实战", turn["actual"], analysis), ("对照", move, contrast)):
        plan = structure_for(turn, action)
        text = re.sub(r"\s+", "", text)
        cost = plan.get("leads")
        claims = re.findall(r"(?:余牌)?手数(?:从\d+手)?(?:可)?(?:减至|增至|降到|为)(\d+)手", text)
        if claims and any(int(n) != cost for n in claims):
            issues.append(f"{label}的最少剩余手数无法核实。" if cost is None else
                          f"若能连续领牌，{label}最少还需 {cost} 手，原点评的余牌手数有误。")
        if len(action["cards"]) != 1:
            continue
        rank = parse_card(action["cards"][0]).rank
        name = {"BJ": "大王", "SJ": "小王"}.get(rank, rank)
        value = point_value(rank, level)
        higher = count_higher(snap, value, level)
        if higher and re.search(rf"(?<![0-9]){name}(?:是|作为|为)最大(?:的)?单张", text):
            issues.append(f"仍有 {higher} 张比 {name} 大的单张未见。")
        if turn.get("nextOpponentSingle") and not higher:
            direct = rf"{name}(?:可能|会|能)被(?:其|他|下家|报单对手)(?:直接)?(?:接走|压过)"
            hypothetical = rf"若他剩的是?{name}或更大[，,](?:可能|可以|就能)接走"
            if re.search(direct, text) or re.search(hypothetical, text):
                issues.append(f"下家只剩一张，未见牌中没有比 {name} 大的单张，同点也不能接走。")
        if re.search(r"(?:无人能压|没人能压|没有人能压|绝对无人可接)", text):
            issues.append("单张大小不能排除炸弹，不能断言无人能压。")
    return issues


def checked_explanation(turn: dict, item: dict, rating: str, level: str) -> tuple[dict, list[str]]:
    """Choose by a one-based ID, never by model-provided cards or results."""
    options = review_options(turn)
    if not options:
        return {}, []
    number = turn["turn"]
    index = item.get("option")
    if type(index) is not int or not 1 <= index <= len(options):
        raise RuntimeError(f"在线复盘第 {number} 手对照编号无效")
    move = options[index - 1]
    fields = {}
    for key in ("contrast", "lesson"):
        value = item.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise RuntimeError(f"在线复盘第 {number} 手缺少有效的 {key}")
        fields[key] = " ".join(value.split())
    highlight = item.get("highlight", False)
    if type(highlight) is not bool:
        raise RuntimeError(f"在线复盘第 {number} 手的优质标记无效")
    facts = comparison_facts(turn, move, level)
    fields.update(option=index, move=move, facts=facts,
                  highlight=highlight and rating == "good" and not turn["skippedFinish"])
    issues = check_remainders(turn, move, item["analysis"], fields["contrast"], level)
    text = item["analysis"] + fields["contrast"] + fields["lesson"]
    actual_plan = structure_for(turn, turn["actual"])
    other_plan = structure_for(turn, move)
    a, b = actual_plan.get("leads"), other_plan.get("leads")
    comparison = re.sub(r"\s+", "", item["analysis"] + "。" + fields["contrast"])
    change = r"(?<!不)(?<!没)(?<!未)(?<!不能)(?:减少(?:剩余|出牌|余牌)?手数|[多少](?:了)?[一二两三四五\d]+手(?!牌))"
    if re.search(change, comparison):
        if a is None or b is None:
            issues.append("本手未完成最少手数计算，不能把张数变化直接当成手数变化。")
        elif a == b:
            issues.append(lead_fact(turn, move) + "原点评声称手数发生变化。")
        else:
            for label, gap in (("实战", a - b), ("备选|对照|改法", b - a)):
                wrong = "少" if gap > 0 else "多"
                if re.search(rf"(?:{label})(?:比(?:实战|备选|对照))?(?:余牌|还要|还需|要)?{wrong}了?[一二两三四五\d]+手", comparison):
                    issues.append(lead_fact(turn, move) + "原点评写反了手数差。")
    for label, plan in (("实战", actual_plan), ("对照", other_plan)):
        if plan.get("leads") is None:
            continue
        claimed = re.findall(rf"{label}(?:余牌)?最少(?:还)?(?:需|要)(\d+)手", comparison)
        if any(int(n) != plan["leads"] for n in claimed):
            issues.append(lead_fact(turn, move) + "原点评写错了最少手数。")
    if actual_plan:
        for kind in ("顺子", "炸弹"):
            kept = [s for s in actual_plan["kept"] if s.startswith(kind)]
            lost = [s for s in actual_plan["lost"] if s.startswith(kind)]
            # A statement about the alternative must not be attributed to the actual play.
            specific = item["analysis"] + "。" + "。".join(re.findall(r"实战[^。]*", fields["contrast"]))
            if kept and not lost and re.search(rf"(?<!不)(?<!未)拆(?:散|掉|开)了?(?:原有的?)?{kind}", specific):
                issues.append(f"实战余牌仍可组成{'、'.join(kept)}，原点评称拆散了{kind}。")
    if len({item["analysis"].strip(), fields["contrast"], fields["lesson"]}) != 3:
        issues.append("实战理由、对照与练习重复，未能说明选择差异。")
    if re.search(r"(?:可|能|会|就|了|将|^)(?:必胜|稳赢|一定能赢|确保牌权|确保拿到牌权)", text):
        issues.append("点评对后续结果作了确定性断言，牌谱无法支持。")
    if len(turn["cards"]) == 1:
        snap = turn["snapshot"]
        rank = parse_card(turn["cards"][0]).rank
        higher = count_higher(snap, point_value(rank, level), level)
        if higher and re.search(r"对手(?:手中)?没有更大(?:的)?单张", item["analysis"]):
            issues.append(f"仍有 {higher} 张更大的单张未见，无法断定对手没有。")
        plain, wild = split_cards(snap["hand"], level)
        count = sum(card.rank == rank for card in plain)
        if not wild and count == 1 and re.search(rf"拆(?:散|掉|开)(?:了)?(?:一?对{rank}|{rank}对)(?![0-9])", item["analysis"]):
            issues.append(f"出牌前只有一张 {rank}，这手没有拆掉该点数的对子。")
    for card in set(turn["cards"] + move["cards"]):
        rank = parse_card(card).rank
        if f"{card}是最大单张" in text and count_higher(turn["snapshot"], point_value(rank, level), level):
            issues.append(f"未见牌中还有比 {card} 更大的单张。")
    if len(turn["cards"]) == len(move["cards"]) == 1:
        for card, compared in ((turn["cards"][0], move["cards"][0]), (move["cards"][0], turn["cards"][0])):
            if point_value(parse_card(card).rank, level) >= point_value(parse_card(compared).rank, level):
                continue
            if re.search(rf"(?<![A-Z0-9]){card}(?:的)?(?:单张|点数|牌面)?(?:比{compared})?更[大高]", text):
                issues.append(f"按本副级牌比较单张，{card} 小于 {compared}。")
    if rating == "good" and re.search(r"实战[^。]{0,16}浪费", fields["contrast"]) and "但" not in fields["contrast"]:
        issues.append("模型认可实战，但换法说明批评了同一选择，未交代这样打的收益。")
    sim = turn.get("rollout") or {}
    if sim.get("alternative") and play_signature(sim["move"]) != play_signature(move):
        if re.search(r"胜场|模拟|试打|胜率|净升级", fields["contrast"]):
            issues.append("所选对照没有参加初测，不能用其他动作的试打结果评价它。")
    return fields, issues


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
    version = provider.get("reviewVersion", 1)
    if version not in (1, COACHING_VERSION):
        raise ValueError("复用报告的点评版本不支持")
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
        item = {"turn": now["turn"], "rating": review.get("rating"), "analysis": review.get("analysis")}
        options = review_options(now) if version == COACHING_VERSION else []
        if options:
            coaching = review.get("coaching")
            if not isinstance(coaching, dict):
                raise ValueError(f"复用报告第 {now['turn']} 手缺少结构化点评")
            item.update({k: coaching.get(k) for k in ("option", "contrast", "lesson", "highlight")})
            index = item["option"]
            if (type(index) is not int or not 1 <= index <= len(options)
                    or coaching.get("move") != options[index - 1]):
                raise ValueError(f"复用报告第 {now['turn']} 手的对照动作不一致")
        updates.append(item)
    metadata = {"type": "llm", "model": provider["model"], "provider": provider["provider"],
                "reviewed": len(updates), "reused": True}
    if version == COACHING_VERSION:
        metadata["reviewVersion"] = version
    return {"summary": data.get("summary"), "turns": updates}, metadata


def practice_picks(turns: list[dict]) -> list[dict]:
    """One distinct example per lesson, ranked by the smaller observed gap."""
    groups = {"试试备选": [], "保留打法": [], "意见分歧": [], "两批相反": []}
    for t in turns:
        check = t.get("verification")
        if not check or check["metric"] != "wins" or t.get("heldReview"):
            continue
        first = t["rollout"]
        if t.get("coaching") and play_signature(t["coaching"]["move"]) != play_signature(first["move"]):
            continue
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
