import logging
import threading
import time
import urllib.request
import urllib.error

from PyQt5.QtCore import QObject, pyqtSignal

logger = logging.getLogger(__name__)

GOPRO_BASE_URL = "http://172.29.157.51:8080"


def _http_get(path: str, timeout: float = 5.0) -> bool:
    """GoPro Open API へ GET リクエストを送る。成功で True を返す。"""
    url = f"{GOPRO_BASE_URL}{path}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            logger.info(f"HTTP GET {url} -> {resp.status}")
            return resp.status == 200
    except Exception as e:
        logger.warning(f"HTTP GET {url} failed: {e}")
        return False


class GoProWorker(QObject):
    # ── BLE版と完全に同じシグナル ──
    status_changed = pyqtSignal(str)
    connection_success = pyqtSignal(bool)
    battery_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.thread = None
        self._keep_running = False

    # ── BLE版と完全に同じ公開メソッド ──

    def start_connection(self):
        """接続開始（UI の Connect ボタンから呼ばれる）"""
        if self.thread and self.thread.is_alive():
            return
        self._keep_running = True
        self.thread = threading.Thread(target=self._connect_loop, daemon=True)
        self.thread.start()

    def stop(self):
        """切断（UI の Disconnect ボタンから呼ばれる）"""
        logger.info(">>> GoProWorker(Ethernet): STOP SIGNAL RECEIVED <<<")
        self._keep_running = False
        self.status_changed.emit("Disconnected")
        self.connection_success.emit(False)

    def send_command_record_start(self):
        """録画開始（エンジン起動時などに呼ばれる）"""
        threading.Thread(target=self._do_record_start, daemon=True).start()

    def send_command_record_stop(self):
        """録画停止（エンジン停止時などに呼ばれる）"""
        threading.Thread(target=self._do_record_stop, daemon=True).start()

    # ── 内部メソッド ──

    def _connect_loop(self):
        """
        接続確立シーケンス。
        1. Wired USB 制御をリセット（off → on）
        2. 録画停止で状態をクリーン化
        3. バッテリー取得して Connected を通知
        接続できなければリトライを繰り返す。
        """
        while self._keep_running:
            self.status_changed.emit("Connecting...")
            logger.info("GoPro(Ethernet): Attempting connection...")

            # Step1: Wired USB 制御リセット
            _http_get("/gopro/camera/control/wired_usb?p=0")
            time.sleep(0.5)
            ok = _http_get("/gopro/camera/control/wired_usb?p=1")

            if not self._keep_running:
                return

            if not ok:
                self.status_changed.emit("Not Found / Retrying")
                logger.warning("GoPro not reachable, retrying in 3s...")
                time.sleep(3.0)
                continue

            # Step2: 録画停止でクリーン化
            _http_get("/gopro/camera/shutter/stop")
            time.sleep(0.3)

            # Step3: バッテリー取得
            battery = self._get_battery()
            if battery is not None:
                self.battery_changed.emit(battery)
                self.status_changed.emit(f"Connected! Bat:{battery}%")
            else:
                self.status_changed.emit("Connected!")

            self.connection_success.emit(True)
            logger.info("GoPro(Ethernet): Connection established.")

            # Step4: 接続直後に録画開始シーケンスを実行
            time.sleep(0.5)
            self._do_record_start()

            # 接続維持（stopが呼ばれるまで待機）
            while self._keep_running:
                time.sleep(5.0)
                # ハートビート: バッテリー確認
                if self._keep_running:
                    bat = self._get_battery()
                    if bat is not None:
                        self.battery_changed.emit(bat)
                    else:
                        # 疎通切れ → 再接続へ
                        logger.warning("GoPro(Ethernet): Heartbeat failed, reconnecting...")
                        self.status_changed.emit("Error / Retrying...")
                        self.connection_success.emit(False)
                        time.sleep(2.0)
                        break

        self.status_changed.emit("Disconnected")

    def _do_record_start(self):
        """録画開始シーケンス（4コマンド）"""
        self.status_changed.emit("REC: Starting...")

        _http_get("/gopro/camera/control/wired_usb?p=0")
        time.sleep(0.5)
        _http_get("/gopro/camera/control/wired_usb?p=1")
        time.sleep(0.5)
        _http_get("/gopro/camera/shutter/stop")
        time.sleep(0.3)
        ok = _http_get("/gopro/camera/shutter/start")

        if ok:
            self.status_changed.emit("Recording!")
            logger.info("GoPro(Ethernet): Recording started.")
        else:
            self.status_changed.emit("REC Start Failed")
            logger.error("GoPro(Ethernet): Failed to start recording.")

    def _do_record_stop(self):
        """録画停止シーケンス"""
        self.status_changed.emit("REC: Stopping...")
        ok = _http_get("/gopro/camera/shutter/stop")
        if ok:
            self.status_changed.emit("Ready")
            logger.info("GoPro(Ethernet): Recording stopped.")
        else:
            self.status_changed.emit("REC Stop Failed")
            logger.error("GoPro(Ethernet): Failed to stop recording.")

    def _get_battery(self) -> int | None:
        """バッテリー残量を取得して返す（失敗時は None）"""
        try:
            url = f"{GOPRO_BASE_URL}/gopro/camera/state"
            with urllib.request.urlopen(url, timeout=5.0) as resp:
                if resp.status == 200:
                    import json
                    data = json.loads(resp.read().decode())
                    # GoPro Open API: status[70] = battery percentage
                    battery = data.get("status", {}).get("70")
                    if battery is not None:
                        return int(battery)
        except Exception as e:
            logger.warning(f"Battery fetch failed: {e}")
        return None