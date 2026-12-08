"""
Battery Durability Tester v3.1 — Light test
Made by Mario Maxim  ·  https://github.com/mariomaxim  ·  mario.mathio.m@gmail.com

Full-drain battery test: a 640x360 / 60 fps video fullscreen at 100% brightness, no extra
load, turbo boost off, Windows prevented from stopping the test. Results are logged
continuously; on the next launch the user can resume an interrupted test, retest, or submit
the Excel report (with battery health) and the motherboard serial number to a Frappe site.
The interface scales to any screen size, from 1024x600 to 4K.
"""

import faulthandler
import os
import sys
import threading
import time
import traceback
from datetime import datetime

import cv2
import psutil
from PyQt5.QtCore import (QDir, QEasingCurve, QEvent, QLockFile, QPointF, QRectF, Qt, QThread,
                          QTimer, QUrl, QVariantAnimation, pyqtSignal)
from PyQt5.QtGui import (QBrush, QColor, QConicalGradient, QDesktopServices, QFont, QFontMetrics,
                         QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen)
from PyQt5.QtWidgets import (QApplication, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from bdt import APP_NAME, AUTHOR, EMAIL, GITHUB_URL
from bdt import frappe, report, session as sess, winsys

APP_VERSION = "3.1"
VIDEO_FILE = "test.mp4"
BRIGHTNESS_REFRESH_SEC = 60
FONT_FAMILY = "Segoe UI"
VIOLET, PINK, MINT, AMBER, SKY, RED = "#7C5CFF", "#FF5C8A", "#2EE6A8", "#FFB547", "#4CC9FF", "#FF4D4D"
LOG_FILE = os.path.join(winsys.app_data_dir(), "error.log")
TEST_PROFILE = {"name": "light test", "description": "screen and video only, no extra load"}


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


# ----------------------------------------------------------------------------------------
# screen scaling: every size in the UI goes through px() / ui_font(), designed at 1600x900
# ----------------------------------------------------------------------------------------

UI = {"scale": 1.0}


def set_ui_scale(width, height):
    UI["scale"] = max(0.6, min(2.5, min(width / 1600, height / 900)))


def px(v):
    return max(1, int(round(v * UI["scale"])))


def ui_font(size, weight=QFont.Normal):
    f = QFont(FONT_FAMILY)
    f.setPointSizeF(max(6.5, size * UI["scale"]))
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


# ----------------------------------------------------------------------------------------
# crash safety
# ----------------------------------------------------------------------------------------

_error_sink = []


def log_error(text):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}\n")
    except Exception:
        pass


def _excepthook(exc_type, exc, tb):
    log_error("".join(traceback.format_exception(exc_type, exc, tb)))
    for cb in list(_error_sink):
        try:
            cb(f"Something went wrong ({exc_type.__name__}). The test keeps running; details in error.log.")
        except Exception:
            pass


def install_crash_guards():
    sys.excepthook = _excepthook          # PyQt would otherwise abort the app on a slot error
    threading.excepthook = lambda a: _excepthook(a.exc_type, a.exc_value, a.exc_traceback)
    try:
        faulthandler.enable(open(os.path.join(winsys.app_data_dir(), "crash.log"), "a"))
    except Exception:
        pass


# ----------------------------------------------------------------------------------------
# styles
# ----------------------------------------------------------------------------------------

def level_colors(percent, charging):
    if charging:
        return QColor(SKY), QColor(MINT)
    if percent is None or percent > 50:
        return QColor(MINT), QColor(SKY)
    if percent > 20:
        return QColor(AMBER), QColor("#FF8A3D")
    return QColor(PINK), QColor(RED)


def glass_style():
    return (f"QFrame#glass {{ background: rgba(14, 12, 30, 212); border: 1px solid rgba(255,255,255,40);"
            f" border-radius: {px(24)}px; }} QLabel {{ background: transparent; }}")


def dialog_style():
    f = lambda pt: f"{max(7.0, pt * UI['scale']):.1f}pt"
    return f"""
    QDialog, QMessageBox {{ background: #15122B; }}
    QLabel {{ color: white; font-family: '{FONT_FAMILY}'; font-size: {f(10.5)}; }}
    QLabel#muted {{ color: rgba(255,255,255,150); font-size: {f(9.5)}; }}
    QLineEdit {{ color: white; background: rgba(255,255,255,18); border: 1px solid rgba(255,255,255,40);
                 border-radius: {px(10)}px; padding: {px(8)}px {px(10)}px; font-family: '{FONT_FAMILY}';
                 font-size: {f(10.5)}; }}
    QLineEdit:focus {{ border: 1px solid {VIOLET}; }}
    QPushButton {{ color: white; background: rgba(255,255,255,22); border: none; border-radius: {px(14)}px;
                   padding: {px(10)}px {px(20)}px; font-weight: 600; font-family: '{FONT_FAMILY}';
                   font-size: {f(10.5)}; }}
    QPushButton:hover {{ background: rgba(255,255,255,40); }}
    QPushButton:disabled {{ color: rgba(255,255,255,90); }}
    QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {PINK}, stop:1 {VIOLET}); }}
    QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #FF7AA0, stop:1 #957BFF); }}
    """


# ----------------------------------------------------------------------------------------
# widgets
# ----------------------------------------------------------------------------------------

