from PyQt5.QtCore import QTimer, pyqtSignal, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QLabel, QVBoxLayout, QListWidget, QWidget

class MachineMenuScreen(QWidget):
    requestOpenLSD = pyqtSignal()
    requestOpenFuel = pyqtSignal()
    requestOpenTire = pyqtSignal()
    requestOpenPwm = pyqtSignal()
    requestBack = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout()
        self.layout.addWidget(QLabel("MACHINE SETUP", alignment=Qt.AlignCenter, styleSheet="font-size: 32px; font-weight: bold; color: orange; margin-bottom: 10px;"))

        self.list = QListWidget()
        self.list.setStyleSheet("""
            QListWidget { font-size: 40px; background-color: #222; color: white; border: 2px solid #555; }
            QListWidget::item { padding: 20px; }
            QListWidget::item:selected { background-color: #8B4500; border: 2px solid orange; }
        """)
        self.list.addItems([
            "1. LSD Setup >",
            "2. Fuel Reset >",
            "3. Tire Select >",
            "4. PWM Control >",
            "5. << BACK"
        ])
        self.list.setCurrentRow(0)
        self.layout.addWidget(self.list)
        self.setLayout(self.layout)
        p = self.palette(); p.setColor(self.backgroundRole(), QColor("#333")); self.setPalette(p); self.setAutoFillBackground(True)

    def handle_input(self, i):
        row = self.list.currentRow()
        if i == "CW": self.list.setCurrentRow(0 if row >= 4 else row + 1); return True
        elif i == "CCW": self.list.setCurrentRow(4 if row <= 0 else row - 1); return True
        elif i == "ENTER":
            if row == 0: self.requestOpenLSD.emit()
            elif row == 1: self.requestOpenFuel.emit()
            elif row == 2: self.requestOpenTire.emit()
            elif row == 3: self.requestOpenPwm.emit()
            elif row == 4: self.requestBack.emit()
            return True
        return False
# --- Sub Screens ---

class LSDMenuScreen(QWidget):
    lsdLevelChanged = pyqtSignal(int)
    requestBack = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout()
        self.level = 1
        self.layout.addWidget(QLabel("LSD ADJUSTMENT", alignment=Qt.AlignCenter, styleSheet="font-size: 32px; font-weight: bold; color: #F0F;"))
        self.lbl = QLabel(f"LEVEL: {self.level}", alignment=Qt.AlignCenter, styleSheet="font-size: 80px; font-weight: bold; color: white;")
        self.layout.addWidget(self.lbl)
        self.layout.addWidget(QLabel("Rotary: Adjust / Push: BACK", alignment=Qt.AlignCenter, styleSheet="font-size: 20px; color: #AAA;"))
        self.setLayout(self.layout)
        p = self.palette(); p.setColor(self.backgroundRole(), QColor("#333")); self.setPalette(p); self.setAutoFillBackground(True)

    def handle_input(self, i):
        if i == "CW":
            if self.level < 5: self.level += 1; self.lbl.setText(f"LEVEL: {self.level}"); self.lsdLevelChanged.emit(self.level)
            return True
        elif i == "CCW":
            if self.level > 1: self.level -= 1; self.lbl.setText(f"LEVEL: {self.level}"); self.lsdLevelChanged.emit(self.level)
            return True
        elif i == "ENTER": self.requestBack.emit(); return True
        return False

class FuelResetScreen(QWidget):
    requestReset = pyqtSignal()
    requestBack = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout()
        self.layout.addWidget(QLabel("FUEL RESET", alignment=Qt.AlignCenter, styleSheet="font-size: 32px; font-weight: bold; color: orange;"))
        self.val = QLabel("Current: -- %", alignment=Qt.AlignCenter, styleSheet="font-size: 60px; font-weight: bold; color: white;")
        self.layout.addWidget(self.val)
        self.msg = QLabel("RESET COMPLETE", alignment=Qt.AlignCenter, styleSheet="font-size: 40px; color: #0F0; background: rgba(0,0,0,150);"); self.msg.hide()
        self.layout.addWidget(self.msg)
        self.layout.addWidget(QLabel("Push: RESET 100%", alignment=Qt.AlignCenter, styleSheet="font-size: 20px; color: #AAA;"))
        self.setLayout(self.layout)
        p = self.palette(); p.setColor(self.backgroundRole(), QColor("#333")); self.setPalette(p); self.setAutoFillBackground(True)

    def update_fuel(self, p): self.val.setText(f"Current: {int(p)} %")
    def handle_input(self, i):
        if self.msg.isVisible(): return True
        if i == "ENTER":
            self.requestReset.emit(); self.msg.show()
            QTimer.singleShot(1500, lambda: [self.msg.hide(), self.requestBack.emit()])
            return True
        elif i in ["CW", "CCW"]: self.requestBack.emit(); return True
        return False

