// Typeset the Rice Court print sheets. Run from any directory on Windows.
const { createCanvas, loadImage, GlobalFonts } = require('@napi-rs/canvas');
const { mkdirSync, writeFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { createHash } = require('node:crypto');
const root = resolve(__dirname, '..');
const art = join(root, 'assets', 'rice_court');
const output = join(root, 'assets', 'poker_cards');
const width = 492, height = 696;
const suits = ['S', 'H', 'C', 'D'];
const symbols = ['♠', '♥', '♣', '♦'];
const ranks = ['A','2','3','4','5','6','7','8','9','10','J','Q','K'];
const navy = '#0b1930', red = '#c31231', gold = '#c29140';

// Source rectangles in the two original ImageGen atlases. Keep their white gutters.
const emblems = [
  [63,23,390,459], [551,52,434,426], [1057,38,426,441],
  [92,530,335,472], [521,538,454,475], [1025,523,470,492],
];

function place(ctx, image, rect, x, y, w, h, inverted = false) {
  const scale = Math.min(w / rect[2], h / rect[3]);
  const dw = rect[2] * scale, dh = rect[3] * scale;
  ctx.save();
  ctx.translate(x, y);
  if (inverted) ctx.rotate(Math.PI);
  ctx.drawImage(image, ...rect, -dw/2, -dh/2, dw, dh);
  ctx.restore();
}

function type(ctx, text, font, x, y, w, h, color) {
  ctx.save();
  ctx.font = font;
  const m = ctx.measureText(text);
  const tw = m.actualBoundingBoxLeft + m.actualBoundingBoxRight;
  const th = m.actualBoundingBoxAscent + m.actualBoundingBoxDescent;
  ctx.translate(x - w/2, y - h/2);
  ctx.scale(w / tw, h / th);
  ctx.fillStyle = color;
  ctx.fillText(text, m.actualBoundingBoxLeft, m.actualBoundingBoxAscent);
  ctx.restore();
}

function ornament(ctx, y) {
  ctx.fillStyle = gold;
  for (const x of [222,246,270]) {
    const r = x === 246 ? 10 : 4;
    ctx.beginPath();
    ctx.moveTo(x, y - r);
    ctx.lineTo(x + r * 0.75, y);
    ctx.lineTo(x, y + r);
    ctx.lineTo(x - r * 0.75, y);
    ctx.fill();
  }
  ctx.fillRect(143, y - 1, 66, 2);
  ctx.fillRect(283, y - 1, 66, 2);
}

function index(ctx, rank, suit, color) {
  if (rank === 'BJ' || rank === 'SJ') {
    type(ctx, rank === 'BJ' ? '大' : '小', 'bold 120px "Microsoft YaHei"', 55, 68, 84, 83, color);
    type(ctx, '王', 'bold 120px "Microsoft YaHei"', 55, 164, 81, 75, color);
  } else {
    const widths = { '10': 88, 'J': 66, 'Q': 81, 'A': 82, 'K': 78 };
    type(ctx, rank, 'bold 132px Arial', 55, 71, widths[rank] || 72, 99, color);
    type(ctx, symbols[suit], '114px "Segoe UI Symbol"', 55, 173, suit === 3 ? 68 : 78, 83, color);
  }
}

function pips(n) {
  const points = [];
  const side = n >= 9 ? 159 : 168;
  const pair = (y) => points.push([side,y], [width-side,y]);
  if (n <= 3) points.push([246,142], [246,554]);
  else if (n < 9) { pair(120); pair(576); }
  else [103,266,430,593].forEach(pair);
  if ([3,5,9].includes(n)) points.push([246,348]);
  if ([6,7,8].includes(n)) pair(348);
  if ([7,8].includes(n)) points.push([246,234]);
  if (n === 8) points.push([246,462]);
  if (n === 10) points.push([246,185], [246,511]);
  if (points.length !== n) throw Error('Wrong pip count');
  return points;
}

function printCard(court, badges, rank, suit) {
  const canvas = createCanvas(width, height);
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingQuality = 'high';
  ctx.fillStyle = '#fff';
  ctx.fillRect(0,0,width,height);
  const color = suit === 1 || suit === 3 || rank === 'BJ' ? red : navy;
  const joker = rank === 'BJ' || rank === 'SJ';
  // Reserve both 108 px rails for the two orientations of an 18 px hand overlap.
  if (joker) {
    place(ctx, badges, emblems[rank === 'BJ' ? 5 : 4], 246, 318, 272, 300);
    type(ctx, 'J O K E R', 'bold 52px Georgia', 246, 496, 186, 31, color);
  } else if (rank === 'A') {
    place(ctx, badges, emblems[suit], 246, 348, 272, 331);
  } else if ('KQJ'.includes(rank)) {
    const row = 'KQJ'.indexOf(rank);
    place(ctx, court, [suit * 314, row * 418, 312, 417], 246, 348, 272, 370);
  } else {
    // Keep the 9/10 center column inside the gap between both outer columns.
    const n = Number(rank);
    const size = n < 4 ? 138 : n >= 9 ? 86 : n >= 7 ? 100 : 104;
    for (const [x,y] of pips(Number(rank))) {
      place(ctx, badges, emblems[suit], x, y, size, size * 1.1, y > 348);
    }
  }
  for (let i = 0; i < 2; i++) {
    index(ctx, rank, suit, color);
    ornament(ctx, 32);
    ctx.translate(width,height);
    ctx.rotate(Math.PI);
  }
  ctx.strokeStyle = '#b7b8b4';
  ctx.lineWidth = 4;
  ctx.strokeRect(2,2,width-4,height-4);
  return canvas;
}

async function build() {
  for (const family of ['Arial','Georgia','Segoe UI Symbol','Microsoft YaHei']) {
    if (!GlobalFonts.has(family)) throw Error('Missing font: ' + family);
  }
  const court = await loadImage(join(art,'court.png'));
  const badges = await loadImage(join(art,'emblems.png'));
  if (court.width !== 1254 || court.height !== 1254 || badges.width !== 1536 || badges.height !== 1024)
    throw Error('Atlas dimensions changed. Recheck cell coordinates.');
  const deck = suits.flatMap((s, i) => ranks.map(r => [r + s, r, i]));
  deck.push(['SJ','SJ',-1], ['BJ','BJ',-1]);
  const items = [];
  const sheet = createCanvas(9*154+14,6*212+14);
  const proof = sheet.getContext('2d');
  proof.fillStyle = '#10463c';
  proof.fillRect(0,0,sheet.width,sheet.height);
  proof.imageSmoothingQuality = 'high';
  mkdirSync(output, { recursive: true });
  for (const [i,[cardCode,rank,suit]] of deck.entries()) {
    const card = printCard(court,badges,rank,suit);
    const data = card.toBuffer('image/jpeg',95);
    const file = 'assets/poker_cards/' + cardCode + '.jpg';
    writeFileSync(join(root,file), data);
    items.push({cardCode, file, bytes:data.length, sha256:createHash('sha256').update(data).digest('hex')});
    proof.drawImage(await loadImage(data),14+(i%9)*154,14+Math.floor(i/9)*212,140,198);
  }
  const manifest = {source:'assets/rice_court', count:items.length, width,height,items};
  writeFileSync(join(output,'manifest.json'),JSON.stringify(manifest,null,2)+'\n');
  writeFileSync(join(art,'proof.jpg'),sheet.toBuffer('image/jpeg',94));
  console.log('Printed',items.length,'cards.');
}

build().catch(error => { console.error(error); process.exitCode = 1; });
