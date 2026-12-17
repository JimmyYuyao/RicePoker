## 实施记录

2026-12-17 · Codex · Windows · 基线 `2210993`。

- 说明文件：README.md、CHANGELOG.md

### 1.1 D1 技能与请求

- 修改：掼蛋技能增设 `references/coaching.md`。复盘只组装共用规则和教练说明，提供候选编号、剩余张数、同点数牌、未见大单张和可一次领出的牌型。唯一动作简化输入。
- 验证：运行技能 `quick_validate.py`。以本机生成的随机桌东家模拟谱、64 组配对初测调用 DeepSeek Pro 两次。检查请求隔离、牌张重数、红桃级牌和候选与试打的对应关系。
- 结果：技能校验通过。两份标准模式回答均覆盖本座 35 手，分别返回 21,861 和 24,365 个总令牌。另一次思考模式实验在 16,384 个输出令牌上限截断，未写报告。取消该实验开关，交付版本保持标准模式且不自动重试。

### 1.2 D2 校验和复用

- 修改：为有不同选项的回合核验比较编号和逐手字段，检查可识别的牌力、拆对及抽样说法。新协议用本地合法动作重建所选对照，保留原始规则建议。复用时校验原始证据和动作，重新计算牌谱提示。旧报告按原格式复用。
- 验证：用 `python -B -m unittest discover -s tests -p test_guandan_coaching.py` 测试错号、漏项、错误事实、复用及隐私边界。两份新版回答与旧版各离线重读一次。
- 结果：14 项教练专项测试通过。候选越界或缺少取舍会拒绝整份响应。事实冲突按手隔离并保留模型原话。第一份新版回答有 4 手未采用，第二份有 9 手未采用，核对不能覆盖全部自由文本。

### 1.3 D3 报告与验证

- 修改：单座模板按手号列出改进与优质案例，展示实战理由、对照、练习和牌谱提示。在模型选的动作与试打动作不同的回合区分两者。补齐说明及更新日志。
- 验证：从第一次标准模式响应离线复用，运行 `python -B -m rice_poker.guandan_replay_agent out/replay-comparison/random.json --focus u002 --samples 64 --reuse-review out/replay-comparison/random-u002-explained-api.html --verify-samples 128 --output out/replay-comparison/random-u002-teaching-verified.html`。执行 `node --check`、浏览器交互与 `python -B -m unittest discover -s tests`。
- 结果：共 35 手，21 手可选，10 手建议改进、3 手优质、4 手常规点评、4 手采用本地核对。21 手均完成独立试打。第 90 手出 6 与拆对出 5 的复验胜场为 41 对 31，第 98 手出 K 与出 8 为 49 对 65。144 项本地测试通过。样例存放在忽略目录。
