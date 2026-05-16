"""Honda CBR1000RR-R 風 アナログメーター画面 (Dashboard2)
  通常モード: タコメーター + 左ステータス + 右SPEED/TPMS
  アクセラモード: ボタン2秒長押しで発動。レーシング演出 (赤背景 + シフトライト + 巨大RPM/Speed)
"""
import math
from PyQt5.QtCore import (
    Qt, QRectF, QPointF, QTimer,
    pyqtProperty, QEasingCurve
)
from PyQt5.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QPainterPath,
    QLinearGradient, QRadialGradient
)
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QWidget

from src.models.models import DashMachineInfo


# ── フォントヘルパー ─────────────────────────────────
# QFont(family, pointSize) はDPI依存。setPixelSize() はDPI非依存で
# 800x480 のラズパイ画面でも Windows でも同じ比率で描画される。
def _font(family: str, pixel_size: int, bold: bool = False) -> QFont:
    f = QFont(family)
    f.setPixelSize(max(4, int(pixel_size)))
    if bold:
        f.setWeight(QFont.Bold)
    return f


# ── RPM設定 ──────────────────────────────────────
RPM_MAX     = 16000
RPM_REDLINE = 14500
TICK_STEP   = 1000
MINOR_STEP  = 250
ARC_START_DEG = 225.0
ARC_SPAN_DEG  = 270.0

# ── TPMS 目標空気圧 ─────────────────────────────
TPMS_TARGET_KPA = 150
TPMS_OK_TOL     = 20
TPMS_WARN_TOL   = 40

# ── 水温・電圧の正常範囲 ──────────────────────────
WATER_TEMP_OK_MIN = 70
WATER_TEMP_OK_MAX = 95
VOLTAGE_OK_MIN    = 12.0
VOLTAGE_OK_MAX    = 14.8

# ── アクセラモード設定 ───────────────────────────
ACCEL_HOLD_MS         = 2000
ACCEL_TRANSITION_MS   = 600
SHIFT_LIGHT_LEVELS    = [
    (8000,  QColor(0, 220, 80)),
    (10000, QColor(0, 220, 80)),
    (12000, QColor(255, 200, 0)),
    (13500, QColor(255, 140, 0)),
    (14500, QColor(255, 30, 30)),
    (15500, QColor(255, 30, 30)),
]


def _ratio(rpm):
    return max(0.0, min(1.0, rpm / RPM_MAX))


def _angle(ratio):
    return ARC_START_DEG - ratio * ARC_SPAN_DEG


def _polar(cx, cy, r, deg):
    a = math.radians(deg)
    return QPointF(cx + r * math.cos(a), cy - r * math.sin(a))


def _tpms_colors(pressure):
    if pressure is None or pressure <= 0:
        return (QColor(245, 245, 245), QColor(170, 170, 170), QColor(215, 215, 215))
    diff = abs(pressure - TPMS_TARGET_KPA)
    if diff <= TPMS_OK_TOL:
        return (QColor(220, 245, 225), QColor(15, 110, 35), QColor(60, 170, 80))
    elif diff <= TPMS_WARN_TOL:
        return (QColor(255, 245, 215), QColor(140, 95, 0), QColor(220, 170, 30))
    else:
        return (QColor(255, 225, 225), QColor(160, 30, 30), QColor(220, 60, 60))


def _extract_pressure(tpms, position):
    if not tpms or not isinstance(tpms, dict):
        return None
    val = tpms.get(position)
    if val is None:
        return None
    if isinstance(val, dict):
        # 小文字・大文字どちらのキーも対応
        for key in ('pressure_kpa', 'pressure_kPa', 'pressure', 'kPa', 'value'):
            if key in val:
                try: return float(val[key])
                except (ValueError, TypeError): pass
        return None
    try: return float(val)
    except (ValueError, TypeError): return None


def _try_get(obj, *attrs, default=None):
    for a in attrs:
        if hasattr(obj, a):
            v = getattr(obj, a)
            if v is not None: return v
    return default


