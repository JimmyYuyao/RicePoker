## Why

2026-12-17 玩家希望推进教练复盘。当前规则 AI 既负责初测又负责复验，未隔离续局策略的影响。人机窗口也缺少跨副查看本人选择的入口。

## What Changes

- 在指定单座回合用同组余牌分别由规则 AI 和 ScoreNet 续打，报告保留两组结果。
- 人机牌桌增加本地个人复盘，按机会统计近期打法，能回到对应牌局和手号。
- 同步说明及测试，保留原复盘口径、默认速度和隐私边界。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `match-replay` 增加同局面双策略续打。
- `human-play` 增加跨副个人复盘。

## Impact

单座命令、续局模拟、人机桌面及 HTML 模板。默认不增加推理或外部费用。