class VideoBackground(QWidget):
    """Fullscreen silent video, scaled smoothly to cover the screen, 60 fps."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._frame = self._image = None
        self.cap = cv2.VideoCapture(path)
        self.ok = self.cap.isOpened()
        fps = self.cap.get(cv2.CAP_PROP_FPS) if self.ok else 0
        self.fps = fps if 1 <= fps <= 240 else 60
        self.frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT)) if self.ok else 0
        self.pos = -1
        self.start = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.next_frame)
        if self.ok:
            self.timer.start(max(4, int(500 / self.fps)))

    def _read(self):
        ret, frame = self.cap.read()
        if not ret:
            return False
        self.pos += 1
        self._frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, _ = self._frame.shape
        self._image = QImage(self._frame.data, w, h, 3 * w, QImage.Format_RGB888)
        return True

    def _seek(self, i):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        self.pos = i - 1

    def next_frame(self):
        target = int((time.monotonic() - self.start) * self.fps)
        if self.frame_count > 0:
            target %= self.frame_count
        if target == self.pos:
            return
        if target < self.pos or target - self.pos > 30:
            self._seek(target)
        while self.pos < target - 1:
            if not self.cap.grab():
                break
            self.pos += 1
        if not self._read():
            self._seek(0)
            if not self._read():
                return
        self.update()

    def release(self):
        self.timer.stop()
        try:
            self.cap.release()
        except Exception:
            pass

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self.rect()
        if self._image is not None:
            iw, ih = self._image.width(), self._image.height()
            sc = max(r.width() / iw, r.height() / ih)
            sw, sh = r.width() / sc, r.height() / sc
            p.drawImage(QRectF(r), self._image, QRectF((iw - sw) / 2, (ih - sh) / 2, sw, sh))
        else:
            g = QLinearGradient(0, 0, r.width(), r.height())
            g.setColorAt(0, QColor(VIOLET)); g.setColorAt(0.5, QColor(PINK)); g.setColorAt(1, QColor(AMBER))
            p.fillRect(r, g)
        fade = QLinearGradient(0, r.height() * 0.4, 0, r.height())
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(8, 6, 20, 180))
        p.fillRect(r, fade)


class GradientTitle(QWidget):
    def __init__(self, text, size, parent=None):
        super().__init__(parent)
        self.text = text
        self._font = ui_font(size, QFont.Black)
        self.setAttribute(Qt.WA_TranslucentBackground)
        fm = QFontMetrics(self._font)
        self.setFixedSize(fm.horizontalAdvance(text) + 6, int(fm.height() * 1.15))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addText(QPointF(1, QFontMetrics(self._font).ascent() + 2), self._font, self.text)
        g = QLinearGradient(0, 0, path.boundingRect().width(), 0)
        g.setColorAt(0, QColor("#B9A8FF")); g.setColorAt(0.5, QColor("#FF8FB1")); g.setColorAt(1, QColor("#FFD08A"))
        p.fillPath(path, QBrush(g))


class BatteryGauge(QWidget):
    """Circular gauge; everything inside is drawn relative to the widget size."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.percent, self.shown, self.charging = None, 0.0, False
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(900)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda v: (setattr(self, "shown", float(v)), self.update()))

    def set_value(self, percent, charging):
        self.charging = charging
        if percent != self.percent:
            self.percent = percent
            self.anim.stop()
            self.anim.setStartValue(float(self.shown))
            self.anim.setEndValue(float(percent or 0))
            self.anim.start()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        ring = side * 0.082
        rect = QRectF((self.width() - side) / 2 + ring / 2 + 2, (self.height() - side) / 2 + ring / 2 + 2,
                      side - ring - 4, side - ring - 4)
        p.setPen(QPen(QColor(255, 255, 255, 28), ring, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(rect)
        c1, c2 = level_colors(self.percent, self.charging)
        if self.shown > 0:
            g = QConicalGradient(rect.center(), 90)
            g.setColorAt(0, c1); g.setColorAt(0.5, c2); g.setColorAt(1, c1)
            p.setPen(QPen(QBrush(g), ring, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 90 * 16, int(-self.shown * 3.6 * 16))
        big = QFont(FONT_FAMILY)
        big.setPixelSize(max(10, int(side * 0.27)))
        big.setWeight(QFont.Bold)
        p.setPen(QColor("white"))
        p.setFont(big)
        p.drawText(QRectF(0, -side * 0.05, self.width(), self.height()), Qt.AlignCenter,
                   "--" if self.percent is None else f"{self.shown:.0f}%")
        small = QFont(FONT_FAMILY)
        small.setPixelSize(max(7, int(side * 0.065)))
        small.setWeight(QFont.DemiBold)
        p.setPen(c1)
        p.setFont(small)
        p.drawText(QRectF(0, self.height() / 2 + side * 0.13, self.width(), side * 0.12), Qt.AlignHCenter,
                   "⚡ CHARGING" if self.charging else "BATTERY")


class StatTile(QFrame):
    def __init__(self, title, accent, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.setStyleSheet(f"QFrame#tile {{ background: rgba(255,255,255,16); border: 1px solid rgba(255,255,255,22);"
                           f" border-radius: {px(14)}px; }} QLabel {{ background: transparent; border: none; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(14), px(9), px(14), px(9))
        lay.setSpacing(px(1))
        self.head = QLabel(f"●  {title.upper()}")
        self.head.setFont(ui_font(8, QFont.DemiBold))
        self.head.setStyleSheet(f"color: {accent}; letter-spacing: 1px;")
        self.value = QLabel("--")
        self.value.setFont(ui_font(18, QFont.Bold))
        self.value.setStyleSheet("color: white;")
        self.sub = QLabel("")
        self.sub.setFont(ui_font(8))
        self.sub.setStyleSheet("color: rgba(255,255,255,140);")
        for w in (self.head, self.value, self.sub):
            w.setMinimumWidth(0)
            lay.addWidget(w)

    def set(self, value, sub=""):
        self.value.setText(value)
        self.sub.setText(sub)
        self.sub.setToolTip(sub)


class StatusPill(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(ui_font(9, QFont.Bold))
        self.setAlignment(Qt.AlignCenter)
        self._state = None

    def set_state(self, text, color):
        if (text, color) == self._state:
            return
        self._state = (text, color)
        c = QColor(color)
        self.setText(text)
        self.setStyleSheet(f"color: {color}; background: rgba({c.red()},{c.green()},{c.blue()},38);"
                           f"border: 1px solid rgba({c.red()},{c.green()},{c.blue()},150);"
                           f"border-radius: {px(15)}px; padding: {px(5)}px {px(14)}px; letter-spacing: 1px;")
        self.adjustSize()


class DurabilityChart(QWidget):
    """Battery % over time, with a dashed projection to 0% from the validated estimate."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.points = []
        self.projection = None

    def set_data(self, readings, estimate_s):
        pts = [(r[0], r[1]) for r in readings]
        if len(pts) > 400:
            step = len(pts) / 400
            pts = [pts[int(i * step)] for i in range(400)] + [pts[-1]]
        self.points = pts
        self.projection = estimate_s
        if self.isVisible():
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        l, t, r, b = px(40), px(26), px(12), px(24)
        pw, ph = max(10, W - l - r), max(10, H - t - b)
        p.setPen(QColor(255, 255, 255, 170))
        p.setFont(ui_font(8, QFont.DemiBold))
        p.drawText(QRectF(0, 0, W, px(18)), Qt.AlignLeft | Qt.AlignVCenter, "  BATTERY DURABILITY")
        last_t = self.points[-1][0] if self.points else 0
        span = max(600.0, last_t + (self.projection or 0), last_t * 1.1)
        X = lambda s: l + pw * s / span
        Y = lambda pct: t + ph * (1 - pct / 100)
        p.setFont(ui_font(7))
        for pct in (0, 25, 50, 75, 100):
            p.setPen(QPen(QColor(255, 255, 255, 25), 1))
            p.drawLine(QPointF(l, Y(pct)), QPointF(l + pw, Y(pct)))
            p.setPen(QColor(255, 255, 255, 110))
            p.drawText(QRectF(0, Y(pct) - px(7), l - px(6), px(14)), Qt.AlignRight | Qt.AlignVCenter, f"{pct}%")
        hours = span / 3600
        step_h = 0.25 if hours <= 1.5 else 0.5 if hours <= 3 else 1 if hours <= 8 else 2
        if pw < px(260):
            step_h *= 2
        k = 0.0
        while k * 3600 <= span + 1:
            x = X(k * 3600)
            p.setPen(QColor(255, 255, 255, 110))
            label = f"{int(k)}h" if k == int(k) else f"{int(k * 60)}m" if k < 1 else f"{k:g}h"
            p.drawText(QRectF(x - px(20), H - b + px(4), px(40), px(14)), Qt.AlignCenter, label)
            k += step_h
        if len(self.points) < 2:
            p.setPen(QColor(255, 255, 255, 120))
            p.setFont(ui_font(9))
            p.drawText(QRectF(l, t, pw, ph), Qt.AlignCenter | Qt.TextWordWrap,
                       "The graph starts when the charger is unplugged")
            return
        path = QPainterPath(QPointF(X(self.points[0][0]), Y(self.points[0][1])))
        for s, pct in self.points[1:]:
            path.lineTo(X(s), Y(pct))
        fill = QPainterPath(path)
        fill.lineTo(X(self.points[-1][0]), Y(0))
        fill.lineTo(X(self.points[0][0]), Y(0))
        fill.closeSubpath()
        g = QLinearGradient(0, t, 0, t + ph)
        g.setColorAt(0, QColor(124, 92, 255, 120))
        g.setColorAt(1, QColor(255, 92, 138, 10))
        p.fillPath(fill, g)
        lg = QLinearGradient(l, 0, l + pw, 0)
        lg.setColorAt(0, QColor(MINT)); lg.setColorAt(0.5, QColor(VIOLET)); lg.setColorAt(1, QColor(PINK))
        p.setPen(QPen(QBrush(lg), max(1.5, 2.6 * UI["scale"])))
        p.drawPath(path)
        s_last, pct_last = self.points[-1]
        if self.projection:
            p.setPen(QPen(QColor(255, 181, 71, 200), max(1.2, 1.8 * UI["scale"]), Qt.DashLine))
            p.drawLine(QPointF(X(s_last), Y(pct_last)), QPointF(X(s_last + self.projection), Y(0)))
        p.setBrush(QColor("white"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(X(s_last), Y(pct_last)), px(4), px(4))


class Toast(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignCenter)
        self.setFont(ui_font(11, QFont.DemiBold))
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_message(self, text, color=RED, seconds=20):
        c = QColor(color)
        self.setStyleSheet(f"color: white; background: rgba({c.red()},{c.green()},{c.blue()},225);"
                           f"border-radius: {px(18)}px; padding: {px(14)}px {px(24)}px;")
        self.setText(text)
        par = self.parentWidget()
        w = min(px(760), par.width() - 2 * px(20))
        self.setFixedWidth(w)
        self.setFixedHeight(self.heightForWidth(w) if self.heightForWidth(w) > 0 else self.sizeHint().height())
        self.move((par.width() - w) // 2, px(24))
        self.show()
        self.raise_()
        self.timer.start(seconds * 1000)


class Dashboard(QFrame):
    """Bottom glass card. Positions are calculated by hand so it can switch between three
    arrangements: 'wide' (graph beside the stats), 'stacked' (graph below), 'compact' (no graph)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glass")
        self.setStyleSheet(glass_style())
        self.status = StatusPill(self)
        self.gauge = BatteryGauge(self)
        self.t_elapsed = StatTile("Time on battery", VIOLET, self)
        self.t_rate = StatTile("Drain rate", PINK, self)
        self.t_left = StatTile("Time left", MINT, self)
        self.t_health = StatTile("Battery health", AMBER, self)
        self.t_power = StatTile("Power draw", SKY, self)
        self.t_start = StatTile("Started at", "#C9A8FF", self)
        self.tiles = [self.t_elapsed, self.t_rate, self.t_left, self.t_health, self.t_power, self.t_start]
        self.chart = DurabilityChart(self)
        self.divider = QFrame(self)
        self.divider.setStyleSheet("background: rgba(255,255,255,30); border: none;")
        self.credits = QLabel(
            f'<span style="color:rgba(255,255,255,150)">Made by </span><b style="color:#FFFFFF">{AUTHOR}</b>'
            f'<span style="color:rgba(255,255,255,90)">&nbsp;&nbsp;•&nbsp;&nbsp;</span>'
            f'<a href="{GITHUB_URL}" style="color:{SKY};text-decoration:none">github.com/mariomaxim</a>'
            f'<span style="color:rgba(255,255,255,90)">&nbsp;&nbsp;•&nbsp;&nbsp;</span>'
            f'<a href="mailto:{EMAIL}" style="color:#FF8FB1;text-decoration:none">{EMAIL}</a>', self)
        self.credits.setFont(ui_font(9))
        self.credits.setTextFormat(Qt.RichText)
        self.credits.setOpenExternalLinks(True)
        self.hint = QLabel("H  hide dashboard     Esc  end test", self)
        self.hint.setFont(ui_font(8))
        self.hint.setStyleSheet("color: rgba(255,255,255,110);")
        self.mode = None

    def arrange(self, width, mode):
        """Lay everything out for the given width and mode. Returns the resulting height."""
        self.mode = mode
        pad, gap = px(22), px(10)
        gauge = px(150) if mode == "compact" else px(190)
        tile_h = max(t.sizeHint().height() for t in self.tiles)
        y0 = pad
        self.status.adjustSize()
        status_h = self.status.sizeHint().height()

        if mode == "wide":
            tile_w = px(172)
            grid_x = pad + gauge + px(20)
            grid_w = 3 * tile_w + 2 * gap
            chart_x = grid_x + grid_w + px(20)
            chart_w = width - pad - chart_x
            grid_h = status_h + gap + 2 * tile_h + gap
            row_h = max(gauge, grid_h)
            self.gauge.setGeometry(pad, y0 + (row_h - gauge) // 2, gauge, gauge)
            self.status.move(grid_x, y0)
            for i, t in enumerate(self.tiles):
                t.setGeometry(grid_x + (i % 3) * (tile_w + gap), y0 + status_h + gap + (i // 3) * (tile_h + gap),
                              tile_w, tile_h)
            self.chart.setGeometry(chart_x, y0, chart_w, row_h)
            self.chart.show()
            y = y0 + row_h + px(12)
        else:
            grid_x = pad + gauge + px(16)
            grid_w = width - pad - grid_x
            tile_w = (grid_w - 2 * gap) // 3
            grid_h = status_h + gap + 2 * tile_h + gap
            row_h = max(gauge, grid_h)
            self.gauge.setGeometry(pad, y0 + (row_h - gauge) // 2, gauge, gauge)
            self.status.move(grid_x, y0)
            for i, t in enumerate(self.tiles):
                t.setGeometry(grid_x + (i % 3) * (tile_w + gap), y0 + status_h + gap + (i // 3) * (tile_h + gap),
                              tile_w, tile_h)
            y = y0 + row_h + px(12)
            if mode == "stacked":
                ch = px(170)
                self.chart.setGeometry(pad, y, width - 2 * pad, ch)
                self.chart.show()
                y += ch + px(10)
            else:
                self.chart.hide()

        self.divider.setGeometry(pad, y, width - 2 * pad, 1)
        y += px(10)
        self.credits.adjustSize()
        self.hint.adjustSize()
        self.credits.move(pad, y)
        fits = self.credits.width() + self.hint.width() + px(30) <= width - 2 * pad
        self.hint.setVisible(fits)
        self.hint.move(width - pad - self.hint.width(), y + (self.credits.height() - self.hint.height()) // 2)
        if self.credits.width() > width - 2 * pad:            # very narrow: shorter credits
            self.credits.setText(f'<span style="color:rgba(255,255,255,150)">Made by </span>'
                                 f'<b style="color:#FFFFFF">{AUTHOR}</b>')
            self.credits.adjustSize()
        height = y + self.credits.height() + px(12)
        self.setFixedSize(width, height)
        return height

    def needed_width_wide(self):
        return px(22) * 2 + px(190) + px(20) + 3 * px(172) + 2 * px(10) + px(20) + px(320)


class Header(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glass")
        self.setStyleSheet(glass_style())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(22), px(10), px(26), px(12))
        lay.setSpacing(0)
        lay.addWidget(GradientTitle(APP_NAME, 19))
        self.sub = QLabel(f"Light test  ·  100% brightness  ·  60 fps  ·  v{APP_VERSION}")
        self.sub.setFont(ui_font(9))
        self.sub.setStyleSheet("color: rgba(255,255,255,150);")
        lay.addWidget(self.sub)


# ----------------------------------------------------------------------------------------
# dialogs
# ----------------------------------------------------------------------------------------

class Worker(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            self.done.emit(self.fn())
        except frappe.FrappeError as e:
            self.failed.emit(str(e))
        except Exception as e:
            log_error(traceback.format_exc())
            self.failed.emit(f"{type(e).__name__}: {e}")


class BaseDialog(QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowIcon(QIcon(resource_path("icon.ico")))
        self.setStyleSheet(dialog_style())
        screen = QApplication.primaryScreen().availableGeometry()
        self.setMinimumWidth(min(px(560), screen.width() - 40))
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(24), px(28), px(22))
        self.lay.setSpacing(px(12))
        self.lay.addWidget(GradientTitle(title, 17))

    def muted(self, text):
        lbl = QLabel(text)
        lbl.setObjectName("muted")
        lbl.setWordWrap(True)
        return lbl

    def buttons(self, *btns):
        row = QHBoxLayout()
        row.addStretch()
        for b in btns:
            row.addWidget(b)
        self.lay.addSpacing(px(6))
        self.lay.addLayout(row)


class ChoiceDialog(BaseDialog):
    """mode: 'empty' (Windows stopped the test because the battery ran out — Retest or
    Submit), 'resume' (the app closed early but the battery hasn't been recharged since —
    Resume or Retest), 'stale' (closed early and already recharged — Retest only)."""

    TITLES = {"empty": "Previous test finished", "resume": "Resume the last test?",
              "stale": "Previous test was interrupted"}
    NOTES = {"empty": "Submit sends the Excel report (with battery health) and the motherboard serial "
                      "number to your Frappe site. Retest discards this result and starts a new test.",
             "resume": "Resume keeps logging onto the same test, right where it left off. Retest "
                       "discards this result and starts a new test instead.",
             "stale": "The battery was charged since this test closed, so it can no longer be resumed "
                      "or submitted. Retest starts a new one."}

    def __init__(self, rec, mode="empty"):
        super().__init__(self.TITLES.get(mode, "Previous test"))
        self.choice = "close"
        started = (rec.get("started_at") or "").replace("T", " ")
        h = rec.get("health_start") or {}
        lines = [
            f"<b>Result:</b> {rec.get('status')}",
            f"<b>Started:</b> {started}",
            f"<b>Time on battery:</b> {sess.fmt_hm(rec.get('elapsed'))}",
            f"<b>Battery:</b> {rec.get('start_percent')}% → {rec.get('last_percent')}%",
            f"<b>Battery health:</b> {h.get('health_pct', 'n/a')}{'%' if h else ''}",
            f"<b>Sudden-drop warnings:</b> {len(rec.get('warnings') or [])}",
        ]
        info = QLabel("<br>".join(lines))
        info.setTextFormat(Qt.RichText)
        self.lay.addWidget(info)
        self.lay.addWidget(self.muted(self.NOTES.get(mode, "")))

        close = QPushButton("Close")
        close.clicked.connect(lambda: self._pick("close"))
        retest = QPushButton("↻  Retest")
        retest.clicked.connect(lambda: self._pick("retest"))

        if mode == "resume":
            resume_btn = QPushButton("▶  Resume test")
            resume_btn.setObjectName("primary")
            resume_btn.clicked.connect(lambda: self._pick("resume"))
            self.buttons(close, retest, resume_btn)
            resume_btn.setDefault(True)
        elif mode == "empty":
            submit = QPushButton("⬆  Submit")
            submit.setObjectName("primary")
            submit.clicked.connect(lambda: self._pick("submit"))
            self.buttons(close, retest, submit)
            submit.setDefault(True)
        else:
            retest.setObjectName("primary")
            self.buttons(close, retest)
            retest.setDefault(True)

    def _pick(self, c):
        self.choice = c
        self.accept()


class SettingsDialog(BaseDialog):
    def __init__(self, parent=None):
        super().__init__("Frappe connection", parent)
        self.s = frappe.load_settings()
        form = QFormLayout()
        form.setSpacing(px(10))
        self.f = {}
        for key, label, placeholder in (
                ("url", "Site address", "https://your-site.frappe.cloud"),
                ("api_key", "API key", ""), ("api_secret", "API secret", ""),
                ("doctype", "DocType", "Battery Test"),
                ("serial_field", "Serial number field", "motherboard_serial"),
                ("file_field", "Attach field (optional)", "test_report")):
            e = QLineEdit(self.s.get(key, ""))
            e.setPlaceholderText(placeholder)
            if key == "api_secret":
                e.setEchoMode(QLineEdit.Password)
            self.f[key] = e
            form.addRow(QLabel(label), e)
        self.lay.addLayout(form)
        self.lay.addWidget(self.muted("API key and secret come from Frappe: User → Settings → API Access → "
                                      "Generate Keys. The secret is stored encrypted for this Windows user."))
        self.result_lbl = QLabel("")
        self.result_lbl.setWordWrap(True)
        self.lay.addWidget(self.result_lbl)
        test = QPushButton("Test connection")
        save = QPushButton("Save")
        save.setObjectName("primary")
        cancel = QPushButton("Cancel")
        test.clicked.connect(self.test)
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        self.buttons(test, cancel, save)

    def values(self):
        return {k: e.text().strip() for k, e in self.f.items()}

    def test(self):
        v = self.values()
        self.result_lbl.setStyleSheet(f"color: {AMBER};")
        self.result_lbl.setText("Connecting…")
        self.w = Worker(lambda: frappe.FrappeClient(v["url"], v["api_key"], v["api_secret"]).whoami())
        self.w.done.connect(lambda u: (self.result_lbl.setStyleSheet(f"color: {MINT};"),
                                       self.result_lbl.setText(f"✓ Connected as {u}")))
        self.w.failed.connect(lambda m: (self.result_lbl.setStyleSheet(f"color: {PINK};"),
                                         self.result_lbl.setText(f"✕ {m}")))
        self.w.start()

    def save(self):
        v = self.values()
        if not all(v[k] for k in ("url", "api_key", "api_secret", "doctype", "serial_field")):
            self.result_lbl.setStyleSheet(f"color: {PINK};")
            self.result_lbl.setText("Site address, API key, API secret, DocType and serial field are required.")
            return
        try:
            frappe.save_settings(v)
        except Exception as e:
            self.result_lbl.setText(f"Could not save: {e}")
            return
        self.accept()


class SubmitDialog(BaseDialog):
    def __init__(self, rec, device):
        super().__init__("Submit test result")
        self.rec, self.device = rec, device
        self.ok = False
        serial = device.get("motherboard_serial") or (rec.get("device") or {}).get("motherboard_serial") or ""
        self.serial = QLineEdit(serial)
        self.serial.setPlaceholderText("Motherboard serial number")
        form = QFormLayout()
        form.setSpacing(px(10))
        form.addRow(QLabel("Motherboard serial"), self.serial)
        self.site = QLabel("")
        self.site.setTextFormat(Qt.RichText)
        self.site.setWordWrap(True)
        form.addRow(QLabel("Send to"), self.site)
        self.lay.addLayout(form)
        if not serial:
            self.lay.addWidget(self.muted("This motherboard doesn't report a serial number. Type it in "
                                          "(it's usually on a sticker under the laptop)."))
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.RichText)
        self.lay.addWidget(self.status)
        self.settings_btn = QPushButton("Settings…")
        self.open_btn = QPushButton("Open report")
        self.back_btn = QPushButton("Back")
        self.send_btn = QPushButton("⬆  Submit")
        self.send_btn.setObjectName("primary")
        self.settings_btn.clicked.connect(self.edit_settings)
        self.open_btn.clicked.connect(self.open_report)
        self.back_btn.clicked.connect(self.reject)
        self.send_btn.clicked.connect(self.submit)
        self.buttons(self.settings_btn, self.open_btn, self.back_btn, self.send_btn)
        self.refresh_site()

    def refresh_site(self):
        s = frappe.load_settings()
        self.site.setText(f"{s['url']}  ·  {s['doctype']}" if frappe.is_configured(s) else
                          f"<span style='color:{AMBER}'>Not set up yet — click Settings…</span>")

    def edit_settings(self):
        SettingsDialog(self).exec_()
        self.refresh_site()

    def build(self, health_now=None):
        return report.build_report(self.rec, report.report_path_for(self.rec), health_now=health_now)

    def open_report(self):
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.build(winsys.battery_health())))
        except Exception as e:
            self.status.setText(f"<span style='color:{PINK}'>Could not create the report: {e}</span>")

    def submit(self):
        s = frappe.load_settings()
        if not frappe.is_configured(s):
            self.edit_settings()
            s = frappe.load_settings()
            if not frappe.is_configured(s):
                return
        serial = self.serial.text().strip()
        if not serial:
            self.status.setText(f"<span style='color:{PINK}'>Please enter the motherboard serial number.</span>")
            return
        self.rec.setdefault("device", {})["motherboard_serial"] = serial
        for b in (self.send_btn, self.back_btn, self.settings_btn, self.open_btn):
            b.setEnabled(False)
        self.status.setText(f"<span style='color:{AMBER}'>Creating the Excel report and sending…</span>")
        health_now = winsys.battery_health()      # WMI/COM: read on the UI thread

        def job():
            path = self.build(health_now)
            client = frappe.FrappeClient(s["url"], s["api_key"], s["api_secret"])
            name, _url = client.submit(s["doctype"], s["serial_field"], s.get("file_field"), serial, path)
            return name, path

        self.w = Worker(job)
        self.w.done.connect(self.on_done)
        self.w.failed.connect(self.on_failed)
        self.w.start()

    def on_done(self, result):
        name, path = result
        sess.mark(self.rec, submitted=True, submitted_as=name,
                  submitted_at=datetime.now().isoformat(timespec="seconds"), report_path=path)
        self.ok = True
        self.status.setText(f"<span style='color:{MINT}'>✓ Submitted as <b>{name}</b>.</span>")
        self.send_btn.setText("Done")
        self.send_btn.setEnabled(True)
        self.send_btn.clicked.disconnect()
        self.send_btn.clicked.connect(self.accept)

    def on_failed(self, msg):
        self.status.setText(f"<span style='color:{PINK}'>✕ {msg}</span>")
        for b in (self.send_btn, self.back_btn, self.settings_btn, self.open_btn):
            b.setEnabled(True)


class AfterSubmitDialog(BaseDialog):
    def __init__(self):
        super().__init__("Result submitted")
        self.choice = "close"
        self.lay.addWidget(self.muted("Start a new test now? It begins as soon as the charger is unplugged."))
        new = QPushButton("Start new test")
        new.setObjectName("primary")
        close = QPushButton("Close")
        new.clicked.connect(lambda: (setattr(self, "choice", "new"), self.accept()))
        close.clicked.connect(self.accept)
        self.buttons(close, new)


# ----------------------------------------------------------------------------------------
# test window
# ----------------------------------------------------------------------------------------

class BatteryTestWindow(QWidget):
    def __init__(self, power, device, health, session=None):
        super().__init__()
        self.power, self.device = power, device
        self.session = session or sess.TestSession(device, health, TEST_PROFILE)
        self.health = self.session.health_start or health   # keep the resumed test's own starting health
        self._closing_confirmed = False
        self.bstatus = None

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("icon.ico")))
        self.setStyleSheet("background: #0B0918;")

        self.video = VideoBackground(resource_path(VIDEO_FILE), self)
        self.header = Header(self.video)
        self.dashboard = Dashboard(self.video)
        self.toast = Toast(self.video)
        _error_sink.append(lambda m: self.toast.show_message(m, AMBER, 10))

        self.exit_btn = QPushButton("✕   End test", self.video)
        self.exit_btn.setCursor(Qt.PointingHandCursor)
        self.exit_btn.setFocusPolicy(Qt.NoFocus)
        self.exit_btn.setFont(ui_font(11, QFont.Bold))
        self.exit_btn.setFixedSize(px(150), px(46))
        self.exit_btn.setStyleSheet(f"""
            QPushButton {{ color: white; border: none; border-radius: {px(23)}px;
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {PINK}, stop:1 {VIOLET}); }}
            QPushButton:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #FF7AA0, stop:1 #957BFF); }}""")
        self.exit_btn.clicked.connect(self.close)
        self.show_health(self.health)

        self.timers = []
        for interval, fn in ((1000, self.tick), (5000, self.read_battery_status),
                             (600000, self.refresh_excel), (600000, self.retry_health),
                             (BRIGHTNESS_REFRESH_SEC * 1000, lambda: winsys.set_brightness(100))):
            t = QTimer(self)
            t.timeout.connect(fn)
            t.start(interval)
            self.timers.append(t)

        self.cursor_timer = QTimer(self)
        self.cursor_timer.setSingleShot(True)
        self.cursor_timer.timeout.connect(lambda: QApplication.setOverrideCursor(Qt.BlankCursor))
        QApplication.instance().installEventFilter(self)
        self.cursor_timer.start(3000)
        if not self.video.ok:
            self.dashboard.hint.setText("Video not found — showing a gradient instead")
        self.read_battery_status()
        self.tick()

    def show_health(self, h):
        self.dashboard.t_health.set(
            f"{h['health_pct']:.0f}%" if h else "N/A",
            (f"{h['full_mwh'] / 1000:.1f} of {h['design_mwh'] / 1000:.1f} Wh"
             + (f" · {h['cycle_count']} cycles" if h.get("cycle_count") else "")) if h else "not reported")

    # -- layout: adapts to any resolution -------------------------------------------------
    def resizeEvent(self, event):
        w, h = self.width(), self.height()
        m = max(px(16), int(min(w, h) * 0.022))
        self.video.setGeometry(0, 0, w, h)

        dw = min(w - 2 * m, px(1320))
        header_room = w - 2 * m - self.exit_btn.width() - px(16)
        self.header.adjustSize()
        self.header.setVisible(self.header.width() <= header_room)   # hide on very narrow screens
        self.header.move(m, m)
        self.exit_btn.move(w - self.exit_btn.width() - m, m)
        top_used = m + max(self.exit_btn.height(), self.header.height() if self.header.isVisible() else 0) + px(12)
        free_h = h - top_used - m

        if dw >= self.dashboard.needed_width_wide():
            mode = "wide"
        else:
            mode = "stacked"
        dh = self.dashboard.arrange(dw, mode)
        if dh > free_h and mode != "compact":            # not enough height: drop the graph
            dh = self.dashboard.arrange(dw, "compact")
        self.dashboard.move((w - dw) // 2, h - dh - m)
        if self.toast.isVisible():
            self.toast.move((w - self.toast.width()) // 2, px(24))
        super().resizeEvent(event)

    # -- data ---------------------------------------------------------------------------
    def read_battery_status(self):
        self.bstatus = winsys.battery_status()

    def refresh_excel(self):
        """Keep an up-to-date .xlsx next to the CSV, so a report exists even if the battery dies."""
        if self.session.started_at is None:
            return
        if getattr(self, "_xl_worker", None) is not None and self._xl_worker.isRunning():
            return
        rec = self.session.record()
        self._xl_worker = Worker(lambda: report.build_report(rec, report.report_path_for(rec)))
        self._xl_worker.failed.connect(lambda msg: log_error("Excel refresh failed: " + msg))
        self._xl_worker.start()

    def retry_health(self):
        if self.session.health_start:
            return
        h = winsys.battery_health()
        if h:
            self.health = self.session.health_start = h
            self.show_health(h)
            self.session.save()

    def tick(self):
        battery = psutil.sensors_battery()
        d = self.dashboard
        if battery is None:
            d.gauge.set_value(None, False)
            d.status.set_state("NO BATTERY DETECTED", "#A9A3C7")
            return
        percent = round(battery.percent)
        plugged = bool(battery.power_plugged)
        secsleft = battery.secsleft if isinstance(battery.secsleft, int) and battery.secsleft > 0 else None
        warn = self.session.update(percent, plugged, secsleft, self.bstatus)
        if warn:
            self.toast.show_message(f"⚠  Sudden battery drop: {warn['from']}% → {warn['to']}% "
                                    f"in {warn['seconds']} seconds. The battery may be faulty.", RED, 25)
        s = self.session
        d.gauge.set_value(percent, plugged)
        if s.running:
            d.status.set_state("●  TEST RUNNING  ·  ON BATTERY", MINT)
        elif s.started_at is None:
            d.status.set_state("⚡  CHARGER CONNECTED  ·  UNPLUG TO START", AMBER)
        else:
            d.status.set_state("⏸  PAUSED  ·  UNPLUG CHARGER TO CONTINUE", AMBER)

        d.t_elapsed.set(sess.fmt_duration(s.elapsed),
                        f"since {s.started_at:%H:%M}" if s.started_at else "starts when unplugged")
        rate = s.drain_rate()
        d.t_rate.set(f"{rate:.1f}% / h" if rate else "--",
                     f"{s.start_percent - percent:.0f}% used" if rate else ("measuring…" if s.running else ""))
        e = s.estimate
        if s.running and e and e.get("seconds"):
            d.t_left.set(sess.fmt_hm(e["seconds"]),
                         f"{sess.fmt_hm(e['low'])}–{sess.fmt_hm(e['high'])} · {e['confidence']}")
        elif s.running:
            d.t_left.set("--", "measuring… " + (e or {}).get("note", "needs ~5 min"))
        else:
            d.t_left.set("--", "")
        watts = (self.bstatus or {}).get("discharge_w")
        rates = [r[3] for r in s.readings if r[3]]
        d.t_power.set(f"{watts:.1f} W" if watts and not plugged else "--",
                      f"avg {sum(rates) / len(rates):.1f} W" if rates else "reported by battery")
        if s.start_percent is not None:
            d.t_start.set(f"{s.start_percent:.0f}%", f"{s.started_at:%d %b, %H:%M}")
        else:
            d.t_start.set("--", "")
        d.chart.set_data(s.readings, e.get("seconds") if s.running and e else None)

    # -- input --------------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseMove:
            while QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
            self.cursor_timer.start(3000)
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
        elif event.key() == Qt.Key_H:
            v = not self.dashboard.isVisible()
            self.dashboard.setVisible(v)
            self.header.setVisible(v)
        else:
            super().keyPressEvent(event)

    # -- closing ------------------------------------------------------------------------
    def confirm_exit(self):
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        box = QMessageBox(self)
        box.setWindowTitle("End test?")
        box.setText("<b>End the battery test?</b>")
        box.setInformativeText("Your power plan, turbo boost and brightness will be restored.\n"
                               "Next time you open the app, you can resume this test (if the battery "
                               "hasn't been charged since) or retest.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        box.button(QMessageBox.Yes).setText("End test")
        box.button(QMessageBox.No).setText("Keep running")
        box.setStyleSheet(dialog_style())
        return box.exec_() == QMessageBox.Yes

    def shutdown(self):
        for t in self.timers:
            t.stop()
        try:
            if self.session.started_at is not None:
                self.session.save("finished (ended by user)")
                rec = self.session.record()
                report.build_report(rec, report.report_path_for(rec), health_now=winsys.battery_health())
        except Exception:
            log_error(traceback.format_exc())
        self.video.release()
        self.power.restore()

    def force_close(self):
        self._closing_confirmed = True
        self.shutdown()

    def closeEvent(self, event):
        if not self._closing_confirmed and not self.confirm_exit():
            event.ignore()
            return
        if not self._closing_confirmed:
            self._closing_confirmed = True
            self.shutdown()
        _error_sink.clear()
        event.accept()


# ----------------------------------------------------------------------------------------
# app start
# ----------------------------------------------------------------------------------------

def main():
    install_crash_guards()
    if "--restore" in sys.argv:
        winsys.PowerManager.restore_from_disk()
        return 0

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    try:   # exact 125% / 150% / 175% Windows scaling instead of rounding to 100% or 200%
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource_path("icon.ico")))
    app.setQuitOnLastWindowClosed(False)
    geo = app.primaryScreen().geometry()
    set_ui_scale(geo.width(), geo.height())

    lock = QLockFile(os.path.join(QDir.tempPath(), "BatteryDurabilityTester.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_NAME, "The battery test is already running.")
        return 0

    if winsys.PowerManager.pending_restore():          # battery died last time: restore now
        winsys.PowerManager.restore_from_disk()

    device = winsys.device_info()
    pending = sess.load_pending()
    resumed_session = None
    while pending:
        batt = psutil.sensors_battery()
        current_pct = round(batt.percent) if batt else None
        if pending.get("status") == "finished (battery empty)":
            mode = "empty"
        elif sess.resumable(pending, current_pct):
            mode = "resume"
        else:
            mode = "stale"
        if mode != "resume":           # resuming just continues the same CSV — no report file yet
            try:
                report.build_report(pending, report.report_path_for(pending), health_now=winsys.battery_health())
            except Exception:
                log_error(traceback.format_exc())
        dlg = ChoiceDialog(pending, mode)
        dlg.exec_()
        if dlg.choice == "submit":
            sd = SubmitDialog(pending, device)
            sd.exec_()
            if sd.ok:
                after = AfterSubmitDialog()
                after.exec_()
                if after.choice != "new":
                    return 0
                pending = None
        elif dlg.choice == "resume":
            resumed_session = sess.TestSession.resume(pending)
            pending = None
        elif dlg.choice == "retest":
            sess.mark(pending, status="discarded")
            pending = None
        else:
            return 0

    health = winsys.battery_health()
    power = winsys.PowerManager()
    power.apply()
    window = BatteryTestWindow(power, device, health, session=resumed_session)
    app.commitDataRequest.connect(lambda _m: window.force_close())
    app.aboutToQuit.connect(power.restore)
    app.setQuitOnLastWindowClosed(True)
    window.showFullScreen()
    try:
        return app.exec_()
    finally:
        power.restore()


if __name__ == "__main__":
    sys.exit(main())
