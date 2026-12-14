# ScoreNet 本地策略

本目录的 [scorenet.onnx](scorenet.onnx) 和 [meta.json](meta.json) 原样取自 [shef-wang/guandan-arena 的公开模型目录](https://github.com/shef-wang/guandan-arena/tree/68f62d6478bb8f4d0578f835977f459d2b38f97c/public/scorenet)。固定提交 `68f62d6478bb8f4d0578f835977f459d2b38f97c`，保留上游 [MIT 许可证和版权声明](LICENSE)。模型 SHA-256 为 `3bf965cc30660de4c6a82d7f64daabc2e7651fac5d5d570cfc74f1aad615ed17`。目录中的文件直接随项目使用，无须启动外部服务器或额外下载权重。

## 输入与适配范围

[Python 适配器](../../rice_poker/guandan_scorenet.py) 参照上游 [feature_codec.ts](https://github.com/shef-wang/guandan-arena/blob/68f62d6478bb8f4d0578f835977f459d2b38f97c/training/scorenet/feature_codec.ts)、[启发式评估](https://github.com/shef-wang/guandan-arena/blob/68f62d6478bb8f4d0578f835977f459d2b38f97c/src/game/ai.ts) 和 [推理接口](https://github.com/shef-wang/guandan-arena/blob/68f62d6478bb8f4d0578f835977f459d2b38f97c/src/arena/scoreNetBrowserSession.ts) 实现。

- 输入为 85 维局面、最多 200 个 65 维候选及 int64 有效掩码。只在有效槽内取最高分，并映射回 RicePoker 的实际牌张和牌型。裁判在应用时再次检查。
- 上游固定红桃 A 为配牌。此处将当前级牌映射到普通牌的最高槽位，顺子沿用自然序列，王的槽位保持不变。候选按牌型、主点数、炸弹大小和同花顺花色归组，优先少用配牌、少拆炸。若超出 200 个代表动作，按启发式得分保留并确保可过牌时保留该项。
- 余牌计划使用本地完整牌型做贪心拆分，近似上游启发式特征。合法性、牌权和终局由本项目裁判决定。已验证实际推理和整场重放，未证明与上游逐手相同或胜率优于规则 AI。
- Qt 通过独立的 `python -B -m rice_poker.guandan_scorenet` 子进程发送当前行动席位的牌、合法候选及公开状态。一次只允许一个请求。权重摘要错误、依赖缺失、异常退出、响应编号无效或等待超过 12 秒时，当前手及之后改用规则 AI 并在桌面提示。可在自己的回合重新切换。
- 每手 `decisionSource` 使用 `human`、`scorenet`、`rule` 或 `forced`，分别表示手动操作、模型选择、规则选择和唯一合法动作。提示来自规则 AI。

## 验证

在已安装项目依赖的环境中运行 `python -B -m unittest discover -s tests -p test_guandan_human.py -v`。测试含两次直接的 ONNX 工作进程推理、完整 Qt 对局、工作进程中断及规则回退。
