## 实施记录

2026-12-14，Codex。基线为 `c2a5885`，本轮交付同时包含该基线之上已完成的开发流程、牌面、统一引擎和人机对局。环境为 Windows、Python 3.12 和项目虚拟环境。

- 说明文件：README.md、CHANGELOG.md、openspec/README.md

### 1.1 同步说明与启动示例

- 修改：重排 `README.md` 首页，增加 Windows 安装与本地模型切换步骤，改用仓库内的单副样本，分开在线配置、实际 Python 输出与 SDK 草案。新增 `CHANGELOG.md` 记录升级步骤、兼容性、牌面和流程变化。
- 验证：执行 `.\Play.cmd --help` 和首页两条离线复盘命令。以 Qt 离屏方式分别运行人机默认入口、`--engine rule --seed rice-human-test` 与回放入口，检查实际窗口和可用操作。逐一解析项目说明、模型、素材、调研和 OpenSpec 记录的本地链接及标题锚点。
- 结果：启动器可识别两种引擎，两个模式均出现人机窗口，示例回放可见「人机对局」和逐手导航。裁判返回 `ok=true`、`ruleset=classic`，玩家 u001 的 HTML 报告写入 `out/v2/classic-u001.html`。92 个本地链接可解析。未重复克隆仓库，也未调用付费服务。

### 1.2 将说明同步纳入开发流程

- 修改：更新 `openspec/README.md`、`openspec/config.yaml` 和 `openspec/schemas/ricepoker/` 的任务、实施及审核指令与模板。`scripts/check_change.py` 检查实施记录中的说明文件或免更理由，以及最后一次审核中的说明复核。旧要求仅适用于此前四份归档的原路径。
- 验证：执行 `python -B -m unittest discover -s tests -p test_check_change.py -v`，检查缺少更新日志、错误路径、空理由、审核占位符、重新审核与历史归档等场景。
- 结果：`tests/test_check_change.py` 的 8 项测试通过。脚本检查记录是否齐全，内容正确性由审核人依实际差异和示例复验。

### 2.1 交付检查

- 修改：把提交前的范围检查和推送后的分支核对方法写入 `openspec/README.md`。纳入本轮实现、模型及许可证、牌面与来源、依赖、测试、工作流和说明，排除私有配置、虚拟环境与本地对局输出。
- 验证：核对 `git remote -v`、`git fetch origin master`、`git rev-parse HEAD origin/master`、`git status --short` 和 `git diff --check`。在项目虚拟环境运行 `python -B -m pip check` 及 `python -B -m unittest discover -s tests`。复算 ScoreNet 文件摘要。
- 结果：本地与远程基线一致，工作区差异检查通过。依赖无冲突，104 项离线测试通过，模型 SHA-256 与说明一致。归档后继续核对暂存区，推送后以 `git ls-remote origin refs/heads/master` 对照本地提交号。提交号及推送结果在交付消息中记录。
