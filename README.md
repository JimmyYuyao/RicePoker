# RicePoker Guandan Referee

本项目先实现掼蛋对局的 referee 层：负责发牌、记牌、校验出牌是否合法、维护回合状态，并在一副牌结束时计算上游方升级数和胜负结果。后续的复盘 agent 可以在 referee 产出的结构化结果上继续做评分、建议和自然语言分析。

规则来源：仓库根目录的 `掼蛋规则.docx`。项目内可加载规则 skill 位于 `skills/guandan/SKILL.md`。

LLM 出牌 agent 和复盘 agent 会在请求中读取并附带 `skills/guandan/SKILL.md` 原文；代码里的短策略摘要只作为补充上下文。

## Requirements

- Python 3.11+ 推荐。
- 核心 referee、规则 agent、模拟器、复盘 HTML 生成基本只依赖 Python 标准库。
- GUI 需要 Qt 绑定，默认 `requirements.txt` 安装 `PyQt5`；代码也支持 `PySide6`，如果你更习惯 PySide6，可以手动安装 `PySide6` 替代 PyQt5。
- 角色头像透明处理和部分可视化测试需要 `Pillow`。
- LLM 调用使用标准库 `urllib`，不需要额外 HTTP 客户端。

安装依赖：

```bash
python -m pip install -r requirements.txt
```

如果只跑 referee、规则模拟、命令行复盘，不启动 GUI，通常可以不装 Qt；但为了完整运行测试和可视化，建议安装 `requirements.txt`。

## 配置 `.env`

先复制模板：

```bash
copy .env.example .env
```

Linux/macOS:

```bash
cp .env.example .env
```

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

下面所有命令都在仓库根目录执行。

### 测试与语法检查

运行全部单元测试：

```bash
python -m unittest discover -s tests -v
```

检查主要模块语法：

```bash
python -m py_compile rice_poker\guandan_referee.py rice_poker\guandan_agent.py rice_poker\guandan_simulator.py rice_poker\guandan_llm_match.py rice_poker\guandan_replay_agent.py rice_poker\guandan_visualizer.py
```

### Referee：发牌与校验

校验一局 JSON：

```bash
python -m rice_poker.guandan_referee path\to\hand.json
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
python -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out\guandan_match_simulation.json --summary-only
```

输出完整 JSON 到 stdout：

```bash
python -m rice_poker.guandan_simulator --seed demo --max-hands 20
```

### 四 Agent 对局

只用规则 agent，不调用 LLM：

```bash
python -m rice_poker.guandan_llm_match --seed four-agent-rule-001 --max-hands 120 --output-dir out\guandan_four_agent_match_rule_run --no-llm --summary-only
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
python -m rice_poker.guandan_replay_agent path\to\hand.json --focus u001 --output out\replay_u001.html
```

使用 DeepSeek pro 润色/复核复盘：

```bash
python -m rice_poker.guandan_replay_agent path\to\hand.json --focus u001 --use-llm --env .env --provider deepseek --output out\replay_u001.html
```

指定 HTML 模板：

```bash
python -m rice_poker.guandan_replay_agent path\to\hand.json --focus u001 --template templates\guandan_replay_report.html --output out\replay_u001.html
```

历史旧日志兼容：如果旧版四 agent 日志里有已关闭牌圈后多写的空 `PASS`，复盘会跳过这些无效行；如果只剩旧借风顺序造成的纯 `out of turn` 差异，会以 `bestEffort` 模式继续生成，并在报告 JSON 的 `legacyRepair` 字段里记录。

### PyQt GUI 可视化

打开单局 JSON：

```bash
python -m rice_poker.guandan_visualizer out\guandan_tribute_log_check\hand_002_team-A-level-5_team-B-level-2_current-5.json
```

打开整场 `match_summary.json`：

```bash
python -m rice_poker.guandan_visualizer out\guandan_four_agent_match_rule_run\match_summary.json
```

打开只有 `hand_*.json`、没有 `match_summary.json` 的历史目录：

```bash
python -m rice_poker.guandan_visualizer out\guandan_four_agent_match\live_20260607_113425
```

GUI 内按钮：

