"""เว็บแอป ArsenEye — หน้าเว็บทั้งหมด (ภาษาไทย)

วิธีปัจจุบัน: วัดฟอสเฟตด้วย molybdenum blue ช่องเดียว อ่านค่าแสงจากเซนเซอร์ของ GoGo Board 7
เริ่มใช้งาน:  ./run.sh   แล้วเปิด http://localhost:8000
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, func, or_, select

from . import chem, csvio
from .api import router as api_router
from .db import get_session, init_db
from .models import Calibration, Run, Sample
from .services import (ValidationError, active_calibration, finalize_run, last_runs, parse_dt, parse_float,
                       parse_points, recompute_all, samples_needing_retry)

APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="ArsenEye", description="บันทึกผลวัดฟอสเฟตด้วยเซนเซอร์แสงของ GoGo Board 7", lifespan=lifespan)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


# ---------------------------------------------------------------- ตัวช่วยของเทมเพลต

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


def dtinput(dt: Optional[datetime]) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M") if dt else ""


def asset(path: str) -> str:
    """URL ของไฟล์ใน static พร้อมเลขเวอร์ชันตามเวลาแก้ไขไฟล์
    เบราว์เซอร์จะโหลดไฟล์ใหม่ทุกครั้งที่ไฟล์เปลี่ยน แทนที่จะใช้ไฟล์เก่าในแคช"""
    f = APP_DIR / "static" / path
    try:
        v = int(f.stat().st_mtime)
    except OSError:
        v = 0
    return f"/static/{path}?v={v}"


templates.env.filters.update(thdate=thdate, num=num, dtinput=dtinput)
templates.env.globals.update(asset=asset, EQUIV_NOTE=chem.EQUIV_NOTE, BELOW_LOD_TEXT=chem.BELOW_LOD_TEXT,
                             AS_PER_P=chem.AS_PER_P)

NAV = [
    ("/", "ภาพรวม", "home"),
    ("/samples", "ตัวอย่างน้ำ", "flask"),
    ("/runs", "ผลการวัด", "list"),
    ("/gogo", "GoGo Board", "usb"),
    ("/linearity", "ทดสอบเซนเซอร์แสง", "linear"),
    ("/calibrations", "สอบเทียบ", "ruler"),
    ("/data", "ส่งออก", "swap"),
    ("/about", "เกี่ยวกับระบบ", "info"),
]


def render(request: Request, name: str, status_code: int = 200, **ctx):
    path = request.url.path
    active = max((href for href, _, _ in NAV if path == href or (href != "/" and path.startswith(href))),
                 key=len, default="/")
    ctx.setdefault("msg", request.query_params.get("msg", ""))
    ctx.setdefault("err", request.query_params.get("err", ""))
    return templates.TemplateResponse(request, name, {"nav": NAV, "active_nav": active, **ctx},
                                      status_code=status_code)


def go(url: str, msg: str = "", err: str = "") -> RedirectResponse:
    if msg or err:
        sep = "&" if "?" in url else "?"
        url += sep + ("msg=" + quote(msg) if msg else "err=" + quote(err))
    return RedirectResponse(url, status_code=303)


def form_str(form, key: str) -> str:
    return str(form.get(key) or "").strip()


# ---------------------------------------------------------------- ภาพรวม

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, session: Session = Depends(get_session)):
    n_samples = session.exec(select(func.count(Sample.id))).one()
    n_runs = session.exec(select(func.count(Run.id))).one()
    n_valid = session.exec(select(func.count(Run.id)).where(Run.qc_status == "VALID")).one()
    recent = session.exec(select(Run).order_by(Run.measured_at.desc(), Run.id.desc()).limit(8)).all()
    samples = {s.id: s for s in session.exec(select(Sample)).all()}
    return render(request, "dashboard.html", n_samples=n_samples, n_runs=n_runs, n_valid=n_valid, recent=recent,
                  samples=samples, retry=samples_needing_retry(session), cal=active_calibration(session))


# ---------------------------------------------------------------- ตัวอย่างน้ำ

def _sample_from_form(sample: Sample, form) -> Sample:
    sample.code = form_str(form, "code")
    if not sample.code:
        raise ValidationError("ต้องระบุรหัสตัวอย่าง")
    sample.collector = form_str(form, "collector")
    sample.note = form_str(form, "note")
    return sample


def _next_code(session: Session) -> str:
    year = datetime.now().year + 543
    n = session.exec(select(func.count(Sample.id)).where(Sample.code.startswith(f"AE-{year}-"))).one()
    return f"AE-{year}-{n + 1:03d}"


@app.get("/samples", response_class=HTMLResponse)
def samples_page(request: Request, q: str = "", session: Session = Depends(get_session)):
    query = select(Sample).order_by(Sample.created_at.desc(), Sample.id.desc())
    if q:
        query = query.where(or_(Sample.code.contains(q), Sample.note.contains(q), Sample.collector.contains(q)))
    last, n = last_runs(session)
    return render(request, "samples.html", samples=session.exec(query).all(), last=last, n=n, q=q)


@app.get("/samples/new", response_class=HTMLResponse)
def sample_new(request: Request, session: Session = Depends(get_session)):
    return render(request, "sample_form.html", sample=Sample(code=_next_code(session)))


@app.post("/samples")
async def sample_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    try:
        sample = _sample_from_form(Sample(code=""), form)
        if session.exec(select(Sample).where(Sample.code == sample.code)).first():
            raise ValidationError(f"รหัสตัวอย่าง {sample.code} มีอยู่แล้ว")
    except ValidationError as e:
        return go("/samples/new", err=str(e))
    session.add(sample)
    session.commit()
    return go(f"/samples/{sample.id}", msg="เพิ่มตัวอย่างน้ำแล้ว บันทึกผลการวัดได้เลย")


@app.get("/samples/{sample_id}", response_class=HTMLResponse)
def sample_detail(sample_id: int, request: Request, session: Session = Depends(get_session)):
    sample = session.get(Sample, sample_id) or _404()
    runs = session.exec(select(Run).where(Run.sample_id == sample_id).order_by(Run.measured_at)).all()
    return render(request, "sample_detail.html", sample=sample, runs=runs)


@app.get("/samples/{sample_id}/edit", response_class=HTMLResponse)
def sample_edit(sample_id: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "sample_form.html", sample=session.get(Sample, sample_id) or _404())


@app.post("/samples/{sample_id}/edit")
async def sample_update(sample_id: int, request: Request, session: Session = Depends(get_session)):
    sample = session.get(Sample, sample_id) or _404()
    try:
        _sample_from_form(sample, await request.form())
        dup = session.exec(select(Sample).where(Sample.code == sample.code, Sample.id != sample_id)).first()
        if dup:
            raise ValidationError(f"รหัสตัวอย่าง {sample.code} มีอยู่แล้ว")
    except ValidationError as e:
        session.rollback()
        return go(f"/samples/{sample_id}/edit", err=str(e))
    session.add(sample)
    session.commit()
    return go(f"/samples/{sample_id}", msg="บันทึกแล้ว")


@app.post("/samples/{sample_id}/delete")
def sample_delete(sample_id: int, session: Session = Depends(get_session)):
    sample = session.get(Sample, sample_id) or _404()
    for r in session.exec(select(Run).where(Run.sample_id == sample_id)).all():
        session.delete(r)
    session.delete(sample)
    session.commit()
    return go("/samples", msg=f"ลบตัวอย่าง {sample.code} และผลการวัดทั้งหมดแล้ว")


# ---------------------------------------------------------------- ผลการวัด

@app.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request, qc: str = "", session: Session = Depends(get_session)):
    query = select(Run).order_by(Run.measured_at.desc(), Run.id.desc())
    if qc in chem.QC_STATUSES:
        query = query.where(Run.qc_status == qc)
    runs = session.exec(query.limit(500)).all()
    samples = {s.id: s for s in session.exec(select(Sample)).all()}
    return render(request, "runs.html", runs=runs, samples=samples, qc=qc)


@app.get("/runs/new", response_class=HTMLResponse)
def run_new(request: Request, sample_id: str = "", session: Session = Depends(get_session)):
    samples = session.exec(select(Sample).order_by(Sample.created_at.desc(), Sample.id.desc())).all()
    return render(request, "run_form.html", samples=samples, sample_id=sample_id,
                  now=datetime.now().replace(second=0, microsecond=0), cal=active_calibration(session))


def _run_from_form(form, run: Run) -> Run:
    run.measured_at = parse_dt(form.get("measured_at")) or datetime.now().replace(microsecond=0)
    run.temperature_c = parse_float(form.get("temperature_c"))
    run.reaction_min = parse_float(form.get("reaction_min"))
    run.i_dark = parse_float(form.get("i_dark"))
    run.i0 = parse_float(form.get("i0"))
    run.i = parse_float(form.get("i"))
    run.qc_status = form_str(form, "qc_status") or "VALID"
    run.qc_reason = form_str(form, "qc_reason")
    run.note = form_str(form, "note")
    return run


@app.post("/runs/new")
async def run_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    sid = form_str(form, "sample_id")
    if not sid.isdigit() or not session.get(Sample, int(sid)):
        return go("/runs/new", err="กรุณาเลือกตัวอย่างน้ำ")
    try:
        run = finalize_run(session, _run_from_form(form, Run(sample_id=int(sid))))
    except ValidationError as e:
        session.rollback()
        return go(f"/runs/new?sample_id={sid}", err=str(e))
    session.add(run)
    session.commit()
    return go(f"/runs/{run.id}", msg="บันทึกผลการวัดแล้ว")


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_detail(run_id: int, request: Request, session: Session = Depends(get_session)):
    run = session.get(Run, run_id) or _404()
    return render(request, "run_detail.html", run=run, sample=session.get(Sample, run.sample_id),
                  cal=session.get(Calibration, run.calibration_id) if run.calibration_id else None)


@app.post("/runs/{run_id}/delete")
def run_delete(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id) or _404()
    sample_id = run.sample_id
    session.delete(run)
    session.commit()
    return go(f"/samples/{sample_id}", msg="ลบผลการวัดแล้ว")


# ---------------------------------------------------------------- สอบเทียบ

@app.get("/calibrations", response_class=HTMLResponse)
def calibrations_page(request: Request, session: Session = Depends(get_session)):
    cals = session.exec(select(Calibration).order_by(Calibration.calibrated_at.desc())).all()
    return render(request, "calibrations.html", cals=cals, now=datetime.now().replace(second=0, microsecond=0))


@app.post("/calibrations")
async def calibration_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    try:
        fit = chem.fit_k(parse_points(form_str(form, "points")))
    except (ValidationError, chem.ChemError) as e:
        return go("/calibrations", err=str(e))
    cal = Calibration(name=form_str(form, "name") or f"ค่าสอบเทียบ {thdate(datetime.now(), False)}",
                      points=form_str(form, "points"), k=fit.k, r2=fit.r2,
                      range_min=fit.x_min, range_max=fit.x_max, lod=fit.lod, loq=fit.loq, note=form_str(form, "note"),
                      calibrated_at=parse_dt(form.get("calibrated_at")) or datetime.now())
    if form.get("activate") == "on":
        _deactivate_all(session)
        cal.active = True
    session.add(cal)
    session.commit()
    msg = "บันทึกค่าสอบเทียบแล้ว"
    if cal.active:
        msg += " ผลที่บันทึกใหม่จะใช้ค่า k นี้ (กด 'คำนวณผลเดิมใหม่' ถ้าต้องการปรับผลเก่า)"
    return go("/calibrations", msg=msg)


def _deactivate_all(session: Session):
    for c in session.exec(select(Calibration).where(Calibration.active == True)).all():  # noqa: E712
        c.active = False
        session.add(c)


@app.post("/calibrations/{cal_id}/activate")
def calibration_activate(cal_id: int, session: Session = Depends(get_session)):
    cal = session.get(Calibration, cal_id) or _404()
    _deactivate_all(session)
    cal.active = True
    session.add(cal)
    session.commit()
    return go("/calibrations", msg=f"ตั้ง '{cal.name}' เป็นค่าที่ใช้งานแล้ว")


@app.post("/calibrations/{cal_id}/delete")
def calibration_delete(cal_id: int, session: Session = Depends(get_session)):
    cal = session.get(Calibration, cal_id) or _404()
    if session.exec(select(Run).where(Run.calibration_id == cal_id)).first():
        return go("/calibrations", err="ลบไม่ได้ เพราะมีผลการวัดที่คำนวณด้วยค่านี้ (ตั้งค่าอื่นแล้วกด 'คำนวณผลเดิมใหม่' ก่อน)")
    session.delete(cal)
    session.commit()
    return go("/calibrations", msg="ลบค่าสอบเทียบแล้ว")


@app.post("/calibrations/recompute")
def calibration_recompute(session: Session = Depends(get_session)):
    n = recompute_all(session)
    return go("/calibrations", msg=f"คำนวณผลใหม่ {n} รอบด้วยค่า k ที่ใช้งานอยู่แล้ว")


# ---------------------------------------------------------------- ส่งออก

@app.get("/data", response_class=HTMLResponse)
def data_page(request: Request):
    return render(request, "data.html")


@app.get("/data/runs.csv")
def data_export(start: str = "", end: str = "", session: Session = Depends(get_session)):
    s = parse_dt(start) if start else None
    e = parse_dt(end) if end else None
    if e and e.hour == 0 and e.minute == 0:
        e = e + timedelta(days=1) - timedelta(seconds=1)
    name = f"arseneye_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(csvio.export_runs(session, s, e), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


# ---------------------------------------------------------------- GoGo Board (WebHID)

@app.get("/gogo", response_class=HTMLResponse)
def gogo_page(request: Request):
    return render(request, "gogo.html")


@app.get("/linearity", response_class=HTMLResponse)
def linearity_page(request: Request):
    """ทดสอบว่าเซนเซอร์แสงให้ค่าการดูดกลืนเป็นเส้นตรงกับความเข้มข้นหรือไม่ (ก่อนวัดตัวอย่างจริง)"""
    return render(request, "linearity.html")


# ---------------------------------------------------------------- อื่น ๆ

@app.get("/about", response_class=HTMLResponse)
def about(request: Request):
    return render(request, "about.html")


def _404():
    raise HTTPException(404, "ไม่พบข้อมูล")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": getattr(exc, "detail", "ไม่พบ")}, status_code=404)
    return render(request, "error.html", status_code=404, code=404, message="ไม่พบหน้าหรือข้อมูลที่ต้องการ")
