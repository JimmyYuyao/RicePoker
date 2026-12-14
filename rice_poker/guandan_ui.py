"""Native table controls and drawing shared by the two Qt windows.

Imported by the window factories only. The referee and CLI need no Qt binding.
"""
from __future__ import annotations

from pathlib import Path

try:
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import (
        QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
    )
    from PyQt5.QtWidgets import QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider
except ImportError:
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
    )
    from PySide6.QtWidgets import QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider

RAIL = "#0b2423"
PANEL = "#102e2b"
CONTROL = "#183c38"
LINE = "#35534c"
GOLD = "#f4ce84"
IVORY = "#faf6e9"
MUTED = "#b4cec2"
DIM = "#87a99c"
FELT = "#155b4d"
HEART = "#ffaba1"
INK = "#122239"
ART = Path(__file__).resolve().parents[1] / "assets" / "rice_court" / "court.png"
# Source windows in the existing Rice Court atlas, in table order.
PORTRAITS = {"bottom": (1102, 171), "right": (465, 596),
             "top": (780, 1008), "left": (145, 177)}

STYLE = f"""
QWidget#main {{ background: {RAIL}; }}
QFrame#header {{ background: {RAIL}; border-bottom: 1px solid {LINE}; }}
QFrame#rail {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
QLabel {{ background: transparent; color: {IVORY}; font: 14px "Microsoft YaHei"; }}
QLabel#brand {{ font: bold 24px Georgia; color: {GOLD}; }}
QLabel#mode {{ color: {MUTED}; font-size: 14px; }}
QLabel#score {{ font-size: 16px; font-weight: bold; }}
QLabel#level {{ color: {GOLD}; font: bold 16px "Microsoft YaHei"; padding: 4px 12px;
    border: 1px solid #806f48; border-radius: 6px; background: #343a2a; }}
QLabel#message {{ color: {MUTED}; }}
QLabel#notice {{ background: #473822; color: #ffe6b6; padding: 4px; }}
QPushButton, QComboBox {{
    font: bold 14px "Microsoft YaHei"; color: {IVORY}; background: {CONTROL};
    border: 1px solid {LINE}; border-radius: 8px; padding: 0 14px; min-height: 38px;
}}
QComboBox {{ padding: 0 28px 0 12px; background: {RAIL}; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{ background: {CONTROL}; color: {IVORY}; outline: 0;
    selection-background-color: {FELT}; selection-color: {GOLD}; border: 1px solid {LINE}; }}
QPushButton:hover, QComboBox:hover {{ background: #245149; border-color: #709488; }}
QPushButton:focus, QComboBox:focus {{ border-color: {GOLD}; }}
QPushButton:pressed, QPushButton:checked {{ background: #0c2624; color: {GOLD}; }}
QPushButton#primary {{ background: {GOLD}; color: {RAIL}; border-color: {GOLD}; }}
QPushButton#primary:hover {{ background: #ffe2a6; }}
QPushButton#primary:pressed {{ background: #d6a85e; }}
QPushButton#primary:focus {{ border: 2px solid {IVORY}; }}
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled {{
    background: #15332f; color: #79998e; border-color: #294641;
}}
QSlider::groove:horizontal {{ height: 5px; border-radius: 2px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {GOLD}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {GOLD}; border-radius: 8px; width: 16px; margin: -6px 0; }}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: {IVORY}; }}
QSlider::handle:horizontal:disabled {{ background: {LINE}; }}
"""


def size_window(window, width, height):
    screen = window.screen() or QApplication.primaryScreen()
    if screen and QApplication.platformName() != "offscreen":
        available = screen.availableGeometry()
        # The client area excludes the title bar and the native resize border.
        width = min(width, available.width() - 20)
        height = min(height, available.height() - 44)
    window.resize(width, height)


def font(size, bold=False, family="Microsoft YaHei"):
    face = QFont(family)
    face.setPixelSize(size)
    face.setBold(bold)
    return face


def text(p, x, y, width, height, value, color=IVORY, size=15, bold=False, family="Microsoft YaHei"):
    p.setFont(font(size, bold, family))
    p.setPen(QColor(color))
    rect = QRectF(x - width / 2, y - height / 2, width, height)
    p.drawText(rect, Qt.AlignCenter, str(value))


def box(p, rect, color, radius=8, outline=None, weight=1):
    p.setPen(QPen(QColor(outline), weight) if outline else Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(rect, radius, radius)


def sprig(p, x, y, scale, color, angle=0):
    """Draw a rice panicle. The same mark appears on the rail and wordmark."""
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    p.scale(scale, scale)
    p.setPen(QPen(QColor(color), 1.1))
    p.drawLine(QPointF(0, 15), QPointF(0, -10))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(-2, -16, 4, 8))
    for i in range(3):
        for sign in (-1, 1):
            p.save()
            p.translate(sign * 4.8, -6 + 6.8 * i)
            p.rotate(-48 * sign)
            p.drawEllipse(QRectF(-2, -5, 4, 10))
            p.restore()
    p.restore()


def emblem():
    pix = QPixmap(72, 72)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    sprig(p, 36, 36, 2.1, GOLD)
    p.end()
    pix.setDevicePixelRatio(2)
    return pix


def bar(parent_layout, name="rail", pad=12):
    frame = QFrame()
    frame.setObjectName(name)
    row = QHBoxLayout(frame)
    row.setContentsMargins(20, pad, 20, pad)
    row.setSpacing(10)
    parent_layout.addWidget(frame)
    return row


def label(row, name, value=""):
    item = QLabel(value)
    item.setObjectName(name)
    item.setTextFormat(Qt.PlainText)
    row.addWidget(item)
    return item


