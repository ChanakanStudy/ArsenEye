"""นำเข้า/ส่งออกข้อมูลเป็นไฟล์ CSV (UTF-8 พร้อม BOM เพื่อให้ Excel แสดงภาษาไทยได้)"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import List, Optional, Tuple

from sqlmodel import Session, select

from .models import Run, Sample, Site
from .services import ValidationError, finalize_run, get_or_create_sample, parse_dt, parse_float

IMPORT_COLUMNS = ["sample_code", "site_name", "collected_at", "measured_at", "temperature_c",
                  "a_u", "a_o", "a_r", "qc_status", "qc_reason", "note"]

TEMPLATE_ROWS = [
    ["MS-2569-001", "แม่น้ำสาย บ้านหัวฝาย", "2026-11-20 09:30", "2026-11-20 13:10", "27.5",
     "0.112", "0.164", "0.041", "VALID", "", "ตัวอย่างการกรอก"],
]

EXPORT_COLUMNS = [
    ("run_id", "รหัสรอบ"), ("sample_code", "รหัสตัวอย่าง"), ("site_name", "แหล่งน้ำ"), ("basin", "ลุ่มน้ำ"),
    ("lat", "ละติจูด"), ("lng", "ลองจิจูด"), ("collected_at", "วันเวลาเก็บ"), ("measured_at", "วันเวลาวัด"),
    ("source", "ที่มา"), ("temperature_c", "อุณหภูมิ (°C)"), ("a_u", "A*_U"), ("a_o", "A*_O"), ("a_r", "A*_R"),
    ("d_total", "ΔA*_total"), ("d_as5", "ΔA*_As(V)"), ("d_as3", "ΔA*_As(III)"), ("qc_status", "QC"),
    ("qc_reason", "เหตุผล QC"), ("level_label", "ผลคัดกรอง"), ("conc_ug_l", "ความเข้มข้น (µg/L)"),
    ("calibration_id", "กราฟสอบเทียบ"), ("anomaly_reason", "ข้อสังเกตความผิดปกติ"), ("note", "หมายเหตุ"),
]


def template_csv() -> str:
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(IMPORT_COLUMNS)
    w.writerows(TEMPLATE_ROWS)
    return buf.getvalue()


def import_csv(session: Session, text: str) -> Tuple[int, List[str]]:
    """ตรวจทุกแถวก่อน ถ้ามีแถวผิดแม้แต่แถวเดียวจะไม่นำเข้าเลย"""
    text = text.lstrip("﻿")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        return 0, ["ไฟล์ว่าง"]
    missing = {"sample_code", "measured_at", "a_u", "a_o", "a_r"} - set(f.strip() for f in reader.fieldnames)
    if missing:
        return 0, [f"ไม่มีคอลัมน์ที่จำเป็น: {', '.join(sorted(missing))}"]

    errors: List[str] = []
    runs: List[Run] = []
    sites = {s.name: s for s in session.exec(select(Site)).all()}
    for i, raw in enumerate(reader, start=2):  # แถวที่ 1 คือหัวตาราง
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        try:
            site: Optional[Site] = None
            if row.get("site_name"):
                site = sites.get(row["site_name"])
                if site is None:
                    site = Site(name=row["site_name"])
                    session.add(site)
                    session.flush()
                    sites[site.name] = site
            sample = get_or_create_sample(session, row.get("sample_code", ""), site, parse_dt(row.get("collected_at")))
            measured = parse_dt(row.get("measured_at"))
            if measured is None:
                raise ValidationError("ต้องระบุ measured_at")
            run = Run(sample_id=sample.id, measured_at=measured, source="csv",
                      temperature_c=parse_float(row.get("temperature_c")),
                      a_u=parse_float(row.get("a_u")), a_o=parse_float(row.get("a_o")), a_r=parse_float(row.get("a_r")),
                      qc_status=(row.get("qc_status") or "VALID").upper(), qc_reason=row.get("qc_reason", ""),
                      note=row.get("note", ""))
            if None in (run.a_u, run.a_o, run.a_r):
                raise ValidationError("ต้องมีค่า a_u, a_o, a_r ครบ")
            finalize_run(session, run)
            runs.append(run)
        except ValidationError as e:
            errors.append(f"แถว {i}: {e}")
    if errors:
        session.rollback()
        return 0, errors
    session.add_all(runs)
    session.commit()
    return len(runs), []


def export_runs(session: Session, start: Optional[datetime] = None, end: Optional[datetime] = None,
                site_id: Optional[int] = None) -> str:
    q = select(Run, Sample, Site).join(Sample, Run.sample_id == Sample.id).join(Site, Sample.site_id == Site.id, isouter=True)
    if start:
        q = q.where(Run.measured_at >= start)
    if end:
        q = q.where(Run.measured_at <= end)
    if site_id:
        q = q.where(Sample.site_id == site_id)
    rows = session.exec(q.order_by(Run.measured_at)).all()

    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow([label for _, label in EXPORT_COLUMNS])
    for run, sample, site in rows:
        rec = {
            "run_id": run.id, "sample_code": sample.code, "site_name": site.name if site else "",
            "basin": site.basin if site else "", "lat": site.lat if site else "", "lng": site.lng if site else "",
            "collected_at": sample.collected_at or "", "measured_at": run.measured_at, "source": run.source,
            "temperature_c": run.temperature_c, "a_u": run.a_u, "a_o": run.a_o, "a_r": run.a_r,
            "d_total": run.d_total, "d_as5": run.d_as5, "d_as3": run.d_as3, "qc_status": run.qc_status,
            "qc_reason": run.qc_reason, "level_label": run.level_label,
            # ส่งออกตัวเลขเฉพาะที่อนุญาตให้แสดงเท่านั้น
            "conc_ug_l": run.conc_estimate if run.conc_shown else "",
            "calibration_id": run.calibration_id or "",
            "anomaly_reason": run.anomaly_reason if run.anomaly_flag and not run.anomaly_dismissed else "",
            "note": run.note,
        }
        w.writerow(["" if rec[k] is None else rec[k] for k, _ in EXPORT_COLUMNS])
    return buf.getvalue()
