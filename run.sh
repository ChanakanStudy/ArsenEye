#!/bin/bash
# เริ่มเว็บแอป ArsenEye: ./run.sh   แล้วเปิด http://localhost:8000
# ให้เครื่องอื่นในวง Wi-Fi เดียวกัน (เช่น บอร์ด) ส่งข้อมูลเข้ามาได้: HOST=0.0.0.0 ./run.sh
set -e
cd "$(dirname "$0")"
VENV=".venv.nosync"   # ชื่อลงท้าย .nosync เพื่อไม่ให้ iCloud ซิงก์ไฟล์ของ Python
if [ ! -x "$VENV/bin/python" ]; then
  echo "กำลังติดตั้งครั้งแรก (ใช้เวลา 1–2 นาที)…"
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q --upgrade pip
  "$VENV/bin/pip" install -q -r requirements.txt
fi
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "พอร์ต $PORT ถูกใช้อยู่ (อาจเปิด ArsenEye ค้างไว้ในหน้าต่างอื่น)"
  echo "  • ถ้าเป็น ArsenEye ที่เปิดอยู่แล้ว ใช้ต่อได้เลยที่ http://localhost:$PORT"
  echo "  • หรือปิดตัวเดิมด้วย Ctrl+C ในหน้าต่างนั้น / ใช้พอร์ตอื่น: PORT=8001 ./run.sh"
  exit 1
fi
echo "ArsenEye พร้อมใช้งานที่ http://localhost:$PORT  (กด Ctrl+C เพื่อหยุด)"
( sleep 1.5 && open "http://localhost:$PORT" >/dev/null 2>&1 || true ) &
exec "$VENV/bin/uvicorn" app.main:app --host "$HOST" --port "$PORT" ${RELOAD:+--reload}
