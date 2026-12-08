"""ตรรกะที่ใช้ร่วมกันระหว่างหน้าเว็บ, API และการส่งออก CSV"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlmodel import Session, select

from . import chem
from .models import Calibration, Run, Sample


class ValidationError(ValueError):
    pass


def active_calibration(session: Session) -> Optional[Calibration]:
    return session.exec(
        select(Calibration).where(Calibration.active == True)  # noqa: E712
        .order_by(Calibration.calibrated_at.desc())
    ).first()


def _cal_like(cal: Optional[Calibration]) -> Optional[chem.CalibrationLike]:
    if cal is None:
        return None
    return chem.CalibrationLike(k=cal.k, lod=cal.lod, range_max=cal.range_max)


def finalize_run(session: Session, run: Run, calibration: Optional[Calibration] = None) -> Run:
    """คำนวณ A จากค่าแสง แล้วแปลงเป็นฟอสเฟตและค่าเทียบ As ด้วยค่า k ที่ใช้งานอยู่"""
    if run.qc_status not in chem.QC_STATUSES:
        raise ValidationError(f"สถานะ QC ต้องเป็น {', '.join(chem.QC_STATUSES)}")

    run.a = None
    if run.i0 is not None and run.i is not None:
        try:
            run.a = round(chem.absorbance(run.i0, run.i, run.i_dark or 0.0), 5)
        except chem.ChemError as e:
            if run.qc_status == "VALID":
                raise ValidationError(str(e)) from e
            # RETRY/INVALID ยังบันทึกได้ แม้คำนวณ A ไม่ได้
    elif run.qc_status == "VALID":
        raise ValidationError("กรอกค่าแสงของ Blank (I0) และของตัวอย่าง (I)")

    cal = calibration if calibration is not None else active_calibration(session)
    res = chem.interpret(run.a, run.qc_status, _cal_like(cal))
    run.calibration_id = cal.id if cal else None
    run.p_ug_l = round(res.p, 3) if res.p is not None else None
    run.as_eq_ug_l = round(res.as_eq, 3) if res.as_eq is not None else None
    run.result = res.state
    run.result_note = res.note
    return run


def recompute_all(session: Session) -> int:
    cal = active_calibration(session)
    runs = session.exec(select(Run)).all()
    for run in runs:
        try:
            finalize_run(session, run, cal)
        except ValidationError:
            continue
        session.add(run)
    session.commit()
    return len(runs)


def last_runs(session: Session) -> Tuple[Dict[int, Run], Dict[int, int]]:
    """รอบล่าสุดและจำนวนรอบของแต่ละตัวอย่าง"""
    last: Dict[int, Run] = {}
    n: Dict[int, int] = {}
    for r in session.exec(select(Run).order_by(Run.measured_at, Run.id)).all():
        last[r.sample_id] = r
        n[r.sample_id] = n.get(r.sample_id, 0) + 1
    return last, n


def samples_needing_retry(session: Session) -> List[Sample]:
    """ตัวอย่างที่ผลล่าสุดเป็น RETRY/INVALID"""
    last, _ = last_runs(session)
    ids = [sid for sid, r in last.items() if r.qc_status != "VALID"]
    if not ids:
        return []
    return list(session.exec(select(Sample).where(Sample.id.in_(ids))).all())


def parse_float(v) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s == "":
        return None
    try:
        return float(s)
    except ValueError as e:
        raise ValidationError(f"'{v}' ไม่ใช่ตัวเลข") from e


DT_FORMATS = ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
              "%d/%m/%Y %H:%M", "%d/%m/%Y")


def parse_dt(v) -> Optional[datetime]:
    if v is None or isinstance(v, datetime):
        return v
    s = str(v).strip()
    if not s:
        return None
    for fmt in DT_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            if dt.year > 2400:  # ปี พ.ศ.
                dt = dt.replace(year=dt.year - 543)
            return dt
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s).replace(tzinfo=None)
    except ValueError as e:
        raise ValidationError(f"รูปแบบวันเวลา '{v}' ไม่ถูกต้อง (ใช้ YYYY-MM-DD HH:MM)") from e


def parse_points(text: str) -> List[Tuple[float, float]]:
    """แปลงข้อความ "ความเข้มข้น, A" ทีละบรรทัดเป็นรายการจุด"""
    pts: List[Tuple[float, float]] = []
    for i, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in line.replace("\t", ",").replace(";", ",").split(",") if p.strip()]
        if len(parts) == 1 and " " in line:
            parts = line.split()
        if len(parts) != 2:
            raise ValidationError(f"บรรทัด {i}: ต้องมี 2 ค่า คือ ความเข้มข้น, A")
        pts.append((parse_float(parts[0]), parse_float(parts[1])))
    return pts
