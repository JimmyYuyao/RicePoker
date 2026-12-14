## 实施记录

2026-12-14，Codex，基于本地已归档的 unify-guandan-engine，Git 基线 `c2a5885`。Windows、Python 3.12.6、PyQt5 5.15.11、ONNX Runtime 1.32.0、NumPy 2.5.5。依赖安装在项目 `.venv`。本次不调用付费模型。

### 1.1 D1 本地 AI

- 修改：在 `models/scorenet` 固定 [Guandan Arena](https://github.com/shef-wang/guandan-arena/tree/68f62d6478bb8f4d0578f835977f459d2b38f97c/public/scorenet) 的 1,364,651 字节 ONNX、元数据和上游 MIT 声明。`rice_poker/guandan_scorenet.py` 对照公开特征编解码器实现 Python 适配，使用独立 CPU 进程。模型不加载第三方 Python 脚本。哈希、动作归组和余牌估算差异见[模型说明](../../../../models/scorenet/README.md)。
- 验证：在项目虚拟环境运行 `python -B -m unittest discover -s tests -p test_guandan_human.py -v`。检查模型、假权重拒绝、85 维状态、65 维动作、200 个动作槽和实际输入输出。从同一进程连续发送领出和跟牌场景，检查映射回的原始合法动作编号。
- 结果：真实 ONNX 推理通过。首次把 Qt 与 ONNX 放在同一进程时，Windows 先加载 PyQt5 会导致原生访问冲突。已改为 QProcess 独立工作进程，异常断开时牌桌改用规则 AI 并继续同一回合。主动终止测试已通过。

### 1.2 D2 人类席位和三名 AI

- 修改：从 `rice_poker/guandan_llm_match.py` 提取 `new_hand_game`、`scene_for_turn` 和 `verified_result`。`rice_poker/guandan_human.py` 逐手运行，南北同队。输入只含行动者的手牌、公开记录和合法动作。每手保存来源，终局重放通过后才允许写入单局并继续升级。
- 验证：用种子 `rice-human-test` 创建 HumanMatch。玩家席位按 `hint()` 逐手提交，AI 的多候选回合调用 `ScoreNet.choose(match.scene)`，唯一合法动作直接执行。每副核验结束后继续至过 A。另以规则 AI 走完整场，读取所有保存文件并从玩家视角复盘。
- 结果：实模完整对照跑完 12 副，B 队过 A。482 次模型决策，预热后同进程特征构造与决策提交耗时中位数约 3.24 毫秒，P95 约 24.11 毫秒。该计时不含界面延迟与进程通信。只验证兼容性，不代表实战胜率。

### 2.1 D3 可操作牌桌

- 修改：新增 `rice_poker/guandan_play.py` 和 `Play.cmd`。`guandan_visualizer.py` 增加人机入口。自己的手牌可以点击和拖选，重复牌分别选择，多种合法牌型可切换声明。提示不自动代打。结束时显示名次和级别，支持下一副及原回放窗口。
- 验证：执行 `.\Play.cmd --help`，离屏运行 QtTest。测试同码双选、Esc、回车、选择同花顺、无法领过、正常出牌、赛后回放与第二副。另从原窗口的「人机对局」按钮启动，在 1190×800 和 960×640 两种尺寸下观察画面。
- 结果：用真实点击选出首张红桃 3，再通过提示和按钮完成 98 手。59 次 ScoreNet、27 次玩家操作、12 次唯一动作。回放可加载，第二副级牌和双贡正常。贡牌文字改用中文花色以避免缺字。[实际画面](../../../../docs/human-play.png)由 Qt 窗口截图生成。

### 2.2 D4 回归和交付

- 修改：新增 `tests/test_guandan_human.py` 的 10 项测试，更新 `requirements.txt`、`.gitignore`、`README.md`、`.github/workflows/offline.yml`。保留原 Linux 测试，追加 Windows 模型与桌面任务。
- 验证：在 Windows 设置 `QT_QPA_PLATFORM=offscreen` 后运行 `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`、`.\.venv\Scripts\python.exe -m pip check`、`git diff --check`。归档前运行项目记录检查器、OpenSpec 状态及严格校验。
- 结果：101 项离线测试全部通过，没有跳过。包含原有的历史牌谱及固定种子整场测试。依赖无冲突，Git 差异检查通过。首次归档后主规格的 Purpose 因不足 50 字未通过严格校验，已补明手牌视角和离线回退的用途。未在托管 CI 或其他桌面平台上运行。
