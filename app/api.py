"""REST API ขนาดเล็กสำหรับหน้าเว็บ"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from . import chem
from .db import get_session
from .models import Run
from .services import ValidationError, parse_points

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/health")
def health():
    return {"ok": True, "app": "ArsenEye", "time": datetime.now().isoformat(timespec="seconds")}


@router.get("/runs/{run_id}")
def get_run(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id)
    if not run:
        raise HTTPException(404, "ไม่พบรอบการวัด")
    return run.model_dump(mode="json")


class FitIn(BaseModel):
    points: str


@router.post("/calibrations/fit")
def fit_calibration(data: FitIn):
    try:
        pts = parse_points(data.points)
        fit = chem.fit_k(pts)
    except (ValidationError, chem.ChemError) as e:
        raise HTTPException(422, str(e))
    return {**asdict(fit), "points": pts}
