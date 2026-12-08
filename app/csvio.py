"""ส่งออกผลการวัดเป็นไฟล์ CSV (UTF-8 พร้อม BOM เพื่อให้ Excel แสดงภาษาไทยได้)"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Optional

from sqlmodel import Session, select

from .chem import BELOW_LOD_TEXT
from .models import Run, Sample

EXPORT_COLUMNS = [
    ("run_id", "รหัสรอบ"), ("sample_code", "รหัสตัวอย่าง"), ("measured_at", "วันเวลาวัด"),
    ("temperature_c", "อุณหภูมิ (°C)"), ("i_dark", "I_dark"), ("i0", "I0"), ("i", "I"), ("a", "A"),
    ("qc_status", "QC"), ("qc_reason", "เหตุผล QC"), ("p_ug_l", "P (µg P/L)"),
    ("as_eq_ug_l", "ค่าเทียบ As (µg/L) จากฟอสเฟต ไม่ใช่สารหนูจริง"), ("result_note", "หมายเหตุผล"),
    ("calibration_id", "ค่าสอบเทียบ"), ("note", "หมายเหตุ"),
]


def export_runs(session: Session, start: Optional[datetime] = None, end: Optional[datetime] = None) -> str:
    q = select(Run, Sample).join(Sample, Run.sample_id == Sample.id)
    if start:
        q = q.where(Run.measured_at >= start)
    if end:
        q = q.where(Run.measured_at <= end)
    rows = session.exec(q.order_by(Run.measured_at)).all()

    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow([label for _, label in EXPORT_COLUMNS])
    for run, sample in rows:
        below = run.result == "below_lod"
        rec = {
            "run_id": run.id, "sample_code": sample.code, "measured_at": run.measured_at,
            "temperature_c": run.temperature_c, "i_dark": run.i_dark, "i0": run.i0, "i": run.i, "a": run.a,
            "qc_status": run.qc_status, "qc_reason": run.qc_reason,
            # ต่ำกว่า LOD: ไม่ส่งออกตัวเลข เพื่อไม่ให้ค่าที่เชื่อไม่ได้ถูกนำไปใช้ต่อ
            "p_ug_l": BELOW_LOD_TEXT if below else run.p_ug_l,
            "as_eq_ug_l": BELOW_LOD_TEXT if below else run.as_eq_ug_l,
            "result_note": run.result_note, "calibration_id": run.calibration_id or "", "note": run.note,
        }
        w.writerow(["" if rec[k] is None else rec[k] for k, _ in EXPORT_COLUMNS])
    return buf.getvalue()
