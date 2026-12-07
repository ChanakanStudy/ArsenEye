"""ตรวจหาข้อมูลผิดปกติ (ใช้เป็นข้อสังเกตเท่านั้น ไม่เปลี่ยนสถานะ QC ของบอร์ด)

ใช้ 3 วิธีร่วมกัน
1. กฎทางเคมี  เช่น A*_O ควรไม่น้อยกว่า A*_R และ A*_U
2. Robust z-score (median/MAD) ของแต่ละค่า เทียบกับรอบอื่นของแหล่งน้ำเดียวกัน
3. Isolation Forest (scikit-learn) เมื่อแหล่งน้ำนั้นมีข้อมูลตั้งแต่ 20 รอบขึ้นไป
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
from sqlmodel import Session, select

from .models import Run, Sample

# (ชื่อฟิลด์, ชื่อที่แสดง, ค่า MAD ขั้นต่ำ ≈ ความคลาดเคลื่อนปกติของการวัด)
# ค่าขั้นต่ำกัน MAD เล็กเกินจริงเมื่อมีข้อมูลน้อยและค่าส่วนใหญ่ใกล้กันมาก
FEATURES = [("a_u", "A*_U", 0.01), ("a_o", "A*_O", 0.01), ("a_r", "A*_R", 0.01), ("temperature_c", "อุณหภูมิ", 1.0)]
TOL = 0.02          # ความคลาดเคลื่อนที่ยอมรับได้ของ ΔA* ที่ติดลบ
Z_LIMIT = 3.5
MIN_Z = 5           # จำนวนรอบ VALID ขั้นต่ำต่อแหล่งน้ำสำหรับ z-score
MIN_FOREST = 20     # จำนวนรอบ VALID ขั้นต่ำต่อแหล่งน้ำสำหรับ Isolation Forest
TEMP_RANGE = (15.0, 40.0)


def rule_checks(run: Run) -> List[str]:
    reasons = []
    if run.d_total is not None and run.d_total < -TOL:
        reasons.append("A*_O ต่ำกว่า A*_R (ΔA*_total ติดลบ)")
    if run.d_as5 is not None and run.d_as5 < -TOL:
        reasons.append("A*_U ต่ำกว่า A*_R (ΔA*_As(V) ติดลบ)")
    if run.d_as3 is not None and run.d_as3 < -TOL:
        reasons.append("A*_O ต่ำกว่า A*_U (ΔA*_As(III) ติดลบ)")
    if run.temperature_c is not None and not (TEMP_RANGE[0] <= run.temperature_c <= TEMP_RANGE[1]):
        reasons.append(f"อุณหภูมิ {run.temperature_c:g} °C อยู่นอกช่วง {TEMP_RANGE[0]:g}–{TEMP_RANGE[1]:g} °C")
    return reasons


def robust_z(values: np.ndarray, min_mad: float = 0.0) -> np.ndarray:
    med = np.nanmedian(values)
    mad = max(float(np.nanmedian(np.abs(values - med))), min_mad)
    if not mad or np.isnan(mad):
        return np.zeros_like(values)
    return 0.6745 * (values - med) / mad


def detect(runs: List[Run], site_of: Dict[int, Optional[int]]) -> Dict[int, List[str]]:
    """เทียบแต่ละรอบกับประวัติของแหล่งน้ำเดียวกัน

    แหล่งน้ำที่มีสารหนูสูงจริงจึงไม่ถูกชี้ว่าผิดปกติเพียงเพราะค่าสูงกว่าแหล่งอื่น
    """
    reasons: Dict[int, List[str]] = {r.id: rule_checks(r) for r in runs}
    groups: Dict[Optional[int], List[Run]] = {}
    for r in runs:
        if r.qc_status == "VALID" and None not in (r.a_u, r.a_o, r.a_r):
            groups.setdefault(site_of.get(r.sample_id), []).append(r)

    for valid in groups.values():
        if len(valid) >= MIN_Z:
            for attr, label, min_mad in FEATURES:
                vals = np.array([getattr(r, attr) if getattr(r, attr) is not None else np.nan for r in valid], float)
                if np.isnan(vals).all():
                    continue
                z = robust_z(vals, min_mad)
                for r, zi in zip(valid, z):
                    if not np.isnan(zi) and abs(zi) > Z_LIMIT:
                        reasons[r.id].append(f"{label} ต่างจากรอบอื่นของแหล่งน้ำเดียวกันมาก (z = {zi:.1f})")
        if len(valid) >= MIN_FOREST:
            try:
                from sklearn.ensemble import IsolationForest

                X = np.array([[r.a_u, r.a_o, r.a_r, r.temperature_c if r.temperature_c is not None else 25.0]
                              for r in valid], float)
                model = IsolationForest(n_estimators=200, contamination=0.05, random_state=0).fit(X)
                for r, p in zip(valid, model.predict(X)):
                    if p == -1:
                        reasons[r.id].append("Isolation Forest: รูปแบบค่า U/O/R และอุณหภูมิต่างจากรอบอื่นของแหล่งน้ำเดียวกัน")
            except ImportError:  # pragma: no cover
                pass
    return reasons


def run_detection(session: Session) -> int:
    runs = list(session.exec(select(Run)).all())
    site_of = {s.id: s.site_id for s in session.exec(select(Sample)).all()}
    found = detect(runs, site_of)
    flagged = 0
    for r in runs:
        rs = found.get(r.id, [])
        new_reason = "; ".join(rs)
        if new_reason != r.anomaly_reason:
            r.anomaly_dismissed = False  # มีเหตุผลใหม่ ให้ผู้ใช้ตรวจอีกครั้ง
        r.anomaly_flag = bool(rs)
        r.anomaly_reason = new_reason
        flagged += bool(rs)
        session.add(r)
    session.commit()
    return flagged
