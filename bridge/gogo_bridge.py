"""ตัวอย่างสคริปต์เชื่อม GoGo Board → เว็บแอป ArsenEye

แนวคิด: GoGo Board ส่งผลแต่ละรอบเป็นข้อความหนึ่งบรรทัดทางพอร์ต USB/Serial
สคริปต์นี้อ่านบรรทัดนั้น แปลงเป็น JSON แล้วส่งไปที่ POST /api/runs

⚠️ รูปแบบข้อความด้านล่างเป็นเพียงตัวอย่าง ต้องปรับฟังก์ชัน parse_line()
   ให้ตรงกับสิ่งที่โปรแกรมบนบอร์ดส่งออกมาจริง

ตัวอย่างข้อความ (คั่นด้วย ,):
    RUN,AE-2569-001,27.4,0.112,0.164,0.041,VALID,
    RUN,AE-2569-002,34.1,,,,RETRY,TEMP_OUT_OF_RANGE

วิธีใช้:
    .venv.nosync/bin/python bridge/gogo_bridge.py --port /dev/tty.usbmodem1101
    .venv.nosync/bin/python bridge/gogo_bridge.py --demo        # ทดสอบโดยไม่ต่อบอร์ด
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import warnings
from typing import Optional

warnings.filterwarnings("ignore", message="urllib3 v2 only supports OpenSSL")
import requests  # noqa: E402

REASONS = {  # รหัสสั้นจากบอร์ด → ข้อความภาษาไทย
    "POSITION": "แท่น Cuvette ไม่อยู่ในตำแหน่ง (IR Proximity)",
    "TEMP_OUT_OF_RANGE": "อุณหภูมิอ่างควบคุมไม่อยู่ในช่วงทดลอง",
    "LIGHT": "ภาพอ้างอิงสว่างหรือมืดเกินเกณฑ์",
    "OUT_OF_CAL": "ค่าดัชนีอยู่นอกช่วงสอบเทียบ",
    "NO_DATA": "ข้อมูลส่งกลับไม่ครบ",
}


def num(s: str) -> Optional[float]:
    s = s.strip()
    return float(s) if s else None


def parse_line(line: str) -> Optional[dict]:
    parts = line.strip().split(",")
    if len(parts) < 7 or parts[0] != "RUN":
        return None
    _, code, temp, a_u, a_o, a_r, status, *rest = parts
    reason = rest[0].strip() if rest else ""
    return {
        "sample_code": code.strip(),
        "temperature_c": num(temp),
        "a_u": num(a_u), "a_o": num(a_o), "a_r": num(a_r),
        "qc_status": status.strip().upper(),
        "qc_reason": REASONS.get(reason, reason),
        "color_channel": "R",
    }


def send(api: str, payload: dict, token: str = "") -> None:
    headers = {"X-API-Key": token} if token else {}
    r = requests.post(f"{api}/api/runs", json=payload, headers=headers, timeout=10)
    if r.ok:
        d = r.json()
        print(f"✓ บันทึกรอบ #{d['id']} ของ {payload['sample_code']}: {d['qc_status']} · {d['level_label']}")
    else:
        print(f"✗ ส่งไม่สำเร็จ ({r.status_code}): {r.text}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description="ส่งผลจาก GoGo Board เข้าเว็บแอป ArsenEye")
    ap.add_argument("--port", help="พอร์ต serial เช่น /dev/tty.usbmodem1101 หรือ COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--api", default=os.environ.get("ARSENEYE_API", "http://localhost:8000"))
    ap.add_argument("--token", default=os.environ.get("ARSENEYE_TOKEN", ""))
    ap.add_argument("--demo", action="store_true", help="ส่งข้อมูลทดสอบ 2 บรรทัดโดยไม่ต่อบอร์ด")
    ap.add_argument("--list", action="store_true", help="แสดงพอร์ต serial ที่พบ")
    args = ap.parse_args()

    if args.list:
        from serial.tools import list_ports
        for p in list_ports.comports():
            print(p.device, "-", p.description)
        return

    if args.demo:
        for line in ["RUN,BRIDGE-TEST-001,27.4,0.112,0.164,0.041,VALID,",
                     "RUN,BRIDGE-TEST-001,34.1,,,,RETRY,TEMP_OUT_OF_RANGE"]:
            print(">", line)
            send(args.api, parse_line(line), args.token)
        return

    if not args.port:
        ap.error("ต้องระบุ --port (ใช้ --list เพื่อดูพอร์ตที่มี)")

    import serial

    print(f"กำลังฟังพอร์ต {args.port} → {args.api}  (กด Ctrl+C เพื่อหยุด)")
    with serial.Serial(args.port, args.baud, timeout=1) as ser:
        while True:
            try:
                line = ser.readline().decode("utf-8", errors="replace").strip()
            except serial.SerialException as e:
                print("พอร์ตขาดการเชื่อมต่อ:", e, file=sys.stderr)
                time.sleep(2)
                continue
            if not line:
                continue
            print(">", line)
            payload = parse_line(line)
            if payload:
                try:
                    send(args.api, payload, args.token)
                except requests.RequestException as e:
                    print("ติดต่อเว็บแอปไม่ได้:", e, file=sys.stderr)


if __name__ == "__main__":
    main()