class PwmCombinedScreen(QWidget):
    """Radiator Fan と Water Pump を1画面で設定するPWM統合画面"""
    requestBack = pyqtSignal()
    fanChanged = pyqtSignal(int)
    pumpChanged = pyqtSignal(int)

    def __init__(self, fan_value: int = 0, pump_value: int = 0):
        super().__init__()
        self._fan = fan_value
        self._pump = pump_value
        self._edit_mode = False
        self._edit_target = -1  # 0=FAN, 1=PUMP

        layout = QVBoxLayout()
        layout.addWidget(QLabel("PWM CONTROL", alignment=Qt.AlignCenter,
                                styleSheet="font-size: 32px; font-weight: bold; color: #0FF; margin-bottom: 10px;"))

        self.list = QListWidget()
        self.list.setStyleSheet("""
            QListWidget { font-size: 40px; background-color: #222; color: white; border: 2px solid #555; }
            QListWidget::item { padding: 20px; }
            QListWidget::item:selected { background-color: #008B8B; border: 2px solid #0FF; }
        """)
        self._refresh_list()
        self.list.setCurrentRow(0)
        layout.addWidget(self.list)

        self._hint = QLabel("Push: SELECT  /  Rotary: Move", alignment=Qt.AlignCenter,
                            styleSheet="font-size: 20px; color: #AAA; margin-top: 6px;")
        layout.addWidget(self._hint)
        self.setLayout(layout)
        p = self.palette(); p.setColor(self.backgroundRole(), QColor("#333")); self.setPalette(p); self.setAutoFillBackground(True)

    def _refresh_list(self):
        row = self.list.currentRow() if self.list.count() > 0 else 0
        fan_mark  = ">> " if (self._edit_mode and self._edit_target == 0) else "    "
        pump_mark = ">> " if (self._edit_mode and self._edit_target == 1) else "    "
        self.list.clear()
        self.list.addItems([
            f"{fan_mark}Radiator Fan   {self._fan}%",
            f"{pump_mark}Water Pump    {self._pump}%",
            "    << BACK",
        ])
        self.list.setCurrentRow(max(0, row))

    def set_fan(self, v: int):
        self._fan = v
        self._refresh_list()

    def set_pump(self, v: int):
        self._pump = v
        self._refresh_list()

    def handle_input(self, input_type: str) -> bool:
        row = self.list.currentRow()

        if self._edit_mode:
            if input_type == "CW":
                self._adjust(+10)
            elif input_type == "CCW":
                self._adjust(-10)
            elif input_type == "ENTER":
                self._edit_mode = False
                self._hint.setText("Push: SELECT  /  Rotary: Move")
                self._refresh_list()
            return True

        if input_type == "CW":
            self.list.setCurrentRow(0 if row >= 2 else row + 1)
        elif input_type == "CCW":
            self.list.setCurrentRow(2 if row <= 0 else row - 1)
        elif input_type == "ENTER":
            if row == 0:
                self._edit_mode = True
                self._edit_target = 0
                self._hint.setText("Rotary: ±10%  /  Push: Confirm")
                self._refresh_list()
            elif row == 1:
                self._edit_mode = True
                self._edit_target = 1
                self._hint.setText("Rotary: ±10%  /  Push: Confirm")
                self._refresh_list()
            elif row == 2:
                self.requestBack.emit()
        return True

    def _adjust(self, delta: int):
        if self._edit_target == 0:
            self._fan = max(0, min(100, self._fan + delta))
            self.fanChanged.emit(self._fan)
        else:
            self._pump = max(0, min(100, self._pump + delta))
            self.pumpChanged.emit(self._pump)
        self._refresh_list()


# タイヤ選択画面
class TireSelectScreen(QWidget):
    tireSetChanged = pyqtSignal(str)
    requestBack = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout()
        self.layout.addWidget(QLabel("TIRE SELECT", alignment=Qt.AlignCenter, styleSheet="font-size: 32px; font-weight: bold; color: #ADFF2F;"))
        
        self.list = QListWidget()
        self.list.setStyleSheet("""
            QListWidget { font-size: 40px; background-color: #222; color: white; }
            QListWidget::item { padding: 20px; }
            QListWidget::item:selected { background-color: #556B2F; border: 2px solid #ADFF2F; }
        """)
        
        # 選択肢
        self.tires = ["Dry 1", "Dry 2", "Dry 3", "Dry 4", "Dry 5", "Wet 1", "Wet 2"]
        self.list.addItems(self.tires)
        self.list.addItem("<< BACK") # 最後の項目
        
        self.list.setCurrentRow(0)
        self.layout.addWidget(self.list)
        self.layout.addWidget(QLabel("Push: SET & BACK", alignment=Qt.AlignCenter, styleSheet="font-size: 20px; color: #AAA;"))
        self.setLayout(self.layout)
        p = self.palette(); p.setColor(self.backgroundRole(), QColor("#333")); self.setPalette(p); self.setAutoFillBackground(True)

    def handle_input(self, input_type: str) -> bool:
        row = self.list.currentRow()
        count = self.list.count()
        
        if input_type == "CW": 
            self.list.setCurrentRow(0 if row >= count-1 else row + 1)
            return True
        elif input_type == "CCW": 
            self.list.setCurrentRow(count-1 if row <= 0 else row - 1)
            return True
        elif input_type == "ENTER":
            # 最後の項目はBACK
            if row == count - 1:
                self.requestBack.emit()
            else:
                selected_tire = self.tires[row]
                self.tireSetChanged.emit(selected_tire)
                self.requestBack.emit()
            return True
        return False