"""สูตรคำนวณของ ArsenEye (อ้างอิงหัวข้อ 5.3 ในเล่มข้อเสนอ)

A*      = log10[(Pblank - Pdark) / (Psample - Pdark)]     ดัชนีแสงเชิงภาพ
ΔA*_total  = A*_O - A*_R                                   สัมพันธ์กับสารหนูอนินทรีย์รวม
ΔA*_As(V)  = A*_U - A*_R                                   สัมพันธ์กับ As(V)
ΔA*_As(III)= A*_O - A*_U                                   สัมพันธ์กับ As(III)
C       = (ΔA* - b) / m                                    ความเข้มข้นจากกราฟสอบเทียบ
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

# ค่าแนะนำขององค์การอนามัยโลกสำหรับสารหนูในน้ำดื่ม (µg/L)
ARSENIC_LIMIT_UG_L = 10.0
# ต่ำกว่าค่านี้ถือว่า "ต่ำ" ระหว่างค่านี้ถึงเกณฑ์ถือว่า "ใกล้เกณฑ์"
NEAR_LIMIT_UG_L = 5.0

QC_STATUSES = ("VALID", "RETRY", "INVALID")


class ChemError(ValueError):
    """ข้อมูลไม่พอหรือไม่สมเหตุสมผลสำหรับการคำนวณ"""


def a_star(p_blank: float, p_sample: float, p_dark: float = 0.0) -> float:
    """ดัชนีแสงเชิงภาพ A* จากค่าพิกเซลเฉลี่ยของ ROI"""
    num = p_blank - p_dark
    den = p_sample - p_dark
    if num <= 0:
        raise ChemError("ค่าพิกเซลภาพ Blank ต้องมากกว่าภาพมืด (Pblank > Pdark)")
    if den <= 0:
        raise ChemError("ค่าพิกเซลภาพตัวอย่างต้องมากกว่าภาพมืด (Psample > Pdark)")
    return math.log10(num / den)


@dataclass
class Deltas:
    total: float
    as5: float
    as3: float


def deltas(a_u: float, a_o: float, a_r: float) -> Deltas:
    """ค่าผลต่างดัชนีระหว่างช่อง U/O/R"""
    return Deltas(total=a_o - a_r, as5=a_u - a_r, as3=a_o - a_u)


@dataclass
class Fit:
    m: float
    b: float
    r2: float
    n: int
    sy_x: Optional[float]  # ส่วนเบี่ยงเบนมาตรฐานของค่าคลาดเคลื่อน (ใช้คำนวณ LOD/LOQ)
    lod: Optional[float]
    loq: Optional[float]
    x_min: float
    x_max: float


def linear_fit(points: Sequence[Tuple[float, float]]) -> Fit:
    """ลากเส้นตรงแบบกำลังสองน้อยที่สุด: ΔA* = m·C + b

    points = [(ความเข้มข้น µg/L, ΔA*), ...]
    LOD = 3.3·s(y/x)/m , LOQ = 10·s(y/x)/m (ต้องมีอย่างน้อย 3 จุด)
    """
    pts = [(float(x), float(y)) for x, y in points]
    n = len(pts)
    if n < 2:
        raise ChemError("ต้องมีจุดมาตรฐานอย่างน้อย 2 จุด")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        raise ChemError("ความเข้มข้นของจุดมาตรฐานต้องไม่เท่ากันทั้งหมด")
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    m = sxy / sxx
    b = my - m * mx
    ss_res = sum((y - (m * x + b)) ** 2 for x, y in pts)
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    sy_x = lod = loq = None
    if n >= 3 and m != 0:
        sy_x = math.sqrt(ss_res / (n - 2))
        lod = 3.3 * sy_x / abs(m)
        loq = 10.0 * sy_x / abs(m)
    return Fit(m=m, b=b, r2=r2, n=n, sy_x=sy_x, lod=lod, loq=loq, x_min=min(xs), x_max=max(xs))


def concentration(delta: float, m: float, b: float) -> float:
    if m == 0:
        raise ChemError("ความชัน m ของกราฟสอบเทียบต้องไม่เป็นศูนย์")
    return (delta - b) / m


# ---------------------------------------------------------------------------
# การแปลผล: จะแสดงตัวเลข µg/L ก็ต่อเมื่อผ่านเงื่อนไขครบทุกข้อ
# ---------------------------------------------------------------------------

LEVEL_LABELS = {
    "low": "ต่ำ",
    "near": "ใกล้เกณฑ์",
    "high": "เกินเกณฑ์",
    "unknown": "สรุปไม่ได้",
}


@dataclass
class CalibrationLike:
    m: float
    b: float
    range_min: float
    range_max: float
    verified: bool
    loq: Optional[float] = None


@dataclass
class Interpretation:
    level: str                    # low / near / high / unknown
    label: str                    # ข้อความภาษาไทยที่แสดงบนหน้าเว็บ
    estimate: Optional[float]     # ค่าประมาณภายใน (เก็บไว้เสมอถ้าคำนวณได้)
    show_number: bool             # อนุญาตให้แสดงตัวเลข µg/L หรือไม่
    reason: str                   # เหตุผลที่ไม่แสดงตัวเลข (ถ้ามี)


def _level_for(conc: float) -> str:
    if conc >= ARSENIC_LIMIT_UG_L:
        return "high"
    if conc >= NEAR_LIMIT_UG_L:
        return "near"
    return "low"


def interpret(delta: Optional[float], qc_status: str, cal: Optional[CalibrationLike]) -> Interpretation:
    if qc_status != "VALID":
        why = "บอร์ดสั่งวัดซ้ำ" if qc_status == "RETRY" else "ผลไม่ผ่านเกณฑ์คุณภาพ"
        return Interpretation("unknown", f"สรุปไม่ได้ ({why})", None, False, f"สถานะ QC = {qc_status}")
    if delta is None:
        return Interpretation("unknown", "สรุปไม่ได้ (ไม่มีค่า ΔA*)", None, False, "ไม่มีค่าดัชนีครบทั้งสามช่อง")
    if cal is None:
        return Interpretation("unknown", "สรุปไม่ได้ (ยังไม่มีกราฟสอบเทียบ)", None, False, "ยังไม่ได้ตั้งกราฟสอบเทียบที่ใช้งาน")

    est = concentration(delta, cal.m, cal.b)
    level = _level_for(est)

    if est > cal.range_max:
        # สูงกว่าจุดมาตรฐานสูงสุด: บอกได้ว่าสูง แต่ไม่บอกตัวเลข
        level = "high" if cal.range_max >= ARSENIC_LIMIT_UG_L else _level_for(cal.range_max)
        return Interpretation(level, f"{LEVEL_LABELS[level]} (สูงกว่าช่วงสอบเทียบ > {cal.range_max:g} µg/L)",
                              est, False, "ค่าอยู่นอกช่วงกราฟสอบเทียบ")
    if est < cal.range_min:
        return Interpretation("low", f"ต่ำ (ต่ำกว่าช่วงสอบเทียบ < {cal.range_min:g} µg/L)",
                              est, False, "ค่าอยู่นอกช่วงกราฟสอบเทียบ")
    if not cal.verified:
        return Interpretation(level, f"{LEVEL_LABELS[level]} (ระดับคัดกรอง)", est, False,
                              "กราฟสอบเทียบยังไม่ผ่านการยืนยันจากห้องปฏิบัติการ")
    if cal.loq is not None and est < cal.loq:
        return Interpretation("low", f"ต่ำ (< LOQ {cal.loq:.1f} µg/L)", est, False, "ต่ำกว่าขีดจำกัดการวัดเชิงปริมาณ")
    return Interpretation(level, LEVEL_LABELS[level], est, True, "")