- `打开 JSON`：选择单局 JSON、`match_summary.json`，或可加载的历史目录。
- `实时对局`：启动四 agent 实时对局，默认读 `.env`。
- `停止实时`：请求停止实时对局，等待当前 agent 返回后停。
- `当前牌局复盘`：按当前选中的 `复盘视角` 立即生成 HTML 报告。
- `赛后复盘`：已结束牌局直接生成；实时局未结束时登记请求，等该局结束自动生成。

### 扑克牌素材下载

查看下载计划，不联网下载：

```bash
python scripts\download_poker_cards.py --dry-run
```

下载 54 张牌面到 `assets/poker_cards`：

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
python scripts\download_poker_cards.py --source 牌库.txt --output-dir assets\poker_cards --timeout 20 --delay 0.1
```

## 第一版范围

- 四人两两结对，使用两副扑克牌，共 108 张，每人 27 张。
- 支持级牌与红心级牌配牌。
- 支持牌型：单张、对子、三连对、三同张、三同连张、三带对、顺子、炸弹、同花顺、四大天王。
- 支持逆时针出牌、过牌、一圈结束、借风出牌、玩家出完牌后的名次记录。
- 支持一副牌终局结算：上游方搭档二游升 3 级，搭档三游升 2 级，搭档下游升 1 级；过 A 单独标记。
- 贡牌、还牌、抗贡、报牌先作为对局数据字段预留，第一版 referee 不强制执行赛前贡还牌流程。

## 牌张编码

普通牌使用 `点数 + 花色`：

- 点数：`2 3 4 5 6 7 8 9 10 J Q K A`，也接受 `T` 表示 `10`。
- 花色：`H` 红心、`S` 黑桃、`C` 梅花、`D` 方片。
- 王牌：`SJ` 小王、`BJ` 大王。

两副牌中重复牌直接重复写同一个编码，例如 `["3H", "3H"]` 表示两张红心 3。referee 使用计数方式记牌，不要求为两副牌增加额外序号。

## 掼蛋对局数据格式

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

## JS SDK 接口改为掼蛋模式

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

## Agent 输出格式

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

## Agent Prompt 模板改为掼蛋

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

## Python referee 使用

校验对局文件：

```bash
python -m rice_poker.guandan_referee path/to/game.json
```

按玩家列表发牌：

```bash
python -m rice_poker.guandan_referee --deal u001,u002,u003,u004 --seed demo
```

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

## 扑克牌素材下载

`牌库.txt` 是 B 站扑克牌素材页的 HTML dump。可以用脚本抽取正文图片并下载：

```bash
python scripts/download_poker_cards.py
```

默认下载 54 张牌面图到 `assets/poker_cards`，跳过页面开头的封面/总览说明图，并按项目牌码命名为 `AS.jpg`、`2S.jpg`、...、`BJ.jpg`。先查看计划但不下载：

```bash
python scripts/download_poker_cards.py --dry-run
```

如果想把封面、总览等正文图片也一起下载：

```bash
python scripts/download_poker_cards.py --all --output-dir assets/poker_article_images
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

输出固定为英文 key，`EmotionalExpression` 的内容来自受限中文白名单：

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

情绪表达仍然是受限集合，只围绕牌局和出牌，不做人身攻击、不输出脏话。

DeepSeek flash 已完成 20 个随机场景 smoke test，结果保存在：

- `out/deepseek_flash_20_scenarios_summary.json`
- `out/deepseek_flash_batch1.json`
- `out/deepseek_flash_batch2.json`
- `out/deepseek_flash_batch3.json`
- `out/deepseek_flash_batch4.json`

## 完整牌局模拟

模拟器会从 `2` 开始自动发牌、让四个规则 agent 出牌、每副牌结束后调用 referee 校验，并持续升级直到某队打 `A` 且过 A。

```bash
python -m rice_poker.guandan_simulator --seed full-match-001 --max-hands 120 --output out/guandan_match_simulation.json --summary-only
```

本地示例结果：

- `handsPlayed`: `9`
- `matchWinnerTeam`: `A`
- `finalLevels`: `{ "A": "A", "B": "6" }`
- 所有副牌 `validationOk`: `true`

完整 replay 保存在 `out/guandan_match_simulation.json`。

## 四 Agent 实战编排

