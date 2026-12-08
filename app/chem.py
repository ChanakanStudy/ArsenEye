"""สูตรคำนวณของ ArsenEye (วิธีปัจจุบัน: ฟอสเฟตด้วย molybdenum blue ช่องเดียว)

A   = log10[(I0 − Idark) / (I − Idark)]     I0 = ค่าแสงของ Blank, I = ค่าแสงของตัวอย่าง
k   = A / C                                   จากจุดมาตรฐาน (เส้นตรงผ่านจุดกำเนิด A = k·C)
C   = A / k                                   ฟอสเฟต µg P/L
As  = P × 74.92 / 30.97                       ค่าเทียบเท่า As (µg/L) จากมวลอะตอม ไม่ใช่การวัดสารหนูจริง
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

AS_PER_P = 74.92 / 30.97   # มวลอะตอม As ÷ P
QC_STATUSES = ("VALID", "RETRY", "INVALID")
EQUIV_NOTE = "ค่าเทียบเท่าจากฟอสเฟต ไม่ใช่การวัดสารหนูจริง"
BELOW_LOD_TEXT = "ต่ำกว่าที่เครื่องวัดได้"


class ChemError(ValueError):
    """ข้อมูลไม่พอหรือไม่สมเหตุสมผลสำหรับการคำนวณ"""


def absorbance(i0: float, i: float, i_dark: float = 0.0) -> float:
    """ค่าการดูดกลืนแสงจากค่าดิบของเซนเซอร์"""
    num = i0 - i_dark
    den = i - i_dark
    if num <= 0:
        raise ChemError("ค่าแสงของ Blank (I0) ต้องมากกว่าค่าตอนปิดไฟ (Idark)")
    if den <= 0:
        raise ChemError("ค่าแสงของตัวอย่าง (I) ต้องมากกว่าค่าตอนปิดไฟ (Idark)")
    return math.log10(num / den)


def as_equivalent(p_ug_l: float) -> float:
    """แปลงฟอสเฟต (µg P/L) เป็นค่าเทียบเท่า As (µg/L)"""
    return p_ug_l * AS_PER_P


@dataclass
class Fit:
    k: float
    r2: float
    n: int
    sy_x: Optional[float]   # ส่วนเบี่ยงเบนมาตรฐานของจุดรอบเส้น (ใช้คำนวณ LOD/LOQ)
    lod: Optional[float]
    loq: Optional[float]
    x_min: float
    x_max: float


def fit_k(points: Sequence[Tuple[float, float]]) -> Fit:
    """หาค่า k จากจุดมาตรฐาน [(C µg P/L, A), ...] ด้วยกำลังสองน้อยที่สุดของเส้น A = k·C

    R² = 1 − SS_res/SS_tot (เทียบกับค่าเฉลี่ยของ A)
    LOD = 3.3·s/k, LOQ = 10·s/k โดย s = √(SS_res/(n − 1)) (ต้องมีอย่างน้อย 3 จุด)
    """
    pts = [(float(x), float(y)) for x, y in points]
    n = len(pts)
    if n < 2:
        raise ChemError("ต้องมีจุดมาตรฐานอย่างน้อย 2 จุด")
    sxx = sum(x * x for x, _ in pts)
    if len({x for x, _ in pts}) < 2 or sxx == 0:
        raise ChemError("ความเข้มข้นของจุดมาตรฐานต้องไม่เท่ากันทั้งหมด")
    k = sum(x * y for x, y in pts) / sxx
    if k <= 0:
        raise ChemError("ค่า k ต้องเป็นบวก (A ต้องเพิ่มขึ้นเมื่อความเข้มข้นเพิ่มขึ้น)")
    my = sum(y for _, y in pts) / n
    ss_res = sum((y - k * x) ** 2 for x, y in pts)
    ss_tot = sum((y - my) ** 2 for _, y in pts)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    sy_x = lod = loq = None
    if n >= 3:
        sy_x = math.sqrt(ss_res / (n - 1))
        lod = 3.3 * sy_x / k
        loq = 10.0 * sy_x / k
    xs = [x for x, _ in pts]
    return Fit(k=k, r2=r2, n=n, sy_x=sy_x, lod=lod, loq=loq, x_min=min(xs), x_max=max(xs))


def concentration(a: float, k: float) -> float:
    if k == 0:
        raise ChemError("ค่า k ต้องไม่เป็นศูนย์")
    return a / k


@dataclass
class CalibrationLike:
    k: float
    lod: Optional[float] = None
    range_max: Optional[float] = None


@dataclass
class Result:
    state: str                  # ok / below_lod / qc / no_cal / none
    p: Optional[float]          # µg P/L
    as_eq: Optional[float]      # µg/L
    note: str


def interpret(a: Optional[float], qc_status: str, cal: Optional[CalibrationLike]) -> Result:
    """แปลงค่า A เป็นฟอสเฟตและค่าเทียบ As (แสดงเป็นตัวเลข ถ้าต่ำกว่า LOD จะแจ้งว่าต่ำกว่าที่เครื่องวัดได้)"""
    if qc_status != "VALID":
        why = "บอร์ดสั่งวัดซ้ำ" if qc_status == "RETRY" else "ผลไม่ผ่านเกณฑ์คุณภาพ"
        return Result("qc", None, None, f"ไม่คำนวณ ({why})")
    if a is None:
        return Result("none", None, None, "ไม่มีค่า A")
    if cal is None:
        return Result("no_cal", None, None, "ยังไม่มีค่าสอบเทียบ k")
    p = concentration(a, cal.k)
    if p <= 0 or (cal.lod is not None and p < cal.lod):
        return Result("below_lod", p, as_equivalent(p), BELOW_LOD_TEXT)
    note = ""
    if cal.range_max is not None and p > cal.range_max:
        note = f"สูงกว่าจุดมาตรฐานสูงสุด ({cal.range_max:g} µg P/L) ค่าอาจคลาดเคลื่อน"
    return Result("ok", p, as_equivalent(p), note)
