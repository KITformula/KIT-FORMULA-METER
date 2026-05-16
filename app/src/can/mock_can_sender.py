import math
import threading
import time
import zlib
from typing import List

import can
from src.util import config  # 係数取得のためにimport

class MockMachine:
    """
    MoTeC Set 3 プロトコルに基づいて、擬似的な車両データを保持・生成するクラス。
    """

    def __init__(self):
        self.rpm: int = 0
        self.throttlePosition: float = 0.0
        self.manifoldPressure: float = 101.3
        self.engineTemperature: float = 90.0
        self.lambda1: float = 1.000
        self.oilTemperature: float = 100.0
        self.oilPressure: float = 4.5
        self.gearVoltage: float = 2.5
        self.batteryVoltage: float = 13.8
        self.fuelPressure: float = 30.0
        
        # 16bitのRaw値 (ECUが送ってくる値をシミュレート)
        self.fuelUsedRaw: int = 0

    def to_motec_set3_messages(self) -> List[can.Message]:
        packet = bytearray(176)

        # Header
        packet[0:3] = [0x82, 0x81, 0x80]
        packet[3] = 84

        try:
            packet[4:6] = (self.rpm & 0xFFFF).to_bytes(2, "big")
            packet[6:8] = (round(self.throttlePosition * 10) & 0xFFFF).to_bytes(2, "big")
            
            # Manifold Pressure (0.1 kPa)
            packet[8:10] = (round(self.manifoldPressure * 10) & 0xFFFF).to_bytes(2, "big")
            
            packet[12:14] = (round(self.engineTemperature * 10) & 0xFFFF).to_bytes(2, "big")
            
            # Lambda 1 (0.001 La)
            packet[14:16] = (round(self.lambda1 * 1000) & 0xFFFF).to_bytes(2, "big")
            
            packet[24:26] = (round(self.fuelPressure * 10) & 0xFFFF).to_bytes(2, "big")
            packet[30:32] = (round(self.gearVoltage * 1000) & 0xFFFF).to_bytes(2, "big")  # 0.001V/bit
            packet[43:45] = (round(self.oilPressure * 10) & 0xFFFF).to_bytes(2, "big")
            packet[45:47] = (round(self.oilTemperature * 10) & 0xFFFF).to_bytes(2, "big")
            packet[48:50] = (round(self.batteryVoltage * 100) & 0xFFFF).to_bytes(2, "big")

            # Fuel Used (Bytes 92:93)
            # 16bit int (0-65535)
            packet[92:94] = (self.fuelUsedRaw & 0xFFFF).to_bytes(2, "big")

        except Exception as e:
            print(f"Error packing data: {e}")
            return []

        data_to_check = packet[:172]
        calculated_crc = zlib.crc32(data_to_check)
        packet[172:176] = calculated_crc.to_bytes(4, "big")

        messages = []
        for i in range(22):
            start = i * 8
            end = start + 8
            data_chunk = packet[start:end]
            msg = can.Message(
                arbitration_id=0xE8,
                is_extended_id=False,
                data=data_chunk,
            )
            messages.append(msg)

        return messages


class MockCanSender:
    def __init__(self) -> None:
        self.bus = can.Bus(channel="debug", interface="virtual")
        self.machine = MockMachine()
        
        # 内部計算用の積算燃料 (mL)
        self.simulated_total_fuel_ml = 0.0
        
        # タイムステップ計算用
        self.last_update_time = time.time()

    def __del__(self) -> None:
        self.bus.shutdown()

    def updateMachine(self):
        now = time.time()
        dt = now - self.last_update_time
        self.last_update_time = now

        t = now  # 秒単位の時刻

        # 全パラメータ 10秒周期 (2π/10 ≈ 0.628)、位相を1ずつずらして同時ピークを回避
        F = 0.628

        # RPM: 0〜14500
        self.machine.rpm = int(7250 + 7250 * math.sin(t * F + 0))

        # TPS: 0〜100%
        self.machine.throttlePosition = round(50 + 50 * math.sin(t * F + 1), 1)

        # 水温: 50〜125°C（LOW<60, MIDDLE<100, WARNING<118, HIGH>=118 を全通過）
        self.machine.engineTemperature = round(87.5 + 37.5 * math.sin(t * F + 2), 1)

        # 油温: 90〜150°C（LOW<120, HIGH>=140 を全通過）
        self.machine.oilTemperature = round(120 + 30 * math.sin(t * F + 3), 1)

        # 油圧: RPMに比例して 0〜250 kPa
        rpm_ratio = max(0.0, self.machine.rpm / 14500.0)
        self.machine.oilPressure = round(250 * rpm_ratio, 1)

        # ギア: RPMに応じた正確な電圧（N〜6速を全通過）
        # EACH_VOLTAGES = [3.58, 2.04, 1.54, 1.19, 0.94, 0.65, 0.37] (N,1,2,3,4,5,6)
        rpm = self.machine.rpm
        if rpm < 1500:
            self.machine.gearVoltage = 3.58    # N
        elif rpm < 4000:
            self.machine.gearVoltage = 2.04    # 1速
        elif rpm < 5500:
            self.machine.gearVoltage = 1.54    # 2速
        elif rpm < 7000:
            self.machine.gearVoltage = 1.19    # 3速
        elif rpm < 8500:
            self.machine.gearVoltage = 0.94    # 4速
        elif rpm < 10000:
            self.machine.gearVoltage = 0.65    # 5速
        else:
            self.machine.gearVoltage = 0.37    # 6速

        # バッテリー: 10.0〜15.0V（LOW<11V を含む全レンジ）
        self.machine.batteryVoltage = round(12.5 + 2.5 * math.sin(t * F + 4), 2)

        # 燃料圧力: 0〜400 kPa（LOW<50 を含む）
        self.machine.fuelPressure = round(200 + 200 * math.sin(t * F + 5), 1)

        # 吸気圧: 30〜150 kPa
        self.machine.manifoldPressure = round(90 + 60 * math.sin(t * F + 6), 1)

        # Lambda: 0.70〜1.30（リッチ〜リーン全域）
        self.machine.lambda1 = round(1.0 + 0.3 * math.sin(t * F + 7), 3)

        # 燃料消費シミュレーション
        rpm_factor = (self.machine.rpm / 15000.0) * 8.0
        tps_factor = (self.machine.throttlePosition / 100.0) * 2.0
        base_flow = 0.2
        current_flow_ml_sec = base_flow + rpm_factor + tps_factor
        consumed_this_step = current_flow_ml_sec * dt
        self.simulated_total_fuel_ml += consumed_this_step

        if config.FUEL_USED_SCALING > 0:
            raw_value = int(self.simulated_total_fuel_ml / config.FUEL_USED_SCALING)
        else:
            raw_value = int(self.simulated_total_fuel_ml)
        self.machine.fuelUsedRaw = raw_value % 65536

    def sendEvery(self):
        while True:
            self.updateMachine()
            messages_to_send = self.machine.to_motec_set3_messages()

            for msg in messages_to_send:
                self.bus.send(msg)
                time.sleep(0.0005)

            # 更新頻度 (20Hz)
            time.sleep(0.05)

    def start(self):
        t = threading.Thread(target=self.sendEvery)
        t.setDaemon(True)
        t.start()