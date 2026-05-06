import math
import sys
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QPen, QPainterPath, QFont
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QApplication

# ※ご自身の環境に合わせてインポートのコメントアウトを外してください
# from src.models.models import DashMachineInfo

# ── ゲージの各種設定 ──
RPM_MAX      = 14000
RPM_RED      = 12500
RPM_YELLOW   = 9000
RPM_STRAIGHT = 8000        # この回転数でカーブが終了し、右への水平直線に切り替わる

# ── 配置とサイズ ──
CX_FRAC = 0.64             # cx = w * 0.64 (少し左寄りに配置して右のスペースを確保)
CY_FRAC = 1.00             # cy = h * 1.00
R_FRAC  = 0.90             # R  = h * 0.90
STRAIGHT_LEN_FRAC = 0.33   # 画面幅に対する直線部分の長さの割合

# ── 弧の太さ ──
TW_MIN_R = 0.011           # 0rpm時のゲージ幅 / R
TW_MAX_R = 0.333           # maxrpm時のゲージ幅 / R

STEPS = 200


def _rpm_ratio(rpm):
    return max(0.0, min(1.0, rpm / RPM_MAX))


def _get_coord(w, cx, cy, R, ratio, tw_min, tw_max, is_inner=False):
    """割合(ratio)に応じた座標と、その地点の角度(ラジアン)を返す"""
    ratio_str = RPM_STRAIGHT / RPM_MAX
    
    # 直線移行時点（8,000rpm）での最終的な太さ
    tw_at_straight = tw_min + ratio_str * (tw_max - tw_min)

    if ratio <= ratio_str:
        # 【1】カーブ区間 (185度 〜 270度=真上)
        local_ratio = ratio / ratio_str if ratio_str > 0 else 0
        
        # 太さの変化をサインカーブにして、頂点(270度)で完全に水平(変化量0)になるようにする
        smooth_ratio = math.sin(local_ratio * math.pi / 2.0)
        tw = tw_min + smooth_ratio * (tw_at_straight - tw_min)
        
        r_actual = (R - tw) if is_inner else R
        a = math.radians(185.0 + local_ratio * (270.0 - 185.0))
        return QPointF(cx + r_actual * math.cos(a), cy + r_actual * math.sin(a)), a
    else:
        # 【2】水平直線区間 (真上から右へX軸と平行に伸びる)
        local_ratio = (ratio - ratio_str) / (1.0 - ratio_str)
        tw = tw_at_straight # 直線区間は太さを完全に固定する
        
        if is_inner:
            # 内側のエッジ（下部）
            base_x = cx
            base_y = cy - (R - tw) # 移行点での内側のY座標を固定
            # X軸方向に移行点からの距離を足す
            length = w * STRAIGHT_LEN_FRAC * local_ratio
            return QPointF(base_x + length, base_y), math.radians(270.0)
        else:
            # 外側のエッジ（上部）
            base_x = cx
            base_y = cy - R # Y座標を固定（中心 - 外側半径）
            # X軸方向にのみ長さを足す
            length = w * STRAIGHT_LEN_FRAC * local_ratio
            return QPointF(base_x + length, base_y), math.radians(270.0)


def _build_path(w, cx, cy, R, r0, r1, tw_min, tw_max):
    path = QPainterPath()
    ratio_str = RPM_STRAIGHT / RPM_MAX
    
    # 描画する割合(r)のリストを作成
    points_r = []
    n = max(4, int(STEPS * (r1 - r0)))
    for i in range(n + 1):
        points_r.append(r0 + i / n * (r1 - r0))
        
    # 8,000rpmの切り替わりポイントを確実に経由させて角抜け（ショートカット）を防ぐ
    if r0 < ratio_str < r1:
        # リスト内にピッタリの点がない場合のみ追加して並び替え
        if not any(abs(r - ratio_str) < 1e-5 for r in points_r):
            points_r.append(ratio_str)
            points_r.sort()

    # 外側のラインを描画
    for i, r in enumerate(points_r):
        pt, _ = _get_coord(w, cx, cy, R, r, tw_min, tw_max, is_inner=False)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
            
    # 内側のラインを逆順で描画（パスを閉じるため）
    for r in reversed(points_r):
        pt, _ = _get_coord(w, cx, cy, R, r, tw_min, tw_max, is_inner=True)
        path.lineTo(pt)
        
    path.closeSubpath()
    return path


class RpmGaugeWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rpm = 0

    def setRpm(self, rpm):
        self._rpm = max(0, min(RPM_MAX, rpm))
        self.update()

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(242, 241, 236))

        cx = w * CX_FRAC
        cy = h * CY_FRAC
        R = h * R_FRAC
        tw_min = R * TW_MIN_R
        tw_max = R * TW_MAX_R
        
        ratio_now = _rpm_ratio(self._rpm)
        ratio_red = RPM_RED / RPM_MAX
        ratio_yel = RPM_YELLOW / RPM_MAX

        p.setPen(Qt.NoPen)

        # ── 背景アーク (グレー)
        p.setBrush(QColor(205, 203, 197))
        p.drawPath(_build_path(w, cx, cy, R, 0, 1.0, tw_min, tw_max))

        # ── レッドゾーン背景 (薄ピンク)
        p.setBrush(QColor(220, 170, 170, 100))
        p.drawPath(_build_path(w, cx, cy, R, ratio_red, 1.0, tw_min, tw_max))

        # ── 充填アーク
        if ratio_now > 0.001:
            fill_end = min(ratio_now, ratio_yel)
            if fill_end > 0.001:
                p.setBrush(QColor(20, 20, 20))
                p.drawPath(_build_path(w, cx, cy, R, 0, fill_end, tw_min, tw_max))
            if ratio_now > ratio_yel:
                yel_end = min(ratio_now, ratio_red)
                p.setBrush(QColor(170, 110, 0))
                p.drawPath(_build_path(w, cx, cy, R, ratio_yel, yel_end, tw_min, tw_max))
            if ratio_now > ratio_red:
                p.setBrush(QColor(190, 30, 30))
                p.drawPath(_build_path(w, cx, cy, R, ratio_red, ratio_now, tw_min, tw_max))

        # ── 目盛り
        for tick_rpm in range(0, RPM_MAX + 1, 500):
            r = _rpm_ratio(tick_rpm)
            is_major = tick_rpm % 1000 == 0
            
            # 外周の座標と角度を取得
            base_pt, a = _get_coord(w, cx, cy, R, r, tw_min, tw_max, is_inner=False)
            ca, sa = math.cos(a), math.sin(a)
            
            t_len = h * 0.042 if is_major else h * 0.025
            if tick_rpm >= RPM_RED:
                col = QColor(180, 30, 30)
            elif tick_rpm >= RPM_YELLOW:
                col = QColor(150, 100, 0)
            else:
                col = QColor(50, 50, 50)
                
            p.setPen(QPen(col, 3 if is_major else 1.5))
            # 外側に向かって線を引く
            p.drawLine(base_pt, QPointF(base_pt.x() + t_len * ca, base_pt.y() + t_len * sa))

        # ── 数字ラベル（弧の内側寄り）
        p.setFont(QFont("Monospace", max(10, int(h * 0.032)), QFont.Bold))
        offset = h * 0.065
        for lrpm in range(0, RPM_MAX + 1, 1000):
            r = _rpm_ratio(lrpm)
            
            # 内側の座標と角度を取得
            base_pt, a = _get_coord(w, cx, cy, R, r, tw_min, tw_max, is_inner=True)
            ca, sa = math.cos(a), math.sin(a)
            
            # 角度に従って内側（マイナス方向）にずらす
            lx = base_pt.x() - offset * ca
            ly = base_pt.y() - offset * sa
            
            if lx < 5 or lx > w - 5 or ly < 5 or ly > h - 8:
                continue
                
            if lrpm >= RPM_RED:
                p.setPen(QColor(170, 30, 30))
            elif lrpm >= RPM_YELLOW:
                p.setPen(QColor(140, 95, 0))
            else:
                p.setPen(QColor(30, 30, 30))
                
            p.drawText(QRectF(lx - 22, ly - 14, 44, 28), Qt.AlignCenter, str(lrpm // 1000))

        # ── 単位ラベル
        p.setFont(QFont("Monospace", max(9, int(h * 0.024))))
        p.setPen(QColor(120, 120, 120))
        p.drawText(QRectF(w * 0.55, h * 0.15, w * 0.42, 24), Qt.AlignCenter, "× 1000 r/min")

        # ── RPM数字
        p.setFont(QFont("Monospace", max(40, int(h * 0.17)), QFont.Bold))
        if self._rpm >= RPM_RED:
            p.setPen(QColor(190, 30, 30))
        elif self._rpm >= RPM_YELLOW:
            p.setPen(QColor(150, 100, 0))
        else:
            p.setPen(QColor(15, 15, 15))
        p.drawText(QRectF(w * 0.35, h * 0.38, w * 0.48, h * 0.38), Qt.AlignCenter, f"{self._rpm:,}")

        # ── r/min サブ
        p.setFont(QFont("Monospace", max(9, int(h * 0.03))))
        p.setPen(QColor(130, 130, 130))
        p.drawText(QRectF(w * 0.35, h * 0.75, w * 0.48, 28), Qt.AlignCenter, "r / m i n")

        p.end()


class Dashboard2Widget(QWidget):
    def __init__(self, listener=None, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background-color: #f2f1ec;")
        self.gauge = RpmGaugeWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.gauge)

    def updateDashboard(self, info, fuel=0.0, tpms=None):
        rpm_val = info.rpm.real if hasattr(info.rpm, 'real') else int(info.rpm)
        self.gauge.setRpm(rpm_val)


# --- テスト実行用 (直接実行した際にウィンドウが表示されます) ---
if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = Dashboard2Widget()
    window.resize(800, 480)
    
    # 動作確認用にダミーデータを流し込む（14000rpmに設定して確認）
    class DummyInfo:
        pass
    info = DummyInfo()
    info.rpm = 14000
    
    window.updateDashboard(info)
    window.show()
    sys.exit(app.exec_())