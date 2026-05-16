import json
import logging
import threading
import time
import queue
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime
from src.models.models import DashMachineInfo
from src.telemetry.sender_interface import TelemetrySender
from src.util import config

logger = logging.getLogger(__name__)

TIRES = ["Dry 1", "Dry 2", "Dry 3", "Dry 4", "Dry 5", "Wet 1", "Wet 2"]
TIRE_DIST_FILE = "tire_distance_state.json"

# Sheet3 の固定レイアウト (1-indexed)
#  Row 1 : Total Distance | XXXX.X
#  Row 2 : (blank)
#  Row 3 : TIRE DISTANCES
#  Row 4 : Dry 1  | XX.X
#  ...
#  Row 10: Wet 2  | XX.X
#  Row 11: (blank)
#  Row 12: Date   | Daily(km)   ← ヘッダー
#  Row 13+: 日付データ（1日1行、上書き更新）
DAILY_HEADER_ROW = 12
DAILY_DATA_START = 13


class GoogleSheetsSender(TelemetrySender):
    def __init__(
        self, json_keyfile="service_account.json", spreadsheet_name="KIT_FORMULA_Log_2026"
    ):
        self.json_keyfile = json_keyfile
        self.spreadsheet_name = spreadsheet_name
        self.client = None
        self.sheet = None
        self.sheet3 = None

        self._tire_distances = self._load_tire_distances()

        self.queue = queue.Queue()
        self.running = True

        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    # ------------------------------------------------------------------ #
    #  タイヤ別走行距離の永続化                                             #
    # ------------------------------------------------------------------ #
    def _load_tire_distances(self) -> dict:
        try:
            with open(TIRE_DIST_FILE, "r") as f:
                data = json.load(f)
            return data.get("tire_distances", {t: 0.0 for t in TIRES})
        except Exception:
            return {t: 0.0 for t in TIRES}

    def _save_tire_distances(self):
        try:
            with open(TIRE_DIST_FILE, "w") as f:
                json.dump({"tire_distances": self._tire_distances}, f, indent=2)
        except Exception as e:
            logger.warning(f"tire_distance_state save failed: {e}")

    # ------------------------------------------------------------------ #
    #  接続                                                                #
    # ------------------------------------------------------------------ #
    def _connect(self):
        try:
            scope = [
                "https://spreadsheets.google.com/feeds",
                "https://www.googleapis.com/auth/drive",
                "https://www.googleapis.com/auth/drive.file",
            ]
            creds = ServiceAccountCredentials.from_json_keyfile_name(
                self.json_keyfile, scope
            )
            self.client = gspread.authorize(creds)
            spreadsheet = self.client.open(self.spreadsheet_name)
            self.sheet = spreadsheet.sheet1
            try:
                self.sheet3 = spreadsheet.get_worksheet(2)
            except Exception:
                self.sheet3 = None
                logger.warning("Sheet3 (Mileage) not found. Create a 3rd sheet in the spreadsheet.")
            logger.info(f"Google Sheets '{self.spreadsheet_name}' Connected successfully.")
            return True
        except Exception as e:
            logger.error(f"Google Sheets Connection Failed: {e}")
            self.client = None
            self.sheet = None
            self.sheet3 = None
            return False

    # ------------------------------------------------------------------ #
    #  公開API                                                             #
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.running = False

    def send(self, info: DashMachineInfo, fuel_percent: float, tpms_data: dict) -> None:
        """Sheet1 へラップデータを送信する"""
        finished_lap_num = info.lapCount - 1
        if finished_lap_num < 1:
            return

        now = datetime.now()
        fuel_ml = round(fuel_percent / 100.0 * config.INITIAL_FUEL_ML)
        self.queue.put({
            "type": "lap",
            "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
            "driver": info.driver,
            "tire": getattr(info, "tireSet", "Unknown"),
            "fuel_ml": fuel_ml,
            "lap": finished_lap_num,
            "total_time": info.lastLapTime,
            "sector_times": info.sector_times.copy(),
            "sector_diffs": info.sector_diffs.copy(),
        })

    def send_mileage(
        self,
        driver: str,
        tire: str,
        daily_km: float,
        total_km: float,
        delta_km: float,
    ) -> None:
        """Sheet3 へ走行距離データを送信する。
        delta_km: 前回のラップ完了時からの増分距離 (km)
        """
        # タイヤ別距離をメインスレッドで即座に積算・保存
        if tire not in self._tire_distances:
            self._tire_distances[tire] = 0.0
        self._tire_distances[tire] = round(
            self._tire_distances[tire] + max(0.0, delta_km), 3
        )
        self._save_tire_distances()

        now = datetime.now()
        self.queue.put({
            "type": "mileage",
            "date": now.strftime("%Y-%m-%d"),
            "driver": driver,
            "tire": tire,
            "daily_km": round(daily_km, 3),
            "total_km": round(total_km, 3),
            "tire_distances": dict(self._tire_distances),  # スナップショット
        })

    # ------------------------------------------------------------------ #
    #  ワーカースレッド                                                     #
    # ------------------------------------------------------------------ #
    def _worker_loop(self):
        logger.info("Sheet Worker Started.")

        while self.running:
            try:
                try:
                    data = self.queue.get(timeout=1.0)
                except queue.Empty:
                    continue

                sent_success = False
                while not sent_success and self.running:
                    try:
                        if self.client is None or self.sheet is None:
                            logger.info("Connecting to Google Sheets...")
                            if not self._connect():
                                time.sleep(5)
                                continue

                        if data.get("type") == "mileage":
                            self._write_mileage(data)
                        else:
                            self._write_lap(data)

                        sent_success = True
                        self.queue.task_done()

                    except Exception as e:
                        logger.warning(f"Sheet Write Error: {e}. Retrying in 5s...")
                        self.client = None
                        self.sheet = None
                        self.sheet3 = None
                        time.sleep(5)

            except Exception as e:
                logger.error(f"Worker Loop Error: {e}")

    # ------------------------------------------------------------------ #
    #  Sheet1 書き込み                                                     #
    # ------------------------------------------------------------------ #
    def _write_lap(self, data: dict):
        """Sheet1 にラップデータを書き込む（最新が上）"""
        total_time_val = round(data["total_time"], 3) if data["total_time"] else ""
        row_data = [
            data["datetime"],
            data["driver"],
            data["tire"],
            data["fuel_ml"],
            data["lap"],
            total_time_val,
        ]

        all_keys = list(data["sector_times"].keys())
        int_keys = [k for k in all_keys if isinstance(k, int)]
        sorted_keys = sorted([k for k in int_keys if k != 0])
        if 0 in int_keys:
            sorted_keys.append(0)

        for idx in sorted_keys:
            row_data.append(round(data["sector_times"][idx], 3))
            row_data.append(
                round(data["sector_diffs"][idx], 3) if idx in data["sector_diffs"] else ""
            )

        try:
            if not self.sheet.acell("A1").value:
                headers = ["Date", "Driver", "Tire", "Fuel(mL)", "Lap", "Total"]
                for idx in sorted_keys:
                    name = "Final" if idx == 0 else f"S{idx}"
                    headers.extend([name, f"{name}_Diff"])
                self.sheet.insert_row(headers, index=1)
        except Exception:
            pass

        self.sheet.insert_row(row_data, index=2)
        logger.info(f"Sheet1: Lap {data['lap']} logged - SUCCESS")

    # ------------------------------------------------------------------ #
    #  Sheet3 書き込み                                                     #
    # ------------------------------------------------------------------ #
    def _write_mileage(self, data: dict):
        """Sheet3 を更新する。
        上部（固定）: 総走行距離・タイヤ別走行距離を上書き
        下部（日別）: 今日の行を探して上書き、なければ末尾に追記
        """
        if self.sheet3 is None:
            logger.warning("Sheet3 is None. Skipping mileage write.")
            return

        total_km = data["total_km"]
        daily_km = data["daily_km"]
        today = data["date"]
        tire_distances = data["tire_distances"]

        # --- 上部サマリーを一括上書き (rows 1-10) ---
        summary_block = [
            ["Total Distance", f"{total_km:.3f} km"],
            ["", ""],
            ["TIRE DISTANCES", ""],
        ]
        for t in TIRES:
            summary_block.append([t, round(tire_distances.get(t, 0.0), 3)])

        self.sheet3.update("A1", summary_block)

        # --- 日別ログセクション ---
        # ヘッダー行を確認・書き込み
        header_val = self.sheet3.acell(f"A{DAILY_HEADER_ROW}").value
        if header_val != "Date":
            self.sheet3.update(f"A{DAILY_HEADER_ROW}", [["Date", "Daily(km)"]])

        # 今日の行を検索して上書き、なければ末尾追記
        col_a = self.sheet3.col_values(1)  # 列Aの全値（0-indexed list）
        today_row = None
        for i in range(DAILY_DATA_START - 1, len(col_a)):
            if col_a[i] == today:
                today_row = i + 1  # gspreadは1-indexed
                break

        if today_row:
            self.sheet3.update(f"A{today_row}", [[today, daily_km]])
        else:
            self.sheet3.insert_row([today, daily_km], index=DAILY_DATA_START)

        logger.info(
            f"Sheet3: Total={total_km:.1f}km | {data['tire']}={tire_distances.get(data['tire'], 0):.1f}km | Today={daily_km:.1f}km"
        )
