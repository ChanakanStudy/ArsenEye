"""การเชื่อมต่อฐานข้อมูล SQLite"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ARSENEYE_DATA", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "arseneye.db"


def _old_schema(path: Path) -> bool:
    """ฐานข้อมูลจากวิธีเดิม (ภาพ U/O/R) มีตาราง run ที่ไม่มีคอลัมน์ i0"""
    if not path.exists():
        return False
    con = sqlite3.connect(path)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(run)")}
    finally:
        con.close()
    return bool(cols) and "i0" not in cols


def _backup_old_db(path: Path) -> None:
    """ย้ายฐานข้อมูลแบบเดิมไปเก็บไว้ข้างกัน (ไม่ลบ) แล้วเริ่มฐานข้อมูลใหม่"""
    if _old_schema(path):
        path.rename(path.with_name(f"arseneye-old-{datetime.now():%Y%m%d-%H%M%S}.db"))


def _make_engine(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup_old_db(path)
    return create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})


engine = _make_engine(DB_PATH)


def init_db() -> None:
    from . import models  # noqa: F401  (ให้ SQLModel รู้จักทุกตาราง)

    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
