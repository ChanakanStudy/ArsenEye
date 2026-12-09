"""API ของหน้าวัด: บันทึกค่าแสงแล้วคืนผลที่คำนวณใหม่ทั้งหมด"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from . import chem
from .db import get_session
from .models import Experiment, Reading

router = APIRouter(prefix="/api", tags=["api"])


def parse_levels(text: str) -> list:
    out = []
    for part in re.split(r"[,\s]+", text or ""):
        try:
            v = float(part)
        except ValueError:
            continue
        if v > 0 and math.isfinite(v) and v not in out:
            out.append(v)
    return sorted(out)


def state(session: Session, exp: Experiment) -> dict:
    readings = session.exec(select(Reading).where(Reading.experiment_id == exp.id).order_by(Reading.id)).all()
    return {
        "experiment": {"id": exp.id, "name": exp.name, "unit": exp.unit, "levels": parse_levels(exp.levels),
                       "levels_text": exp.levels, "sample_ms": exp.sample_ms, "note": exp.note,
                       "created_at": exp.created_at.isoformat(timespec="seconds")},
        **chem.compute(readings),
        "as_per_p": chem.AS_PER_P, "min_levels": chem.MIN_LEVELS, "min_r2": chem.MIN_R2,
    }


def _exp(session: Session, exp_id: int) -> Experiment:
    exp = session.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(404, "ไม่พบการทดลองนี้")
    return exp


@router.get("/health")
def health():
    return {"ok": True, "app": "ArsenEye", "time": datetime.now().isoformat(timespec="seconds")}


@router.get("/experiments/{exp_id}")
def get_experiment(exp_id: int, session: Session = Depends(get_session)):
    return state(session, _exp(session, exp_id))


class ExperimentPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    unit: Optional[str] = Field(None, max_length=20)
    levels: Optional[str] = Field(None, max_length=200)
    sample_ms: Optional[int] = None
    note: Optional[str] = Field(None, max_length=2000)


@router.patch("/experiments/{exp_id}")
def update_experiment(exp_id: int, data: ExperimentPatch, session: Session = Depends(get_session)):
    exp = _exp(session, exp_id)
    if data.name is not None:
        exp.name = data.name.strip()
    if data.unit is not None:
        exp.unit = data.unit.strip() or "mg/L"
    if data.levels is not None:
        exp.levels = data.levels
    if data.sample_ms is not None:
        exp.sample_ms = min(max(int(data.sample_ms), 500), 20000)
    if data.note is not None:
        exp.note = data.note
    session.add(exp)
    session.commit()
    return state(session, exp)


class ReadingIn(BaseModel):
    kind: str
    raw: float
    conc: Optional[float] = None
    label: str = Field("", max_length=80)
    sd: Optional[float] = None
    n: Optional[int] = None
    how: str = "board"


@router.post("/experiments/{exp_id}/readings")
def add_reading(exp_id: int, data: ReadingIn, session: Session = Depends(get_session)):
    exp = _exp(session, exp_id)
    if data.kind not in ("dark", "blank", "standard", "sample"):
        raise HTTPException(422, "ชนิดค่าที่อ่านไม่ถูกต้อง")
    if not math.isfinite(data.raw):
        raise HTTPException(422, "ค่าแสงต้องเป็นตัวเลข")
    if data.kind == "standard" and (data.conc is None or not math.isfinite(data.conc) or data.conc <= 0):
        raise HTTPException(422, "ต้องระบุความเข้มข้นของสารมาตรฐาน (มากกว่า 0)")
    label = data.label.strip()
    if data.kind == "sample" and not label:
        n = len(session.exec(select(Reading.label).where(Reading.experiment_id == exp.id, Reading.kind == "sample")
                             .distinct()).all())
        label = f"ตัวอย่าง {n + 1}"
    session.add(Reading(experiment_id=exp.id, kind=data.kind, raw=data.raw, sd=data.sd, n=data.n,
                        conc=data.conc if data.kind == "standard" else None,
                        label=label if data.kind == "sample" else "",
                        how="manual" if data.how == "manual" else "board"))
    session.commit()
    return state(session, exp)


@router.delete("/readings/{reading_id}")
def delete_reading(reading_id: int, session: Session = Depends(get_session)):
    r = session.get(Reading, reading_id)
    if not r:
        raise HTTPException(404, "ไม่พบค่านี้")
    exp = _exp(session, r.experiment_id)
    session.delete(r)
    session.commit()
    return state(session, exp)
