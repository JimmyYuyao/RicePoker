# RicePoker · 掼蛋

和三名本地 AI 打一场双人组队掼蛋，也可以让四个 Agent 自动对局，逐手回放并从任一玩家视角生成复盘报告。**人机模式、裁判、规则模拟和命令行规则复盘均可离线使用，无需 API Key。**

[人机操作](#人机掼蛋) · [个人复盘](#个人复盘) · [双策略续局](#双策略续局) · [离线复盘](#离线复盘) · [同牌对照](#同牌对照) · [命令总览](#命令总览) · [更新日志](CHANGELOG.md) · [开发与审核流程](openspec/README.md)

## Windows 快速开始

推荐使用 64 位 Python 3.12。在 PowerShell 中获取项目，已有仓库可直接进入项目根目录。

```powershell
git clone https://github.com/JimmyYuyao/RicePoker.git
cd RicePoker
```

首次运行前创建环境并安装依赖。已有 `.venv` 的用户更新仓库后重新执行安装依赖的命令即可。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Play.cmd
```

以后双击 [Play.cmd](Play.cmd) 即可开局。要直接使用规则 AI 并复现首副发牌，可以运行 `.\Play.cmd --engine rule --seed rice-human-test`。其他系统在已安装依赖的 Python 环境中运行 `python -m rice_poker.guandan_play`。

## 人机掼蛋

你在下方南座，北座是 AI 搭档，东西两家是 AI 对手。首副你先出，之后按升级、进贡和抗贡规则决定首出。三名 AI 默认使用 [ScoreNet 本地模型](models/scorenet/README.md)，不需要 API Key。只有唯一合法动作时直接执行。模型不可用时会提示并自动改用项目内置规则 AI。轮到你或本副结束后，可在右上角切换 AI。

![人机掼蛋实机画面](docs/human-play.png)

北位熊猫是搭档，东位狐狸和西位老虎是对手，回放中南位由龙代表。当前行动席有金色标记。开局中央展示本副红桃配牌，手中的级牌带「级」字。点右上角「动效」可关闭或恢复出牌过渡。

| 操作 | 方法 |
|---|---|
| 选牌 | 左键点选或拖选。两副牌中相同的牌可分别选择 |
| 取消选择 | 再点一次、右键、按 Esc 或点击「重选」 |
| 提示 | 点击「提示」或按 H，由本地规则 AI 预选手牌或建议过牌。仍需手动确认 |
| 出牌 | 点击「出牌」或按回车键。可声明多种牌型时先选择牌型 |
| 过牌 | 跟牌时点击「过牌」或按空格键，领出时不可过牌 |
| 离线分析 | 结算并保存后，点「个人复盘」看跨副趋势，或点「AI 续局对照」比较本副两种策略。后台完成后自动打开浏览器 |
| 赛后 | 「查看回放」打开本副牌谱。「下一副」继承等级及名次，自动处理贡还牌，过 A 后可以再开一场 |

已完成的牌谱保存在 `out/human/时间戳/`。对局中只显示自己的手牌、他人余量和公开动作。赛后牌谱包含四家起手牌，请留意分享范围。中途关闭不会保存未结束的牌局。

查看牌谱的 `decisionSource` 可区分玩家操作（`human`）、模型选择（`scorenet`）、规则选择（`rule`）和唯一合法动作（`forced`）。[模型来源、适配范围与故障处理](models/scorenet/README.md)说明了本地推理的输入、超时与限制。

## 个人复盘

人机桌面保存本副后，点「个人复盘」打开本机生成的报告。报告汇总当前人机目录中已完成的真人南座牌谱。页首显示已完成副数、可选决策和只能过牌的次数。标注「演示数据」的页面只用于体验。

1. 在「打法指标」选一个行为，用「每段」切换对比范围。虚线表示前段，实线表示近期。实心零点表示有机会但未发生，短横线表示没有机会。只有一副时直接显示这副的统计。
2. 点击趋势点或副号，跳到这副里该行为第一次发生的手牌。未发生时打开整副。也可以从提示旁的手号直接回看。右上角「统计说明」可查阅统计口径。
3. 「逐副回看」按时间倒序保留全部牌局，独立于对比范围。点任一手号查看当时的公开牌面和自己的手牌，点「整副」查看完整复盘。打开「只看发生过的牌局」可筛选当前指标。

| 指标 | 统计范围 |
| --- | --- |
| 主动过牌 | 能接牌却选择过牌的次数，除以能接牌的机会数。排除只能过牌的回合 |
| 接过搭档的牌 | 搭档尚未出完且牌最大时，压过搭档的次数，除以此时能接牌的机会数 |
| 能走未走 | 可以一次出完但留牌的次数，除以能一次出完且有其他选择的机会数 |
| 规则建议回看 | 本地规则标记的可选回合数，除以全部可选回合数。适合定位案例 |

比例按段内机会总数计算。每段最多 10 副，仅在前后两段都有机会时计算百分点变化。场次按保存目录时间排序，其他目录按文件修改时间排序。本人牌局用 `classic-human`、`humanSeat` 与 `human` 行动标记识别。同一开局与完整行动序列只记一次。每位玩家宜使用各自的人机存档目录。

保存过人机牌谱后，也可以在项目根目录执行以下命令，打开 `out/human/history/index.html`。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_history out/human
```

可把 `out/human` 换成自己选择的存档目录。`--output-dir` 指定报告目录，`--demo` 给测试报告添加演示标记。逐副详情仍包含本座手牌，请留意分享范围。

## 离线复盘

在 Windows 项目根目录用自带的[示例牌谱](tests/fixtures/guandan/classic.json)校验牌局，再生成玩家 `u001` 的 HTML 复盘。把输入路径和 `--focus` 改成自己的单局文件及玩家编号，即可分析自己的对局。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_referee tests/fixtures/guandan/classic.json
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --output out/v2/classic-u001.html
```

用浏览器打开 `out/v2/classic-u001.html`。如需逐手回放，用 `.\.venv\Scripts\python.exe -B -m rice_poker.guandan_visualizer tests/fixtures/guandan/classic.json` 打开牌桌，按左右方向键逐手查看，按空格连续播放或暂停。拖动进度条会暂停并定位到选中的手数。回放窗口也可点「人机对局」开始新游戏。

![Qt 回放、记牌器与时间轴](docs/qt-replay.png)

单座页面把实战和备选牌并排展示，手牌、记牌器与各座余量均取自动作前。点「重点」筛选需要回看的出手，按 `←` / `→` 切换本座前后手，`J` 跳到下一处重点。点击两个箭头之间的手数按钮可指定全局手数。链接末尾加 `#turn-127` 可以直接定位到全局第 127 手（须由当前座位行动）。

### 分支模拟与胜率走势

在单座复盘或同牌对照命令后加 `--samples 64`，为每手抽取 64 组可能的余牌。组数越多，生成越慢。默认值为 0，关闭模拟仍可查看逐手分析。单座示例可用较少样本快速试跑。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --samples 8 --output out/v2/rollout-u001.html
```

- 绿色曲线表示本座实际出牌后的本队模拟胜率，金色菱形表示用另一手牌替换这次动作的估计。横轴按本座行动顺序等距排列，标签使用全局手数。点选曲线可同步定位到牌桌。点「最大模拟提升」查看备选相对实战胜率差最大的正值回合。
- 每次模拟保留本座手牌、已出牌、各座余量和当前牌权，均匀重分未见牌。实战和备选共享同一批样本，之后由本地规则策略续打至终局，裁判逐手验证。模拟不会修改原始牌谱。对照报告优先比较与实战不同的 ScoreNet 建议，其他情况取不同的规则候选。唯一合法动作没有备选。
- 平均净升级差为备选减实战，本队升级为正，另一队升级为负。头游出现后胜队已定，此时仍可比较升几级。裁判重算的当手终局单独标出。
- 样本未根据对手风格或进贡线索推断持牌。模拟值会受到续局策略和小样本波动影响。相邻两手之间也发生了其他玩家行动，不能把曲线跌幅直接归因于本座的单次出牌。

### 双策略续局

人机桌面结算后选「AI 续局对照」，对本副有备选的每一手抽 16 组未知余牌。网页保存在该副 JSON 旁的 `*.policies.html`。可以先打下一副，关闭人机窗口会中止尚未完成的报告。依赖本地 ScoreNet、NumPy 和 ONNX Runtime，无需联网。

下面的命令可直接对仓库内的示例牌谱执行同样的模拟。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --scorenet-samples 16 --output out/replay-comparison/quick-study.html
```

- 每组固定本座手牌和其余三家的随机余牌。实战和同一个合法备选分别起步，此后四席统一使用规则 AI 或 ScoreNet，四条分支均由裁判验证。模型看不到另外三家的手牌或原谱未来动作。缺少推理依赖时停止，避免产生错误的对照。
- 在「换个 AI 续打」选手号。实战与备选列显示本队胜场，差值按备选减实战计算，单位为百分点。头游出现后改比平均净升级。若两个引擎方向相反，说明这次样本中结果受续局策略影响，不能直接据此判为失误。
- `--scorenet-samples` 默认关闭。启用后可追加 `--scorenet-turns 10 26 98 114 125` 指定本座可选的全局手号。这组手号适用于下方默认种子的随机桌东家。组数和回合数越多，耗时越长。
- 对照样本单独生成，可与 `--samples`、`--verify-samples`、`--reuse-review` 一起使用。三种结果分别展示，双策略数据不会发送给在线模型。

### 同牌对照

使用项目自带的 ScoreNet 和已安装的 ONNX Runtime、NumPy。在项目根目录运行以下命令，生成两桌自对弈和 50 组直接对阵。示例同时启用每手 64 组分支模拟，生成八座报告需要几分钟。只想快速查看自对弈时可以省略 `--pairs 50 --samples 64`。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_compare --seed rice-compare-001 --pairs 50 --samples 64 --output-dir out/replay-comparison
```

打开 `out/replay-comparison/index.html`。在「全桌」和南、东、北、西之间切换，可从两列下方进入各座报告。输出目录还包含 `scorenet.json`、`random.json` 原谱和 `comparison.json` 统计。同目录再次运行会更新这些文件。牌面和角色分别引用仓库的 `assets/poker_cards` 与 `assets/rice_court`。

- **同一副牌看打法**。两桌都由南家首出，打 2。第一桌四席使用 ScoreNet，另一桌四席从合法动作等概率抽取，允许过牌时也包括过牌。实际牌张或声明牌型不同算不同动作。两桌分别决出自己的赢家。
- **同一局面看选择**。首处分歧后按随机桌的真实进程，逐手把行动者的手牌和公开信息交给 ScoreNet。仅在改出建议牌即刻结束本副时，复制局面并请裁判重算结果。启用模拟后，案例和单座报告还会分别列出估计胜率。规则复查指标采用原有的 20 分阈值，不能直接换算为胜率。
- **换队交手看胜负**。每组另发一副牌，ScoreNet 先控南北，再控东西，另一队随机。每组两局共享手牌和首出座位。双胜、各胜一局、双负按组统计，胜率只描述本次样本。模型加载或推理失败会停止对照。

## 开发与说明同步

- 按 [OpenSpec 六阶段流程](openspec/README.md)记录立项、规格、决策、任务、实施与审核。[调研及基线](docs/RicePoker-调研与优化方案.md)和[已归档变更](openspec/changes/archive/)可用于追溯决策与验证结果。
- 用户能感知的变化应同时更新本页和 [CHANGELOG.md](CHANGELOG.md)。实施时列出说明文件，审核时实测示例并记录结果。纯内部改动需写明免更原因。详见[说明同步和归档检查](openspec/README.md#同步说明文件)。
- 规则以仓库内的 [掼蛋规则](掼蛋规则.docx) 为依据。在线出牌与复盘请求会附带 [掼蛋技能说明](skills/guandan/SKILL.md)。
- 牌桌与报告使用同一套 [54 张牌面](assets/rice_court/proof.jpg)。[原始图集与排印方法](assets/rice_court/README.md)可用于重新制作牌面。

## 环境与依赖

- Python 3.11+ 推荐。
- 核心 referee、规则 agent、模拟器、复盘 HTML 生成基本只依赖 Python 标准库。
- GUI 需要 Qt 绑定，默认 `requirements.txt` 安装 `PyQt5`；代码也支持 `PySide6`，如果你更习惯 PySide6，可以手动安装 `PySide6` 替代 PyQt5。
- 角色头像透明处理和部分可视化测试需要 `Pillow`。
- 人机模式的 ScoreNet 使用 `numpy` 和 `onnxruntime` 在独立 CPU 进程中推理。仅玩规则 AI 时可以只安装 Qt 和 Pillow。
- LLM 调用使用标准库 `urllib`，不需要额外 HTTP 客户端。

安装依赖：

```bash
python -m pip install -r requirements.txt
```

如果只跑 referee、规则模拟、命令行复盘，不启动 GUI，通常可以不装 Qt；但为了完整运行测试和可视化，建议安装 `requirements.txt`。

## 可选的在线模型配置

仅在需要调用在线模型时配置 `.env`。请勿提交密钥。首次设置时在 PowerShell 运行以下命令，保留已有配置。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Linux 或 macOS 可用 `test -e .env || cp .env.example .env`。

当前推荐的 DeepSeek 配置：

```env
DS_URL=https://api.deepseek.com
DS_API_KEY_1=sk-your-first-key
DS_API_KEY_2=sk-your-second-key
DS_API_KEY_3=sk-your-third-key
DS_API_KEY_4=sk-your-fourth-key
DS_MODEL_PRO=deepseek-v4-pro
DS_MODEL_FLASH=deepseek-v4-flash
LLM_TIMEOUT=20
DS_MAX_TOKENS=65536
```

四 agent 对局按玩家顺序使用 `DS_API_KEY_1..4`。单 agent 或复盘缺少 `DS_API_KEY` 时，会默认使用 `DS_API_KEY_1`。旧变量名 `DS_API_KEY`、`DS_MODEL`、`DS_FLASH_MODEL` 仍兼容。

## 命令总览

下文在仓库根目录执行，`python` 指安装了依赖的解释器。Windows 未激活虚拟环境时，可将 `python` 替换为 `.\.venv\Scripts\python.exe`。

### 测试与依赖检查

```sh
python -B -m pip check
python -B -m unittest discover -s tests -v
```

### Referee：发牌与校验

可直接校验裸单局或包含 `game` 对象的单局文件。缺少 `initialHands` 时必须提供可复现的 `dealSeed`。整场索引需先选择一副，Qt 可以直接打开整场。

```bash
python -m rice_poker.guandan_referee tests/fixtures/guandan/classic.json
python -m rice_poker.guandan_referee tests/fixtures/guandan/immediate.json
```

按四个玩家发牌：

```bash
python -m rice_poker.guandan_referee --deal u001,u002,u003,u004 --seed demo
```

指定从某个玩家开始抓牌：

```bash
python -m rice_poker.guandan_referee --deal u001,u002,u003,u004 --starter u003 --seed demo
```

### 合法出牌枚举

从请求文件枚举：

```bash
python skills\guandan\scripts\list_legal_plays.py request.json
```

命令行直接传手牌和上一手：

```bash
python skills\guandan\scripts\list_legal_plays.py --level 2 --hand "3H,3S,2H,4C,4D,AH" --previous "KH,KS" --previous-type pair --include-pass
```

领出场景只传手牌：

```bash
python skills\guandan\scripts\list_legal_plays.py --level 2 --hand "3H,3S,4C,5D,6H"
```

### 单个出牌 Agent

规则模式，不调用 LLM：

```bash
python -m rice_poker.guandan_agent scene.json --no-llm
```

使用 DeepSeek pro 配置：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek --env .env
```

使用 DeepSeek flash 配置：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek-flash --env .env
```

临时覆盖模型：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek-flash --model deepseek-v4-flash --env .env
```

显示 LLM 失败后的回退原因：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek-flash --show-llm-error
```

### LLM smoke test

随机生成 5 个场景测试 LLM 输出是否合规：

```bash
python scripts\test_guandan_agent_llm.py --provider deepseek-flash --env .env
```

指定场景类型和数量：

```bash
python scripts\test_guandan_agent_llm.py --provider deepseek-flash --case finish_pair --cases 10 --summary-only
```

同时走最终 agent 决策路径：

```bash
python scripts\test_guandan_agent_llm.py --provider deepseek-flash --cases 5 --final-agent --output out\llm_smoke.json
```

临时覆盖超时和 token：

```bash
python scripts\test_guandan_agent_llm.py --provider deepseek --timeout 30 --max-tokens 4096
```

可用 `--case`：`lead`、`single`、`pair`、`partner_pair`、`urgent_bomb`、`finish_pair`、`straight`。

### 规则整场模拟

从 2 开始，用规则 agent 打到过 A：

```bash
python -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out\v2\simulation.json --summary-only
```

输出完整 JSON 到 stdout：

```bash
python -m rice_poker.guandan_simulator --seed demo --max-hands 20
```

### 四 Agent 对局

只用规则 agent，不调用 LLM：

```bash
python -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --output-dir out\v2\four-agent --no-llm --summary-only
```

使用 DeepSeek flash，允许失败时规则兜底：

```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --seed four-agent-llm-001 --max-hands 120 --output-dir out\guandan_four_agent_match_llm --summary-only
```

严格 LLM 模式，每一手都必须来自有效 LLM 选择：

```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --strict-llm --seed four-agent-strict-001 --max-hands 120 --output-dir out\guandan_four_agent_match_llm_strict --summary-only
```

只让前 N 次决策调用 LLM，之后规则兜底：

```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --llm-call-limit 4 --seed probe-001 --output-dir out\guandan_four_agent_match_probe --summary-only
```

自定义四个 key 的变量名映射：

```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --key-names DS_API_KEY_1,DS_API_KEY_2,DS_API_KEY_3,DS_API_KEY_4
```

关闭 stderr 过程日志，只输出 JSON：

```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --quiet
```

### 复盘 HTML 报告

规则复盘，不调用 LLM：

```bash
python -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --output out/v2/classic-u001.html
```

#### 用 DeepSeek 复核单座决策

先按[同牌对照](#同牌对照)生成 `random.json`，在本地 `.env` 中配置 `DS_MODEL_PRO` 和 `DS_API_KEY` 或 `DS_API_KEY_1`。以下 PowerShell 示例从随机桌东家视角复核整副牌。超时和输出上限只在当前 PowerShell 会话生效。输出使用独立文件，保留离线报告。

```powershell
$env:LLM_TIMEOUT='240'
$env:DS_MAX_TOKENS='12288'
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent out/replay-comparison/random.json --focus u002 --samples 64 --use-llm --provider deepseek --output out/replay-comparison/random-u002-deepseek.html
```

打开生成的 HTML。页首从通过核对的点评中选取「建议改进」和「精彩出牌」各一例，有对应案例时才显示。点手号回到当时的牌桌。「本副复盘 · 核验后」根据本副计数和逐手证据生成，可跳至有分歧、值得推敲或被折叠的点评。也可在地址末尾添加 `#turn-10`。

- **为什么这样打**　教练根据出牌前的牌型、各座余量和牌权，说明这一手解决了什么问题或付出了什么代价。普通选择和只能过牌的回合不会被自动列为亮点。
- **换法与取舍**　有其他合法动作时，模型按编号选一个对照。本机还原牌张、剩余张数和可直接领出的组合。例子中若你出单张 6 保住了对 5，另一种出法是拆 5 跟牌，就能比较两条路线的代价。
- **下次判断**　把这手变成下一副可用的检查。展开「查看牌谱依据」可核对保留的同点数牌、逢人配或未见的更大单张。可一次领出仍需先取得领出权。
- **核对差异**　遇到可识别的事实冲突，页面保留模型原话并使用规则原评。手牌不超过 16 张时检查顺子、炸弹是否仍可组成，按最多 4,096 个搜索状态核算最少剩余手数。超出预算不报手数。最少手数假设之后能连续领牌，不代表一定能走完。
- **六种结论**　「精彩出牌」「合理出牌」「值得推敲」「建议改进」「策略分歧」「无需评价」由本地生成，保留模型和规则的原始评级。重点回合可包含分歧，但个人回看标记排除分歧。只能过和唯一出法都无需评价。判断依据和局限见[复盘优化方案](docs/复盘优化方案.md)。

- 单座命令默认离线。`--use-llm` 会消耗服务商额度，发送共用规则与[逐手教练指南](skills/guandan/references/coaching.md)、座位标识、本座决策时的手牌、公开局面、候选动作、规则初评以及可用的 ScoreNet 选择和模拟结果。其他座位的隐藏手牌和整副牌最终结果不进入请求。
- `--samples 64` 先在本地按同批余牌试打，再把结果发送给模型。省略此选项可跳过试打。普通单局 JSON 也可以复核，缺少对照动作时不会额外运行 ScoreNet。
- 单次在线复盘发送一次请求。DeepSeek 默认使用 JSON 输出并关闭扩展推理。成功后命令行显示模型标识、复核手数与服务商返回的用量。超时、截断、漏评、重复手号、无效对照编号或缺少必要解释会报错，原有 HTML 不会被本次失败覆盖。移除 `--use-llm` 可直接生成本地复盘。
- 请求参数见 [DeepSeek JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode/) 和 [思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)。

#### 复用点评与独立复验

已有上一节的东家在线报告时，运行下面的命令可在本机重读旧点评。程序重新计算 64 组初测，另用 256 组新余牌复验可选动作，再把结果写入新文件。整个过程不会请求模型。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent out/replay-comparison/random.json --focus u002 --samples 64 --verify-samples 256 --reuse-review out/replay-comparison/random-u002-deepseek.html --output out/replay-comparison/random-u002-coach.html
```

- `--verify-samples` 默认关闭。启用时须给出正数 `--samples`。复验使用另一条固定随机序列，两个动作共享同批余牌。每次运行相同参数会复现相同结果。初测与复验分开显示，复验不会进入模型请求。省略 `--reuse-review` 也可以独立运行本地复验。
- `--reuse-review` 与 `--use-llm` 互斥。输入须为带有规则原评和模型来源的项目单座 HTML。座位、手牌快照、备选动作或初测不匹配会报错。新版会按编号重新生成对照动作与牌谱依据。旧版可继续复用原文，不补写当时没有的优质标记或解释。请使用自己的报告，程序核对局面，无法鉴别第三方文件中点评的真实作者。
- 打开 `random-u002-coach.html`，从「先看这几手」跳至典型回合。头游出来后，单手面板比较净升级。遇到可识别的三带对组成或胜场错误，网页采用规则原评，并允许展开模型原文。选择依据、实测结果和局限见[复盘优化方案](docs/复盘优化方案.md)。

#### 多候选试打与残局枚举

已有抽样时，如果教练另选了一个合法动作，程序会用相同随机序列补测这手牌。即使原话被隔离，也能独立验证这个动作。初测、复验和双策略对照的原始两列保持不变。额外计算在本地完成，不增加模型请求。

使用[同牌对照](#同牌对照)默认种子生成的随机桌，无需在线服务即可重现第 26 手的三种出法和第 114 手的枚举。

```powershell
.\.venv\Scripts\python.exe -B -m rice_poker.guandan_replay_agent out/replay-comparison/random.json --focus u002 --samples 2 --study-turns 26 114 --exact-limit 2310 --output out/replay-comparison/endgames.html
```

- `--study-turns` 指定本座有不同合法备选的全局手号，按已有候选最多比较三种打法。需要已有试打或开启枚举。选择手号只限定主动扩展与枚举，教练选择不同动作时仍自动补测。
- `--exact-limit` 是每手允许枚举的实体牌分配总数，默认 0 关闭。不指定手号时检查所有可选回合。超限显示已有抽样，未抽样的回合只展示局面依据。上例的 2 组抽样仅供快速检查。
- 如需两种策略同时枚举，追加 `--scorenet-samples 128 --scorenet-turns 26 114`。第 114 手每种策略需跑 2,310 组、每组两种起手。耗时随分配数、策略数和候选数增加。仅按本座手牌和公开余量均匀分配，不能反映真实玩家偏好，也不证明最优。

指定 HTML 模板：

```bash
python -m rice_poker.guandan_replay_agent tests/fixtures/guandan/classic.json --focus u001 --template templates\guandan_replay_report.html --output out/v2/classic-u001.html
```

未标版本的牌谱按两套借风规则判定。裁判在首位玩家出完后，按两套规则从头核验。若结果存在歧义，须在副本里显式指定 `ruleset`。错序、伪造余牌或无法核验的牌谱会提示出错手号，不生成正式评分。兼容重放保留全部动作，报告标注适用规则与推断状态。

### PyQt GUI 可视化

打开单局 JSON：

```bash
python -m rice_poker.guandan_visualizer tests/fixtures/guandan/classic.json
```

打开整场 `match_summary.json`：

```bash
python -m rice_poker.guandan_visualizer out\v2\four-agent\match_summary.json
```

打开只有 `hand_*.json`、没有 `match_summary.json` 的历史目录：

```bash
python -m rice_poker.guandan_visualizer out\guandan_four_agent_match\live_20260607_113425
```

GUI 内按钮：

- `人机对局` 打开本地牌桌，与三名 AI 组队对战。
- `打开 JSON` 选择单局 JSON 或 `match_summary.json`。历史目录可通过命令行传入。
- `实时对局`：启动四 agent 实时对局，默认读 `.env`。
- `停止实时`：请求停止实时对局，等待当前 agent 返回后停。
- `当前牌局复盘`：按当前选中的 `复盘视角` 立即生成 HTML 报告。
- `赛后复盘`：已结束牌局直接生成；实时局未结束时登记请求，等该局结束自动生成。

### 旧版扑克牌素材下载

牌桌和复盘已自带新版牌面。以下命令仅用于获取旧版参考素材，默认写入独立目录。

查看下载计划，不联网下载：

```bash
python scripts\download_poker_cards.py --dry-run
```

下载 54 张旧牌面到 `out/legacy_poker_cards`：

```bash
python scripts\download_poker_cards.py
```

重新覆盖已有素材：

```bash
python scripts\download_poker_cards.py --overwrite
```

下载正文所有图片，包括封面/总览：

```bash
python scripts\download_poker_cards.py --all --output-dir assets\poker_article_images
```

指定源文件、超时和下载间隔：

```bash
python scripts\download_poker_cards.py --source 牌库.txt --output-dir out\legacy_poker_cards --timeout 20 --delay 0.1
```

## 裁判范围

- 四人两两结对，使用两副扑克牌，共 108 张，每人 27 张。
- 支持级牌与红心级牌配牌。
- 支持牌型：单张、对子、三连对、三同张、三同连张、三带对、顺子、炸弹、同花顺、四大天王。
- 支持逆时针出牌、过牌、一圈结束、借风出牌、玩家出完牌后的名次记录。
- 支持一副牌终局结算：上游方搭档二游升 3 级，搭档三游升 2 级，搭档下游升 1 级；过 A 单独标记。
- `schemaVersion=2` 的新局记录 `ruleset`、`dealStarter`、`dealtHands`、`tribute` 和 `initialHands`。裁判核对交换对象、最高贡牌、还牌上限、首出及牌张守恒。旧版缺失的交换明细无法追验。
- `classic` 在出完后等待其余在场玩家按序跟牌，所有人过牌后由搭档借风。`immediate` 保留旧版立即借风。双上或三人出完时直接结算。
- 过 A 沿用胜方自身级别为 A 且搭档非末位的判定，当前桌面级牌可以不同。
- Python 可用 `GuandanReferee(game).start()` 创建显式规则的初始状态。每次调用 `apply(action)` 后检查 `accepted`，用 `snapshot()` 读取牌权与牌圈，用 `finish()` 查询结算。导入旧谱时用 `validate_game(data)` 完成规则推断。

## 牌张编码

普通牌使用 `点数 + 花色`：

- 点数：`2 3 4 5 6 7 8 9 10 J Q K A`，也接受 `T` 表示 `10`。
- 花色：`H` 红心、`S` 黑桃、`C` 梅花、`D` 方片。
- 王牌：`SJ` 小王、`BJ` 大王。

两副牌中重复牌直接重复写同一个编码，例如 `["3H", "3H"]` 表示两张红心 3。referee 使用计数方式记牌，不要求为两副牌增加额外序号。

## 掼蛋对局数据格式

下方输入输出为字段示意，省略了部分手牌和动作。可直接运行的完整旧谱见 [回归样本](tests/fixtures/guandan/)，新版牌谱可用下文离线命令生成。

```json
{
  "gameId": "g_20260605_001",
  "game": "guandan",
  "mode": "classic",
  "levelRank": "2",
  "levels": {
    "A": "2",
    "B": "2"
  },
  "players": [
    { "uid": "u001", "seat": "E", "teamId": "A" },
    { "uid": "u002", "seat": "S", "teamId": "B" },
    { "uid": "u003", "seat": "W", "teamId": "A" },
    { "uid": "u004", "seat": "N", "teamId": "B" }
  ],
  "starter": "u001",
  "initialHands": {
    "u001": ["3H", "3H", "4S"],
    "u002": ["4H"],
    "u003": ["5H"],
    "u004": ["6H"]
  },
  "tribute": {
    "enabled": false,
    "antiTribute": false,
    "gives": [],
    "returns": []
  },
  "rounds": [
    {
      "turn": 1,
      "player": "u001",
      "action": "play",
      "cards": ["3H"],
      "declaredType": "单张",
      "remainCount": 26
    },
    {
      "turn": 2,
      "player": "u002",
      "action": "pass",
      "cards": [],
      "remainCount": 27
    }
  ],
  "result": {
    "winnerTeam": "A",
    "finishOrder": ["u001", "u003"],
    "upgrade": 3
  }
}
```

说明：

- `players` 的数组顺序就是本桌逆时针行动顺序；默认第 1、3 名玩家为一方，第 2、4 名玩家为一方，也可以显式传 `teamId`。
- `levelRank` 是当前这副牌的级牌点数，首副默认为 `2`。
- `levels` 是双方当前级数，用于终局升级；未提供时默认双方都等于 `levelRank`。
- `starter` 是首圈领出牌玩家；未提供时默认为 `players[0]`。
- `action` 取值为 `play` 或 `pass`。领出牌不能 `pass`。

## Referee 输出格式

```json
{
  "ok": true,
  "gameId": "g_20260605_001",
  "game": "guandan",
  "mode": "classic",
  "levelRank": "2",
  "rounds": [
    {
      "turn": 1,
      "player": "u001",
      "accepted": true,
      "action": "play",
      "analysis": {
        "kind": "single",
        "name": "单张",
        "primaryRank": "3",
        "size": 1
      },
      "errors": []
    }
  ],
  "state": {
    "nextPlayer": "u002",
    "finishOrder": [],
    "remainingCounts": {
      "u001": 26,
      "u002": 27,
      "u003": 27,
      "u004": 27
    },
    "playedCards": {
      "3H": 1
    }
  },
  "result": {
    "status": "in_progress"
  },
  "errors": []
}
```

一副牌结束时，`result` 会变为：

```json
{
  "status": "finished",
  "winnerTeam": "A",
  "finishOrder": ["u001", "u003"],
  "finishCase": "partner_second",
  "upgrade": 3,
  "rankResult": {
    "team": "A",
    "fromLevel": "2",
    "toLevel": "5",
    "passedA": false
  },
  "nextLevels": {
    "A": "5",
    "B": "2"
  }
}
```

当 `rankResult.passedA` 为 `true` 时，结果会额外包含 `matchWinnerTeam`，表示整局胜方。

## JS SDK 接口草案

本仓库尚未提供 JS SDK 或相应服务。以下示例仅描述计划中的调用形式。

```js
import { ReplaySDK } from '@game/guandan-replay-sdk'

const sdk = new ReplaySDK({
  appId: 'your-app-id',
  env: 'production',
  endpoint: 'https://api.game.com/guandan/replay'
})

const result = await sdk.analyze({
  gameId: 'g_20260605_001',
  gameData: guandanRecordJSON,
  options: {
    depth: 'detailed',
    focusPlayer: 'u001',
    ruleset: 'classic-guandan'
  }
})

sdk.analyzeStream({
  gameId: 'g_20260605_001',
  gameData: guandanRecordJSON,
  onChunk(chunk) {
    renderAnalysis(chunk)
  },
  onComplete(fullResult) {
    showReplayUI(fullResult)
  },
  onError(err) {
    showFallback(err)
  }
})

const history = await sdk.getHistory({ uid: 'u001', limit: 10 })
```

### SDK 草案中的复盘输出

以下是待设计的字段示例。当前 [Python 复盘器](rice_poker/guandan_replay_agent.py)保留 `good`、`bad`、`unable` 三种原评，`verdict` 为本地核验后的六类结论。

```json
{
  "score": 79,
  "percentile": 68,
  "summary": "开局抢牌权积极，中盘炸弹使用偏早，终局对搭档名次保护不足。",
  "rounds": [
    {
      "turn": 12,
      "rating": "mistake",
      "actual": ["KH", "KS"],
      "suggested": ["QD"],
      "reason": "过早拆对子 K，削弱后续压制和接风能力。",
      "impact": -12,
      "dimension": "牌权控制"
    }
  ],
  "suggestions": [
    "保留高对子用于中后盘接牌权。",
    "炸弹优先用于阻止对手上游或保护搭档二游。",
    "进入 10 张以内后优先规划出清路径和借风机会。"
  ],
  "tags": ["控牌偏弱", "炸弹时机偏早", "终局规划不足"]
}
```

### SDK 草案中的复盘提示词

```text
# System Prompt
你是一位掼蛋专业复盘分析师。请基于 referee 校验后的对局数据分析玩家决策，并输出严格 JSON。

## 评分维度
- 牌型选择：是否选择了合理牌型组合，是否过早拆关键牌。
- 牌权控制：是否有效获得、保留或转交出牌主动权。
- 炸弹与同花顺时机：是否在阻断上游、保护搭档、终局冲刺时使用。
- 搭档协作：是否配合搭档冲游、借风和压制对手。
- 终局规划：是否为最后几手保留可出清路径。

## 标注规则
- 每手牌标注为 optimal / acceptable / mistake。
- 对 mistake 给出替代出牌、原因和分值影响。
- 总分 0-100，输出 percentile、summary、rounds、suggestions、tags。

## 对局数据
{{guandan_referee_checked_game_json}}
```

## 合法出牌请求示例

列出当前手牌中所有能压过上一手的打法：

```bash
python skills/guandan/scripts/list_legal_plays.py request.json
```

`request.json` 示例：

```json
{
  "levelRank": "2",
  "hand": ["3H", "3S", "2H", "4C", "4D", "AH", "SJ", "BJ"],
  "previousPlay": {
    "cards": ["KH", "KS"],
    "declaredType": "pair"
  },
  "includePass": true
}
```

## Guandan Agent

referee 每次轮到某个玩家行动时，可以把当前场面传给 agent：

```json
{
  "agentUid": "u001",
  "levelRank": "2",
  "hand": ["3H", "3S", "2H", "4C", "4D", "AH", "SJ", "BJ"],
  "previousPlay": {
    "player": "u002",
    "cards": ["KH", "KS"],
    "declaredType": "pair"
  },
  "players": [
    { "uid": "u001", "teamId": "A" },
    { "uid": "u002", "teamId": "B" },
    { "uid": "u003", "teamId": "A" },
    { "uid": "u004", "teamId": "B" }
  ],
  "remainingCounts": {
    "u001": 8,
    "u002": 20,
    "u003": 18,
    "u004": 17
  }
}
```

调用：

```bash
python -m rice_poker.guandan_agent scene.json
```

禁用 LLM、只用规则引擎：

```bash
python -m rice_poker.guandan_agent scene.json --no-llm
```

输出字段名固定。`EmotionalExpression` 是经过手牌泄露检查的中文短句。

```json
{
  "Analysis": "选择 AH,2H（对子）。用较低成本压过上一手，争取拿回牌权。",
  "Play": {
    "action": "play",
    "cards": ["AH", "2H"],
    "type": "pair",
    "typeName": "对子"
  },
  "EmotionalExpression": "稳一点，先保牌权。"
}
```

`.env` 支持的 DeepSeek 连接配置：

- `DS_URL`：例如 `https://api.deepseek.com`，会解析为 `https://api.deepseek.com/chat/completions`。
- `DS_API_KEY_1` / `DS_API_KEY_2` / `DS_API_KEY_3` / `DS_API_KEY_4`：四个 agent 按玩家顺序使用；单 agent 调用缺少 `DS_API_KEY` 时会默认使用 `DS_API_KEY_1`。
- `DS_MODEL_PRO`：复盘/分析默认使用的 DeepSeek pro 模型。
- `DS_MODEL_FLASH`：出牌/四 agent 对局默认使用的 DeepSeek flash 模型。
- `LLM_TIMEOUT`
- `DS_MAX_TOKENS`

兼容旧变量名：

- `DS_API_KEY`
- `DS_MODEL`
- `DS_FLASH_MODEL`
- `LLM_MODEL_ID`
- `LLM_API_KEY`
- `LLM_BASE_URL`
- `LLM_MAX_TOKENS`
- `ENDPOINT_URL`

当 `ENDPOINT_URL` 不存在时，agent 会把 `LLM_BASE_URL` 规范化成 OpenAI-compatible `/v1/chat/completions` 地址。LLM 只用于在合法候选中复核选择；若超时、异常或返回非法候选，agent 会回退到规则引擎。
`LLM_MAX_TOKENS` 默认是 `65536`，用于兼容带 reasoning 阶段的模型；测试脚本也支持 `--max-tokens` 临时覆盖。

DeepSeek provider：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek
python scripts/test_guandan_agent_llm.py --provider deepseek --case finish_pair --cases 1
```

`DS_URL=https://api.deepseek.com` 会解析为 `https://api.deepseek.com/chat/completions`。

DeepSeek flash provider：

```bash
python -m rice_poker.guandan_agent scene.json --provider deepseek-flash --model deepseek-v4-flash
python scripts/test_guandan_agent_llm.py --provider deepseek-flash --model deepseek-v4-flash --cases 20 --summary-only
```

如果 `.env` 里配置了 `DS_MODEL_FLASH`，可以省略 `--model`。旧变量名 `DS_FLASH_MODEL` 仍然兼容。

## Poker 人设与情绪表达

出牌 agent 的牌手名叫 Poker：自信、嘴硬、会算牌。它的决策必须来自合法候选，但 `EmotionalExpression` 可以是牌桌情绪短句，例如：

- `小小对3也敢出？`
- `这点小牌，也敢拦我？`
- `哈哈哈，我们快胜利了！`
- `一把出清，牌桌见分晓。`
- `这炸弹先收着，关键时刻再响。`

模型可自由生成 36 字以内的中文短句，内容限于公开牌局和节奏。程序过滤明显泄露手牌的台词，必要时使用规则短句。

仓库保留了早期 DeepSeek flash 20 个随机场景的测试结果，本轮离线验收未调用线上模型。

- `out/deepseek_flash_20_scenarios_summary.json`
- `out/deepseek_flash_batch1.json`
- `out/deepseek_flash_batch2.json`
- `out/deepseek_flash_batch3.json`
- `out/deepseek_flash_batch4.json`

## 完整牌局模拟

模拟器会从 `2` 开始自动发牌、让四个规则 agent 出牌、每副牌结束后调用 referee 校验，并持续升级直到某队过 A。

```bash
python -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out/v2/simulation.json --summary-only
```

本地复验 `full-match-001` 共 11 副、927 手，B 队过 A，最终 A 队为 J、B 队为 A。11 副均通过独立复验。命令会写入一份包含 `hands` 的整场 JSON。

## 离线回归和同牌换边

```bash
python -B -m unittest discover -s tests
python -B scripts/evaluate_guandan.py --seed rice-paired --pairs 100
```

每组使用同一发牌、级数 2 和同一首出，把可选残局策略分别交给 A、B 两队。余牌不超过 8 张时，该策略估算连续领出所需的最少手数。统计胜率、保守的 95% 区间、每副平均升级数、双上率与运行异常。100 组试验中实验策略赢 101 副，原策略赢 99 副，证据不足以改变默认策略。离线程序记录超时异常，不模拟网络延迟。

## 四 Agent 实战编排

`rice_poker.guandan_llm_match` 会把四个玩家分别绑定到四个 agent，referee 每轮把场面传给当前 agent，并把 agent 返回的出牌记录进本局 replay。每一局单独写一个文件，整场另写 `match_summary.json`。单局文件名包含双方等级和当前级牌，例如 `hand_001_team-A-level-2_team-B-level-2_current-2.json`。

agent 每次收到的输入包含：
- `cardCounter`：每张牌在未知区还剩多少，已扣除已出牌和自己的手牌。
- `remainingCounts`：四家剩余手牌数。
- `levelRank` / `levels`：当前级牌和双方级数。
- `hand`：当前 agent 自己的手牌。
- `previousPlay`：上一手非 pass 出牌；领出时为 `null`。
- `legalCandidates`：referee/规则引擎算出的所有当前可出牌型，包含可用的 pass。
- `tribute`：本局赛前贡牌、还牌、抗贡信息。

`.env` 中四个 DeepSeek key 默认按玩家顺序映射：
- `u001` -> `DS_API_KEY_1`
- `u002` -> `DS_API_KEY_2`
- `u003` -> `DS_API_KEY_3`
- `u004` -> `DS_API_KEY_4`

如果仍使用旧写法 `DS_API_KEY` + `DS_API_KEY_1..3`，也会按旧顺序兼容。

真实 DeepSeek flash 跑法：
```bash
python -m rice_poker.guandan_llm_match --env .env --provider deepseek-flash --strict-llm --seed four-agent-llm-001 --max-hands 120 --output-dir out/guandan_four_agent_match_llm --summary-only
```

模型只收到排名前 8 个可执行候选，`CandidateIndex` 必须是本次展示过的整数编号。`--strict-llm` 要求每手都调用并返回合法编号，失败即停止。普通模式会回退到规则出牌及对应说明。

- `--skip-forced` 可在普通模式下跳过唯一候选的请求。严格模式忽略该选项。
- 默认牌谱省略逐手 `agentInput`。需要审计时加 `--record-inputs`，这会保留手牌与全部可执行候选。两种牌谱都含四家初始牌，只应在适当范围共享。
- 模型调用在 `agentOutput.llmMetrics` 记录展示编号、有效选择、耗时及服务商实际返回的 token 用量。回退可查 `llmError` 和 `fallbackReason`。

运行时默认会把过程日志输出到 stderr，包括 match 开始、四个 agent 的 key 映射、每局文件名、贡牌/还牌/抗贡、每手出牌、LLM 状态、每局结果和最终结果。最终 JSON 仍输出到 stdout；需要纯 JSON 时加 `--quiet`。

从第二局起会根据上一局名次记录并执行贡还牌：
- 单贡：下游向上游进贡最大牌，红心级牌除外。
- 双贡时，大贡给上游，小贡给二游，同点按顺时针进贡。贡给上游者首出。
- 贡方合计抓到两张大王则抗贡，本局不交换，由上游首出。
- 还牌可选牌面不超过 10 的牌。模拟器在可还牌中选牌力最低的一张。若没有可还牌，程序报告错误，等待明确地方规则。

单局 JSON 中会同时保存 `dealtHands`（发牌后、贡牌前）、`initialHands`（贡还牌后，供 referee 校验和开打）、`tribute.gives[]`、`tribute.returns[]`、`tribute.antiTribute`。

## PyQt 牌局可视化

启动可视化窗口：
```bash
python -m rice_poker.guandan_visualizer out/guandan_tribute_log_check/match_summary.json
```

也可以直接打开单局 JSON：
```bash
python -m rice_poker.guandan_visualizer tests/fixtures/guandan/classic.json
```

### 回放操作

- 四个座位的手牌沿牌桌四边排列。中央显示当前轮次、手号和最近的动作，金色头像圈表示当前手的行动者。
- 右侧记牌器按点数显示未出牌张数。级牌以金色标记，红桃级牌单独列出，已经计入级牌总数。顶部显示双方等级，底栏显示进贡或抗贡信息。
- 按左右方向键或「前一步」「下一步」逐手查看，拖动进度条可直接跳转。按空格或「播放」自动前进，到最后一手自动停止。此时再次播放从开局开始。
- 打开多副牌谱后，在进度条左侧选择牌局。切换后暂停，回到所选牌局的开头。实时模式自动跟随最新动作，结束后可手动回放。
- 下方 `复盘视角` 可以选择任一玩家，`当前牌局复盘` 会立刻按当前选中的单局生成该视角 HTML 复盘报告；报告默认调用 `.env`/`.ENV` 里的 DeepSeek pro，失败时自动降级为规则复盘。
- `赛后复盘` 用于实时对局或已结束单局：已结束时立即生成赛后报告；实时局未结束时会先登记当前视角，等该局结束后自动生成并打开报告。
- 可视化界面生成的复盘报告默认写入 `out/visualizer_reviews/`，文件名包含牌局、复盘模式和视角。

如果想先验证 referee、记录和单局文件落盘，不打 API：
```bash
python -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --output-dir out/v2/four-agent --no-llm --summary-only
```

本地复验 `four-agent-full-001` 共 12 副、995 手，A 队过 A，最终 A 队为 A、B 队为 K。12 副均通过独立复验。

以下为仓库旧版本的 DeepSeek flash 四 agent 探针结果。前 4 次决策真实调用 LLM，后续规则兜底继续打完整场，`handsPlayed=14`，`matchWinnerTeam=B`，所有单局 `validationOk=true`，结果位于 `out/guandan_four_agent_match_llm_probe_verified/`。前 4 手 `agentOutput` 均无 `llmError`。
