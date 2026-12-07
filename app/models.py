"""ตารางในฐานข้อมูล (SQLite) ของ ArsenEye"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Site(SQLModel, table=True):
    """แหล่งน้ำ / จุดเก็บตัวอย่าง"""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    basin: str = ""                      # ลุ่มน้ำ เช่น แม่น้ำสาย แม่น้ำกก แม่น้ำรวก
    district: str = ""                   # อำเภอ/จังหวัด
    lat: Optional[float] = None
    lng: Optional[float] = None
    note: str = ""
    is_demo: bool = False
    created_at: datetime = Field(default_factory=now)


class Sample(SQLModel, table=True):
    """ตัวอย่างน้ำหนึ่งขวด"""
    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True)
    site_id: Optional[int] = Field(default=None, foreign_key="site.id", index=True)
    collected_at: Optional[datetime] = None
    collector: str = ""
    color: str = ""                      # ลักษณะสีของน้ำ
    turbidity: str = ""                  # ความขุ่น
    note: str = ""
    is_demo: bool = False
    created_at: datetime = Field(default_factory=now)


class Calibration(SQLModel, table=True):
    """กราฟสอบเทียบ ΔA* = m·C + b"""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    kind: str = "total"                  # total / as5 / as3
    points: str = ""                     # "C,ΔA*" ทีละบรรทัด
    m: float
    b: float
    r2: float
    range_min: float
    range_max: float
    lod: Optional[float] = None
    loq: Optional[float] = None
    verified: bool = False               # ผ่านการยืนยันจากห้องปฏิบัติการแล้ว
    active: bool = False                 # ใช้คำนวณผลใหม่
    calibrated_at: datetime = Field(default_factory=now)
    note: str = ""
    is_demo: bool = False


class Run(SQLModel, table=True):
    """การตรวจวัดหนึ่งรอบ (ภาพ U/O/R หนึ่งชุด)"""
    id: Optional[int] = Field(default=None, primary_key=True)
    sample_id: int = Field(foreign_key="sample.id", index=True)
    measured_at: datetime = Field(default_factory=now, index=True)
    source: str = "manual"               # manual / csv / image / api
    temperature_c: Optional[float] = None
    reaction_min: Optional[float] = None # เวลาเกิดปฏิกิริยา (นาที)
    color_channel: str = ""              # R / G / B / gray

    # ค่าพิกเซลเฉลี่ยของ ROI (ถ้ามี)
    p_dark_u: Optional[float] = None
    p_dark_o: Optional[float] = None
    p_dark_r: Optional[float] = None
    p_blank_u: Optional[float] = None
    p_blank_o: Optional[float] = None
    p_blank_r: Optional[float] = None
    p_sample_u: Optional[float] = None
    p_sample_o: Optional[float] = None
    p_sample_r: Optional[float] = None

    # ดัชนีภาพและผลต่าง
    a_u: Optional[float] = None
    a_o: Optional[float] = None
    a_r: Optional[float] = None
    d_total: Optional[float] = None
    d_as5: Optional[float] = None
    d_as3: Optional[float] = None

    # สถานะจาก GoGo Board
    qc_status: str = "VALID"             # VALID / RETRY / INVALID
    qc_reason: str = ""

    # ผลการแปลผล (บันทึกไว้ ณ เวลาที่คำนวณ)
    calibration_id: Optional[int] = Field(default=None, foreign_key="calibration.id")
    conc_estimate: Optional[float] = None
    conc_shown: bool = False
    level: str = "unknown"
    level_label: str = ""
    level_reason: str = ""

    # การตรวจหาค่าผิดปกติ
    anomaly_flag: bool = False
    anomaly_reason: str = ""
    anomaly_dismissed: bool = False

    img_dark: str = ""
    img_blank: str = ""
    img_sample: str = ""
    note: str = ""
    created_at: datetime = Field(default_factory=now)
