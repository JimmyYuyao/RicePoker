## 实施记录

2026-12-17 · Codex · Windows · 基线 `ca7f40a` 和工作区的 DeepSeek 接入、复验变更。

- 说明文件：README.md、CHANGELOG.md、docs/复盘优化方案.md

### 1.1 D1 固定余牌的双策略续打

- 修改：`rice_poker/guandan_rollout.py` 用裁判确认的当手状态构造 ScoreNet 观测，逐组比较两种动作和两种策略。`rice_poker/guandan_replay_agent.py` 增加 `--scorenet-samples` 与 `--scorenet-turns`。`templates/guandan_replay_report.html` 展示策略对照，允许按手号跳转。
- 验证：执行 README 自带 classic 示例，以及优化方案中的 128 组命令。真实 ONNX 推理，初测和复验与上次东家报告逐手对比。测试覆盖分支共享余牌、屏蔽后续记录、非法候选及加载失败。
- 结果：classic 的 13 个可选回合均生成对照。随机桌第 10、26、98、114、125 手各跑 128 组，共 2560 条分支，保留原 35 手证据。第 26 手规则续局为 44 对 37 胜，ScoreNet 为 29 对 49 胜。原有 DeepSeek 解释离线复用，未新增在线调用。

### 1.2 D2 本机个人复盘

- 修改：`rice_poker/guandan_history.py` 扫描人机保存目录，核验已结束对局和真人来源，按实际牌谱内容去重。`templates/guandan_history.html` 提供四项指标、前后段对照、逐副筛选和手号跳转。`tests/test_guandan_history.py` 覆盖重复副号、错误输入、强制动作和本机链接。
- 验证：使用 `python -B -m rice_poker.guandan_history out/manual-check --demo --output-dir out/replay-comparison/history-demo`，逐手核对链接。测试空目录、损坏文件、来源不符与未终局。
- 结果：26 份测试文件排除 13 份重复，13 副含 133 次决策和 112 次被迫过牌。所有手号均匹配本座可选动作。未把测试数据当作用户习惯。

### 1.3 D3 桌面入口和说明

- 修改：`rice_poker/guandan_play.py` 在人机结算后开放个人复盘和 AI 续局对照。独立进程负责生成，完成后打开浏览器。更新说明与优化方案。
- 验证：虚拟环境下运行 `python -B -m unittest discover -s tests`，Qt 使用 offscreen。浏览器检查桌面与 390 像素视口，验证选段、筛选、翻页、南家第 38 手、东家第 26 手和第 125 手。两份模板均通过 Node 语法检查。
- 结果：138 项测试通过，Qt 960 × 640 下完成结算与后台生成个人复盘。个人页和双策略页在窄屏均无横向溢出。
