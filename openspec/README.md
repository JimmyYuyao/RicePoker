# RicePoker 开发与审核流程

一个可独立交付、可独立回退的目标对应一个变更。开发者维护事实与证据，审核者核对这些证据，维护者决定是否合并或发布。大小改动共用同一套记录，小改动可以各写一行。

## 开始任务

使用 [OpenSpec CLI](https://github.com/Fission-AI/OpenSpec) 2.4.1。本仓库通过[项目级 schema](schemas/ricepoker/schema.yaml)增加实施与审核阶段，配置只作用于本项目。已有同名命令可直接用。未安装时可用 `pnpm dlx @fission-ai/openspec@2.4.1` 替代下文的 `openspec`，或用 `npm install -g @fission-ai/openspec@2.4.1` 安装。无需重新初始化。参考[官方定制指南](https://github.com/Fission-AI/OpenSpec/blob/main/docs/customization.md)。

在项目根目录先检查现状。以下以新的示例任务 `fix-borrow-wind` 演示。名称由小写英文和连字符组成，每次只创建一次。

```sh
git status --short
openspec list
openspec list --specs
openspec new change fix-borrow-wind
openspec status --change fix-borrow-wind
openspec instructions proposal --change fix-borrow-wind
```

CLI 创建变更目录和元数据。按 `instructions` 返回的路径、模板和依赖手写或由助手填写各文件。将命令中的 `proposal` 依次替换为 `specs`、`design`、`tasks`、`implementation`、`review`。用 `status` 查看还有哪些文件缺失。CLI 看到文件即标记产物已存在，内容和证据另行核验。

## 六个阶段

| 阶段 | 位置 | 进入下一阶段前应回答的问题 |
|---|---|---|
| 1 立项 | [proposal.md](schemas/ricepoker/templates/proposal.md) | 谁何时提出什么问题？基线、预期收益、影响范围和非目标是什么？ |
| 2 规格 | [specs/能力名/spec.md](schemas/ricepoker/templates/spec.md) | 可以观察到什么变化？正常、异常及兼容场景如何验收？ |
| 3 决策 | [design.md](schemas/ricepoker/templates/design.md) | 谁基于什么证据选择哪种方案？其他选项、代价、风险及回退步骤是什么？ |
| 4 拆分 | [tasks.md](schemas/ricepoker/templates/tasks.md) | 每个任务关联哪项决策？哪些操作和说明会变化？ |
| 5 实施 | [implementation.md](schemas/ricepoker/templates/implementation.md) | 哪些代码与说明已修改？怎样重现结果，和设计有何差异？ |
| 6 审核 | [review.md](schemas/ricepoker/templates/review.md) | 操作与文档是否一致？哪些场景已覆盖，谁复验了什么？ |

**编号示例**。在 `design.md` 写 `- D1 · 日期 · 决策人 · 选择及理由`。在 `tasks.md` 写 `- [ ] 1.1 D1 补齐轮次验证，运行借风用例`。落地后写 `### 1.1 补齐轮次验证`，按模板列出修改、验证和结果，再勾选任务。编号在同一变更内唯一。决策有变化时追加 `D2` 并注明替代 `D1` 的原因。避免覆盖已有记录。

变更内的规格记录增量，归档后 `openspec/specs` 存放当前有效要求。新增能力写 `## Purpose` 和 `## ADDED Requirements`。修改已有行为用 `## MODIFIED Requirements` 并保留完整的新要求和场景。每项验收至少有一组 WHEN 和 THEN。本项目的六阶段流程适用于有可验收要求的任务。仅纠正错字等无行为变化的工作，可直接记录在相关变更，不必虚构新能力。

## 同步说明文件

每次变更都要核对说明文件。将这项工作排进任务清单，随功能一起完成，在最后一轮审核中留下复核结果。

| 变化 | 同步内容 |
|---|---|
| 启动、依赖、操作或选项 | 更新 [README.md](../README.md) 中的当前用法，并按新用户的顺序执行示例 |
| 规则、默认值、牌谱或兼容性 | 在 README 中写明行为和旧数据处理方式，在 [CHANGELOG.md](../CHANGELOG.md) 记录日期、影响和迁移办法 |
| 模型、牌面或工作流 | 同步对应的[模型说明](../models/scorenet/README.md)、[牌面说明](../assets/rice_court/README.md)或本页，复查示例、截图、来源和相关链接 |

凡是用户能观察到的变化，都应同时更新 README 和 CHANGELOG。更新日志按日期倒序，同一天的相关条目归在一起，未发布的变更不要写成已发布版本。专项说明只在对应领域受到影响时更新。

在 `implementation.md` 的第一个任务标题之前填写一行，文件路径相对于仓库根目录。示例如下。

```md
- 说明文件：README.md、CHANGELOG.md、models/scorenet/README.md
```

纯内部改动可写 `- 说明文件：无需更新，仅重构缓存，命令、输出和配置均保持一致`。审核人应检查实际差异，在 `review.md` 的每个审核记录中填写复核结果，例如 `- 说明复核：按首页命令启动并打开示例牌谱，默认引擎和快捷键与文档一致。` 不能只写“待确认”。涉及外部模型或付费服务的操作应说明是否实测。

项目检查器会核对说明文件声明、免更理由和最后一次说明复核。2026-12-14 在这项要求生效前已归档的四个变更沿用原检查项。检查器无法判断实际行为是否与文字相符，须由审核人复验。

## 实施检查

```sh
openspec instructions apply --change fix-borrow-wind --json
python -B -m unittest discover -s tests
git diff --check
git status --short
```

按任务保留失败样例与修复结果，必要时附上种子、平台、版本、相对路径、截图或对比数据。提交和 PR 已存在时可关联，尚未提交则写基线及工作区文件。禁止记录密钥和真实用户手牌。跨场景改动按下表补证。

| 变更 | 重点验证 |
|---|---|
| 裁判与模拟器 | 规则条款、异常动作、同种子回归、旧牌谱兼容及回退 |
| Agent 与模型 | 离线模拟、超时和非法输出、严格模式和回退路径。单独说明是否调用真实模型 |
| 牌桌、素材与复盘 | 四向叠放、缩略图、历史路径、不同玩家视角及信息可见范围 |
| 工具与流程 | 示例命令、通过及拒绝路径、版本和平台差异 |

## 审核与返工

审核者对照场景逐项检查差异、测试证据和用户可见结果。将问题按 R1、R2 编号，标明阻断或建议。影响正确性、隐私或交付的缺陷修复前标为阻断。结论使用“待审核”“需修改”或“通过”。若需返工，重新打开对应任务，修复后补充实施证据，再追加完整的 `## 审核记录` 小节。最后一节表示当前结论，旧结论保留。

自审必须如实写明审核人和“自审”。如需独立批准，待实际审核者复核后追加“独立审核”及其依据。脚本不会验证身份或判断截图质量。通过自审不意味着合并、发布或获得他人批准。

## 归档与复核

归档前按顺序执行，任一项失败就修正后重验。项目检查器单独运行，直接调用 OpenSpec 不会自动触发它。

```sh
python -B scripts/check_change.py openspec/changes/fix-borrow-wind
openspec schema validate ricepoker
openspec validate fix-borrow-wind --strict
openspec status --change fix-borrow-wind
openspec archive fix-borrow-wind
openspec validate --all --strict
openspec list --specs
```

确认状态为 6/6、任务已完成且无未解决阻断项，再执行归档。核对主规格和 `openspec/changes/archive/日期-变更名` 中的记录。归档不执行 Git 提交和发布。若需回退已交付功能，按原决策中的回退步骤新建关联变更并验证，保留原审核事实。

[查看归档实例](changes/archive/) · [当前能力规格](specs/)

## 提交与远程核对

提交前用 `git status --short` 核对新增文件，再用 `git diff --cached --stat` 和 `git diff --cached --check` 检查暂存区。确认代码、依赖、说明文件、测试和归档一起纳入，排除密钥、个人配置、虚拟环境和本地对局输出。

有推送授权时，先确认远程仓库和目标分支，获取远程最新提交并处理分歧。正常推送后，用 `git ls-remote origin refs/heads/<目标分支>` 对照 `git rev-parse HEAD`，交付时附上提交链接并说明验证范围。若推送失败，保留本地提交并记录原因。
