"""เว็บแอป ArsenEye: วัดแสงที่ผ่านสารด้วย GoGo Board 7 แล้วคำนวณความเข้มข้นให้

เริ่มใช้งาน:  ./run.sh   แล้วเปิด http://localhost:8000
"""
from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, func, select

from . import chem, csvio
from .api import router as api_router
from .api import state
from .db import get_session, init_db
from .models import Experiment, Reading

APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="ArsenEye", description="วัดแสงที่ผ่านสารด้วย GoGo Board 7 แล้วคำนวณความเข้มข้น", lifespan=lifespan)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")

TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def thdate(dt: Optional[datetime], with_time: bool = True) -> str:
    if not dt:
        return "–"
    s = f"{dt.day} {TH_MONTHS[dt.month - 1]} {dt.year + 543}"
    return f"{s} {dt:%H:%M}" if with_time else s


def num(v, digits: int = 3) -> str:
    if v is None or v == "":
        return "–"
    return f"{v:.{digits}f}"


def asset(path: str) -> str:
    """URL ของไฟล์ใน static พร้อมเลขเวอร์ชันตามเวลาแก้ไขไฟล์ เบราว์เซอร์จะไม่ใช้ไฟล์เก่าในแคช"""
    try:
        v = int((APP_DIR / "static" / path).stat().st_mtime)
    except OSError:
        v = 0
    return f"/static/{path}?v={v}"


templates.env.filters.update(thdate=thdate, num=num)
templates.env.globals.update(asset=asset, EQUIV_NOTE=chem.EQUIV_NOTE, AS_PER_P=chem.AS_PER_P)

NAV = [
    ("/", "วัด", "linear"),
    ("/history", "ผลที่ผ่านมา", "list"),
    ("/gogo", "ตั้งค่าบอร์ด", "usb"),
    ("/help", "วิธีใช้", "info"),
]


def render(request: Request, name: str, status_code: int = 200, active: str = "", **ctx):
    path = request.url.path
    if not active:
        active = max((href for href, _, _ in NAV if path == href or (href != "/" and path.startswith(href))),
                     key=len, default="/")
    ctx.setdefault("msg", request.query_params.get("msg", ""))
    ctx.setdefault("err", request.query_params.get("err", ""))
    return templates.TemplateResponse(request, name, {"nav": NAV, "active_nav": active, **ctx},
                                      status_code=status_code)


def go(url: str, msg: str = "") -> RedirectResponse:
    if msg:
        url += ("&" if "?" in url else "?") + "msg=" + quote(msg)
    return RedirectResponse(url, status_code=303)


def _new_experiment(session: Session, copy_from: Optional[Experiment] = None, name: str = "") -> Experiment:
    n = session.exec(select(func.count(Experiment.id))).one()
    exp = Experiment(name=name.strip()[:120] or f"การทดลองที่ {n + 1}")
    if copy_from:   # ใช้ชุดความเข้มข้นและหน่วยเดิม จะได้ไม่ต้องตั้งใหม่ทุกครั้ง
        exp.unit, exp.levels, exp.sample_ms = copy_from.unit, copy_from.levels, copy_from.sample_ms
    session.add(exp)
    session.commit()
    return exp


def _latest(session: Session) -> Optional[Experiment]:
    return session.exec(select(Experiment).order_by(Experiment.id.desc())).first()


# ---------------------------------------------------------------- หน้าวัด

@app.get("/", response_class=HTMLResponse)
def lab_latest(request: Request, session: Session = Depends(get_session)):
    exp = _latest(session) or _new_experiment(session)
    return render(request, "lab.html", exp=exp, initial=state(session, exp), latest=True)


@app.get("/experiments/{exp_id}", response_class=HTMLResponse)
def lab_open(exp_id: int, request: Request, session: Session = Depends(get_session)):
    exp = session.get(Experiment, exp_id) or _404()
    latest = _latest(session)
    return render(request, "lab.html", active="/", exp=exp, initial=state(session, exp),
                  latest=latest is not None and latest.id == exp.id)


@app.post("/experiments/new")
def lab_new(name: str = Form(""), session: Session = Depends(get_session)):
    _new_experiment(session, _latest(session), name)
    return go("/")


@app.post("/experiments/{exp_id}/delete")
def lab_delete(exp_id: int, session: Session = Depends(get_session)):
    exp = session.get(Experiment, exp_id) or _404()
    name = exp.name or "การทดลอง"
    for r in session.exec(select(Reading).where(Reading.experiment_id == exp_id)).all():
        session.delete(r)
    session.delete(exp)
    session.commit()
    return go("/history", msg=f"ลบ {name} แล้ว")


@app.get("/experiments/{exp_id}/export.csv")
def lab_export(exp_id: int, session: Session = Depends(get_session)):
    exp = session.get(Experiment, exp_id) or _404()
    ascii_name = f"arseneye_{exp.id}_{exp.created_at:%Y%m%d}.csv"
    nice = re.sub(r'[\\/:*?"<>|]+', "_", exp.name.strip()) or ascii_name[:-4]
    disposition = f"attachment; filename={ascii_name}; filename*=UTF-8''{quote(nice + '.csv')}"
    return Response(csvio.export_experiment(state(session, exp)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": disposition})


# ---------------------------------------------------------------- ผลที่ผ่านมา

@app.get("/history", response_class=HTMLResponse)
def history(request: Request, session: Session = Depends(get_session)):
    rows = []
    for exp in session.exec(select(Experiment).order_by(Experiment.id.desc())).all():
        st = state(session, exp)
        times = [r["at"] for k in ("darks", "blanks", "standards", "samples") for r in st[k]]
        last = datetime.fromisoformat(max(times)) if times else None
        rows.append({"exp": exp, "fit": st["fit"], "n_std": len(st["levels"]), "groups": st["sample_groups"],
                     "n_readings": len(times), "last": last})
    return render(request, "history.html", rows=rows)


# ---------------------------------------------------------------- อื่น ๆ

@app.get("/gogo", response_class=HTMLResponse)
def gogo_page(request: Request):
    return render(request, "gogo.html")


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return render(request, "help.html")


def _404():
    raise HTTPException(404, "ไม่พบข้อมูล")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": getattr(exc, "detail", "ไม่พบ")}, status_code=404)
    return render(request, "error.html", status_code=404, code=404, message="ไม่พบหน้าหรือข้อมูลที่ต้องการ")
