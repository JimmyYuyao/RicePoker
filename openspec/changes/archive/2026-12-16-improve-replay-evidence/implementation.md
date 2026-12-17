## 实施记录

2026-12-16 · Codex · Windows · 基线 `ca7f40a` 及工作区的 `integrate-deepseek-replay`。

- 说明文件：README.md、CHANGELOG.md、docs/复盘优化方案.md

### 1.1 D1 独立配对复验

- 修改：`rice_poker/guandan_rollout.py` 保持初测序列，新增固定的复验随机序列，记录仅实战赢、仅备选赢的次数。按是否已产生头游选择胜场或净升级，比较两批方向。`rice_poker/guandan_replay_agent.py` 新增 `--verify-samples`。
- 验证：在 `rice-compare-001` 随机桌的 `u002` 上运行 64 组初测和 256 组追加试打。逐手核对原报告。另用 `review-check-01` 到 `review-check-03` 四座位各跑 2 组初测和 3 组复验，和仅初测比较。补充 `tests/test_guandan_rollout.py`。
- 结果：35 手的初测、原动作、快照和 ScoreNet 选择均保留。21 手复验，18 手按胜场比较，3 手按净升级比较。三副额外牌谱的 402 手中 218 手有分支，184 手跳过复验。未改变原谱。

### 1.2 D2 核对事实和复用已有点评

- 修改：`rice_poker/guandan_review_evidence.py` 核对明确的无歧义三带对组成及胜场，匹配历史单座 HTML。`rice_poker/guandan_replay_agent.py` 保留原始规则建议，增加 `--reuse-review`，冲突点评回到规则原评并保留模型原话。
- 验证：复用上次 DeepSeek V4 Pro 的 35 手实际输出。`tests/test_guandan_coaching.py` 检查拒绝局面错配、禁用网络、模型修改评级时保留原建议，以及复用后仍可追溯原话。
- 结果：第 2 手牌型错误被识别，其余 34 手保留点评。第 114 手保留与模拟不同的策略意见。复验数据不进入请求。本次未新增在线调用。

### 1.3 D3 练习入口及说明

- 修改：`templates/guandan_replay_report.html` 新增四种入口、原文折叠、来源与双批结果，头游后切换净升级。更新 README、CHANGELOG 及独立方案。
- 验证：执行 README 的复用示例、Node 脚本语法检查和 `python -B -m unittest discover -s tests`。在本机浏览器用默认宽度和 390 像素视口核对页面。
- 结果：`out/replay-comparison/random-u002-coach.html` 已生成。导览落到第 98、10、114、26 手。第 125 手复验按净升级显示备选多 0.18 级。132 项离线测试通过。
