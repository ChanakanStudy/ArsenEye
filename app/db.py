"""การเชื่อมต่อฐานข้อมูล SQLite"""
from __future__ import annotations

import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ARSENEYE_DATA", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "arseneye.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})


def init_db() -> None:
    from . import models  # noqa: F401  (ให้ SQLModel รู้จักทุกตาราง)

    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
