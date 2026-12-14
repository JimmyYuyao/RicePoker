# 稻穗王庭

牌面以稻穗和动物宫廷为主题。[完整校样](proof.jpg)按黑桃、红心、梅花、方片排列，每组从 A 到 K，末尾为小王和大王。[实际发布目录](../poker_cards/)包含 54 张 492 × 696 的 JPEG 和校验清单。

- [court.png](court.png) 是由内置 imagegen 生成的原始人物图集。列顺序为黑桃、红心、梅花、方片，三行依次是 K、Q、J。
- [emblems.png](emblems.png) 是以第一张图集为风格参考生成的花色与猫王图集。数字牌重复印刷对应花色图案，A 使用放大图案。角标以常规花色字形排印，保证 18 像素叠距内可读。
- [排印脚本](../../scripts/build_card_faces.cjs)固定坐标、点数、配色及方向。原始图集是可复用的美术源文件，重新生成图集可能改变位置，需重新核对格子。运行项目直接使用成品牌面，无需生成工具。

## 重新排印

在 Windows、Node.js 24 和 `@napi-rs/canvas` 0.1.100 下验证。需要 Arial、Segoe UI Symbol、Georgia、Microsoft YaHei。可在仓库的忽略目录下安装工具，以下 PowerShell 命令会重建全部成品、清单和校样。不同字体或图形库版本可能导致校验和不同。

```powershell
npm install --prefix out/print-tools @napi-rs/canvas@0.1.100
$env:NODE_PATH = (Resolve-Path out/print-tools/node_modules).Path
node scripts/build_card_faces.cjs
python -B -m unittest discover -s tests -p test_card_faces.py
```

## 内置 imagegen 原始提示词

### 人物图集

```text
Use case: stylized-concept. Create ONE premium playing-card COURT ARTWORK SPRITE ATLAS, a perfectly regular four-column by three-row sheet of exactly TWELVE isolated illustrations for the face cards of an original deck called Rice Court. Square canvas 2048x2048. Each cell is a portrait 3:4 rectangle, centered at an exact quarter of the width and a third of the height. Each is an individual die-cut emblem on PURE WHITE #ffffff uninterrupted background. Leave generous flat white margins of at least 9 percent INSIDE every cell on ALL sides. No frames, no grid lines, no labels, no card outlines. Each motif fits fully inside its cell with clear white space on every side. Full bleed sheet, equal margins, evenly spaced rows.
Art direction: stunning collectible art deco playing cards inspired by East Asian imperial dress, bold flat screenprinted colors, intricate yet very legible strong negative shapes, premium woodblock print, crisp dark midnight-ink outlines and graphic cream highlights, warm antique gold detailing, geometric floral elements, fine gold rice panicles and clouds curling at each shoulder. Beautiful noble anthropomorphic animal portrait busts in striking 3/4 view, elegant brocade collars and expressive eyes, solid clean shapes with beautifully designed silhouettes readable at tiny game size. One upright head and shoulders per cell finishing in a graceful V-shaped robe flourish, no lower mirror. Keep scale consistent. Make each suit column color-coordinated. Alternating facing left and right.
TOP ROW four distinct KINGS with prominent regal golden crowns: 1 a majestic black and gold tiger in midnight navy robe, 2 a white male lion with fiery scarlet mane in rich red robe, 3 a dark water buffalo with upward horns and gold crown in dark jade and black, 4 a regal red and gold eastern dragon with antlers in vermilion.
MIDDLE ROW four distinct QUEENS with beautiful elaborate gold floral headdresses, diadems, long dangling earrings: 1 a graceful white crane in navy, 2 a red fox in rich red, 3 an emerald peacock in dark jade, 4 a spotted honey deer in vermilion.
BOTTOM ROW four youthful JACKS with smaller princely hats and sweeping single feather: 1 a black panther in midnight navy, 2 a white rabbit in scarlet, 3 a panda in jade black, 4 a red panda in vermilion.
NO TEXT OR TYPOGRAPHY. No digits, suit icons, borders, panels, shadows, backgrounds, photo, hands, playing cards, mockups or watermark. Just the 12 gorgeous animal court emblems, aligned and separate.
```

### 花色与大小王图集

参考输入为 `court.png`。两张图集均为不透明白底。

```text
Use case: stylized-concept. Generate ONE matching artwork sprite atlas, production print artwork for the Rice Court deck. Only use the previous sheet as a style and palette guide. This is a NEW landscape 3:2 sprite atlas with exactly 6 separate centered symbols, a 3 column by 2 row grid of equal square cells, on continuous completely white #FFFFFF. Leave 9% pure white padding on ALL sides inside each cell, surrounding each individual symbol. No grid lines, no text, no outside frame, no outline of cards. All sprites upright and aligned.
TOP ROW left: one large solid midnight navy BLACK SPADE suit pip ♠. Top middle: one large solid carmine RED HEART suit pip ♥. Top right: one large solid midnight navy BLACK CLUB suit pip ♣ with three big rounded lobes and a stem. BOTTOM ROW left: one large solid carmine RED DIAMOND suit pip ♦ (a pristine tall lozenge with four straight edges and sharp corners).
The four pips should be pure bold iconic standard suit shapes with flawless traditional silhouette and beautiful symmetry. Rich deeply saturated solid color fields. INSIDE each pip a fine gold inner hairline and a matching elegant single, upright, very simple curved GOLD RICE PANICLE motif with a few grains, like foil embossed on enamel. Color must dominate, gold motif occupies little area. Nothing beyond the silhouette! No other elements near the pips. These are the four matching Ace emblems.
BOTTOM ROW middle: one mischievous smiling black and white cat JESTER with a gorgeous dark midnight navy, emerald and gold two-pointed fool's hat with golden bells, ruffled collar, and small rice panicles, a charming expressive cartoon bust. BOTTOM ROW right: one joyous laughing orange tabby cat JESTER in a spectacular Scarlet red, cream and gold three-pointed fool's hat with bells, gold tiny royal crown, ruffled collar, and small rice panicles; the red cat is the grander royal jester, winking. Both cats in matching style, clear faces full of personality, head and shoulders only, professional woodblock illustration with crisp black outlines, luxurious detailed brocade. As large as possible with 9% margins around them, no cropping. Absolutely NO lettering, no numbers, no hands, no cards, no shadows or watermarks.
```
