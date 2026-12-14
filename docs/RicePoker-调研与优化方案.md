# RicePoker 调研与优化方案

> **实施进展**　已按本方案完成引擎优化和离线验收。下文保留改动前的测量值和复现步骤。现有工作区的结果、限制及复验命令见[实施记录](../openspec/changes/archive/2026-12-14-unify-guandan-engine/implementation.md)。

调研日期为 2026 年 12 月 14 日。基线是 [master 的 c2a5885](https://github.com/JimmyYuyao/RicePoker/tree/c2a5885a480d7092b332aebda8b83dfaecd8e477)。以下是调研结论与实施建议。所有实验在本地完成，未改动业务代码。

## 建议先做什么

**先让同一份牌谱在裁判、实战和复盘里得到相同结论，再提升速度和打牌水平。** 已有 66 项测试全部通过，但测试明确固化了“出完立即借风”的行为。按当前裁判重验，仓库中有 86 份历史牌谱无法直接通过。快速出牌还会漏掉可以直接出完的组合。这两点会改变比赛结果，也会让复盘给出错误建议。

以仓库[规则文档](../掼蛋规则.docx)和[项目规则说明](../skills/guandan/SKILL.md#基本规则)为新对局的默认依据，同时保留现有玩法用于重放旧局。若产品明确要采用“立即借风”，可以调换默认版本，兼容方案与验收用例仍然适用。

| 次序 | 工作包 | 主要收益 | 估算 |
|---|---|---|---|
| P0 第一批 | 固定回归样本，统一牌谱读取，修复拒绝动作仍改变状态的问题 | 裁判结果可复核，命令行可以直接检查实战文件 | 1–2 人日 |
| P0 第二批 | 借风分版本，共用回合逻辑，修正双贡和抗贡首出 | 兼容历史记录，避免跳过对手或错误交权 | 2–4 人日 |
| P0 第三批 | 修复漏牌，分开合法性判定和策略筛选 | 避免把能出完的局面判成只能过牌 | 2–3 人日 |
| P1 | 增量校验、按视角评分、精简存储和实时事件 | 降低批量自对局与复盘耗时 | 2–4 人日 |
| P1 至 P2 | 约束模型选择、记录调用指标、建立策略对照赛 | 降低无效请求，量化策略收益 | 2–4 人日 |

估算按一名熟悉 Python 的开发者计算，包含相应测试，不含外部模型实验和产品规则讨论。建议第一轮只排前三项，约 5–9 人日。下文的性能和体积数字均为本机实验，验收目标单列。

## 当前结构与验证范围

[裁判](../rice_poker/guandan_referee.py)负责牌型、轮次与升级。[规则模拟器](../rice_poker/guandan_simulator.py)自行推进对局，结束后交给裁判验证。[四 Agent 编排](../rice_poker/guandan_llm_match.py)额外负责贡还牌、模型选择、每手验证和落盘。[复盘](../rice_poker/guandan_replay_agent.py)与 [Qt 牌桌](../rice_poker/guandan_visualizer.py)还各自重建牌圈。单个 Agent 缺少外部候选时调用[完整枚举脚本](../skills/guandan/scripts/list_legal_plays.py)，实战和复盘则依赖模拟器的快速枚举。规则演进时，这两处重复实现最容易产生分歧。

| 检查项 | 本次观察 |
|---|---|
| Windows、Python 3.12.6、Pillow 11.2.1 | `unittest` 共 66 项通过，耗时 2.72 秒 |
| 规则模拟 `full-match-001` | 11 副、886 手，B 队胜，11 副全通过，单次约 1.15 秒 |
| 四 Agent 离线 `four-agent-full-001` | 9 副、772 手，B 队胜，9 副全通过，含文件写入约 3.89 秒 |
| 仓库 `out/**/hand_*.json` | 88 份文件。按初始牌和出牌者、动作、牌张序列去重后为 60 组。本文兼容性统计按文件计 |
| 复盘与界面数据 | 检查历史牌谱、加载新生成的整场摘要、回放快照、规则评分及 HTML 生成。未安装 Qt，未做窗口交互测试。未调用真实模型，费用、线上延迟、胜率均未测量 |

[README 的规则模拟示例](../README.md#完整牌局模拟)记载 9 副 A 胜，四 Agent 示例记载 16 副 B 胜。同种子在当前提交的结果见上表。两条模拟路径的贡还牌处理不同，应各自固定版本、种子和期望结果。

## P0 先修正对局与复盘

### 1 让裁判输入和状态变更可验证

- **输入格式。** 将 [样例牌谱](../out/replay_agent_sample_hand/hand_001_team-A-level-2_team-B-level-2_current-2.json) 直接传给 `python -m rice_poker.guandan_referee`，会抛出“四名玩家”异常。取内层 `game` 后可以通过。[命令行入口](../rice_poker/guandan_referee.py#L847)读取根对象，实战写入的是带 `game` 的外层对象。统一两个入口的读取逻辑，显式区分裸单局、包装单局和整场索引。对缺牌且没有发牌种子的外部牌谱返回字段错误，避免随机重发。
- **状态提交。** 用种子 `bad-count` 发牌，u001 打出首张 KD 并误报剩 25 张。[裁判](../rice_poker/guandan_referee.py#L777)返回 `accepted=false`，却已扣掉 KD，轮到 u002。剩余张数填非数字还会抛出 `ValueError`。先校验手牌、动作、牌型、预计余量，再一次提交。将动作错误汇总到顶层，保留具体手号。
- **验收。** 相同单局两种输入的结果完全一致。所有被拒动作都保留原手牌、当前牌圈、下一位玩家、名次和出牌计数。非法输入返回可定位的错误，CLI 以非零状态退出。

### 2 借风兼容与贡还牌

规则第九条要求余下各家都不压才由搭档借风。[裁判](../rice_poker/guandan_referee.py#L781)、[模拟器](../rice_poker/guandan_simulator.py#L438)和[复盘](../rice_poker/guandan_replay_agent.py#L309)在出完时立即清空牌圈，[现有测试](../tests/test_guandan_referee.py#L127)也要求如此。[牌桌快照](../rice_poker/guandan_visualizer.py#L359)则继续累计同一圈。

**实际影响**在四 Agent 离线首副第 72 手可见。u004 用 6C 出完，u001 有 7C 可以压，程序直接交给搭档 u002 领出。第 73 手牌桌仍把两手合并显示。

| 对 88 份历史文件的检查 | 结果 |
|---|---|
| 文件内保存的 `validationOk` | 88 份均为真 |
| 当前 `validate_game(hand["game"])` | 2 份通过。另 86 份中，首个错误分别为 47 次出牌顺序错误、39 次过牌顺序及领出错误 |
| 当前 `analyze_replay(game, "u001")` | 2 份直接通过，17 份跳过过牌后通过，22 份以 `bestEffort` 继续，47 份抛出 `ValueError` |
| 仅在内存中保留未终局的最后一手，按顺序等其余玩家回应 | 原先失败的 86 份全部通过并正常结束，原先通过的 2 份不通过。实验只检验借风差异，未证明每份牌谱的贡还牌都正确 |

**落地方式**

1. 牌谱写入 `schemaVersion` 和 `ruleset`，把“等待过牌”和“立即借风”分开。对无版本文件从头分别严格回放。若仅一套通过，记录推断依据。若两套都通过且轨迹相同，标为兼容。若结果不同或均失败，显示分歧手号，限制为诊断预览。保留原始记录，避免靠删除 PASS 或忽略错序生成正式评分。
2. 把回合推进放入裁判的单步接口。先检查双上或三家出完是否已终局，再判断是否保留最后一手、顺次响应、全过借风。复用[已有的全过逻辑](../rice_poker/guandan_referee.py#L655)。实战、模拟、复盘和界面都读取同一份状态。
3. 规则第十条要求双贡按贡牌大小决定接收方，同点按顺时针处理。[现有配对](../rice_poker/guandan_llm_match.py#L113)固定下游给上游，[实战](../rice_poker/guandan_llm_match.py#L789)和[实时窗口](../rice_poker/guandan_visualizer.py#L1476)始终取上一副名次末位首出。实测第 6、8 副抗贡后仍由 u003 首出，按文档应由上游 u004 首出。将发牌起点与首圈领出分开，先发牌、算贡牌和还牌，再确定首出。双贡由贡给上游者首出，抗贡由上游首出。裁判用 `dealtHands`、交换记录和 `initialHands` 复核牌张守恒。
4. **验收**要求 88 份原文件按对应版本全部严格通过，无须删除动作。增加能压、全过、搭档已出完、双上提前终局、双贡大小互换、同点及抗贡用例。每手对照裁判、牌桌和复盘的牌圈编号、行动人及余牌。

**另有一项结算口径需要明确。** 四 Agent 第 9 副当前级牌为 3，B 队自身级数为 A，取得上游和二游后触发过 A。[结算函数](../rice_poker/guandan_referee.py#L495)只检查胜方自身级数与搭档名次。规则第二条写作“打 A 方”，应明确是否还要求当前级牌为 A。建议把这个真实案例加入规则版本测试，在口径确定前保留现有结算，避免把样例胜方当作独立的正确性依据。

### 3 防止快速枚举漏掉能直接出完的组合

打 2 时，上一手为 `2S 2C 3D 3H 4S 4D`，自己剩 `2H 3S 3C 4H 4C 5H`。红心 2 补成一张 5，就能用 `33 44 55` 压过 `22 33 44` 并直接出完。裁判与完整枚举都认可，实战候选却只有 PASS。[三连对生成](../rice_poker/guandan_simulator.py#L191)每组只取第一种配法，提前用掉了红心 2。[复盘评分](../rice_poker/guandan_replay_agent.py#L349)也用这份候选判断“无法出手”。

同样以四 Agent 首副 u001 的 27 张牌领出为例，按具体牌张和牌型分析去重，完整枚举得到 363 项，单次约 20.13 秒。快速枚举得到 68 项，约 4.57 毫秒。差异包含相同牌型的不同花色组合，不能据此推算误判率。直接在每手换成现有完整枚举会造成明显等待。

- **先补关键判断。** 直接让裁判检查整手能否一次出清。只有在精确判断确实不存在压制方案后，才标记 `onlyPass`。复盘先采纳裁判认可的实际出牌，不能因策略候选被截断就判差。
- **再统一生成器。** 先根据上一手筛出可压牌型和炸弹类，按点数与花色计数构造目标组合，计算各点数缺口后统一分配红心级牌。覆盖三带对的不同带牌及 9、10 张炸弹。对外区分完整合法集合、是否存在出法和策略推荐列表，仅最后一层限制条数。
- **验收。** 上述六张例子必须可出清。建议固定至少 1,000 个小手牌场景，以完整枚举做差分测试，覆盖重复牌、双配牌、A 低顺、同花顺、王炸和指定牌型。完整模式集合一致，快速模式不漏整手出清，不误报只能过牌。对 27 张牌单独记录耗时分布。

## P1 提速与降低重复数据

### 用增量校验取代反复回放

[四 Agent 循环](../rice_poker/guandan_llm_match.py#L499)在行动前后分别从头验证，并在终局再次校验。首副只有 84 手，却调用了 171 次 `validate_game`，累计处理 7,308 个回合。用 [Python cProfile](https://docs.python.org/zh-cn/3.12/library/profile.html) 观察，校验累计占该次运行时间约 72%。以下计时单独使用 `perf_counter`，关闭性能分析器。

| 同规则、无模型、不含写盘 | 现有实现 | 内存实验 |
|---|---:|---:|
| 第 1 副预热一次、再跑五次的中位数 | 395.77 ms | 112.58 ms |
| 固定每副起始条件，依次模拟 9 副，单轮合计 | 4.03 s | 1.02 s |

实验让每副持有一个裁判实例，只对新增动作调用单步验证，结尾保留完整复验。九副返回的完整对象都与原始输出相等。实验使用内部方法，仅覆盖有效对局。实测约 3.5 倍的首副加速不能外推到联网调用。

正式实现建议公开 `start / apply / snapshot / finish` 接口，全量验证通过同一接口重放。常规每手只验证一次，结尾保留一次独立重放比对。用相同规则版本和相同种子比较耗时，避免把规则变更误当成性能差异。建议门槛为九副完整输出一致、首副中位耗时至少减半、拒绝动作不改状态。

### 精简牌谱与复盘

- 新生成的九副牌共 772 手。相同紧凑 JSON 格式下，去掉每手的 `agentInput` 后，体积从 2,126,724 降到 327,982 字节，约减 84.6%。九副仍通过校验，u001 的九份规则复盘结果全部相等。建议默认保存初始牌、贡还、动作、声明、版本和决策结果。需要审计模型时，另存可选的请求上下文与候选索引，避免丢失当时的策略信息。
- [复盘入口](../rice_poker/guandan_replay_agent.py#L680)先给所有玩家评分再筛选。九副中 u001 只占 203 手。按顺序更新全部 772 手状态，仅在所选玩家行动时枚举并评分。验收对比四个视角的评分、建议、记牌器与 HTML 数据。
- [实时事件入队](../rice_poker/guandan_visualizer.py#L1372)和[界面接收](../rice_poker/guandan_visualizer.py#L1555)都会深拷贝整局。改成开始时发初始状态，每手发不可变动作与序号，结束时发结算。用检查点支持回退，测试快速切局和过期事件。
- [HTML 模板](../templates/guandan_replay_report.html#L470)将模型分析拼入 `innerHTML`。普通文本改用 `textContent`，牌面与标签用 DOM 节点构建，保留 JSON 嵌入时的转义。将兼容模式和诊断警告展示在报告顶部。参见 [MDN 的纯文本渲染建议](https://developer.mozilla.org/zh-CN/docs/Web/API/Element/innerHTML#安全问题)。

## P1 至 P2 模型决策与工程维护

1. **明确模型可以选什么。** [请求构造](../rice_poker/guandan_agent.py#L260)同时发送含全量候选的场景和评分前 8 项，[返回校验](../rice_poker/guandan_agent.py#L708)却遍历所有候选。首手实际发送的前 8 项不含编号 44，解析仍接受 44。改成一份候选表、一份未知牌计数，只接受展示过的整数编号。对错号、空内容和超时分别记录。严格模式保持逐手调用，普通模式允许规则回退，解释必须与最终出牌一致。
2. **测量真实节省。** 772 手中有 323 手仅有一个快速候选，其中 312 手是 PASS。先修复漏牌，再在可选的普通模式跳过确认唯一的决策。41.8% 仅代表本样本的候选占比。真实调用量、费用与延迟需另测。把固定规则放在稳定前缀，动态场景放后面，按请求记录输入、输出、缓存命中、耗时和回退原因。可参考 [DeepSeek 上下文缓存](https://api-docs.deepseek.com/zh-cn/guides/kv_cache/) 与 [JSON 输出的空内容处理](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)。
3. **用对照赛评估打牌水平。** 当前[出牌评分](../rice_poker/guandan_agent.py#L424)和[复盘排序](../rice_poker/guandan_replay_agent.py#L361)使用相近的启发式。先建立同牌换边、固定规则和策略版本的基线，再试残局最少出手数、保炸和搭档配合。分别统计胜率及置信区间、平均升级数、双上率、非法动作与超时。单看复盘“好牌率”无法证明胜率提升。
4. **整理仓库。** 当前 230 个跟踪文件中有 131 个位于 `out/`，工作区约 54.97 MiB，另有 16 个 `.pyc`。先保存历史回归集及其校验摘要，挑选小样本放入 `tests/fixtures`，再独立提交清理生成物和补充忽略规则。增加离线 CI，跑单测、两种规则回放、漏牌差分和固定种子整场。同步更新 README 的示例成绩、情绪表达约束和 JS SDK 实现状态。

## 离线复现

在仓库根目录运行以下 PowerShell 命令。输出写入独立的调研目录，避免覆盖原有样本。

```powershell
python -B -m unittest discover -s tests
python -B -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out/audit/sim.json --summary-only
python -B -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --output-dir out/audit/match --no-llm --quiet --summary-only
python -B skills/guandan/scripts/list_legal_plays.py --level 2 --hand "2H,3S,3C,4H,4C,5H" --previous "2S,2C,3D,3H,4S,4D" --previous-type chain_pair --include-pass
```

以下检查只读取 Git 已跟踪的单局文件，避免把本次生成的牌谱混入统计。第一行应输出 88 和 2，第二行应只出现 `pass`。与上面的完整枚举对照即可复现漏牌。

```powershell
@'
import json, subprocess
from pathlib import Path
from rice_poker.guandan_referee import validate_game
from rice_poker.guandan_llm_match import legal_candidates_for_scene

files = subprocess.check_output(
    ["git", "ls-files", "out/**/hand_*.json"], text=True
).splitlines()
games = [json.loads(Path(p).read_text(encoding="utf-8"))["game"] for p in files]
print(len(games), sum(validate_game(g)["ok"] for g in games))
hand = "2H 3S 3C 4H 4C 5H".split()
prev = {"cards": "2S 2C 3D 3H 4S 4D".split(), "declaredType": "chain_pair"}
print([p["action"] for p in legal_candidates_for_scene(hand, prev, "2")])
'@ | python -B -
```
