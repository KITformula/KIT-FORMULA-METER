import json
import logging
import time
from typing import Any, Optional

import paho.mqtt.client as mqtt

from src.models.models import DashMachineInfo, GearType
from src.telemetry.sender_interface import TelemetrySender
from src.util import config

logger = logging.getLogger(__name__)


class MqttTelemetrySender(TelemetrySender):

    def __init__(self):
        unique_id = f"pi-telemetry-{config.machineId}-{int(time.time() * 1000)}"
        self.client = mqtt.Client(client_id=unique_id, clean_session=True)
        self.is_connected = False
        self._setup_client()

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            logger.info("MQTT Broker Connected successfully.")
            self.is_connected = True
        else:
            logger.error(f"MQTT Connection Failed. Return code: {rc}")
            self.is_connected = False

    def _on_disconnect(self, client, userdata, rc):
        self.is_connected = False
        if rc != 0:
            logger.warning("MQTT Disconnected unexpectedly. Attempting to reconnect...")

    def _setup_client(self):
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.will_set(
            f"{config.MQTT_TOPIC}/status",
            payload=f"Machine {config.machineId} Disconnected",
            qos=1,
            retain=False,
        )

    def start(self) -> None:
        try:
            self.client.connect(
                config.MQTT_BROKER_URL,
                config.MQTT_BROKER_PORT,
                keepalive=config.MQTT_KEEP_ALIVE_SEC,
            )
            self.client.loop_start()
            logger.info("MQTT loop started.")
        except Exception as e:
            logger.error(f"Failed to start MQTT connection: {e}")

    def stop(self) -> None:
        if self.is_connected:
            self.client.loop_stop()
            self.client.disconnect()
            logger.info("MQTT connection stopped.")

    def send(self, info: DashMachineInfo, fuel_percent: float, tpms_data: dict, gps_data: Optional[dict] = None) -> None:
        if not self.is_connected:
            return

        def safe_val(val):
            try:
                return float(val)
            except (TypeError, ValueError):
                return 0.0

        payload_data: dict[str, Any] = {}

        # --- 基本データ ---
        payload_data["rpm"] = int(safe_val(getattr(info, "rpm", 0)))
        payload_data["spd"] = safe_val(getattr(info, "speed", 0))

        gear_type = (
            getattr(info.gearVoltage, "gearType", GearType.NEUTRAL)
            if hasattr(info, "gearVoltage")
            else GearType.NEUTRAL
        )
        payload_data["gr"] = 0 if gear_type == GearType.NEUTRAL else int(safe_val(gear_type.value))

        # --- センサーデータ ---
        payload_data["wt"] = round(safe_val(getattr(info, "waterTemp", 0)), 1)
        payload_data["ot"] = round(safe_val(getattr(info, "oilTemp", 0)), 1)
        payload_data["tp"] = round(safe_val(getattr(info, "throttlePosition", 0)), 1)

        oil_press_obj = getattr(info, "oilPress", None)
        payload_data["op"] = round(safe_val(oil_press_obj.oilPress), 2) if (oil_press_obj and hasattr(oil_press_obj, "oilPress")) else 0.0

        payload_data["v"] = round(safe_val(getattr(info, "batteryVoltage", 0)), 1)

        # --- ラップタイム関連 ---
        payload_data["lc"] = int(safe_val(getattr(info, "lapCount", 0)))
        payload_data["clt"] = round(safe_val(getattr(info, "currentLapTime", 0)), 3)
        payload_data["ltd"] = round(safe_val(getattr(info, "lapTimeDiff", 0)), 3)

        # --- エンジン追加センサー ---
        payload_data["lam"] = round(safe_val(getattr(info, "lambda1", 0)), 3)
        payload_data["map"] = round(safe_val(getattr(info, "manifoldPressure", 0)), 2)
        payload_data["aux5"] = int(safe_val(getattr(info, "aux5DutyCycle", 0)))
        payload_data["fan"] = int(safe_val(getattr(info, "radiatorFan", 0)))
        payload_data["pump"] = int(safe_val(getattr(info, "waterPump", 0)))

        # --- 燃料 ---
        payload_data["fp"] = round(fuel_percent, 2)

        # --- GPS ---
        gps = gps_data or {}
        payload_data["lat"] = round(safe_val(gps.get("latitude", 0)), 7)
        payload_data["lon"] = round(safe_val(gps.get("longitude", 0)), 7)

        # --- TPMS ---
        for wheel, data in tpms_data.items():
            wheel_key = wheel.lower()
            payload_data[f"t_{wheel_key}_p"] = round(safe_val(data.get("pressure_psi", 0)), 2)
            payload_data[f"t_{wheel_key}_t"] = round(safe_val(data.get("temperature_c", 0)), 1)

        try:
            payload = json.dumps(payload_data, separators=(",", ":"))
            self.client.publish(config.MQTT_TOPIC, payload, qos=0)
        except Exception as e:
            logger.error(f"MQTT Publish Failed: {e}")
