"""ตัวช่วยคำนวณตำแหน่งสำหรับ "ไม้วัด" บนหน้าเว็บ

- gauge(run): ไม้วัดความเข้มข้น 0–20 µg/L (ขีดเกณฑ์ที่ 5 และ 10)
- mechanism(run): ไม้วัด A* ที่ปักหมุด U / O / R บนสเกลเดียว และวงเล็บ ΔA* ระหว่างหมุด
"""
from __future__ import annotations

import math
import re
from typing import Optional

from . import chem

GAUGE_MAX = 20.0
GAUGE_LABELS = [0, 5, 10, 15, 20]
# ช่วงของแต่ละระดับบนไม้วัด (เป็น % ของความยาว)
ZONES = {
    "low": (0.0, chem.NEAR_LIMIT_UG_L / GAUGE_MAX * 100),
    "near": (chem.NEAR_LIMIT_UG_L / GAUGE_MAX * 100, (chem.ARSENIC_LIMIT_UG_L - chem.NEAR_LIMIT_UG_L) / GAUGE_MAX * 100),
    "high": (chem.ARSENIC_LIMIT_UG_L / GAUGE_MAX * 100, (GAUGE_MAX - chem.ARSENIC_LIMIT_UG_L) / GAUGE_MAX * 100),
}


def hidden_reason(run) -> str:
    """เหตุผลสั้นๆ ที่ไม่แสดงตัวเลข µg/L (แสดงให้เห็นบนหน้าเว็บ ไม่ซ่อนใน tooltip)"""
    if run is None or run.conc_shown:
        return ""
    r = run.level_reason or ""
    if "QC" in r:
        return "ไม่ผ่าน QC" if run.qc_status == "INVALID" else "บอร์ดสั่งวัดซ้ำ"
    if "นอกช่วง" in r:
        return "นอกช่วงกราฟสอบเทียบ"
    if "ยังไม่ผ่านการยืนยัน" in r:
        return "กราฟสอบเทียบยังไม่ยืนยัน"
    if "LOQ" in r or "ขีดจำกัด" in r:
        return "ต่ำกว่าขีดจำกัดการวัด (LOQ)"
    if "ยังไม่ได้ตั้งกราฟ" in r:
        return "ยังไม่มีกราฟสอบเทียบ"
    if "ครบ" in r:
        return "ค่าดัชนีไม่ครบสามช่อง"
    return r


def gauge(run) -> dict:
    labels = [{"v": v, "pct": v / GAUGE_MAX * 100, "mark": v in (chem.NEAR_LIMIT_UG_L, chem.ARSENIC_LIMIT_UG_L)}
              for v in GAUGE_LABELS]
    if run is None or run.level not in ZONES:
        return {"state": "unknown", "level": "unknown", "labels": labels, "reason": hidden_reason(run)}
    base = {"level": run.level, "labels": labels, "reason": hidden_reason(run)}
    if run.conc_shown and run.conc_estimate is not None:
        v = run.conc_estimate
        pct = max(0.0, min(100.0, v / GAUGE_MAX * 100))
        edge = "edge-l" if pct < 6 else ("edge-r" if pct > 94 else "")
        return {**base, "state": "pointer", "pct": round(pct, 2), "edge": edge, "text": f"{v:.1f}"}
    if run.level == "high" and run.conc_estimate is not None and run.conc_estimate > GAUGE_MAX:
        # เกินสเกล: ชี้ที่ปลายไม้วัดโดยไม่บอกตัวเลข (ตัวเลขไม่ได้รับอนุญาตให้แสดง)
        # ใช้ขอบเขตเดียวกับป้ายระดับ (เช่น "> 40" เมื่อเกินช่วงสอบเทียบ) เพื่อไม่ให้ตัวเลขขัดกัน
        m = re.search(r"> ([\d.]+) µg/L", run.level_label or "")
        bound = m.group(1) if m else f"{GAUGE_MAX:g}"
        return {**base, "state": "pointer", "pct": 100.0, "edge": "edge-r", "text": f"> {bound}"}
    left, width = ZONES[run.level]
    return {**base, "state": "zone", "left": round(left, 2), "width": round(width, 2)}


def _nice_max(v: float) -> float:
    if v <= 0:
        return 0.1
    step = 0.05 if v <= 0.5 else 0.1
    return math.ceil(v * 1.12 / step) * step


def mechanism(run, width: int = 640) -> Optional[dict]:
    """ตำแหน่งหมุด U/O/R และวงเล็บ ΔA* (หน่วย px ใน viewBox)"""
    vals = {"u": run.a_u, "o": run.a_o, "r": run.a_r}
    if any(v is None for v in vals.values()):
        return None
    lo = min(0.0, min(vals.values()))
    hi = _nice_max(max(vals.values()))
    pad_l, pad_r = 16, 16
    span = width - pad_l - pad_r

    def x(v: float) -> float:
        return round(pad_l + (v - lo) / (hi - lo) * span, 1)

    axis_y = 104
    step = 0.05 if hi <= 0.5 else 0.1
    n = int(round((hi - lo) / step))
    ticks = []
    for i in range(n + 1):
        v = round(lo + i * step, 4)
        ticks.append({"x": x(v), "label": f"{v:.2f}".rstrip("0").rstrip(".") if v else "0"})
    minor = [x(lo + (i + 0.5) * step) for i in range(n)]

    # ปักหมุดเรียงจากค่าน้อยไปมาก สลับความสูงเพื่อไม่ให้ป้ายชนกันเมื่อค่าใกล้กัน
    order = sorted(vals, key=lambda k: vals[k])
    heights = [62, 34, 62]
    if x(vals[order[2]]) - x(vals[order[0]]) > 160:
        heights = [48, 48, 48]
    pins = []
    for k, h in zip(order, heights):
        pins.append({"ch": k, "x": x(vals[k]), "top": axis_y - h, "value": f"{vals[k]:.3f}"})

    def bracket(a: str, b: str, y: int, label: str, value: float, cls: str):
        x1, x2 = sorted((x(vals[a]), x(vals[b])))
        return {"x1": x1, "x2": x2, "y": y, "mid": round((x1 + x2) / 2, 1), "label": f"{label} = {value:.3f}", "cls": cls}

    d = chem.deltas(vals["u"], vals["o"], vals["r"])
    brackets = [
        bracket("r", "u", axis_y + 28, "As(V)", d.as5, ""),
        bracket("u", "o", axis_y + 28, "As(III)", d.as3, ""),
        bracket("r", "o", axis_y + 66, "ΔA* รวม", d.total, "total"),
    ]
    top = min(p["top"] for p in pins) - 6
    return {"w": width, "vb_y": top, "h": axis_y + 92 - top, "axis_y": axis_y, "x0": pad_l, "x1": width - pad_r,
            "ticks": ticks, "minor": minor, "pins": pins, "brackets": brackets}
