## 实施记录

2026-12-14 · Codex · 基线 `c2a5885` · 本地工作区

### 1.1 生成美术源文件

- 修改：用内置 imagegen 生成 `assets/rice_court/court.png` 和 `emblems.png`。该目录的 README.md 保存原始提示词、风格参考、排列顺序与使用环境。
- 验证：检查 1254 × 1254 的四列三行人物图集和 1536 × 1024 的三列两行花色与大小王图集。
- 结果：12 个动物角色、4 个稻穗花色及 2 只猫王均完整。图集白边不完全等宽，排版使用实测源矩形。

### 1.2 排印并接入两端

- 修改：用 `scripts/build_card_faces.cjs` 为图集排印固定角标、数字点数和朝向，替换 `assets/poker_cards/` 下原名 JPEG 与 manifest.json。旧下载器默认写入 `out/legacy_poker_cards`，同步更新 README.md。
- 验证：`node scripts/build_card_faces.cjs`、`python -B scripts/download_poker_cards.py --dry-run`，对比原目录和裁判牌码。
- 结果：发布 54 个独立 JPG，尺寸均为 492 × 696，原牌码不变。清单含文件大小与 SHA-256。旧素材下载计划仅指向新隔离目录，不再与现有成品共用清单。

### 2.1 牌面回归测试

- 修改：增加 `tests/test_card_faces.py`，检查清单、文件、重复数据、角标色彩、两端方向和白边。
- 验证：`python -B -m unittest discover -s tests -p test_card_faces.py`，逐一解码原牌码对应的成品。
- 结果：3 个测试通过，含全部 54 张牌。像素检查验证几何位置与颜色，数字语义另由校样核对。

### 2.2 视觉与集成复验

- 修改：根据校样缩小密集牌点，保留两侧叠牌空白。更新 `assets/rice_court/proof.jpg`。没有变动牌局代码和旧牌谱。
- 验证：PyQt5 5.15.11 在独立目录中用 offscreen 模式打开 `out/replay_agent_sample_hand` 中的样例，检查第 0、14 手，测试四个旋转方向。以同局 u001 视角生成 HTML，核对资源目录及 48 × 68 缩略图校样。执行 `python -B -m unittest discover -s tests`。
- 结果：216 种牌张与方向组合均可加载。27 张叠放仍能辨识 10、花色与大小王。HTML 中 22 手指向现有牌面目录。74 项单测通过。浏览器交互及其他系统字体渲染未测。
