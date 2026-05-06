import logging
import threading
import time
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal

logger = logging.getLogger(__name__)

GOPRO_BASE_URL = "http://172.29.157.51:8080"


def _http_get(path: str, timeout: float = 5.0) -> bool:
    url = f"{GOPRO_BASE_URL}{path}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            logger.info(f"HTTP GET {url} -> {resp.status}")
            return resp.status == 200
    except Exception as e:
        logger.warning(f"HTTP GET {url} failed: {e}")
        return False


class GoProWorker(QObject):
    status_changed = pyqtSignal(str)
    connection_success = pyqtSignal(bool)
    battery_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.thread = None
        self._keep_running = False
        self._is_busy = False

    def start_connection(self):
        self.status_changed.emit("Ready (Ethernet)")
        self.connection_success.emit(True)

    def stop(self):
        self.status_changed.emit("Disconnected")
        self.connection_success.emit(False)

    def send_command_record_start(self):
        if self._is_busy:
            return
        threading.Thread(target=self._do_record_start, daemon=True).start()

    def send_command_record_stop(self):
        if self._is_busy:
            return
        threading.Thread(target=self._do_record_stop, daemon=True).start()

    def _do_record_start(self):
        self._is_busy = True
        self.status_changed.emit("REC: Starting...")
        _http_get("/gopro/camera/control/wired_usb?p=0")
        time.sleep(0.1)
        _http_get("/gopro/camera/control/wired_usb?p=1")
        time.sleep(0.1)
        _http_get("/gopro/camera/shutter/stop")
        time.sleep(0.1)
        ok = _http_get("/gopro/camera/shutter/start")
        if ok:
            self.status_changed.emit("Recording!")
        else:
            self.status_changed.emit("REC Start Failed")
        self._is_busy = False

    def _do_record_stop(self):
        self._is_busy = True
        self.status_changed.emit("REC: Stopping...")
        ok = _http_get("/gopro/camera/shutter/stop")
        time.sleep(0.1)
        if ok:
            self.status_changed.emit("Ready")
        else:
            self.status_changed.emit("REC Stop Failed")
        self._is_busy = False