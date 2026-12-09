"""ตารางในฐานข้อมูล (SQLite) ของ ArsenEye

การทดลองหนึ่งครั้ง = ค่าแสงที่อ่านจากเซนเซอร์หลายครั้ง (Dark, Blank, สารมาตรฐาน, ตัวอย่าง)
ผลทุกอย่าง (A, ค่า k, ความเข้มข้น) คำนวณใหม่จากค่าแสงทุกครั้งที่เปิดดู จึงแก้หรือลบค่าที่วัดผิดได้เสมอ
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Experiment(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = ""
    unit: str = "mg/L"                     # หน่วยความเข้มข้นของสารมาตรฐาน (เป็นฟอสฟอรัส P)
    levels: str = "5, 10, 15, 20"          # ความเข้มข้นของสารมาตรฐานที่จะวัด
    sample_ms: int = 3000                  # อ่านค่าแสงต่อครั้งนานเท่าไร (มิลลิวินาที)
    note: str = ""
    created_at: datetime = Field(default_factory=now)


class Reading(SQLModel, table=True):
    """ค่าแสงหนึ่งครั้ง (ค่าเฉลี่ยของช่วงที่อ่าน)"""
    id: Optional[int] = Field(default=None, primary_key=True)
    experiment_id: int = Field(foreign_key="experiment.id", index=True)
    kind: str                              # dark / blank / standard / sample
    conc: Optional[float] = None           # ความเข้มข้นของสารมาตรฐาน
    label: str = ""                        # ชื่อตัวอย่าง
    raw: float                             # ค่าแสงเฉลี่ย
    sd: Optional[float] = None
    n: Optional[int] = None                # จำนวนค่าที่เฉลี่ย
    how: str = "board"                     # board / manual
    created_at: datetime = Field(default_factory=now)
