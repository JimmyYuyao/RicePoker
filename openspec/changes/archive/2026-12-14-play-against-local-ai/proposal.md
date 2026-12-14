## Why

2026-12-14 用户希望接入现有 AI 引擎来玩人机掼蛋。当前基线为 c2a5885 加本地已归档的统一引擎、牌面和流程。项目具备规则与远程模型决策，但只有四座自动对局和回放，缺少人类操作席位。

## What Changes

- 接入 Guandan Arena 的 ScoreNet ONNX 离线策略，保留原规则引擎作为备用。
- 提供一人和三名 AI 的 Qt 牌桌，支持提示、跟牌、过牌、连续升级和赛后回看。
- 沿用 RicePoker 裁判，不请求线上模型，不引入外部游戏界面或重训权重。

## Capabilities

### New Capabilities

- `human-play` 人机对局与本地 AI 选择。

### Modified Capabilities

无。现有四 Agent 对局、回放及规则语义保持不变。

## Impact

增加本地 ONNX 权重、授权声明、推理依赖、桌面入口及回归。模型依赖不可用时仍可使用原规则 AI。
