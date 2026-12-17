"""Private, playable GuanDan table. No opponent hand is passed to a drawing routine."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import webbrowser
from collections import Counter
from pathlib import Path

from .guandan_human import HUMAN, NAMES, HumanMatch
from .guandan_plays import sorted_cards as hand_order
from .guandan_referee import TYPE_NAMES, GuandanRuleError
from .guandan_visualizer import (
    CardImageCache, build_main_window_class, format_card, import_qt,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "out" / "human"
PLACES = ("上游", "二游", "三游", "下游")


def result_text(result):
    final = result.get("matchWinnerTeam")
    winner = final or result["winnerTeam"]
    title = ("我方" if winner == "A" else "对方") + ("过 A 获胜" if final else "赢得本副")
    order = result["finishOrder"]
    if result["upgrade"] == 3:
        placement = f"双上    {NAMES[order[0]]}  ·  {NAMES[order[1]]}"
    else:
        placement = "    ".join(f"{rank} {NAMES[uid]}" for rank, uid in zip(PLACES, order))
    if not final:
        levels = result["nextLevels"]
        if (result.get("rankResult") or {}).get("fromLevel") == levels[winner]:
            placement += f"     仍打 {levels[winner]}"
        else:
            placement += f"     升至 {levels[winner]}"
    return title, placement


def public_card(code):
    if code in ("SJ", "BJ"):
        return format_card(code)
    suit = {"H": "红桃", "D": "方块", "C": "梅花", "S": "黑桃"}[code[-1]]
    return suit + code[:-1]


def build_human_window_class(qt):
    from .guandan_ui import (
        GOLD, IVORY, MUTED, STYLE, Combo, TableArt, bar, box, brand, button, label, size_window, sprig, text,
    )
    if qt["QWidget"].__module__.startswith("PyQt5"):
        from PyQt5.QtCore import QEasingCurve, QProcess, QRectF, Qt, QTimer, QVariantAnimation
        from PyQt5.QtGui import QPainter
    else:
        from PySide6.QtCore import QEasingCurve, QProcess, QRectF, Qt, QTimer, QVariantAnimation
        from PySide6.QtGui import QPainter

    class Felt(qt["QWidget"]):
        def __init__(self, window):
            super().__init__(window)
            self.window = window
            self.art = TableArt(CardImageCache(qt))
            self.motion = QVariantAnimation(self)
            self.motion.setStartValue(0.)
            self.motion.setEndValue(1.)
            self.motion.setDuration(155)
            self.motion.setEasingCurve(QEasingCurve.OutCubic)
            self.motion.valueChanged.connect(lambda _: self.update())
            self.selected = set()
            self.hover = None
            self.drag = None
            self.cards = []
            self.setMouseTracking(True)
            self.setMinimumSize(880, 470)

        def refresh(self):
            self.motion.stop()
            if self.window.motion_button.isChecked() and self.window.match.game["rounds"]:
                self.motion.start()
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
            step = min(width + 4, (self.width() - 66 - width) / max(1, len(self.cards) - 1))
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

        def role(self, p, uid, x, y, horizontal=False):
            state = self.window.match.state
            active = not self.window.match.result and uid == state["nextPlayer"]
            count = state["remainingCounts"][uid]
            finish = (self.window.match.result or state)["finishOrder"]
            status = (PLACES[finish.index(uid)] if uid in finish else f"余 {count} 张")
            pos = {"u002": "right", "u003": "top", "u004": "left"}[uid]
            ax, ay = (x - 42, y) if horizontal else (x, y - 28)
            self.art.portrait(p, pos, ax, ay, 52 if horizontal else 64, active)
            tx, ty = (x + 30, y - 10) if horizontal else (x, y + 25)
            text(p, tx, ty, 116, 24, NAMES[uid], GOLD if active else IVORY, 16, True)
            text(p, tx, ty + 23, 106, 22, status, GOLD if count <= 5 else MUTED, 14)

        def play_group(self, p, x, y, row, width, cw):
            cards = row["cards"]
            if not cards:
                box(p, QRectF(x-36, y-16, 72, 32), "#4a0b2924", 16, "#608f8270")
                text(p, x, y, 72, 32, "过牌", MUTED, 14, True)
                return
            ch = round(cw * 696 / 492)
            step = min(cw * .55, (width - cw) / max(1, len(cards) - 1))
            start = x - (cw + step * (len(cards) - 1)) / 2
            for i, code in enumerate(cards):
                self.art.card(p, code, QRectF(round(start + step * i), round(y - ch / 2), cw, ch))
            text(p, x, y + ch / 2 + 13, 155, 22, TYPE_NAMES[row["declaredType"]], IVORY, 13)

        def result_panel(self, p, match, cx, mid):
            result = match.result
            title, placement = result_text(result)
            rect = QRectF(cx-252, mid-94, 504, 188)
            box(p, rect, "#ed0c322e", 20, "#877c66")
            sprig(p, cx-177, mid-35, 1.36, GOLD, -24)
            sprig(p, cx+177, mid-35, 1.36, GOLD, 24)
            text(p, cx, mid-46, 348, 42, title, GOLD, 28, True)
            text(p, cx, mid-3, 488, 28, placement, IVORY, 16, True)
            levels = result["nextLevels"]
            text(p, cx, mid+30, 440, 24, f"我方  {levels['A']}      /      对方  {levels['B']}", MUTED)
            last = match.game["rounds"][-1]
            cards = "  ".join(public_card(c) for c in last["cards"])
            text(p, cx, mid+64, 492, 22, f"最后一手    {NAMES[last['player']]}    {cards}", MUTED, 13)

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            w, h = self.width(), self.height()
            match = self.window.match
            hand_height = round(min(110, max(76, int(h * .149))) * 696 / 492)
            table_h = h - hand_height - 24
            cx, mid = w / 2, table_h * .52
            self.art.cloth(p, QRectF(0, 0, w, h), 14)
            state = match.state
            turn = len(match.game["rounds"])
            trick = state["trickIndex"] + int(not match.result and not state["currentTrick"])
            text(p, 132, 49, 210, 24, f"第 {trick} 轮    /    第 {turn} 手", MUTED, 14)
            text(p, w-132, 49, 210, 24, f'逢人配    红桃 {match.game["levelRank"]}', GOLD, 14, True)
            self.role(p, "u003", cx, 54, True)
            self.role(p, "u004", 90, mid)
            self.role(p, "u002", w - 90, mid)
            if match.result:
                self.result_panel(p, match, cx, mid + 10)
            else:
                self.draw_turn(p, match, w, table_h)
            rects = self.card_rects()
            for i, rect in enumerate(rects):
                step = rects[i+1].left() - rect.left() if i+1 < len(rects) else rect.width()
                if step < rect.width() * .81:
                    self.art.index(p, self.cards[i], rect, step, i in self.selected, match.game["levelRank"])
                else:
                    self.art.card(p, self.cards[i], rect, i in self.selected)
                    if self.cards[i][:-1] == match.game["levelRank"]:
                        self.art.level_mark(p, rect.left() + 14, rect.bottom() + 4)
            if not self.cards:
                text(p, cx, (h + table_h) / 2, 460, 34, "手牌已出完", MUTED, 18)
            p.end()

        def draw_turn(self, p, match, w, height):
            state = match.state
            previous = state["currentTrick"]
            latest = {}
            if previous:
                for row in reversed(match.game["rounds"]):
                    if row["trickIndex"] != state["trickIndex"]:
                        break
                    latest.setdefault(row["player"], row)
            cw = max(36, min(68, int((height-89) / 5.7)))
            y1, y2 = 94 + cw*.71, height - 27 - cw*.71
            cx, cy = w / 2, (y1 + y2) / 2 + 8
            centers = {"u003": (cx, y1), HUMAN: (cx, y2),
                       "u004": (w*.273, cy), "u002": (w*.727, cy)}
            for uid, row in latest.items():
                x, y = centers[uid]
                p.save()
                if row is match.game["rounds"][-1] and self.motion.state() == QVariantAnimation.Running:
                    remaining = 1 - self.motion.currentValue()
                    p.translate((x-cx) * .085 * remaining, (y-cy) * .14 * remaining)
                    p.setOpacity(1 - .65 * remaining)
                self.play_group(p, x, y, row, int(w*.214), cw)
                p.restore()
            if match.human_turn:
                title = "轮到你跟牌" if previous else "由你领出"
            else:
                title = NAMES[state["nextPlayer"]] + "思考中…"
            if previous:
                target = previous["analysis"]
                detail = f'{NAMES[previous["lastPlayer"]]}  ·  {target["name"]}  {target["primaryRank"]}'
            else:
                detail = "上一轮其余玩家都过牌" if match.game["rounds"] else "首轮自由出牌"
                cy = height * .56
                if not match.game["rounds"]:
                    self.art.wild_card(p, cx, height * .45 - 30, match.game["levelRank"])
                    cy = height * .59 + 4
                sprig(p, cx-111, cy-3, 1.13, GOLD, -24)
                sprig(p, cx+111, cy-3, 1.13, GOLD, 24)
                text(p, cx, cy+62, 620, 24, self.window.tribute_note(), MUTED, 14)
            text(p, cx, cy-12, 216, 36, title, GOLD if match.human_turn else IVORY, 22 if latest else 28, True)
            text(p, cx, cy+18, 216, 24, detail, MUTED, 14)

    class HumanWindow(qt["QMainWindow"]):
        def __init__(self, *, seed=None, output=DEFAULT_OUTPUT, engine="scorenet", delay_ms=650):
            super().__init__()
            self.setWindowTitle("RicePoker   ·   人机掼蛋")
            size_window(self, 1190, 800)
            self.delay_ms = delay_ms
            self.output = Path(output)
            self.process = None
            self.report_job = None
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
            header = bar(layout, "header")
            brand(self, header, "人机掼蛋")
            header.addStretch()
            self.score = label(header, "score")
            self.level = label(header, "level")
            header.addStretch()
            self.engine = Combo("AI 引擎")
            self.engine.addItem("ScoreNet AI", "scorenet")
            self.engine.addItem("规则 AI", "rule")
            self.engine.setCurrentIndex(1 if engine == "rule" else 0)
            self.engine.setMinimumWidth(142)
            self.engine.setToolTip("三名 AI 共用本地策略，不访问网络")
            header.addWidget(self.engine)
            self.motion_button = button(header, "动效", self.toggle_motion, tip="开关出牌过渡动画")
            self.motion_button.setCheckable(True)
            self.motion_button.setChecked(True)
            self.motion_button.setAccessibleName("出牌动效")
            self.restart = button(header, "新开一场", self.restart_match)
            self.felt = Felt(self)
            layout.addWidget(self.felt, 1)
            controls = bar(layout)
            self.count = label(controls, "score")
            self.message = label(controls, "message")
            controls.addStretch()
            self.kind = Combo("声明牌型")
            self.kind.setMinimumWidth(128)
            controls.addWidget(self.kind)
            self.hint_button = button(controls, "提示", self.hint)
            self.clear_button = button(controls, "重选", lambda: self.felt.select_cards([]))
            self.pass_button = button(controls, "过牌", self.pass_turn)
            self.play_button = button(controls, "出  牌", self.play, True)
            self.play_button.setMinimumWidth(112)
            self.hint_button.setToolTip("按 H 获取建议，仍需确认")
            self.clear_button.setToolTip("按 Esc 清空选择")
            self.pass_button.setToolTip("空格键过牌")
            self.play_button.setToolTip("回车键出牌")
            self.review = button(controls, "查看回放", self.replay)
            self.history_button = button(controls, "个人复盘", lambda: self.start_report("history"),
                                         tip="统计本目录已保存的人机牌谱，离线生成个人报告")
            self.study_button = button(controls, "AI 续局对照", lambda: self.start_report("study"),
                                       tip="每个可选回合用 16 组余牌分别由规则和 ScoreNet 续打，完成后打开网页")
            self.next_button = button(controls, "下一副", self.next_hand, True)
            self.notice = label(layout, "notice")
            self.notice.setAlignment(Qt.AlignCenter)
            self.notice.setMinimumHeight(25)
            self.notice.hide()
            self.setFocusPolicy(Qt.StrongFocus)
            self.setFocus()
            self.engine.currentIndexChanged.connect(self._engine_changed)
            self._new(seed)

        def toggle_motion(self, enabled):
            if not enabled:
                self.felt.motion.stop()
                self.felt.update()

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

        def start_report(self, mode):
            if self.report_job or not self.saved or not self.match.result:
                return
            if mode == "history":
                target = self.output.resolve() / "history" / "index.html"
                args = ["rice_poker.guandan_history", str(self.output.resolve())]
                self.history_button.setText("统计中…")
            else:
                target = self.saved.resolve().with_suffix(".policies.html")
                args = ["rice_poker.guandan_replay_agent", str(self.saved.resolve()), "--focus", HUMAN,
                        "--scorenet-samples", "16", "--output", str(target)]
                self.study_button.setText("试打中…")
            proc = self.report_job = QProcess(self)
            self.history_button.setEnabled(False)
            self.study_button.setEnabled(False)
            proc.setWorkingDirectory(str(ROOT))
            proc.finished.connect(lambda code, status: self.finish_report(proc, target, code == 0))
            proc.errorOccurred.connect(lambda error: self.finish_report(proc, target, False))
            proc.start(sys.executable, ["-B", "-m", *args])

        def finish_report(self, proc, target, success):
            if proc is not self.report_job:
                return
            self.report_job = None
            proc.deleteLater()
            self.history_button.setText("个人复盘")
            self.study_button.setText("AI 续局对照")
            for b in (self.history_button, self.study_button):
                b.setEnabled(bool(self.saved))
            if not success or not target.is_file():
                self._notice("报告生成失败，请检查牌谱、保存目录或 ScoreNet 依赖。未使用替代结果。")
            elif not webbrowser.open(target.as_uri()):
                self._notice(f"浏览器未打开，报告已保存到 {target}")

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
            self.score.setText(f'第 {match.hand_no:02} 副    ·    我方 {game["levels"]["A"]}    对方 {game["levels"]["B"]}')
            self.level.setText(f'打 {game["levelRank"]}')
            self.count.setText(f"手牌  {len(self.felt.cards)}")
            self.kind.hide()
            for b in (self.play_button, self.pass_button, self.hint_button, self.clear_button):
                b.setVisible(not done)
                b.setEnabled(False)
            self.review.setVisible(done)
            self.history_button.setVisible(done)
            self.study_button.setVisible(done)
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
                for b in (self.history_button, self.study_button):
                    b.setEnabled(bool(self.saved) and self.report_job is None)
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
                msg = "没有可压的牌，请过牌" if unable else "点击或拖选手牌，按 H 提示"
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
                if event.key() == Qt.Key_H:
                    self.hint()
                    return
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
            if self.report_job:
                self.report_job.blockSignals(True)
                self.report_job.kill()
                self.report_job.waitForFinished(1000)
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