`rice_poker.guandan_llm_match` 会把四个玩家分别绑定到四个 agent，referee 每轮把场面传给当前 agent，并把 agent 返回的出牌记录进本局 replay。每一局单独写一个文件，整场另写 `match_summary.json`。单局文件名包含双方等级和当前级牌，例如 `hand_001_team-A-level-2_team-B-level-2_current-2.json`。

agent 每次收到的输入包含：
- `cardCounter` / `unseenCardCounts`：每张牌在未知区还剩多少，已扣除已出牌和自己的手牌。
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

`--strict-llm` 表示每一手都必须由 LLM 在 `legalCandidates` 中选择；如果 LLM 连接失败、JSON 不合法、`CandidateIndex` 不在候选中，或出牌无法通过 referee 校验，程序会立即停止，不会使用规则引擎替它打。

运行时默认会把过程日志输出到 stderr，包括 match 开始、四个 agent 的 key 映射、每局文件名、贡牌/还牌/抗贡、每手出牌、LLM 状态、每局结果和最终结果。最终 JSON 仍输出到 stdout；需要纯 JSON 时加 `--quiet`。

从第二局起会根据上一局名次记录并执行贡还牌：
- 单贡：下游向上游进贡最大牌，红心级牌除外。
- 双下：下游贡上游，三游贡二游。
- 贡方合计抓到两张大王则抗贡，本局不交换。
- 上游按当前实现还最小的 `10` 以下牌。

单局 JSON 中会同时保存 `dealtHands`（发牌后、贡牌前）、`initialHands`（贡还牌后，供 referee 校验和开打）、`tribute.gives[]`、`tribute.returns[]`、`tribute.antiTribute`。

## PyQt 牌局可视化

启动可视化窗口：
```bash
python -m rice_poker.guandan_visualizer out/guandan_tribute_log_check/match_summary.json
```

也可以直接打开单局 JSON：
```bash
python -m rice_poker.guandan_visualizer out/guandan_tribute_log_check/hand_002_team-A-level-5_team-B-level-2_current-5.json
```

界面布局：
- 四个 agent 的手牌按上下左右贴着牌桌四边，使用 `assets/poker_cards` 里的牌面图叠放渲染；除最上层牌外，其余牌只露出数字和花色，手牌按从小到大排序，27 张手牌不需要拖动滚动条查看。
- 中间显示当前步骤对应的一手出牌或 PASS。
- 左上角是记牌器：按点数聚合，不分花色，大小王单独列出，当前级牌高亮。
- 右上角显示当前级牌、A/B 队级别和贡牌摘要。
- 历史牌局可以用 `前一步` / `下一步` 按钮逐手回放，也支持键盘左右方向键。
- 打开 `match_summary.json` 时，下方下拉框可以在多局之间切换。
- 下方 `复盘视角` 可以选择任一玩家，`当前牌局复盘` 会立刻按当前选中的单局生成该视角 HTML 复盘报告；报告默认调用 `.env`/`.ENV` 里的 DeepSeek pro，失败时自动降级为规则复盘。
- `赛后复盘` 用于实时对局或已结束单局：已结束时立即生成赛后报告；实时局未结束时会先登记当前视角，等该局结束后自动生成并打开报告。
- 可视化界面生成的复盘报告默认写入 `out/visualizer_reviews/`，文件名包含牌局、复盘模式和视角。

如果想先验证 referee、记录和单局文件落盘，不打 API：
```bash
python -m rice_poker.guandan_llm_match --seed four-agent-full-001 --max-hands 120 --output-dir out/guandan_four_agent_match_rule_run --no-llm --summary-only
```

本地规则模式已跑通一整场：`handsPlayed=16`，`matchWinnerTeam=B`，所有单局 `validationOk=true`，单局文件位于 `out/guandan_four_agent_match_rule_run/hand_*_team-*-level-*_team-*-level-*_current-*.json`。

已完成一次 DeepSeek flash 四 agent 探针：前 4 次决策真实调用 LLM，后续规则兜底继续打完整场，`handsPlayed=14`，`matchWinnerTeam=B`，所有单局 `validationOk=true`，结果位于 `out/guandan_four_agent_match_llm_probe_verified/`。前 4 手 `agentOutput` 均无 `llmError`。
