import unittest

from scripts.check_change import ARCHIVE, check, check_directory


class ChangeReviewTest(unittest.TestCase):
    def setUp(self):
        self.records = {
            "proposal": "记录任务",
            "design": "- D1 使用可追溯编号",
            "tasks": "- [x] 1.1 D1 检查任务",
            "implementation": (
                "- 说明文件：README.md、CHANGELOG.md\n\n"
                "### 1.1 检查\n- 修改：a.py\n- 验证：单测\n- 结果：通过"
            ),
            "review": (
                "## 审核记录\n- 日期：2026-12-14\n- 审核人：开发者\n- 类型：自审\n"
                "- 范围：全部\n- 发现：无\n- 复验：通过\n- 说明复核：运行示例成功\n"
                "- 遗留风险：无\n- 阻断项：0\n- 结论：通过"
            ),
        }

    def test_complete(self):
        self.assertEqual(check(self.records), [])

    def test_documentation_paths_and_explanation(self):
        original = self.records["implementation"]
        for declaration in ("", "README.md", "docs/README.md、CHANGELOG.md", "无需更新，", "无需更新，<理由>"):
            with self.subTest(declaration=declaration):
                self.records["implementation"] = original.replace("README.md、CHANGELOG.md", declaration)
                self.assertTrue(any("说明文件" in error for error in check(self.records)))
        self.records["implementation"] = original.replace("README.md、CHANGELOG.md", "无需更新，仅调整测试目录")
        self.assertEqual(check(self.records), [])

    def test_documentation_review_is_required_in_last_review(self):
        review = self.records["review"]
        for replacement in ("", "- 说明复核：待确认", "- 说明复核：<填写结果>"):
            self.records["review"] = review + "\n" + review.replace("- 说明复核：运行示例成功", replacement)
            self.assertIn("最后一次审核缺少说明复核结果", check(self.records))

    def test_archived_changes_match_their_workflow(self):
        for path in ARCHIVE.iterdir():
            if path.is_dir():
                with self.subTest(change=path.name):
                    self.assertEqual(check_directory(path), [])

    def test_missing_evidence_or_decision(self):
        self.records["tasks"] += "\n- [x] 1.2 D2 检查结果"
        errors = check(self.records)
        self.assertIn("1.2 缺少实施证据", errors)
        self.assertIn("1.2 未找到决策 D2", errors)

    def test_incomplete_or_repeated_tasks(self):
        self.records["tasks"] += "\n- [ ] 1.1 D1 未完成"
        self.assertIn("1.1 未完成", check(self.records))
        self.assertIn("1.1 重复任务", check(self.records))

    def test_latest_review_controls_result(self):
        passed = self.records["review"]
        blocked = passed.replace("阻断项：0", "阻断项：1").replace("结论：通过", "结论：需修改")
        self.records["review"] = passed + "\n" + blocked
        self.assertIn("仍有阻断项", check(self.records))
        self.assertIn("审核尚未通过", check(self.records))
        self.records["review"] += "\n" + passed
        self.assertEqual(check(self.records), [])

    def test_template_and_missing_review_do_not_pass(self):
        self.records["implementation"] = self.records["implementation"].replace("单测", "<待填写>")
        self.assertIn("1.1 缺少验证", check(self.records))
        del self.records["review"]
        self.assertIn("缺少 review.md", check(self.records))
