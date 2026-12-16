## 实施记录

2026-12-14 Codex 在基线 `2ecf2e5` 上实现，命令均在 Windows 项目根目录执行。

- 说明文件：README.md、CHANGELOG.md

### 1.1 D1 同牌自对弈

- 修改：从 `rice_poker/guandan_human.py` 提取人机和实验共用的场景、提交函数。`rice_poker/guandan_compare.py` 以固定种子为各座创建独立随机流，检查两桌发牌条件，模型出错即停止。
- 验证：用真实 ScoreNet 重复运行 `python -B -m rice_poker.guandan_compare --seed rice-compare-001 --pairs 50 --output-dir out/replay-comparison`。用单测确认建议开关不改变随机动作，非法模型索引会被拒绝。另用裁判回读两份 JSON。
- 结果：同为南家首出、打 2、手牌逐座相同。ScoreNet 桌 87 次行动，B 队升 2 级。随机桌 140 次行动，A 队升 2 级。两次执行结果一致。

### 1.2 D2 决策证据和复盘展示

- 修改：`guandan_replay_agent.py` 统计可选决策、过牌类型、搭档配合和走完机会。新增对照页，扩展单座模板。对随机桌独立计算 ScoreNet 的选择，在复制的裁判上验证当手可结束的分支。
- 验证：核对 8 份单座报告的 227 次行动及 2457 处手牌图片引用。用无头 Chrome 检查桌面与 390 像素视口，逐项切换全桌和四座案例，并验证 `random-u001.html#turn-127`。单测重构替换动作后的原谱前缀，独立核对终局。
- 结果：随机桌 82 次可选决策中有 59 次选择不同。第 127 手打出红桃 8，A 队可双上升 3 级，原局升 2 级。第 136 手打出同一张牌仍升 2 级。全桌和分座共 164 次案例定位均通过。

### 1.3 D3 换队验证与文档

- 修改：增加换队实验、`comparison.json`、`tests/test_guandan_compare.py` 和 README、更新日志中的可复现实例及指标说明。
- 验证：按 README 运行 50 组独立发牌，每组交换策略各打一局。核对逐局胜队与汇总值。运行 `python -B -m unittest discover -s tests` 及文档链接检查。
- 结果：ScoreNet 98 胜，随机策略 2 胜。48 组 AI 双胜、2 组各胜一局、0 组 AI 双负。114 项测试全部通过，96 个本地链接有效。生成物保留在忽略目录 `out/replay-comparison`。
