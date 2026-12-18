## 实施记录

2026-12-18 · Codex · Windows · 基线 70c2f29。

- 说明文件：README.md、CHANGELOG.md、docs/复盘优化方案.md、skills/guandan/SKILL.md、skills/guandan/references/coaching.md

### 1.1 D1 核对理由与结论

- 修改：guandan_table 为最少手数搜索提供可选上限。guandan_review_evidence 重建候选余牌的组合及报单风险，guandan_review_verdict 分开原始评级和六类展示结论。更新单座请求、教练指南与总评。
- 验证：用默认合成随机桌 u002 和 64 组初测真实调用一次 DeepSeek V4 Pro，128 组复验留在本地。以已保存的返回值通过 --reuse-review 重跑最终校验，不另发请求。
- 结果：实际返回 35 手，服务商报告 22,833 个输入令牌和 3,454 个输出令牌。复核后 6 手折叠保留。第 94、98 手把未见牌里不存在的更大单张作为报单风险，已增加回归样例。旧版三类评级仍可复用。

### 1.2 D2 多候选与枚举

- 修改：guandan_review_study 按初测、复验和策略对照原有的随机序列补测不同动作，按实体位置枚举预算内分配。新增 --study-turns 和 --exact-limit。头游后比较净升级。
- 验证：运行 README 中的 endgames.html 示例。另用旧版结构化 DeepSeek 报告运行 --samples 64 --verify-samples 128 --scorenet-samples 128 --scorenet-turns 26 114 --study-turns 26 114 --exact-limit 2310。
- 结果：第 26 手同批双策略分别得到 44、37、70 和 29、49、40 胜。第 114 手 2,310 种分配的规则胜场为 1,044 与 936，真实本地 ScoreNet 为 1,455 与 1,273。原始初测不变。两手均标为策略分歧。

### 1.3 D3 展示、统计和回归

- 修改：单座 HTML 新增结论、手数与多动作对照表，首页引用已核对的回合。统一决策指标和个人历史规则回看筛选。更新首页、更新日志和专项方案。
- 验证：运行 python -B -m unittest discover -s tests。用 Node 检查模板脚本语法，在独立的最小元素替身上运行 showAudit，检查快速离线、双策略和新版在线复核三份样例的每手可见性及数字。
- 结果：155 项测试全部通过。三份报告共 105 个回合的模板逻辑检查通过。浏览器不允许 file 协议，未完成真实浏览器排版与触控验收。
