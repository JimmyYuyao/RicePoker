## Why

2026-12-14，用户授权落实之前的 RicePoker 调研方案。当前 88 份旧文件仅 2 份可直接通过裁判，配牌可能漏掉整手出清。每手反复校验历史也拖慢实战。

## What Changes

- 统一回合、借风和贡还牌语义，保留已存数据。
- 用完整候选生成器支持实战、单 Agent 与复盘。减少重复校验、记录与模型请求。
- 增加可运行的回归及策略对照。无付费模型实测，无 Git 历史清理。

## Capabilities

### New Capabilities

- `guandan-rules` 版本化单局校验和行动顺序。
- `legal-plays` 完整合法牌型与出牌选择。
- `match-replay` 低重复的实战与复盘。

### Modified Capabilities

无。

## Impact

新牌谱明确版本和借风规则。旧完整有效牌谱按兼容规则读取，无法合法重放的记录不出具正式评分。