class Dashboard2Widget(QWidget):
    requestReturnToDashboard = pyqtSignal()

    def __init__(self, listener=None, parent=None):
        super().__init__(parent)
        self._rpm = 0
        self._gear = "N"
        self._speed = 0
        self._tpms = {}
        self._lsd_locked = False
        self._auto_shift = False
        self._water_temp = None
        self._voltage = None
        self.setStyleSheet("background-color: #ffffff;")

        self._accel_mode = False
        self._accel_progress = 0.0
        self._accel_transition = 0.0
        self._button_held = False

        self._hold_timer = QTimer(self)
        self._hold_timer.setInterval(16)
        self._hold_timer.timeout.connect(self._on_hold_tick)
        self._hold_elapsed = 0

        self._trans_timer = QTimer(self)
        self._trans_timer.setInterval(16)
        self._trans_timer.timeout.connect(self._on_trans_tick)
        self._trans_target = 0.0
        self._trans_step_per_tick = 16.0 / ACCEL_TRANSITION_MS

        self._flicker_phase = 0.0
        self._flicker_timer = QTimer(self)
        self._flicker_timer.setInterval(40)
        self._flicker_timer.timeout.connect(self._on_flicker_tick)
        self._flicker_timer.start()

    # ─────────── データ更新 ───────────
    def updateDashboard(self, info: DashMachineInfo, fuel=0.0, tpms=None):
        rpm_val = info.rpm.real if hasattr(info.rpm, 'real') else int(info.rpm)
        self._rpm = rpm_val

        if hasattr(info, 'gearVoltage') and hasattr(info.gearVoltage, 'gearType'):
            try:
                idx = int(info.gearVoltage.gearType)
                self._gear = {0: "N", 1: "1", 2: "2", 3: "3",
                              4: "4", 5: "5", 6: "6"}.get(idx, "N")
            except (ValueError, TypeError): pass

        if hasattr(info, 'speed'):
            try: self._speed = int(info.speed)
            except (ValueError, TypeError): pass

        lsd_val = _try_get(info, 'lsd_locked', 'lsdLocked', 'is_lsd_locked')
        if lsd_val is not None:
            self._lsd_locked = bool(lsd_val)
        else:
            level = _try_get(info, 'lsd_level', 'lsdLevel', 'current_lsd_level')
            if level is not None:
                try: self._lsd_locked = int(level) >= 2
                except (ValueError, TypeError): pass

        as_val = _try_get(info, 'auto_shift', 'autoShift',
                          'auto_shifter', 'autoShifter', 'as_mode')
        if as_val is not None: self._auto_shift = bool(as_val)

        wt = _try_get(info, 'water_temp', 'waterTemp',
                      'water_temperature', 'coolant_temp', 'engine_temp')
        if wt is not None:
            try: self._water_temp = float(wt)
            except (ValueError, TypeError): pass

        v = _try_get(info, 'voltage', 'battery_voltage', 'batteryVoltage')
        if v is None and hasattr(info, 'gearVoltage'):
            v = _try_get(info.gearVoltage, 'voltage', 'value')
        if v is not None:
            try: self._voltage = float(v)
            except (ValueError, TypeError): pass

        self._tpms = tpms or {}
        self.update()

    # ─────────── 入力 ───────────
    def enter_accel_mode(self):
        self._accel_mode = True
        self._accel_transition = 0.0
        self._trans_target = 1.0
        self._trans_timer.start()

    def on_button_press(self):
        if not self._accel_mode:
            return
        self._button_held = True
        self._hold_elapsed = 0
        self._accel_progress = 0.0
        self._hold_timer.start()

    def on_button_release(self):
        self._button_held = False
        self._hold_timer.stop()
        self._accel_progress = 0.0
        self.update()

    def handle_input(self, input_type):
        if self._accel_mode and input_type in ("CW", "CCW", "ENTER"):
            return True
        return False

    def _on_hold_tick(self):
        self._hold_elapsed += 16
        self._accel_progress = min(1.0, self._hold_elapsed / ACCEL_HOLD_MS)
        if self._accel_progress >= 1.0:
            self._hold_timer.stop()
            self._trigger_exit_accel()
        self.update()

    def _trigger_exit_accel(self):
        self._accel_mode = False
        self._button_held = False
        self._accel_progress = 0.0
        self._trans_target = 0.0
        self._trans_timer.start()
        self.requestReturnToDashboard.emit()

    def _on_trans_tick(self):
        if self._accel_transition < self._trans_target:
            self._accel_transition = min(1.0, self._accel_transition + self._trans_step_per_tick)
        elif self._accel_transition > self._trans_target:
            self._accel_transition = max(0.0, self._accel_transition - self._trans_step_per_tick)
        else:
            self._trans_timer.stop()
        self.update()

    def _on_flicker_tick(self):
        self._flicker_phase = (self._flicker_phase + 0.15) % (2 * math.pi)
        if self._accel_mode or self._accel_transition > 0:
            self.update()

    # ─────────── 描画 ───────────
    def paintEvent(self, event):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.HighQualityAntialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        t = self._accel_transition

        if t < 0.999:
            self._paint_normal(p, w, h, alpha=1.0 - t)

        if t > 0.001:
            self._paint_accel(p, w, h, alpha=t)

        if self._button_held and self._accel_progress < 1.0 and self._accel_progress > 0:
            self._paint_charge_indicator(p, w, h)

        p.end()

    # ───────────────────────────────────
    # 通常モード描画
    # ───────────────────────────────────
    def _paint_normal(self, p, w, h, alpha=1.0):
        bg = QColor(255, 255, 255)
        bg.setAlphaF(alpha)
        p.fillRect(self.rect(), bg)

        cx = w * 0.50
        cy = h * 0.55
        # タコメーター半径: 右パネルのスペースを確保するため幅方向の係数を0.24に
        R  = min(h * 0.42, w * 0.24)
        gear_r = R * 0.36

        a8 = int(255 * alpha)

        # レッドゾーン
        red_wedge = QPainterPath()
        ratio_red = RPM_REDLINE / RPM_MAX
        n_pts = 40
        outer_r = R - 2
        inner_r = R - 32
        first = True
        for i in range(n_pts + 1):
            r = ratio_red + (1.0 - ratio_red) * (i / n_pts)
            pt = _polar(cx, cy, outer_r, _angle(r))
            if first: red_wedge.moveTo(pt); first = False
            else: red_wedge.lineTo(pt)
        for i in range(n_pts, -1, -1):
            r = ratio_red + (1.0 - ratio_red) * (i / n_pts)
            red_wedge.lineTo(_polar(cx, cy, inner_r, _angle(r)))
        red_wedge.closeSubpath()
        p.setPen(Qt.NoPen)
        c = QColor(253, 235, 235); c.setAlpha(a8)
        p.setBrush(c)
        p.drawPath(red_wedge)

        # 外周トラック
        track_rect = QRectF(cx - R, cy - R, 2 * R, 2 * R)
        c = QColor(195, 195, 195); c.setAlpha(a8)
        p.setPen(QPen(c, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(track_rect, int(ARC_START_DEG * 16), int(-ARC_SPAN_DEG * 16))

        # マイナー目盛り
        for tick in range(0, RPM_MAX + 1, MINOR_STEP):
            if tick % TICK_STEP == 0: continue
            ang = _angle(_ratio(tick))
            p1 = _polar(cx, cy, R - 2, ang)
            p2 = _polar(cx, cy, R - 10, ang)
            col = QColor(190, 30, 30) if tick >= RPM_REDLINE else QColor(110, 110, 110)
            col.setAlpha(a8)
            p.setPen(QPen(col, 1.0))
            p.drawLine(p1, p2)

        # メジャー目盛り
        for tick in range(0, RPM_MAX + 1, TICK_STEP):
            ang = _angle(_ratio(tick))
            p1 = _polar(cx, cy, R - 2, ang)
            p2 = _polar(cx, cy, R - 18, ang)
            col = QColor(200, 30, 30) if tick >= RPM_REDLINE else QColor(40, 40, 40)
            col.setAlpha(a8)
            p.setPen(QPen(col, 2.5))
            p.drawLine(p1, p2)

        # 数字ラベル
        label_r = R - 38
        lbl_px = max(10, int(R * 0.13))
        p.setFont(_font("Arial", lbl_px, True))
        lbl_box = int(lbl_px * 3.5)
        for label_rpm in range(0, RPM_MAX + 1, 2000):
            ang = _angle(_ratio(label_rpm))
            pt = _polar(cx, cy, label_r, ang)
            col = QColor(200, 30, 30) if label_rpm >= RPM_REDLINE else QColor(30, 30, 30)
            col.setAlpha(a8)
            p.setPen(col)
            p.drawText(QRectF(pt.x() - lbl_box / 2, pt.y() - lbl_px * 1.4,
                              lbl_box, lbl_px * 2.8),
                       Qt.AlignCenter, str(label_rpm // 1000))

        # ×1000 r/min と «SETTING
        info_px = max(7, int(R * 0.08))
        p.setFont(_font("Arial", info_px))
        c = QColor(110, 110, 110); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(cx - R * 0.5, cy - R * 0.55, R, info_px * 1.8),
                   Qt.AlignCenter, "×1000 r/min")
        p.setFont(_font("Arial", max(6, int(R * 0.07))))
        c = QColor(140, 140, 140); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(cx - R * 0.5, cy - R * 0.40, R, info_px * 1.6),
                   Qt.AlignCenter, "«SETTING")

        # 中央の白円とギア
        c = QColor(220, 220, 220); c.setAlpha(a8)
        p.setPen(QPen(c, 1.5))
        c = QColor(255, 255, 255); c.setAlpha(a8); p.setBrush(c)
        p.drawEllipse(QPointF(cx, cy), gear_r, gear_r)
        p.setFont(_font("Arial", int(gear_r * 1.3), True))
        if self._gear == "N":
            c = QColor(40, 160, 50)
        else:
            c = QColor(30, 30, 30)
        c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(cx - gear_r, cy - gear_r, gear_r * 2, gear_r * 2),
                   Qt.AlignCenter, self._gear)

        # 針
        n_ang = _angle(_ratio(self._rpm))
        tip   = _polar(cx, cy, R - 8, n_ang)
        base  = _polar(cx, cy, gear_r + 4, n_ang)
        c = QColor(220, 30, 30); c.setAlpha(a8)
        p.setPen(QPen(c, 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(base, tip)
        p.setPen(Qt.NoPen)
        c = QColor(20, 20, 20); c.setAlpha(a8); p.setBrush(c)
        p.drawEllipse(base, 5.5, 5.5)

        self._paint_left_panel(p, w, h, a8)
        self._paint_right_panel(p, w, h, a8)

    def _paint_left_panel(self, p, w, h, a8):
        panel_x = w * 0.022
        panel_y = h * 0.06
        panel_w = w * 0.135
        panel_h = h * 0.86

        c = QColor(180, 180, 180); c.setAlpha(a8)
        p.setPen(QPen(c, 1))
        c = QColor(255, 255, 255); c.setAlpha(a8); p.setBrush(c)
        p.drawRoundedRect(QRectF(panel_x, panel_y, panel_w, panel_h), 6, 6)

        wt_active = (self._water_temp is not None and
                     WATER_TEMP_OK_MIN <= self._water_temp <= WATER_TEMP_OK_MAX)
        v_active = (self._voltage is not None and
                    VOLTAGE_OK_MIN <= self._voltage <= VOLTAGE_OK_MAX)
        wt_str = f"{int(self._water_temp)}°" if self._water_temp is not None else "—"
        v_str  = f"{self._voltage:.1f}" if self._voltage is not None else "—"

        cells = [
            ("LSD",     "LOCK" if self._lsd_locked else "OPEN", self._lsd_locked),
            ("A.SHIFT", "ON" if self._auto_shift else "OFF",     self._auto_shift),
            ("TEMP",    wt_str, wt_active),
            ("VOLT",    v_str,  v_active),
        ]
        cell_h_panel = panel_h / 4
        small_font = _font("Arial", max(8, int(h * 0.024)))
        big_font   = _font("Arial", max(12, int(h * 0.045)), True)

        for i, (label, value, active) in enumerate(cells):
            row_y = panel_y + i * cell_h_panel
            if active:
                inner_rect = QRectF(panel_x + 3, row_y + 3, panel_w - 6, cell_h_panel - 6)
                p.setPen(Qt.NoPen)
                c = QColor(220, 245, 225); c.setAlpha(a8); p.setBrush(c)
                if i == 0 or i == 3:
                    p.drawRoundedRect(inner_rect, 4, 4)
                else:
                    p.drawRect(inner_rect)
                text_color = QColor(15, 110, 35)
                label_color = QColor(60, 130, 70)
            else:
                text_color = QColor(20, 20, 20)
                label_color = QColor(110, 110, 110)
            text_color.setAlpha(a8); label_color.setAlpha(a8)

            p.setFont(small_font); p.setPen(label_color)
            p.drawText(QRectF(panel_x + 4, row_y + 4, panel_w - 8, cell_h_panel * 0.30),
                       Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setFont(big_font); p.setPen(text_color)
            p.drawText(QRectF(panel_x, row_y + cell_h_panel * 0.28,
                              panel_w, cell_h_panel * 0.68),
                       Qt.AlignCenter, value)
            if i < 3 and not active and not cells[i + 1][2]:
                c = QColor(225, 225, 225); c.setAlpha(a8)
                p.setPen(QPen(c, 0.5))
                p.drawLine(QPointF(panel_x + 6, row_y + cell_h_panel),
                           QPointF(panel_x + panel_w - 6, row_y + cell_h_panel))

    def _paint_right_panel(self, p, w, h, a8):
        # 右パネル: タコメーターとの余白を確保しつつ広めに取る
        right_x = w * 0.76
        right_w = w - right_x - w * 0.012

        c = QColor(140, 140, 140); c.setAlpha(a8); p.setPen(c)
        p.setFont(_font("Arial", max(9, int(h * 0.026))))
        p.drawText(QRectF(right_x, h * 0.04, right_w, int(h * 0.05)),
                   Qt.AlignCenter, "SPEED")

        # SPEED数字: right_w基準でサイズを決めることではみ出しを防ぐ
        speed_px = int(min(right_w * 0.55, h * 0.22))
        p.setFont(_font("Arial", speed_px, True))
        c = QColor(20, 20, 20); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(right_x, h * 0.09, right_w, h * 0.32),
                   Qt.AlignCenter, str(self._speed))

        p.setFont(_font("Arial", max(10, int(h * 0.032))))
        c = QColor(110, 110, 110); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(right_x, h * 0.43, right_w, int(h * 0.06)),
                   Qt.AlignCenter, "km/h")

        c = QColor(230, 230, 230); c.setAlpha(a8)
        p.setPen(QPen(c, 0.5))
        p.drawLine(QPointF(right_x + 8, h * 0.53),
                   QPointF(right_x + right_w - 8, h * 0.53))

        # TPMS
        cell_w = right_w * 0.46
        cell_h_t = h * 0.115
        gap = right_w * 0.04
        total_w = cell_w * 2 + gap
        tpms_x = right_x + (right_w - total_w) / 2
        tpms_y = h * 0.58

        wheels = [(0, 0), (1, 0), (0, 1), (1, 1)]
        positions = ["FL", "FR", "RL", "RR"]
        tpms_font = _font("Arial", max(12, int(cell_h_t * 0.52)), True)
        for (col_idx, row_idx), pos in zip(wheels, positions):
            x = tpms_x + col_idx * (cell_w + gap)
            y = tpms_y + row_idx * (cell_h_t + gap)
            pressure = _extract_pressure(self._tpms, pos)
            bg, txt, border = _tpms_colors(pressure)
            bg = QColor(bg); bg.setAlpha(a8)
            border = QColor(border); border.setAlpha(a8)
            p.setPen(QPen(border, 1.5)); p.setBrush(bg)
            p.drawRoundedRect(QRectF(x, y, cell_w, cell_h_t), 6, 6)
            t_col = QColor(txt if pressure is not None else QColor(190, 190, 190))
            t_col.setAlpha(a8)
            p.setFont(tpms_font); p.setPen(t_col)
            p.drawText(QRectF(x, y, cell_w, cell_h_t),
                       Qt.AlignCenter,
                       f"{int(pressure)}" if pressure is not None else "—")

    # ───────────────────────────────────
    # アクセラモード描画
    # ───────────────────────────────────
    def _paint_accel(self, p, w, h, alpha=1.0):
        a8 = int(255 * alpha)

        grad = QRadialGradient(w / 2, h * 0.45, max(w, h) * 0.75)
        c1 = QColor(60, 0, 0); c1.setAlpha(a8); grad.setColorAt(0.0, c1)
        c2 = QColor(20, 0, 0); c2.setAlpha(a8); grad.setColorAt(0.65, c2)
        c3 = QColor(0, 0, 0);  c3.setAlpha(a8); grad.setColorAt(1.0, c3)
        p.fillRect(self.rect(), QBrush(grad))

        # ── シフトライトバー ──
        led_count = 8
        led_w = w * 0.085
        led_h = h * 0.058
        led_gap = w * 0.012
        leds_total = led_count * led_w + (led_count - 1) * led_gap
        led_y = h * 0.05
        led_x_start = (w - leds_total) / 2

        led_thresholds = [
            (6000,  QColor(0, 255, 100)),
            (8000,  QColor(40, 255, 80)),
            (10000, QColor(140, 255, 50)),
            (11500, QColor(255, 240, 30)),
            (12500, QColor(255, 190, 0)),
            (13500, QColor(255, 130, 0)),
            (14500, QColor(255, 50, 30)),
            (15500, QColor(255, 30, 30)),
        ]

        flicker_on = True
        if self._rpm >= RPM_REDLINE:
            flicker_on = math.sin(self._flicker_phase * 4) > 0

        for i, (thr, color) in enumerate(led_thresholds):
            x = led_x_start + i * (led_w + led_gap)
            on = self._rpm >= thr
            if on and not flicker_on and self._rpm >= RPM_REDLINE:
                on = False

            if on:
                glow_grad = QRadialGradient(x + led_w/2, led_y + led_h/2, led_w * 0.95)
                gc = QColor(color); gc.setAlpha(int(a8 * 0.45))
                glow_grad.setColorAt(0.4, gc)
                gc2 = QColor(color); gc2.setAlpha(0)
                glow_grad.setColorAt(1.0, gc2)
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(glow_grad))
                p.drawRoundedRect(QRectF(x - 8, led_y - 8, led_w + 16, led_h + 16), 8, 8)

            p.setPen(Qt.NoPen)
            p.setBrush(QColor(15, 15, 15, a8))
            p.drawRoundedRect(QRectF(x - 1.5, led_y - 1.5, led_w + 3, led_h + 3), 5, 5)

            if on:
                core = QRadialGradient(x + led_w/2, led_y + led_h * 0.45, led_w * 0.6)
                white_hot = QColor(255, 255, 255); white_hot.setAlpha(int(a8 * 0.85))
                bright = QColor(color); bright.setAlpha(a8)
                edge = QColor(color)
                edge.setRed(int(edge.red() * 0.55))
                edge.setGreen(int(edge.green() * 0.55))
                edge.setBlue(int(edge.blue() * 0.55))
                edge.setAlpha(a8)
                core.setColorAt(0.0, white_hot)
                core.setColorAt(0.35, bright)
                core.setColorAt(1.0, edge)
                p.setBrush(QBrush(core))
            else:
                dark = QColor(color)
                dark.setRed(dark.red() // 8)
                dark.setGreen(dark.green() // 8)
                dark.setBlue(dark.blue() // 8)
                dark.setAlpha(a8)
                p.setBrush(dark)
            p.drawRoundedRect(QRectF(x, led_y, led_w, led_h), 4, 4)

        # ── ACCEL MODE ラベル ──
        p.setFont(_font("Arial", max(11, int(h * 0.034)), True))
        c = QColor(255, 60, 60); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(0, h * 0.16, w, int(h * 0.07)),
                   Qt.AlignCenter, "▲ ACCEL MODE ▲")

        # ── 巨大RPM数字: 幅・高さ両方から上限を決めてはみ出しを防ぐ ──
        # "14,500" は6文字。ピクセルフォントでは文字幅 ≈ font_px * 0.55
        # w = 800 で収めるには: font_px * 0.55 * 6 < 800 → font_px < 242
        # 安全マージンを取り min(h*0.35, w*0.22) とする
        rpm_px = int(min(h * 0.35, w * 0.22))
        rpm_str = f"{self._rpm:,}"
        p.setFont(_font("Arial", rpm_px, True))
        # シャドウ
        c = QColor(255, 0, 0); c.setAlpha(int(a8 * 0.55)); p.setPen(c)
        p.drawText(QRectF(0, h * 0.24 + 4, w, h * 0.46), Qt.AlignCenter, rpm_str)
        # 本体
        c = QColor(255, 255, 255); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(0, h * 0.24, w, h * 0.46), Qt.AlignCenter, rpm_str)
        # 単位
        p.setFont(_font("Arial", max(10, int(h * 0.030))))
        c = QColor(255, 110, 110); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(0, h * 0.66, w, int(h * 0.06)), Qt.AlignCenter, "r/min")

        # ── ギア表示 ──
        gear_box_w = w * 0.22
        gear_box_h = h * 0.26
        gear_x = (w - gear_box_w) / 2
        gear_y = h * 0.72

        c = QColor(255, 50, 50); c.setAlpha(a8)
        p.setPen(QPen(c, 2))
        c = QColor(20, 0, 0); c.setAlpha(int(a8 * 0.85)); p.setBrush(c)
        p.drawRoundedRect(QRectF(gear_x, gear_y, gear_box_w, gear_box_h), 8, 8)

        p.setFont(_font("Arial", max(9, int(h * 0.028))))
        c = QColor(255, 80, 80); c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(gear_x, gear_y + gear_box_h * 0.05,
                          gear_box_w, gear_box_h * 0.28),
                   Qt.AlignCenter, "GEAR")

        p.setFont(_font("Arial", int(gear_box_h * 0.65), True))
        if self._gear == "N":
            c = QColor(80, 255, 100)
        else:
            c = QColor(255, 255, 255)
        c.setAlpha(a8); p.setPen(c)
        p.drawText(QRectF(gear_x, gear_y + gear_box_h * 0.22,
                          gear_box_w, gear_box_h * 0.75),
                   Qt.AlignCenter, self._gear)

        # ── 右側: LSD と Auto Shift ステータスボックス ──
        status_box_w = w * 0.20
        status_box_h = h * 0.13
        status_gap = h * 0.025
        status_x = w - status_box_w - w * 0.025
        status_y_lsd = h * 0.66
        status_y_as  = status_y_lsd + status_box_h + status_gap

        self._draw_status_box(p, a8, status_x, status_y_lsd,
                              status_box_w, status_box_h,
                              "LSD", "LOCK" if self._lsd_locked else "STBY",
                              self._lsd_locked)
        self._draw_status_box(p, a8, status_x, status_y_as,
                              status_box_w, status_box_h,
                              "Auto Shift", "READY" if self._auto_shift else "STBY",
                              self._auto_shift)

    def _draw_status_box(self, p, a8, x, y, bw, bh, label, value, active):
        if active:
            border_col = QColor(60, 220, 110)
            bg_col     = QColor(0, 60, 25)
            label_col  = QColor(160, 255, 180)
            value_col  = QColor(120, 255, 140)
            glow = QColor(60, 220, 110); glow.setAlpha(int(a8 * 0.25))
            p.setPen(Qt.NoPen); p.setBrush(glow)
            p.drawRoundedRect(QRectF(x - 4, y - 4, bw + 8, bh + 8), 10, 10)
        else:
            border_col = QColor(110, 110, 110)
            bg_col     = QColor(28, 28, 28)
            label_col  = QColor(170, 170, 170)
            value_col  = QColor(220, 220, 220)

        border_col.setAlpha(a8); bg_col.setAlpha(int(a8 * 0.85))
        label_col.setAlpha(a8); value_col.setAlpha(a8)

        p.setPen(QPen(border_col, 2))
        p.setBrush(bg_col)
        p.drawRoundedRect(QRectF(x, y, bw, bh), 8, 8)

        p.setFont(_font("Arial", max(9, int(bh * 0.20)), True))
        p.setPen(label_col)
        p.drawText(QRectF(x, y + bh * 0.06, bw, bh * 0.32), Qt.AlignCenter, label)

        p.setFont(_font("Arial", max(12, int(bh * 0.36)), True))
        p.setPen(value_col)
        p.drawText(QRectF(x, y + bh * 0.35, bw, bh * 0.60), Qt.AlignCenter, value)

    # ───────────────────────────────────
    # 長押しチャージインジケーター
    # ───────────────────────────────────
    def _paint_charge_indicator(self, p, w, h):
        prog = self._accel_progress
        bar_w = w * 0.50
        bar_h = max(4, int(h * 0.014))
        bar_x = (w - bar_w) / 2
        bar_y = h * 0.96

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(50, 50, 50, 180))
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 3, 3)

        if prog < 0.5:
            col = QColor(255, 200, 0)
        elif prog < 0.85:
            col = QColor(255, 130, 0)
        else:
            col = QColor(255, 30, 30)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w * prog, bar_h), 3, 3)

        lbl_px = max(8, int(h * 0.026))
        p.setFont(_font("Arial", lbl_px, True))
        p.setPen(QColor(220, 220, 220))
        p.drawText(QRectF(0, bar_y - lbl_px * 1.8, w, lbl_px * 1.6),
                   Qt.AlignCenter, "HOLD FOR ACCEL MODE")
