"""ตารางในฐานข้อมูล (SQLite) ของ ArsenEye

วิธีปัจจุบัน: วัดฟอสเฟตด้วย molybdenum blue ช่องเดียว อ่านความเข้มแสงจากเซนเซอร์ของ GoGo Board 7
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Sample(SQLModel, table=True):
    """ตัวอย่างน้ำหนึ่งขวด"""
    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True)
    collector: str = ""
    note: str = ""
    created_at: datetime = Field(default_factory=now)


class Calibration(SQLModel, table=True):
    """ค่าสอบเทียบ k = A/C จากสารละลายฟอสเฟตมาตรฐาน (เส้นตรงผ่านจุดกำเนิด A = k·C)"""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    points: str = ""                     # "C (µg P/L), A" ทีละบรรทัด
    k: float                             # ความชัน (ต่อ µg P/L)
    r2: float
    range_min: float
    range_max: float
    lod: Optional[float] = None          # µg P/L
    loq: Optional[float] = None          # µg P/L
    active: bool = False                 # ใช้คำนวณผลใหม่
    calibrated_at: datetime = Field(default_factory=now)
    note: str = ""


class Run(SQLModel, table=True):
    """การวัดหนึ่งรอบ: ความเข้มแสงช่องเดียว"""
    id: Optional[int] = Field(default=None, primary_key=True)
    sample_id: int = Field(foreign_key="sample.id", index=True)
    measured_at: datetime = Field(default_factory=now, index=True)
    temperature_c: Optional[float] = None
    reaction_min: Optional[float] = None  # เวลาเกิดปฏิกิริยา (นาที)

    # ค่าดิบจากเซนเซอร์แสง
    i_dark: Optional[float] = None       # ปิดไฟ
    i0: Optional[float] = None           # Blank
    i: Optional[float] = None            # ตัวอย่าง
    a: Optional[float] = None            # A = log10((I0 − Idark)/(I − Idark))

    # สถานะ QC
    qc_status: str = "VALID"             # VALID / RETRY / INVALID
    qc_reason: str = ""

    # ผลที่คำนวณ ณ เวลาบันทึก
    calibration_id: Optional[int] = Field(default=None, foreign_key="calibration.id")
    p_ug_l: Optional[float] = None       # ฟอสเฟต µg P/L
    as_eq_ug_l: Optional[float] = None   # ค่าเทียบ As µg/L = P × 74.92/30.97
    result: str = "none"                 # ok / below_lod / qc / no_cal / none
    result_note: str = ""

    note: str = ""
    created_at: datetime = Field(default_factory=now)
