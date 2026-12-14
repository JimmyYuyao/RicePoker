## 实施记录

2026-12-14，Codex。基线为 `c2a5885` 和本地已归档的开发流程与牌面变更。本次实现位于工作区，未提交。原始观察见[调研报告](../../../../docs/RicePoker-调研与优化方案.md)。验证环境为 Windows 和 Python 3.12.6，所有对局均离线运行。

### 1.1 D1 单步裁判、借风与贡牌

- 修改：`rice_poker/guandan_referee.py` 统一单局读取和行动校验，加入 `start / apply / snapshot / finish`。行动被拒时保留牌局。新谱写入版本 2、发牌起点、首出和交换明细。新局默认全过后借风，旧局可以显式立即借风。未标规则时在首位出完后严格对照两个版本，记录不匹配的手号。存在歧义的未完局不生成正式评分。
- 验证：运行 `python -B -m unittest discover -s tests -p test_guandan_engine.py`。从 `tests/fixtures/guandan/history.sha256` 逐个读取仓库原文件，对内层 game 使用键名排序、UTF-8、无额外空格的 JSON 核对摘要，再比较 u001 的所有出手编号。另以 CLI 校验裸单局、包装单局和整场索引。
- 结果：88 份历史文件保持原样。86 份符合 classic，2 份符合 immediate。所有文件恰好通过其中一个版本，未删除过牌或忽略错序。裸单局及包装单局通过，整场索引退出码为 1。错误余量、错误领出、歧义局、双上、等点双贡、贡牌大小互换、抗贡以及篡改交换记录均有回归测试。历史文件的交换明细不足以追验全部贡还牌。

### 1.2 D2 完整枚举与决策去重

- 修改：`rice_poker/guandan_plays.py` 按点数、花色和实际重复张数分配红心级牌，供 `skills/guandan/scripts/list_legal_plays.py`、出牌 Agent、模拟和复盘使用。完整查询返回每种合法解释。决策时，同牌张同声明牌型取裁判判定的最强解释。
- 验证：`EnumerationTests` 以种子 481 生成 1,000 组小手牌，逐个子集调用裁判的 `analyze_candidates` 和 `beats`，与新枚举器逐项比较实际牌张和完整分析。另测 A 低同花顺、四王、9 张与 10 张炸弹以及指定三连对。
- 结果：1,000 组无差异。原漏牌案例可以用红心 2 补成 334455 并整手出清。调研首副的 27 张领出牌得到 363 个完整候选。预热后测 100 次，耗时中位数 1.37 毫秒，P95 为 1.73 毫秒。差分验证枚举覆盖范围，规则本身另由手工场景检验。

### 2.1 D3 实战、实时牌桌与复盘

- 修改：`rice_poker/guandan_table.py` 提供座位、排序和规则决策。`guandan_simulator.py` 和 `guandan_llm_match.py` 共用逐手推进，每副终局单独复验。默认省略逐手输入，`--record-inputs` 保留完整审计场景。`guandan_replay_agent.py` 只给目标玩家评分。`guandan_visualizer.py` 根据裁判牌圈和连续动作更新上一帧，回退时重建，支持整场索引及内嵌多局。`templates/guandan_replay_report.html` 以文本显示模型说明、玩家和规则版本。
- 验证：固定 `four-agent-full-001` 跑完整审计版和默认版，按副比较去掉 agentInput 后的结构及四个玩家的 HTML。旧谱逐手比对桌面余牌、累计已出牌和牌圈。使用 PyQt5 离屏窗口播放 81 手增量事件，重复发送第 5 手，测试旧局回退和 54 种牌面各四向加载。另生成两套规则的 u001 报告并执行 `node --check`。
- 结果：12 副、995 手全部一致，48 份视角报告相等。按无缩进、无额外空格的 UTF-8 JSON 计算，单局文件总计从 4,154,214 字节降至 347,746 字节，减少 91.6%。历史 7,620 手的界面状态逐手一致，离屏与脚本语法检查通过。未手工逐页测试浏览器交互。

### 2.2 D4 模型约束和策略对照

- 修改：`rice_poker/guandan_agent.py` 移除模型场景内重复候选和未知牌计数，要求只选择展示的前八项中的整数编号。错号回退时同步替换说明和台词，严格模式停止。调用记录包括展示编号、选择、耗时与可用 token 用量。`--skip-forced` 仅影响普通模式。同步修正 `scripts/test_guandan_agent_llm.py`。`scripts/evaluate_guandan.py` 提供固定发牌、同牌换边试验。
- 验证：`ModelContractTests` 模拟有效返回、越界、字符串、布尔、浮点、空内容和超时。另运行 `python -B scripts/evaluate_guandan.py --seed rice-paired --pairs 100`。每组两副均打 2 且 u001 首出，对换实验队和原策略队，实验策略在不超过 8 张余牌时计入连续领出所需的最少手数。
- 结果：严格模式逐手调用，普通模式仅跳过唯一候选。100 组 200 副无拒绝和超时异常，实验策略 101 胜，原策略 99 胜。实验胜率 50.5%，以每组为观察单位的保守 Hoeffding 95% 区间为 36.9% 至 64.1%。双方平均每副升级 1.045、1.050 级，双上率均为 20.5%。实验策略保留为可选项。未调用真实模型，未测线上耗时、费用和收益。

### 2.3 D3 回归、性能和维护

- 修改：更新 `README.md`、`skills/guandan/SKILL.md`、`.gitignore` 和 `.github/workflows/offline.yml`。新增两份精简历史样本及 88 份原记录的摘要。旧日志和已跟踪的生成文件保留。示例命令写入独立的 `out/v2` 路径。
- 验证：运行 `python -B -m unittest discover -s tests`、`git diff --check` 以及下方复现命令。以调研时的 9 副 772 手旧记录固定立即借风规则，比较每手前后校验完整前缀与逐手校验加终局重放，二者均核对最终状态和结算。性能计时不含网络。
- 结果：91 项测试通过，Git 差异检查通过。9 副旧局的状态和结算完全一致。固定旧首副只计校验，预热后 5 次中位耗时从 284.02 毫秒降至 4.65 毫秒。新版首副 81 手，1 次全量复验、共 162 次单步校验，预热后 11 次全副模拟中位数 29.67 毫秒。规则或策略发生变化的对局不直接比较整场加速倍数。CI 配置已写入，未在托管平台运行。

## 复现命令

```sh
python -B -m rice_poker.guandan_referee tests/fixtures/guandan/classic.json
python -B -m rice_poker.guandan_referee tests/fixtures/guandan/immediate.json
python -B -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out/v2/simulation.json --summary-only
python -B -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --no-llm --quiet --output-dir out/v2/four-agent --summary-only
python -B -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --no-llm --quiet --record-inputs --output-dir out/v2/audit --summary-only
python -B -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --output out/v2/classic-u001.html
```

| 种子 | 副数 | 手数 | 胜队 | 最终 A 队 / B 队 | 通过复验 |
|---|---:|---:|---|---|---:|
| full-match-001 | 11 | 927 | B | J / A | 11 |
| four-agent-full-001 | 12 | 995 | A | A / K | 12 |
