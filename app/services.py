"""ตรรกะที่ใช้ร่วมกันระหว่างหน้าเว็บ, API และการนำเข้า CSV"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlmodel import Session, select

from . import chem
from .models import Calibration, Run, Sample, Site


class ValidationError(ValueError):
    pass


def active_calibration(session: Session, kind: str = "total") -> Optional[Calibration]:
    return session.exec(
        select(Calibration).where(Calibration.kind == kind, Calibration.active == True)  # noqa: E712
        .order_by(Calibration.calibrated_at.desc())
    ).first()


def _cal_like(cal: Optional[Calibration]) -> Optional[chem.CalibrationLike]:
    if cal is None:
        return None
    return chem.CalibrationLike(m=cal.m, b=cal.b, range_min=cal.range_min, range_max=cal.range_max,
                                verified=cal.verified, loq=cal.loq)


def finalize_run(session: Session, run: Run, calibration: Optional[Calibration] = None) -> Run:
    """คำนวณ A* (ถ้ามีค่าพิกเซล), ΔA* และแปลผลตามกราฟสอบเทียบที่ใช้งานอยู่"""
    if run.qc_status not in chem.QC_STATUSES:
        raise ValidationError(f"สถานะ QC ต้องเป็น {', '.join(chem.QC_STATUSES)}")

    for ch in ("u", "o", "r"):
        if getattr(run, f"a_{ch}") is None:
            pb, ps = getattr(run, f"p_blank_{ch}"), getattr(run, f"p_sample_{ch}")
            pd = getattr(run, f"p_dark_{ch}") or 0.0
            if pb is not None and ps is not None:
                try:
                    setattr(run, f"a_{ch}", round(chem.a_star(pb, ps, pd), 5))
                except chem.ChemError as e:
                    if run.qc_status == "VALID":
                        raise ValidationError(f"ช่อง {ch.upper()}: {e}") from e
                    # RETRY/INVALID ยังบันทึกได้ แม้คำนวณ A* ไม่ได้

    if None not in (run.a_u, run.a_o, run.a_r):
        d = chem.deltas(run.a_u, run.a_o, run.a_r)
        run.d_total, run.d_as5, run.d_as3 = round(d.total, 5), round(d.as5, 5), round(d.as3, 5)
    else:
        run.d_total = run.d_as5 = run.d_as3 = None

    cal = calibration if calibration is not None else active_calibration(session, "total")
    res = chem.interpret(run.d_total, run.qc_status, _cal_like(cal))
    run.calibration_id = cal.id if cal else None
    run.conc_estimate = round(res.estimate, 3) if res.estimate is not None else None
    run.conc_shown = res.show_number
    run.level = res.level
    run.level_label = res.label
    run.level_reason = res.reason
    return run


def species_estimates(session: Session, run: Run) -> Dict[str, chem.Interpretation]:
    """ค่าประมาณ As(V) / As(III) (ถ้ามีกราฟสอบเทียบของชนิดนั้น) — แสดงในหน้ารายละเอียดเท่านั้น"""
    out = {}
    for kind, delta in (("as5", run.d_as5), ("as3", run.d_as3)):
        cal = active_calibration(session, kind)
        if cal is not None:
            out[kind] = chem.interpret(delta, run.qc_status, _cal_like(cal))
    return out


def recompute_all(session: Session) -> int:
    cal = active_calibration(session, "total")
    runs = session.exec(select(Run)).all()
    for run in runs:
        finalize_run(session, run, cal)
        session.add(run)
    session.commit()
    return len(runs)


def get_or_create_sample(session: Session, code: str, site: Optional[Site] = None,
                         collected_at: Optional[datetime] = None) -> Sample:
    code = code.strip()
    if not code:
        raise ValidationError("ต้องระบุรหัสตัวอย่าง")
    sample = session.exec(select(Sample).where(Sample.code == code)).first()
    if sample is None:
        sample = Sample(code=code, site_id=site.id if site else None, collected_at=collected_at)
        session.add(sample)
        session.flush()
    return sample


def latest_runs_by_site(session: Session) -> Dict[int, Run]:
    """ผลการวัดล่าสุดที่ VALID ของแต่ละแหล่งน้ำ (ใช้กำหนดสีความเสี่ยงบนแผนที่)"""
    rows = session.exec(
        select(Run, Sample).join(Sample, Run.sample_id == Sample.id)
        .where(Run.qc_status == "VALID").order_by(Run.measured_at)
    ).all()
    latest: Dict[int, Run] = {}
    for run, sample in rows:
        if sample.site_id is not None:
            latest[sample.site_id] = run
    return latest


def samples_needing_retry(session: Session) -> List[Sample]:
    """ตัวอย่างที่ผลล่าสุดเป็น RETRY/INVALID"""
    rows = session.exec(select(Run).order_by(Run.measured_at)).all()
    last: Dict[int, Run] = {}
    for r in rows:
        last[r.sample_id] = r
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
    """แปลงข้อความ "ความเข้มข้น, ΔA*" ทีละบรรทัดเป็นรายการจุด"""
    pts: List[Tuple[float, float]] = []
    for i, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in line.replace("\t", ",").replace(";", ",").split(",") if p.strip()]
        if len(parts) == 1 and " " in line:
            parts = line.split()
        if len(parts) != 2:
            raise ValidationError(f"บรรทัด {i}: ต้องมี 2 ค่า คือ ความเข้มข้น, ΔA*")
        x, y = parse_float(parts[0]), parse_float(parts[1])
        pts.append((x, y))
    return pts
