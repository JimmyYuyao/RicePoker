# RicePoker 更新日志

按日期倒序记录玩家和开发者可感知的变化。当前用法见 [README](README.md)，决策、实现和审核记录见 [OpenSpec 归档](openspec/changes/archive/)。

## 2026-12-14 · 未发布

### Qt 牌桌与回放

- 统一人机、结算和回放窗口的配色与控件。四个座位使用不同的「稻穗王庭」角色，行动席有金色标记。手牌较多时突出角标，牌少时展开显示。
- 增加级牌标记、H 键提示和可关闭的出牌动效。修正双上过 A 后继续显示升级的文案，区分升至 A、仍打 A 与过 A 获胜。
- [回放窗口](README.md#回放操作)增加拖动定位、空格播放与暂停。记牌器随当前手更新，切换牌局或到达末手时停止。保留原有牌谱格式和启动命令。

### 本地人机对局

- 新增 [Windows 启动器](Play.cmd)和 `python -m rice_poker.guandan_play`。玩家坐南位，与北位 AI 搭档。支持拖选、重选、提示、牌型声明、过牌、连续升级、贡还牌和赛后回放。详见[人机操作](README.md#人机掼蛋)。
- 默认用随仓库提供的 [ScoreNet](models/scorenet/README.md) 在本地 CPU 上选牌。模型不可用或超时会提示并切换为规则 AI。可用 `--engine rule` 直接选择规则 AI。无需配置云端密钥。
- 完成的单副牌谱写入 `out/human/` 下的时间戳目录，逐手记录决策来源。赛后文件包含四家起手牌，分享前请确认范围。
- **升级现有环境**时，在项目虚拟环境中重新执行 `python -m pip install -r requirements.txt`，安装新增的 NumPy 和 ONNX Runtime。已安装 Qt 与 Pillow 的用户仍可只玩规则模式。

### 牌桌与复盘

- 换用「稻穗王庭」[54 张新牌面](assets/rice_court/proof.jpg)，保留原牌码和文件名。牌桌和 HTML 报告共用素材。原图集及生成说明见[牌面目录](assets/rice_court/README.md)。
- 旧版素材下载脚本默认写入 `out/legacy_poker_cards`，避免覆盖当前牌面。
- 支持从指定玩家视角生成[离线复盘](README.md#离线复盘)。先校验动作和牌权，无法验证时报告问题，停止正式评分。

### 裁判与牌谱兼容

- 模拟器、四 Agent 对局和人机玩法共用逐手裁判。新版 `schemaVersion=2` 牌谱记录规则版本、发牌、贡还牌及开局状态。
- 默认 `classic` 允许在玩家出完后继续跟牌，保留 `immediate` 兼容旧版立即借风。旧谱无须批量转换。无法唯一推断规则时，在副本中显式指定 `ruleset`，保留原始动作。[历史回归](openspec/changes/archive/2026-12-14-unify-guandan-engine/implementation.md)覆盖 86 份 classic 和 2 份 immediate。
- 四 Agent 牌谱默认省略逐手 `agentInput`，需要完整输入时加 `--record-inputs`。普通模式可用 `--skip-forced` 跳过唯一合法动作的模型请求。严格模式仍要求每手成功调用模型。详见[四 Agent 实战编排](README.md#四-agent-实战编排)。

### 开发流程

- 新增 [OpenSpec 六阶段流程](openspec/README.md)、项目模板、归档检查、离线回归和同牌换边评估。
- 将[更新说明文件](openspec/README.md#同步说明文件)纳入任务、实施与审核。用户可见变化同步 README 和本日志，内部改动可记录免更理由。归档前检查说明记录及最后一次审核的复核结果。
