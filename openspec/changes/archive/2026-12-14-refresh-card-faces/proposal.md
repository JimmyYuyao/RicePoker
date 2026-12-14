# 更新掼蛋牌面

## Why

2026-12-14，用户希望用 imagegen 替换不美观的牌面。原先 54 张来源图尺寸与边距不一，四人手牌叠放后尤其需要清晰的角标。

## What Changes

- 用原创稻穗主题插画和统一的双向角标制作 54 张常规扑克牌面，保留所有牌码、路径和格式。
- 验证 Qt 叠牌与 HTML 小图可辨识性。保持现有游戏规则、角色头像及牌桌布局。

## Capabilities

### New Capabilities

- `card-faces` 统一牌面资源和双端显示要求。

### Modified Capabilities

无。

## Impact

`assets/poker_cards`、旧素材下载工具、素材说明和自动化测试。已有牌谱无需迁移。
