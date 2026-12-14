"""Check RicePoker's evidence and review convention before OpenSpec archive."""

from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

RECORDS = ("proposal", "design", "tasks", "implementation", "review")
TASK = re.compile(r"- \[([xX ])\] (\d+\.\d+) (D\d+) (.+)")
ARCHIVE = Path(__file__).resolve().parents[1] / "openspec" / "changes" / "archive"
# Keep the four existing audit trails intact. A new change cannot opt out by name.
PRE_DOC_ARCHIVES = {
    ARCHIVE / "2026-12-14-adopt-development-workflow",
    ARCHIVE / "2026-12-14-refresh-card-faces",
    ARCHIVE / "2026-12-14-unify-guandan-engine",
    ARCHIVE / "2026-12-14-play-against-local-ai",
}


def field(text: str, key: str) -> str:
    match = re.search(rf"^- {key}：[ \t]*(.+)$", text, re.MULTILINE)
    if not match or "<" in match[1]:
        return ""
    return match[1].strip()


def check_documentation(implementation: str, review: str) -> list[str]:
    errors = []
    header = re.split(r"^### ", implementation, maxsplit=1, flags=re.MULTILINE)[0]
    docs = field(header, "说明文件")
    if not docs or len(re.findall(r"^- 说明文件：", header, re.MULTILINE)) != 1:
        errors.append("实施记录应在任务前填写一行说明文件")
    elif docs.startswith("无需更新"):
        reason = docs.removeprefix("无需更新").strip(" ，,。:：")
        if reason in {"", "无", "待填写", "待确认", "具体原因"}:
            errors.append("无需更新说明文件时须写明具体原因")
    else:
        paths = {item.strip(" `") for item in re.split(r"[、,，]", docs)}
        for name in ("README.md", "CHANGELOG.md"):
            if name not in paths:
                errors.append(f"说明文件缺少 {name}")
    if (len(re.findall(r"^- 说明复核：", review, re.MULTILINE)) != 1
            or field(review, "说明复核").strip("。") in {"", "无", "待复核", "待确认", "待填写"}):
        errors.append("最后一次审核缺少说明复核结果")
    return errors


def check(records: dict[str, str], *, require_docs: bool = True) -> list[str]:
    errors = [f"缺少 {key}.md" for key in RECORDS if not records.get(key, "").strip()]
    if errors:
        return errors

    decisions = re.findall(r"^- (D\d+) .+", records["design"], re.MULTILINE)
    if len(set(decisions)) != len(decisions):
        errors.append("决策编号重复")

    tasks = set()
    for line in records["tasks"].splitlines():
        if not re.match(r"^\s*[-*+]\s*\[", line):
            continue
        match = TASK.fullmatch(line.strip())
        if not match:
            errors.append(f"任务格式有误：{line}")
            continue
        mark, number, decision, _ = match.groups()
        if mark.lower() != "x":
            errors.append(f"{number} 未完成")
        if decision not in decisions:
            errors.append(f"{number} 未找到决策 {decision}")
        if number in tasks:
            errors.append(f"{number} 重复任务")
        tasks.add(number)
    if not tasks:
        errors.append("缺少任务")

    evidence = set()
    for block in re.split(r"^### ", records["implementation"], flags=re.MULTILINE)[1:]:
        number = block.split(maxsplit=1)[0] if block.strip() else ""
        if number not in tasks or number in evidence:
            errors.append(f"未匹配或重复的实施条目 {number}")
        evidence.add(number)
        for key in ("修改", "验证", "结果"):
            if not field(block, key):
                errors.append(f"{number} 缺少{key}")
    for number in sorted(tasks - evidence):
        errors.append(f"{number} 缺少实施证据")

    # Append one complete section per review. Historical rejections remain on file.
    reviews = re.split(r"^## 审核记录[ \t]*$", records["review"], flags=re.MULTILINE)
    if len(reviews) < 2:
        return errors + ["缺少审核记录标题"]
    review = reviews[-1]
    if require_docs:
        errors.extend(check_documentation(records["implementation"], review))
    for key in ("日期", "审核人", "类型", "范围", "发现", "复验", "遗留风险", "阻断项", "结论"):
        if not field(review, key) or len(re.findall(rf"^- {key}：", review, re.MULTILINE)) != 1:
            errors.append(f"审核字段缺失或重复：{key}")
    try:
        date.fromisoformat(field(review, "日期"))
    except ValueError:
        errors.append("审核日期无效")
    if field(review, "类型") not in {"自审", "独立审核"}:
        errors.append("需说明审核类型")
    if field(review, "阻断项") != "0":
        errors.append("仍有阻断项")
    if field(review, "结论") != "通过":
        errors.append("审核尚未通过")
    return errors


def check_directory(path: Path) -> list[str]:
    records = {}
    for key in RECORDS:
        source = path / f"{key}.md"
        if source.is_file():
            records[key] = source.read_text(encoding="utf-8")
    errors = check(records, require_docs=path.resolve() not in PRE_DOC_ARCHIVES)
    if not any((path / "specs").rglob("spec.md")):
        errors.append("缺少规格增量")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("change", type=Path, help="变更目录，例如 openspec/changes/refresh-card-faces")
    path = parser.parse_args().change
    errors = check_directory(path)
    if errors:
        print("\n".join(errors))
        return 1
    print(f"{path.name} 记录检查通过。仍需执行 OpenSpec 严格校验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
