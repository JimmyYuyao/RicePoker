"""Private, playable GuanDan table. No opponent hand is passed to a drawing routine."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

from .guandan_human import HUMAN, NAMES, HumanMatch
from .guandan_plays import sorted_cards as hand_order
from .guandan_referee import TYPE_NAMES, GuandanRuleError
from .guandan_visualizer import (
    CardImageCache, build_main_window_class, format_card, import_qt, role_asset_paths, role_pixmap,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "out" / "human"
GOLD = "#f1cc82"
IVORY = "#fff5db"
MUTED = "#b5d5c6"
STYLE = """
QMainWindow, QWidget#main { background: #092c29; }
QFrame#top { background: #0b2b29; border-bottom: 1px solid #34574b; }
QLabel { background: transparent; color: #eff5e7; font: 15px 'Microsoft YaHei'; }
QLabel#brand { font: bold 24px Georgia; color: #f3d397; }
QLabel#title { font-size: 15px; color: #b0c9c0; }
QLabel#score { font-weight: bold; font-size: 16px; }
QLabel#level { color: #ffdb91; font-weight: bold; font-size: 17px; }
QPushButton, QComboBox {
    font: bold 15px 'Microsoft YaHei'; color: #f1f3de; background: #17433d;
    border-radius: 8px; border: 1px solid #407063; padding: 7px 18px;
}
QComboBox { padding: 7px 10px; min-width: 116px; }
QComboBox QAbstractItemView { color: #143934; background: white; selection-background-color: #24695b; }
QPushButton:hover, QComboBox:hover { background: #215b50; border-color: #94bd9e; }
QPushButton:pressed { background: #11352f; }
QPushButton#primary { color: #162f29; background: #f4cc81; border-color: #ffdd9c; }
QPushButton#primary:hover { background: #ffe5a7; }
QPushButton:disabled, QPushButton#primary:disabled {
    background: #123932; border-color: #245045; color: #799c90;
}
QLabel#message { font-size: 14px; color: #c7e0d2; }
QLabel#notice { font-size: 13px; color: #f1cc82; }
"""


def public_card(code):
    if code in ("SJ", "BJ"):
        return format_card(code)
    suit = {"H": "红桃", "D": "方块", "C": "梅花", "S": "黑桃"}[code[-1]]
    return suit + code[:-1]


def build_human_window_class(qt):
    if qt["QWidget"].__module__.startswith("PyQt5"):
        from PyQt5.QtCore import QProcess, QRectF, Qt, QTimer
        from PyQt5.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
    else:
        from PySide6.QtCore import QProcess, QRectF, Qt, QTimer
        from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient

    def font(size, bold=False, family="Microsoft YaHei"):
        face = QFont(family)
        face.setPixelSize(size)
        face.setBold(bold)
        return face

    def box(p, rect, color, radius=8, outline=None, weight=1):
        p.setPen(QPen(QColor(outline), weight) if outline else Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(rect, radius, radius)

    def text(p, x, y, width, height, value, color=IVORY, size=15, bold=False):
        p.setPen(QColor(color))
        p.setFont(font(size, bold))
        p.drawText(QRectF(x - width / 2, y - height / 2, width, height), Qt.AlignCenter, value)

    class Felt(qt["QWidget"]):
        def __init__(self, window):
            super().__init__(window)
            self.window = window
            self.cache = CardImageCache(qt)
            self.avatars = {uid: role_pixmap(qt, path, 116) for uid, path in zip(NAMES, role_asset_paths())}
            self.selected = set()
            self.hover = None
            self.drag = None
            self.cards = []
            self.setMouseTracking(True)
            self.setMinimumSize(880, 470)

        def refresh(self):
            self.selected.clear()
            self.drag = self.hover = None
            match = self.window.match
            self.cards = hand_order(match.hand, match.game["levelRank"])
            self.setCursor(Qt.PointingHandCursor if match.human_turn else Qt.ArrowCursor)
            self.update()

        def selected_cards(self):
            return [self.cards[i] for i in sorted(self.selected)]

        def select_cards(self, cards):
            self.selected.clear()
            needed = Counter(cards)
            for i, code in enumerate(self.cards):
                if needed[code]:
                    self.selected.add(i)
                    needed[code] -= 1
            self.window.selection_changed()
            self.update()

        def card_rects(self):
            width = min(110, max(76, int(self.height() * .149)))
            height = round(width * 696 / 492)
            step = min(width * .56, (self.width() - 66 - width) / max(1, len(self.cards) - 1))
            start = (self.width() - width - step * (len(self.cards) - 1)) / 2
            return [QRectF(round(start + step * i),
                           self.height() - height - 8 - (21 if i in self.selected else 5 if i == self.hover else 0),
                           width, height) for i in range(len(self.cards))]

        def hit(self, point):
            for i, rect in reversed(list(enumerate(self.card_rects()))):
                if rect.contains(point):
                    return i
            return None

        def mousePressEvent(self, event):
            if not self.window.match.human_turn:
                return
            if event.button() == Qt.RightButton:
                self.select_cards([])
                return
            index = self.hit(event.pos())
            if event.button() == Qt.LeftButton and index is not None:
                self.drag = (index, self.selected.copy())
                self._drag_to(index)

        def _drag_to(self, index):
            first, old = self.drag
            group = set(range(min(first, index), max(first, index) + 1))
            self.selected = old - group if first in old else old | group
            self.window.selection_changed()
            self.update()

        def mouseMoveEvent(self, event):
            if not self.window.match.human_turn:
                return
            index = self.hit(event.pos())
            if index != self.hover:
                self.hover = index
                self.setCursor(Qt.PointingHandCursor if index is not None else Qt.ArrowCursor)
                if self.drag and index is not None:
                    self._drag_to(index)
                self.update()

        def mouseReleaseEvent(self, event):
            self.drag = None

        def leaveEvent(self, event):
            self.hover = None
            self.update()

        def card(self, p, code, rect, selected=False):
            pixmap = self.cache.pixmap(code, (int(rect.width()), int(rect.height())))
            box(p, rect.translated(1, 3), "#40000906", 6)
            if selected:
                box(p, rect.adjusted(-2, -3, 2, 3), GOLD, 8)
            if pixmap:
                path = QPainterPath()
                path.addRoundedRect(rect, 5, 5)
                p.save()
                p.setClipPath(path)
                p.drawPixmap(rect.toRect(), pixmap)
                p.restore()
            else:
                box(p, rect, "#fffdf5")
                text(p, rect.x() + 16, rect.y() + 16, 34, 26, format_card(code), "#182e28", 12, True)

        def role(self, p, uid, x, y, horizontal=False):
            match = self.window.match
            state = match.state
            active = uid == state["nextPlayer"]
            label = NAMES[uid]
            count = state["remainingCounts"][uid]
            if uid in state["finishOrder"]:
                status = ("上游", "二游", "三游")[state["finishOrder"].index(uid)]
            else:
                status = f"余 {count} 张"
            accent = GOLD if active else "#8bb7a5"
            ax = x - 47 if horizontal else x
            ay = y if horizontal else y - 32
            box(p, QRectF(ax - 30, ay - 30, 60, 60), "#153e35", 30, accent, 2 if active else 1)
            if uid in self.avatars:
                p.drawPixmap(round(ax - 26), round(ay - 26), 52, 52, self.avatars[uid])
            tx = x + 26 if horizontal else x
            ty = y - 13 if horizontal else y + 17
            text(p, tx, ty, 120, 24, label, GOLD if active else IVORY, 16, True)
            text(p, tx, ty + 24, 124, 22, status, GOLD if count <= 5 else MUTED, 14)
            if active:
                text(p, tx, ty + 47, 120, 22, "出牌中", GOLD, 12, True)

        def play_group(self, p, x, y, row, width, cw):
            cards = row["cards"]
            if not cards:
                box(p, QRectF(x - 37, y - 17, 74, 34), "#59304f44", 17, "#657f68")
                text(p, x, y, 74, 34, "过牌", MUTED, 15, True)
                return
            ch = round(cw * 696 / 492)
            step = min(cw * .62, (width - cw) / max(1, len(cards) - 1))
            start = x - (cw + step * (len(cards) - 1)) / 2
            for i, code in enumerate(cards):
                self.card(p, code, QRectF(round(start + step * i), round(y - ch / 2), cw, ch))
            text(p, x, y + ch / 2 + 13, 155, 23, TYPE_NAMES[row["declaredType"]], MUTED, 13)

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            w, h = self.width(), self.height()
            match = self.window.match
            table_h = h - round(min(110, max(76, int(h * .149))) * 696 / 492) - 45
            mid = table_h * .52
            gradient = QRadialGradient(w / 2, mid, w * .64)
            gradient.setColorAt(0, QColor("#1c6754"))
            gradient.setColorAt(.76, QColor("#0d493e"))
            gradient.setColorAt(1, QColor("#0a322f"))
            p.fillRect(self.rect(), QBrush(gradient))
            p.setBrush(Qt.NoBrush)
            for inset, color in [(18, "#527b61"), (23, "#326653")]:
                p.setPen(QPen(QColor(color), 1))
                p.drawRoundedRect(QRectF(inset, inset - 5, w - inset * 2, table_h - 2 * inset + 16), 122, 122)

            turn = len(match.game["rounds"])
            trick = match.state["trickIndex"] + int(not match.result and not match.state["currentTrick"])
            text(p, 166, 48, 210, 26, f"第 {trick} 轮   ·   已出 {turn} 手", MUTED, 14)
            text(p, w - 166, 48, 210, 26, f'逢人配   ·   红桃 {match.game["levelRank"]}', GOLD, 14)
            self.role(p, "u003", w / 2, 52, True)
            self.role(p, "u004", 92, mid)
            self.role(p, "u002", w - 92, mid)
            cx = w / 2
            if match.result:
                result = match.result
                won = result["winnerTeam"] == "A"
                title = "我方获胜" if won else "对方获胜"
                if result.get("matchWinnerTeam"):
                    title += " · 已过 A"
                text(p, cx, mid - 44, 540, 48, title, GOLD, 30, True)
                order = result["finishOrder"]
                placement = "     ".join(f"{rank}  {NAMES[uid]}" for rank, uid in
                                          zip(("上游", "二游", "三游", "下游"), order))
                if result["upgrade"] == 3:
                    placement = f"双上    {NAMES[order[0]]}  ·  {NAMES[order[1]]}      升 3 级"
                text(p, cx, mid + 1, 610, 30, placement, IVORY, 16, True)
                levels = result["nextLevels"]
                last = match.game["rounds"][-1]
                last_cards = "  ".join(public_card(c) for c in last["cards"])
                text(p, cx, mid + 76, 600, 26, f'最后一手    {NAMES[last["player"]]}    {last_cards}', MUTED, 13)
                text(p, cx, mid + 36, 550, 30, f"我方  {levels['A']}      /      对方  {levels['B']}", MUTED)
            else:
                state = match.state
                latest = {}
                if state["currentTrick"]:
                    for row in reversed(match.game["rounds"]):
                        if row["trickIndex"] != state["trickIndex"]:
                            break
                        latest.setdefault(row["player"], row)
                cw = max(38, min(62, int((table_h - 95) / 5.5)))
                top_y = 99 + cw * .64
                bottom_y = table_h - 30 - cw * .71
                centers = {"u003": (cx, top_y), HUMAN: (cx, bottom_y),
                           "u004": (w * .265, mid), "u002": (w * .735, mid)}
                for uid, row in latest.items():
                    x, y = centers[uid]
                    self.play_group(p, x, y, row, int(w * .22), cw)
                turn = state["nextPlayer"]
                previous = state["currentTrick"]
                if match.human_turn:
                    title = "轮到你跟牌" if previous else "由你领出"
                else:
                    title = NAMES[turn] + "思考中…"
                if previous:
                    target = previous["analysis"]
                    detail = f'{NAMES[previous["lastPlayer"]]}  ·  {target["name"]}  {target["primaryRank"]}'
                else:
                    detail = "上一轮其余玩家都过牌" if match.game["rounds"] else "首轮自由出牌"
                # Keep the decision summary between the two horizontal play groups.
                sy = (top_y + bottom_y) / 2 + 7
                text(p, cx, sy - 12, 248, 36, title, GOLD if match.human_turn else IVORY, 21, True)
                text(p, cx, sy + 16, 246, 24, detail, MUTED, 14)
                if not latest:
                    text(p, cx, sy - 58, 260, 22, "R I C E   ◆   P O K E R", "#8eb79e", 13, True)
                    if not match.game["rounds"]:
                        text(p, cx, sy + 64, 560, 25, self.window.tribute_note(), MUTED, 13)
            for i, rect in enumerate(self.card_rects()):
                self.card(p, self.cards[i], rect, i in self.selected)
            if not self.cards:
                text(p, cx, (h + table_h) / 2, 460, 34, "手牌已出完", MUTED, 18)
            p.end()

    class HumanWindow(qt["QMainWindow"]):
        def __init__(self, *, seed=None, output=DEFAULT_OUTPUT, engine="scorenet", delay_ms=650):
            super().__init__()
            self.setWindowTitle("RicePoker   ·   人机掼蛋")
            self.resize(1190, 800)
            self.delay_ms = delay_ms
            self.output = Path(output)
            self.process = None
            self.request_id = 0
            self.pending = None
            self.failed = False
            self.viewer = None
            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.timeout.connect(self._advance_ai)
            self.deadline = QTimer(self)
            self.deadline.setSingleShot(True)
            self.deadline.timeout.connect(self._failed)

            main = qt["QWidget"]()
            main.setObjectName("main")
            self.setCentralWidget(main)
            main.setStyleSheet(STYLE)
            layout = qt["QVBoxLayout"](main)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            top = qt["QFrame"]()
            top.setObjectName("top")
            bar = qt["QHBoxLayout"](top)
            bar.setContentsMargins(24, 13, 24, 13)
            bar.setSpacing(16)
            layout.addWidget(top)

            def label(row, name, value=""):
                widget = qt["QLabel"](value)
                widget.setObjectName(name)
                row.addWidget(widget)
                return widget

            def button(row, title, slot, primary=False):
                widget = qt["QPushButton"](title)
                if primary:
                    widget.setObjectName("primary")
                widget.clicked.connect(slot)
                widget.setCursor(Qt.PointingHandCursor)
                widget.setFocusPolicy(Qt.NoFocus)
                row.addWidget(widget)
                return widget

            label(bar, "brand", "RicePoker")
            label(bar, "title", "人机掼蛋")
            bar.addStretch()
            self.score = label(bar, "score")
            self.level = label(bar, "level")
            bar.addStretch()
            self.engine = qt["QComboBox"]()
            self.engine.addItem("ScoreNet AI", "scorenet")
            self.engine.addItem("规则 AI", "rule")
            self.engine.setCurrentIndex(1 if engine == "rule" else 0)
            self.engine.setToolTip("三名 AI 共用本地策略，不访问网络")
            self.engine.setFocusPolicy(Qt.NoFocus)
            bar.addWidget(self.engine)
            self.restart = button(bar, "新开一场", self.restart_match)
            self.felt = Felt(self)
            layout.addWidget(self.felt, 1)
            lower = qt["QWidget"]()
            controls = qt["QHBoxLayout"](lower)
            controls.setContentsMargins(24, 14, 24, 16)
            controls.setSpacing(12)
            layout.addWidget(lower)
            self.count = label(controls, "score")
            self.message = label(controls, "message")
            controls.addStretch()
            self.kind = qt["QComboBox"]()
            self.kind.setFocusPolicy(Qt.NoFocus)
            controls.addWidget(self.kind)
            self.hint_button = button(controls, "提示", self.hint)
            self.clear_button = button(controls, "重选", lambda: self.felt.select_cards([]))
            self.pass_button = button(controls, "过牌", self.pass_turn)
            self.play_button = button(controls, "出  牌", self.play, True)
            self.play_button.setMinimumWidth(112)
            self.pass_button.setToolTip("空格键过牌")
            self.play_button.setToolTip("回车键出牌")
            self.review = button(controls, "查看回放", self.replay)
            self.next_button = button(controls, "下一副", self.next_hand, True)
            self.notice = label(layout, "notice")
            self.notice.setAlignment(Qt.AlignCenter)
            self.notice.setMinimumHeight(25)
            self.notice.hide()
            self.engine.currentIndexChanged.connect(self._engine_changed)
            self._new(seed)

        def _new(self, seed=None):
            self.timer.stop()
            self._stop_worker()
            self.failed = False
            self.notice.hide()
            self.match = HumanMatch(seed)
            self.folder = self.output / dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            self._render()

        def restart_match(self):
            if self.match.game["rounds"] and not self.match.result:
                answer = qt["QMessageBox"].question(self, "重新开场", "本副尚未结束，确定放弃本副并从 2 重新开始？")
                if answer != qt["QMessageBox"].Yes:
                    return
            self._new()

        def next_hand(self):
            if not self.match.result:
                return
            if self.match.result.get("matchWinnerTeam"):
                self._new()
                return
            try:
                self.match.next_hand()
            except GuandanRuleError as exc:
                self._notice(str(exc))
                return
            self._render()

        def replay(self):
            if self.match.result and self.saved:
                self.viewer = build_main_window_class(qt)(str(self.saved))
                self.viewer.show()

        def tribute_note(self):
            tribute = self.match.game["tribute"]
            if tribute.get("antiTribute"):
                return "双大王抗贡 · 上游首出"
            if tribute["enabled"]:
                pairs = zip(tribute["gives"], tribute["returns"])
                return "    ".join(f'{NAMES[g["from"]]}贡{public_card(g["card"])}  {NAMES[g["to"]]}还{public_card(b["card"])}'
                                   for g, b in pairs)
            return "你和上方搭档一队   ·   两侧为对手"

        def _notice(self, message):
            self.notice.setText(message)
            self.notice.show()

        def _render(self):
            match = self.match
            game = match.game
            done = bool(match.result)
            self.saved = None
            self.message.setToolTip("")
            self.felt.refresh()
            self.score.setText(f'第 {match.hand_no:02} 副     ·     我方 {game["levels"]["A"]}     对方 {game["levels"]["B"]}')
            self.level.setText(f'打 {game["levelRank"]}')
            self.count.setText(f"手牌  {len(self.felt.cards)}")
            self.kind.hide()
            for b in (self.play_button, self.pass_button, self.hint_button, self.clear_button):
                b.setVisible(not done)
                b.setEnabled(False)
            self.review.setVisible(done)
            self.next_button.setVisible(done)
            self.engine.setEnabled(done or match.human_turn)
            self.restart.setEnabled(done or match.human_turn)
            if done:
                total = len(game["rounds"])
                self.next_button.setText("再来一场" if match.result.get("matchWinnerTeam") else "下一副")
                try:
                    self.saved = match.save(self.folder)
                    self.message.setText(f"共 {total} 手   ·   牌谱已保存")
                    self.message.setToolTip(str(self.saved))
                except OSError as exc:
                    self.message.setText("牌谱保存失败")
                    self._notice(str(exc))
                self.review.setEnabled(bool(self.saved))
            elif match.human_turn:
                self.hint_button.setEnabled(True)
                self.pass_button.setEnabled(match.may_pass)
                self.selection_changed()
            else:
                self.message.setText("你已出完，等待本副结算" if not self.felt.cards else "等待其他玩家出牌")
                self.timer.start(self.delay_ms)

        def selection_changed(self):
            if not self.match.human_turn:
                return
            cards = self.felt.selected_cards()
            kinds = self.match.legal_types(cards)
            self.kind.clear()
            for k in kinds:
                self.kind.addItem(TYPE_NAMES[k], k)
            self.kind.setVisible(len(kinds) > 1)
            self.clear_button.setEnabled(bool(cards))
            self.play_button.setEnabled(bool(kinds))
            if not cards:
                unable = len(self.match.scene["legalCandidates"]) == 1 and self.match.may_pass
                msg = "没有可压的牌，请过牌" if unable else "点击或拖选手牌，右键取消"
            elif not kinds:
                msg = "无法压过上家或牌型不符" if self.match.may_pass else "所选牌无法组成合法牌型"
            elif len(kinds) > 1:
                msg = "请选择牌型"
            else:
                msg = f"已选 {len(cards)} 张   ·   {TYPE_NAMES[kinds[0]]}"
            self.message.setText(msg)

        def hint(self):
            if self.match.human_turn:
                play = self.match.hint()
                self.felt.select_cards(play["cards"])
                if play["action"] == "pass":
                    self.message.setText("建议过牌，保留牌力")
                else:
                    self.kind.setCurrentIndex(self.kind.findData(play["analysis"]["kind"]))

        def play(self):
            if self.match.human_turn and self.play_button.isEnabled():
                self.match.play(self.felt.selected_cards(), self.kind.currentData())
                self._render()

        def pass_turn(self):
            if self.match.may_pass:
                self.match.pass_turn()
                self._render()

        def keyPressEvent(self, event):
            if self.match.human_turn and not event.isAutoRepeat():
                if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self.play()
                    return
                if event.key() == Qt.Key_Space:
                    self.pass_turn()
                    return
                if event.key() == Qt.Key_Escape:
                    self.felt.select_cards([])
                    return
            super().keyPressEvent(event)

        def _engine_changed(self):
            self._stop_worker()
            self.failed = False
            self.notice.hide()

        def _advance_ai(self):
            if self.match.result or self.match.human_turn or self.pending is not None:
                return
            if self.engine.currentData() == "rule" or len(self.match.scene["legalCandidates"]) == 1:
                self.match.ai_turn()
                self._render()
                return
            self.request_id += 1
            self.pending = self.request_id
            self.deadline.start(12000)
            if self.process is None:
                proc = self.process = QProcess(self)
                proc.setWorkingDirectory(str(ROOT))
                proc.started.connect(self._send)
                proc.readyReadStandardOutput.connect(self._reply)
                proc.errorOccurred.connect(self._failed)
                proc.finished.connect(self._failed)
                proc.start(sys.executable, ["-B", "-m", "rice_poker.guandan_scorenet"])
            else:
                self._send()

        def _send(self):
            if self.pending is None or not self.process:
                return
            payload = json.dumps({"id": self.pending, "scene": self.match.scene}, separators=(",", ":"))
            if self.process.write((payload + "\n").encode("ascii")) < 0:
                self._failed()

        def _reply(self):
            proc = self.process
            if self.sender() is not proc or self.pending is None or not proc.canReadLine():
                return
            try:
                reply = json.loads(bytes(proc.readLine()))
                if not isinstance(reply, dict) or reply.get("id") != self.pending:
                    raise ValueError("unexpected reply")
                index = reply["index"]
                if type(index) is not int or not 0 <= index < len(self.match.scene["legalCandidates"]):
                    raise ValueError("invalid candidate")
            except (KeyError, ValueError):
                self._failed()
                return
            self.deadline.stop()
            self.pending = None
            self.match.ai_turn(index)
            self._render()

        def _failed(self, *args):
            if self.sender() not in (None, self.process, self.deadline, self.timer):
                return
            pending = self.pending is not None
            self._stop_worker()
            self.engine.blockSignals(True)
            self.engine.setCurrentIndex(self.engine.findData("rule"))
            self.engine.blockSignals(False)
            self.failed = True
            self._notice("ScoreNet 未能运行，已切换到离线规则 AI。请检查本地模型和推理依赖。")
            if pending:
                self.match.ai_turn()
                self._render()

        def _stop_worker(self):
            self.deadline.stop()
            self.pending = None
            proc, self.process = self.process, None
            if proc:
                proc.blockSignals(True)
                proc.kill()
                proc.waitForFinished(1000)
                proc.deleteLater()

        def closeEvent(self, event):
            self.timer.stop()
            self._stop_worker()
            super().closeEvent(event)

    return HumanWindow


def main(argv=None):
    parser = argparse.ArgumentParser(description="Play a local 2 vs 2 Guandan match.")
    parser.add_argument("--seed", help="repeat the opening deal")
    parser.add_argument("--engine", choices=("scorenet", "rule"), default="scorenet")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    qt = import_qt()
    app = qt["QApplication"](sys.argv[:1])
    window = build_human_window_class(qt)(seed=args.seed, output=args.output_dir, engine=args.engine)
    window.show()
    return (getattr(app, "exec_", None) or app.exec)()


if __name__ == "__main__":
    raise SystemExit(main())
