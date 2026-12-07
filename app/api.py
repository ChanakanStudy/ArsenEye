"""REST API สำหรับโปรแกรมวิเคราะห์ภาพ, สคริปต์เชื่อม GoGo Board และกราฟบนหน้าเว็บ"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from . import chem, imaging
from .db import UPLOAD_DIR, get_session
from .models import Run, Sample, Site
from .services import ValidationError, finalize_run, get_or_create_sample, parse_points

router = APIRouter(prefix="/api", tags=["api"])

API_TOKEN = os.environ.get("ARSENEYE_TOKEN", "")
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def check_token(x_api_key: Optional[str] = Header(default=None)):
    if API_TOKEN and x_api_key != API_TOKEN:
        raise HTTPException(status_code=401, detail="X-API-Key ไม่ถูกต้อง")


@router.get("/health")
def health():
    return {"ok": True, "app": "ArsenEye", "time": datetime.now().isoformat(timespec="seconds")}


# ---------------------------------------------------------------- ผลการวัด

class RunIn(BaseModel):
    sample_code: str = Field(..., description="รหัสตัวอย่าง (ถ้ายังไม่มีจะสร้างใหม่)")
    site_id: Optional[int] = None
    measured_at: Optional[datetime] = None
    temperature_c: Optional[float] = None
    reaction_min: Optional[float] = None
    color_channel: str = ""
    a_u: Optional[float] = None
    a_o: Optional[float] = None
    a_r: Optional[float] = None
    p_dark: Optional[List[float]] = Field(None, description="[U, O, R]")
    p_blank: Optional[List[float]] = Field(None, description="[U, O, R]")
    p_sample: Optional[List[float]] = Field(None, description="[U, O, R]")
    qc_status: str = "VALID"
    qc_reason: str = ""
    note: str = ""


def run_to_dict(run: Run) -> dict:
    d = run.model_dump()
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat(timespec="seconds")
    if not run.conc_shown:
        d["conc_estimate"] = None  # ไม่ส่งตัวเลขที่ยังไม่อนุญาตให้แสดง
    return d


@router.post("/runs", dependencies=[Depends(check_token)])
def create_run(data: RunIn, session: Session = Depends(get_session)):
    site = session.get(Site, data.site_id) if data.site_id else None
    if data.site_id and site is None:
        raise HTTPException(404, "ไม่พบแหล่งน้ำ site_id นี้")
    try:
        sample = get_or_create_sample(session, data.sample_code, site)
        run = Run(sample_id=sample.id, measured_at=data.measured_at or datetime.now(), source="api",
                  temperature_c=data.temperature_c, reaction_min=data.reaction_min, color_channel=data.color_channel,
                  a_u=data.a_u, a_o=data.a_o, a_r=data.a_r, qc_status=data.qc_status.upper(),
                  qc_reason=data.qc_reason, note=data.note)
        for key in ("p_dark", "p_blank", "p_sample"):
            vals = getattr(data, key)
            if vals is not None:
                if len(vals) != 3:
                    raise ValidationError(f"{key} ต้องมี 3 ค่า [U, O, R]")
                for ch, v in zip("uor", vals):
                    setattr(run, f"{key}_{ch}", v)
        finalize_run(session, run)
    except ValidationError as e:
        session.rollback()
        raise HTTPException(422, str(e))
    session.add(run)
    session.commit()
    session.refresh(run)
    return run_to_dict(run)


@router.get("/runs/{run_id}")
def get_run(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id)
    if not run:
        raise HTTPException(404, "ไม่พบรอบการวัด")
    return run_to_dict(run)


# ---------------------------------------------------------------- วิเคราะห์ภาพ

def _save_upload(f: UploadFile, folder: Path, name: str) -> Path:
    ext = Path(f.filename or "").suffix.lower()
    if ext not in IMG_EXT:
        ext = ".jpg"
    path = folder / f"{name}{ext}"
    with path.open("wb") as out:
        shutil.copyfileobj(f.file, out)
    return path


@router.post("/analyze")
def analyze_images(sample: UploadFile = File(...), blank: UploadFile = File(...),
                   dark: Optional[UploadFile] = File(None), rois: str = Form(""), color: str = Form("R")):
    token = uuid.uuid4().hex
    folder = UPLOAD_DIR / "tmp" / token
    folder.mkdir(parents=True, exist_ok=True)
    try:
        paths = {"sample": _save_upload(sample, folder, "sample"), "blank": _save_upload(blank, folder, "blank")}
        if dark is not None and dark.filename:
            paths["dark"] = _save_upload(dark, folder, "dark")
        imgs = {k: imaging.decode(p.read_bytes()) for k, p in paths.items()}
        h, w = imgs["sample"].shape[:2]
        if rois:
            raw = json.loads(rois)
            roi_map = {ch: imaging.Roi(**{k: int(round(float(raw[ch][k]))) for k in ("x", "y", "w", "h")})
                       for ch in imaging.CHANNELS}
        else:
            roi_map = imaging.default_rois(w, h)
        res = imaging.analyze(imgs["sample"], imgs["blank"], roi_map, imgs.get("dark"), color)
    except (imaging.ImageError, ValueError, KeyError, TypeError) as e:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(422, f"วิเคราะห์ภาพไม่สำเร็จ: {e}")
    out = asdict(res)
    out["token"] = token
    out["size"] = {"w": w, "h": h}
    out["rois"] = {ch: asdict(r) for ch, r in roi_map.items()}
    return out


# ---------------------------------------------------------------- กราฟแนวโน้ม

METRICS = {
    "conc": ("ความเข้มข้นสารหนูรวม (µg/L)", lambda r: r.conc_estimate if r.conc_shown else None),
    "d_total": ("ΔA* รวม (O − R)", lambda r: r.d_total),
    "d_as5": ("ΔA* As(V) (U − R)", lambda r: r.d_as5),
    "d_as3": ("ΔA* As(III) (O − U)", lambda r: r.d_as3),
    "a_u": ("A* ช่อง U", lambda r: r.a_u),
    "a_o": ("A* ช่อง O", lambda r: r.a_o),
    "a_r": ("A* ช่อง R", lambda r: r.a_r),
    "temperature_c": ("อุณหภูมิ (°C)", lambda r: r.temperature_c),
}


@router.get("/trends")
def trends(metric: str = "d_total", site_ids: str = "", valid_only: bool = True,
           session: Session = Depends(get_session)):
    if metric not in METRICS:
        raise HTTPException(422, "metric ไม่ถูกต้อง")
    label, getter = METRICS[metric]
    q = select(Run, Sample, Site).join(Sample, Run.sample_id == Sample.id).join(Site, Sample.site_id == Site.id)
    ids = [int(x) for x in site_ids.split(",") if x.strip().isdigit()]
    if ids:
        q = q.where(Site.id.in_(ids))
    if valid_only:
        q = q.where(Run.qc_status == "VALID")
    series = {}
    for run, sample, site in session.exec(q.order_by(Run.measured_at)).all():
        y = getter(run)
        if y is None:
            continue
        s = series.setdefault(site.id, {"site_id": site.id, "name": site.name, "points": []})
        s["points"].append({"x": int(run.measured_at.timestamp() * 1000), "y": round(y, 4),
                            "sample": sample.code, "run_id": run.id, "qc": run.qc_status,
                            "anomaly": run.anomaly_flag and not run.anomaly_dismissed})
    return {"metric": metric, "label": label, "limit": chem.ARSENIC_LIMIT_UG_L if metric == "conc" else None,
            "series": list(series.values())}


# ---------------------------------------------------------------- สอบเทียบ

class FitIn(BaseModel):
    points: str


@router.post("/calibrations/fit")
def fit_calibration(data: FitIn):
    try:
        pts = parse_points(data.points)
        fit = chem.linear_fit(pts)
    except (ValidationError, chem.ChemError) as e:
        raise HTTPException(422, str(e))
    return {**asdict(fit), "points": pts}


@router.get("/sites")
def list_sites(session: Session = Depends(get_session)):
    return [s.model_dump(mode="json") for s in session.exec(select(Site).order_by(Site.name)).all()]

