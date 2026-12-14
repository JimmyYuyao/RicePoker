## 实施记录

2026-12-14 · Codex · 基线 `c2a5885` · 本地工作区

### 1.1 初始化流程

- 修改：用 OpenSpec 2.4.1 执行 `init --tools none --language zh-CN --scope project`、`schema fork spec-driven ricepoker`，配置 `openspec/config.yaml` 和 `openspec/schemas/ricepoker/` 下的六阶段模板。无全局助手配置变更。
- 验证：`openspec schema validate ricepoker`、`openspec status --change adopt-development-workflow` 和 `openspec instructions apply --change adopt-development-workflow --json`。
- 结果：schema 有效。规划阶段状态为 4/6，实施可写，审核等待实施记录。官方 CLI 识别出三项任务。

### 1.2 开发手册与实例

- 修改：在 README.md 增加入口，`openspec/README.md` 记录从建项到审核、复验和回退的操作。用默认 schema 创建 `refresh-card-faces`。
- 验证：读取 `openspec instructions review --change refresh-card-faces --json`，核对变更路径、默认模板、决策与任务。
- 结果：项目使用 ricepoker 工作流，审核产物依赖实施记录。牌面实例中 D1、D2、D3 可追溯到四项任务。

### 1.3 归档前检查

- 修改：`scripts/check_change.py` 和 `tests/test_check_change.py` 覆盖任务编号、决策引用、完成状态、对应实施证据及最近一轮审核。
- 验证：`python -B -m unittest discover -s tests -p test_check_change.py`。在牌面变更尚未写入实施和审核时执行检查器。
- 结果：5 个用例均通过，未完成的变更退出码为 1，提示缺少 implementation.md 和 review.md。检查器不修改变更。
