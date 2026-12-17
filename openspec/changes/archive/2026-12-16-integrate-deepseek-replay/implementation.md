## 实施记录

2026-12-16 · Codex · Windows · 基线 `ca7f40a`。

- 说明文件：README.md、CHANGELOG.md

### 1.1 D1 串联本座证据和在线请求

- 修改：`rice_poker/guandan_replay_agent.py` 在请求前完成裁判校验、规则评分、同局面 ScoreNet 动作核对和配对分支模拟。`rice_poker/guandan_compare.py` 复用同一入口。沿用已有 DeepSeek 配置和掼蛋技能说明，按字段组装本座证据。
- 验证：用 `out/replay-comparison/random.json` 离线读取四席。`tests/test_guandan_coaching.py` 拦截请求，核对本座手号、牌张、搭档和分支信息，检查拒绝非法 ScoreNet 动作。
- 结果：四席分别 38、35、30、37 手。测试未发现整副牌初始手牌、对手内部数据或终局结果混入请求。关闭在线选项不会发出请求。

### 1.2 D2 校验响应并显示模型出处

- 修改：`rice_poker/guandan_replay_agent.py` 在采用评级前核对手号覆盖、总评、逐手文本、可选动作评级及显式红桃级牌误认。`templates/guandan_replay_report.html` 分别显示 DeepSeek 点评和本地依据，提供分歧手号跳转及牌型和胜场核对提示。
- 验证：新增离线用例覆盖超时、截断、错号、漏评、重号、无效内容、无牌可接、模型额外字段和 HTML 特殊文本。逐手比对两份 HTML 中的原始动作、手牌快照、规则参考、ScoreNet 和模拟值。用 Node 检查脚本语法，在本机浏览器预览中核对第 2、10、98、114 手。
- 结果：35 手本地证据一致，模型在第 2、10、18、74、98 手给出不同评级。页面跳转、原评展开和提示有效。第 10 手 1265 像素宽预览无横向溢出或损坏图片。

### 1.3 D3 联网试跑和说明同步

- 修改：README.md 增加单座复核命令、发送范围、用量和失败处理说明。CHANGELOG.md 记录本次变化。保留离线输出，模型报告单独存放于忽略目录 `out/replay-comparison/random-u002-deepseek.html`。
- 验证：按 README 的 PowerShell 命令使用随机桌 `u002` 和每手 64 组配对模拟，真实请求 DeepSeek Pro 共三次。用虚拟环境执行 `python -B -m unittest discover -s tests`，Qt 使用 offscreen。
- 结果：第一轮 35 手但有误认和遗漏分支依据。第二轮因输出限制被拒绝。第三轮服务返回 `deepseek-v4-pro`，35 手完整，有效响应输入 17,198、输出 2,186，共 19,384 token，仅计第三轮。6 手大幅分歧的两边胜场均与本地模拟一致。126 项离线测试通过。