def brand(window, row, mode):
    mark = emblem()
    window.setWindowIcon(QIcon(mark))
    label(row, "mark").setPixmap(mark)
    label(row, "brand", "RicePoker")
    label(row, "mode", mode)


def button(row, title, slot, primary=False, tip=None):
    b = QPushButton(title)
    if primary:
        b.setObjectName("primary")
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(slot)
    b.setFocusPolicy(Qt.TabFocus)
    b.setCursor(Qt.PointingHandCursor)
    row.addWidget(b)
    return b


class Combo(QComboBox):
    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(MUTED if self.isEnabled() else LINE), 1.6))
        x, y = self.width() - 16, self.height() / 2
        p.drawLine(QPointF(x - 4, y - 2), QPointF(x, y + 2))
        p.drawLine(QPointF(x, y + 2), QPointF(x + 4, y - 2))
        p.end()


class TableArt:
    def __init__(self, cache):
        self.cache = cache
        self.court = QPixmap(str(ART))
        self.weave = QPixmap(8, 8)
        self.weave.fill(Qt.transparent)
        p = QPainter(self.weave)
        p.setPen(QColor(255, 255, 235, 6))
        p.drawLine(0, 2, 2, 0)
        p.drawLine(4, 6, 6, 4)
        p.end()

    def cloth(self, p, rect, inset=16):
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        wash = QRadialGradient(rect.center(), rect.width() * .61)
        wash.setColorAt(0, QColor("#196953"))
        wash.setColorAt(.54, QColor(FELT))
        wash.setColorAt(1, QColor("#08352f"))
        p.fillRect(rect, QBrush(wash))
        p.drawTiledPixmap(rect.toRect(), self.weave)
        p.setBrush(Qt.NoBrush)
        for offset, color in [(inset, "#656e8d71"), (inset + 5, "#3593c39e")]:
            p.setPen(QPen(QColor(color), 1))
            p.drawRoundedRect(rect.adjusted(offset, offset, -offset, -offset), 68, 68)
        p.restore()

    def portrait(self, p, pos, x, y, size, active=False):
        rect = QRectF(x - size / 2, y - size / 2, size, size)
        if active:
            box(p, rect.adjusted(-7, -7, 7, 7), "#28f4ce84", size, GOLD, 1)
        box(p, rect.adjusted(-3, -3, 3, 3), RAIL, size, GOLD if active else "#699383", 1.6)
        if self.court.isNull():
            text(p, x, y, size, size, {"top": "北", "right": "东", "bottom": "南", "left": "西"}[pos])
            return
        path = QPainterPath()
        path.addEllipse(rect)
        ax, ay = PORTRAITS[pos]
        p.save()
        p.setClipPath(path)
        p.drawPixmap(rect, self.court, QRectF(ax - 116, ay - 116, 232, 232))
        p.restore()

    def card(self, p, code, rect, selected=False, rotation=0):
        width, height = int(rect.width()), int(rect.height())
        size = (height, width) if rotation % 180 else (width, height)
        pixmap = self.cache.pixmap(code, size, rotation)
        box(p, rect.translated(0, 2), "#4a031412", 5)
        if selected:
            box(p, rect.adjusted(-2, -3, 2, 3), GOLD, 7)
        if not pixmap:
            box(p, rect, IVORY)
            text(p, rect.center().x(), rect.center().y(), width, height, code, INK, 12, True)
            return
        path = QPainterPath()
        path.addRoundedRect(rect, min(6, width / 12), min(6, width / 12))
        p.save()
        p.setClipPath(path)
        p.drawPixmap(rect.toRect(), pixmap)
        p.restore()

    def wild_card(self, p, x, y, rank):
        """A small fan identifies the wild card on the opening lead."""
        for angle in (-16, 16):
            p.save()
            p.translate(x + angle * 1.8, y + 7)
            p.rotate(angle)
            box(p, QRectF(-24, -34, 48, 68), RAIL, 5, "#c3b783")
            box(p, QRectF(-20, -30, 40, 60), CONTROL, 3, "#837c55")
            sprig(p, 0, 0, .9, GOLD)
            p.restore()
        self.card(p, rank + "H", QRectF(x-26, y-37, 52, 74))

    @staticmethod
    def level_mark(p, center, bottom):
        box(p, QRectF(center - 10, bottom - 32, 20, 23), "#fae6be", 4)
        text(p, center, bottom - 21, 22, 23, "级", "#81541b", 12, True)

    def index(self, p, code, rect, step, selected, level, *, compact=False):
        """Use the printed corner at higher resolution in a crowded rack."""
        box(p, rect.translated(0, 3), "#50051917", 7)
        if selected:
            box(p, rect.adjusted(-2, -3, 2, 3), GOLD, 8)
        box(p, rect, "#fffdf8", 4 if compact else 6, "#c3c8bc")
        pixmap = self.cache.pixmap(code, (246, 348))
        if pixmap:
            span = min(step - 4, rect.height() * .224, 32)
            if compact:
                span = min(step - 1, rect.height() * .234)
            center = rect.left() + step / 2
            p.drawPixmap(QRectF(center - span / 2, rect.top()+6, span, span * 2),
                         pixmap, QRectF(2, 3, 52, 104))
            if compact:
                if step >= 16:
                    box(p, QRectF(center - 3, rect.bottom() - 12, 6, 2), "#cdb58d", 1)
                return
            if code[:-1] == level:
                self.level_mark(p, center, rect.bottom())
            else:
                sprig(p, center, rect.bottom()-22, .61, "#d8c8a6" if not selected else "#a57b30")
        else:
            text(p, rect.left()+step/2, rect.top()+22, step, 28, code, INK, 12, True)
