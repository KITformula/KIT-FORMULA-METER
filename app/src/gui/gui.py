from PyQt5.QtCore import pyqtSignal, Qt, QTimer
from PyQt5.QtGui import QColor, QKeyEvent
from PyQt5.QtWidgets import QDialog, QGridLayout, QStackedWidget, QApplication
from src.util import config

# 分割したファイルのインポート
from src.gui.screens.dashboard import DashboardWidget, WindowListener
from src.gui.screens.menu_main import SettingsScreen
from src.gui.screens.menu_race import RaceMenuScreen, DriverSelectScreen, GpsSetScreen, GpsSectorScreen, TargetLapsScreen
from src.gui.screens.menu_machine import MachineMenuScreen, LSDMenuScreen, FuelResetScreen, TireSelectScreen, PwmCombinedScreen
from src.gui.screens.menu_device import DeviceMenuScreen, GoProMenuScreen

# ★この行が一番重要です！この行がないと InfoMenuScreen エラーが出ます
from src.gui.screens.menu_info import InfoMenuScreen, MileageScreen

from src.gui.screens.dashboard2 import Dashboard2Widget

class MainDisplayWindow(QDialog):
    # アプリケーションへ通知するシグナル
    requestSetStartLine = pyqtSignal()
    requestResetFuel = pyqtSignal()
    requestGoProConnect = pyqtSignal()
    requestGoProDisconnect = pyqtSignal()
    requestGoProRecStart = pyqtSignal()
    requestGoProRecStop = pyqtSignal()
    requestSetTargetLaps = pyqtSignal(int)
    requestLsdChange = pyqtSignal(int)
    requestTireChange = pyqtSignal(str) # ★追加
    requestSetSector = pyqtSignal(int)
    requestDriverChange = pyqtSignal(str)
    requestResetSession = pyqtSignal()

    requestRadiatorFanChange = pyqtSignal(int)
    requestWaterPumpChange = pyqtSignal(int)

    def __init__(self, listener: WindowListener, initial_settings=None): # ★初期設定を受け取るように変更
        super(MainDisplayWindow, self).__init__(None)
        self.resize(800, 480)
        palette = QApplication.palette()
        palette.setColor(self.backgroundRole(), QColor("#000"))
        palette.setColor(self.foregroundRole(), QColor("#FFF"))
        self.setPalette(palette)
        if not config.debug:
            self.setCursor(Qt.BlankCursor)

        self.listener = listener
        self.stack = QStackedWidget()
        self._button_held = False
        self._debug_enter_held = False

        # アクセラモード突入用タイマー (2秒長押し)
        self._enter_accel_timer = QTimer(self)
        self._enter_accel_timer.setSingleShot(True)
        self._enter_accel_timer.setInterval(2000)
        self._enter_accel_timer.timeout.connect(self._on_enter_accel_triggered)

        # 設定のデフォルト値
        fan_val = initial_settings.get("radiator_fan", 0) if initial_settings else 0
        pump_val = initial_settings.get("water_pump", 0) if initial_settings else 0
        driver_val = initial_settings.get("driver", "None") if initial_settings else "None"
        tire_val = initial_settings.get("tire_set", "Dry_Soft") if initial_settings else "Dry_Soft"

        # 1. Dashboard (Main View)
        self.dashboard = DashboardWidget(listener)
        self.dashboard.requestSetStartLine.connect(self.requestSetStartLine.emit)

        self.dashboard2 = Dashboard2Widget(listener)
        

        # 2. Main Menu
        self.settings = SettingsScreen()
        self.settings.requestOpenRaceMenu.connect(lambda: self.stack.setCurrentWidget(self.race_menu))
        self.settings.requestOpenMachineMenu.connect(lambda: self.stack.setCurrentWidget(self.machine_menu))
        self.settings.requestOpenDeviceMenu.connect(lambda: self.stack.setCurrentWidget(self.device_menu))
        self.settings.requestOpenInfoMenu.connect(lambda: self.stack.setCurrentWidget(self.info_menu))
        self.settings.requestExit.connect(self.return_to_dashboard)

        # 3. Category Menus & Sub Screens
        # [RACE SETUP]
        self.race_menu = RaceMenuScreen()
        self.race_menu.requestOpenDriver.connect(lambda: self.stack.setCurrentWidget(self.driver_screen))
        self.race_menu.requestOpenStartLine.connect(lambda: self.stack.setCurrentWidget(self.gps_set_screen))
        self.race_menu.requestOpenSector.connect(lambda: self.stack.setCurrentWidget(self.gps_sector_screen))
        self.race_menu.requestOpenTargetLaps.connect(lambda: self.stack.setCurrentWidget(self.target_laps_screen))
        self.race_menu.requestResetSession.connect(self.requestResetSession.emit)
        self.race_menu.requestBack.connect(self.return_to_settings)

        # ★ ここが消えていた（または読み込まれていなかった）箇所です
        self.driver_screen = DriverSelectScreen()
        if hasattr(self.driver_screen, 'set_current_driver'):
            self.driver_screen.set_current_driver(driver_val)
        self.driver_screen.driverChanged.connect(self.requestDriverChange.emit)
        self.driver_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.race_menu))

        self.gps_set_screen = GpsSetScreen()
        self.gps_set_screen.requestSetLine.connect(self.requestSetStartLine.emit)
        self.gps_set_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.race_menu))

        self.gps_sector_screen = GpsSectorScreen()
        self.gps_sector_screen.requestSetSector.connect(self.requestSetSector.emit)
        self.gps_sector_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.race_menu))

        self.target_laps_screen = TargetLapsScreen()
        self.target_laps_screen.requestSetLaps.connect(self.requestSetTargetLaps.emit)
        self.target_laps_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.race_menu))

        # [MACHINE SETUP]
        self.machine_menu = MachineMenuScreen()
        self.machine_menu.requestOpenLSD.connect(lambda: self.stack.setCurrentWidget(self.lsd_screen))
        self.machine_menu.requestOpenFuel.connect(lambda: self.stack.setCurrentWidget(self.fuel_screen))
        self.machine_menu.requestOpenTire.connect(lambda: self.stack.setCurrentWidget(self.tire_screen))
        self.machine_menu.requestOpenPwm.connect(lambda: self.stack.setCurrentWidget(self.pwm_screen))
        self.machine_menu.requestBack.connect(self.return_to_settings)

        self.lsd_screen = LSDMenuScreen()
        self.lsd_screen.lsdLevelChanged.connect(self.requestLsdChange.emit)
        self.lsd_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.machine_menu))

        self.fuel_screen = FuelResetScreen()
        self.fuel_screen.requestReset.connect(self.requestResetFuel.emit)
        self.fuel_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.machine_menu))

        self.tire_screen = TireSelectScreen()
        if hasattr(self.tire_screen, 'set_current_tire'):
            self.tire_screen.set_current_tire(tire_val)
        self.tire_screen.tireSetChanged.connect(self.requestTireChange.emit)
        self.tire_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.machine_menu))

        self.pwm_screen = PwmCombinedScreen(fan_value=fan_val, pump_value=pump_val)
        self.pwm_screen.fanChanged.connect(self.requestRadiatorFanChange.emit)
        self.pwm_screen.pumpChanged.connect(self.requestWaterPumpChange.emit)

        # [DEVICES]
        self.device_menu = DeviceMenuScreen()
        self.device_menu.requestOpenGoPro.connect(lambda: self.stack.setCurrentWidget(self.gopro_screen))
        self.device_menu.requestBack.connect(self.return_to_settings)

        self.gopro_screen = GoProMenuScreen()
        self.gopro_screen.requestConnect.connect(self.requestGoProConnect.emit)
        self.gopro_screen.requestDisconnect.connect(self.requestGoProDisconnect.emit)
        self.gopro_screen.requestRecStart.connect(self.requestGoProRecStart.emit)
        self.gopro_screen.requestRecStop.connect(self.requestGoProRecStop.emit)
        self.gopro_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.device_menu))

        # [INFO / LOG]
        self.info_menu = InfoMenuScreen()
        self.info_menu.requestOpenMileage.connect(lambda: self.stack.setCurrentWidget(self.mileage_screen))
        self.info_menu.requestBack.connect(self.return_to_settings)

        self.mileage_screen = MileageScreen()
        self.mileage_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.info_menu))

        self.pwm_screen.requestBack.connect(lambda: self.stack.setCurrentWidget(self.machine_menu))

        # Stackに追加
        for w in [self.dashboard, self.settings,
                  self.race_menu, self.driver_screen, self.gps_set_screen, self.gps_sector_screen, self.target_laps_screen,
                  self.machine_menu, self.lsd_screen, self.fuel_screen, self.tire_screen, self.pwm_screen,
                  self.device_menu, self.gopro_screen,
                  self.info_menu, self.mileage_screen]:
            self.stack.addWidget(w)
            self.stack.addWidget(self.dashboard2)

        self.dashboard2.requestReturnToDashboard.connect(self._on_return_to_dashboard)

        layout = QGridLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)
        self.setLayout(layout)


    def keyPressEvent(self, event: QKeyEvent):
        if event.isAutoRepeat():
            return
        key = event.key()
        if key == Qt.Key_Escape:
            print("ESCキーが押されました。アプリを終了します。")
            self.close()
            return
        if config.debug:
            if key in (Qt.Key_Right, Qt.Key_Down):
                self.input_cw()
            elif key in (Qt.Key_Left, Qt.Key_Up):
                self.input_ccw()
            elif key == Qt.Key_Return or key == Qt.Key_Enter:
                self._debug_enter_held = True
                self.input_button_press()
                self.input_enter()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent):
        if event.isAutoRepeat():
            return
        if config.debug:
            key = event.key()
            if key == Qt.Key_Return or key == Qt.Key_Enter:
                self._debug_enter_held = False
                self.input_button_release()
            else:
                super().keyReleaseEvent(event)
        else:
            super().keyReleaseEvent(event)

    def return_to_settings(self):
        self.stack.setCurrentWidget(self.settings)
    
    def return_to_dashboard(self):
        self.stack.setCurrentWidget(self.dashboard)

    # --- 更新メソッド ---
    def updateGoProStatus(self, text: str):
        self.gopro_screen.update_status(text)

    def updateGoProBattery(self, value: int):
        self.dashboard.updateGoProBattery(value)
        self.gopro_screen.update_battery(value)

    def updateDashboard(self, dashMachineInfo, fuel_percentage, tpms_data, gps_data, daily_km=0.0, total_km=0.0):
        current_widget = self.stack.currentWidget()

        if current_widget == self.dashboard:
            self.dashboard.updateDashboard(dashMachineInfo, fuel_percentage, tpms_data)
        elif current_widget == self.gps_set_screen:
            self.gps_set_screen.update_data(gps_data)
        elif current_widget == self.gps_sector_screen:
            self.gps_sector_screen.update_gps_data(gps_data)
        elif current_widget == self.fuel_screen:
            self.fuel_screen.update_fuel(fuel_percentage)
        elif current_widget == self.mileage_screen:
            self.mileage_screen.update_distance(daily_km, total_km)

    # --- 入力ハンドリング ---
    def input_cw(self): self._dispatch_input("CW")
    def input_ccw(self): self._dispatch_input("CCW")
    def input_enter(self): self._dispatch_input("ENTER")
    def input_button_press(self):
        self._button_held = True
        current = self.stack.currentWidget()
        if current == self.dashboard:
            self._enter_accel_timer.start()
        elif current == self.dashboard2:
            self.dashboard2.on_button_press()

    def input_button_release(self):
        self._button_held = False
        self._enter_accel_timer.stop()
        if self.stack.currentWidget() == self.dashboard2:
            self.dashboard2.on_button_release()

    def _on_enter_accel_triggered(self):
        """dashboardで2秒長押し完了 → アクセラモードへ"""
        self._button_held = False
        self.dashboard2.enter_accel_mode()
        self.stack.setCurrentWidget(self.dashboard2)

    def _on_return_to_dashboard(self):
        """アクセラモードで2秒長押し完了 → dashboardへ"""
        self.stack.setCurrentWidget(self.dashboard)

    def _dispatch_input(self, input_type):
        current_widget = self.stack.currentWidget()
        if hasattr(current_widget, "handle_input"):
            if current_widget.handle_input(input_type): return
        
       
        if current_widget == self.dashboard and self._button_held:
            if input_type == "CW":
                self.stack.setCurrentWidget(self.settings)
            elif input_type == "CCW":
                self.stack.setCurrentWidget(self.dashboard2)  # ← 2個目のメーター画面

        elif current_widget == self.dashboard2 and self._button_held:
            if input_type == "CW":
                self.stack.setCurrentWidget(self.dashboard)