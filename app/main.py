"""เว็บแอป ArsenEye — หน้าเว็บทั้งหมด (ภาษาไทย)

เริ่มใช้งาน:  ./run.sh   แล้วเปิด http://localhost:8000
"""
from __future__ import annotations

import shutil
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

from . import anomaly, chem, csvio, seed, viz
from .api import router as api_router
from .db import UPLOAD_DIR, get_session, init_db
from .models import Calibration, Run, Sample, Site
from .services import (ValidationError, active_calibration, finalize_run, latest_runs_by_site, parse_dt,
                       parse_float, parse_points, recompute_all, samples_needing_retry, species_estimates)

APP_DIR = Path(__file__).resolve().parent

@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="ArsenEye", description="ระบบบันทึกและแสดงผลการคัดกรองสารหนูอนินทรีย์ในแหล่งน้ำ", lifespan=lifespan)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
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
templates.env.globals.update(LIMIT=chem.ARSENIC_LIMIT_UG_L, NEAR=chem.NEAR_LIMIT_UG_L, LEVEL_LABELS=chem.LEVEL_LABELS,
                             gauge_data=viz.gauge, mech_data=viz.mechanism, asset=asset)

NAV = [
    ("/", "สถานีเฝ้าระวัง", "home"),
    ("/sites", "แหล่งน้ำ", "map"),
    ("/samples", "ตัวอย่างน้ำ", "flask"),
    ("/runs", "ผลการวัด", "list"),
    ("/measure/image", "วิเคราะห์ภาพ", "camera"),
    ("/gogo", "GoGo Board", "usb"),
    ("/linearity", "ทดสอบเซนเซอร์แสง", "linear"),
    ("/trends", "กราฟแนวโน้ม", "chart"),
    ("/calibrations", "สอบเทียบ", "ruler"),
    ("/anomalies", "ข้อมูลผิดปกติ", "alert"),
    ("/data", "นำเข้า/ส่งออก", "swap"),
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


# ---------------------------------------------------------------- แดชบอร์ด

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, session: Session = Depends(get_session)):
    sites = session.exec(select(Site).order_by(Site.name)).all()
    latest = latest_runs_by_site(session)
    sample_codes = {s.id: s for s in session.exec(select(Sample)).all()}
    n_runs = session.exec(select(func.count(Run.id))).one()
    n_valid = session.exec(select(func.count(Run.id)).where(Run.qc_status == "VALID")).one()
    n_anom = session.exec(select(func.count(Run.id)).where(Run.anomaly_flag == True,  # noqa: E712
                                                          Run.anomaly_dismissed == False)).one()  # noqa: E712
    recent = session.exec(select(Run).order_by(Run.measured_at.desc()).limit(8)).all()
    site_rows = []
    for s in sites:
        r = latest.get(s.id)
        site_rows.append({"site": s, "run": r, "sample": sample_codes.get(r.sample_id) if r else None})
    order = {"high": 0, "near": 1, "low": 2, "unknown": 3}
    site_rows.sort(key=lambda x: (order.get(x["run"].level if x["run"] else "unknown", 3), x["site"].name))
    return render(request, "dashboard.html", sites=sites, site_rows=site_rows, n_runs=n_runs, n_valid=n_valid,
                  n_samples=len(sample_codes), n_anom=n_anom, retry=samples_needing_retry(session),
                  recent=recent, samples=sample_codes, cal=active_calibration(session),
                  has_demo=any(s.is_demo for s in sites))


@app.post("/demo/seed")
def demo_seed(session: Session = Depends(get_session)):
    seed.seed_demo(session)
    return go("/", msg="ใส่ข้อมูลสาธิตแล้ว (ข้อมูลสมมติ ไม่ใช่ผลตรวจจริง)")


@app.post("/demo/clear")
def demo_clear(session: Session = Depends(get_session)):
    seed.clear_demo(session)
    return go("/", msg="ลบข้อมูลสาธิตทั้งหมดแล้ว")


# ---------------------------------------------------------------- แหล่งน้ำ

def _site_from_form(site: Site, form) -> Site:
    site.name = form_str(form, "name")
    if not site.name:
        raise ValidationError("ต้องระบุชื่อแหล่งน้ำ")
    site.basin = form_str(form, "basin")
    site.district = form_str(form, "district")
    site.lat = parse_float(form.get("lat"))
    site.lng = parse_float(form.get("lng"))
    if (site.lat is None) != (site.lng is None):
        raise ValidationError("ต้องกรอกละติจูดและลองจิจูดคู่กัน")
    site.note = form_str(form, "note")
    return site


@app.get("/sites", response_class=HTMLResponse)
def sites_page(request: Request, session: Session = Depends(get_session)):
    sites = session.exec(select(Site).order_by(Site.basin, Site.name)).all()
    counts = dict(session.exec(select(Sample.site_id, func.count(Sample.id)).group_by(Sample.site_id)).all())
    return render(request, "sites.html", sites=sites, counts=counts, latest=latest_runs_by_site(session))


@app.post("/sites")
async def sites_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    try:
        site = _site_from_form(Site(name=""), form)
    except ValidationError as e:
        return go("/sites", err=str(e))
    session.add(site)
    session.commit()
    return go(f"/sites/{site.id}", msg="เพิ่มแหล่งน้ำแล้ว")


@app.get("/sites/{site_id}", response_class=HTMLResponse)
def site_detail(site_id: int, request: Request, session: Session = Depends(get_session)):
    site = session.get(Site, site_id) or _404()
    samples = session.exec(select(Sample).where(Sample.site_id == site_id).order_by(Sample.collected_at.desc())).all()
    runs = session.exec(select(Run).where(Run.sample_id.in_([s.id for s in samples]))
                        .order_by(Run.measured_at.desc())).all() if samples else []
    last = {}
    for r in sorted(runs, key=lambda r: r.measured_at):
        last[r.sample_id] = r
    return render(request, "site_detail.html", site=site, samples=samples, last=last,
                  latest=latest_runs_by_site(session).get(site_id))


@app.get("/sites/{site_id}/edit", response_class=HTMLResponse)
def site_edit(site_id: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "site_form.html", site=session.get(Site, site_id) or _404())


@app.post("/sites/{site_id}/edit")
async def site_update(site_id: int, request: Request, session: Session = Depends(get_session)):
    site = session.get(Site, site_id) or _404()
    try:
        _site_from_form(site, await request.form())
    except ValidationError as e:
        session.rollback()
        return go(f"/sites/{site_id}/edit", err=str(e))
    session.add(site)
    session.commit()
    return go(f"/sites/{site_id}", msg="บันทึกแล้ว")


@app.post("/sites/{site_id}/delete")
def site_delete(site_id: int, session: Session = Depends(get_session)):
    site = session.get(Site, site_id) or _404()
    if session.exec(select(Sample).where(Sample.site_id == site_id)).first():
        return go(f"/sites/{site_id}", err="ลบไม่ได้ เพราะยังมีตัวอย่างน้ำของแหล่งนี้อยู่")
    session.delete(site)
    session.commit()
    return go("/sites", msg="ลบแหล่งน้ำแล้ว")


# ---------------------------------------------------------------- ตัวอย่างน้ำ

def _sample_from_form(sample: Sample, form) -> Sample:
    sample.code = form_str(form, "code")
    if not sample.code:
        raise ValidationError("ต้องระบุรหัสตัวอย่าง")
    sid = form_str(form, "site_id")
    sample.site_id = int(sid) if sid else None
    sample.collected_at = parse_dt(form.get("collected_at"))
    for k in ("collector", "color", "turbidity", "note"):
        setattr(sample, k, form_str(form, k))
    return sample


@app.get("/samples", response_class=HTMLResponse)
def samples_page(request: Request, q: str = "", site_id: str = "", session: Session = Depends(get_session)):
    query = select(Sample).order_by(Sample.collected_at.desc(), Sample.id.desc())
    if q:
        query = query.where(or_(Sample.code.contains(q), Sample.note.contains(q), Sample.collector.contains(q)))
    if site_id.isdigit():
        query = query.where(Sample.site_id == int(site_id))
    samples = session.exec(query).all()
    runs = session.exec(select(Run).order_by(Run.measured_at)).all()
    last, n = {}, {}
    for r in runs:
        last[r.sample_id] = r
        n[r.sample_id] = n.get(r.sample_id, 0) + 1
    sites = {s.id: s for s in session.exec(select(Site).order_by(Site.name)).all()}
    return render(request, "samples.html", samples=samples, sites=sites, last=last, n=n, q=q, site_id=site_id)


@app.get("/samples/new", response_class=HTMLResponse)
def sample_new(request: Request, site_id: str = "", session: Session = Depends(get_session)):
    sample = Sample(code=_next_code(session), site_id=int(site_id) if site_id.isdigit() else None,
                    collected_at=datetime.now().replace(second=0, microsecond=0))
    return render(request, "sample_form.html", sample=sample, sites=session.exec(select(Site).order_by(Site.name)).all())


def _next_code(session: Session) -> str:
    year = datetime.now().year + 543
    n = session.exec(select(func.count(Sample.id)).where(Sample.code.startswith(f"AE-{year}-"))).one()
    return f"AE-{year}-{n + 1:03d}"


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
    return render(request, "sample_detail.html", sample=sample, runs=runs,
                  site=session.get(Site, sample.site_id) if sample.site_id else None)


@app.get("/samples/{sample_id}/edit", response_class=HTMLResponse)
def sample_edit(sample_id: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "sample_form.html", sample=session.get(Sample, sample_id) or _404(),
                  sites=session.exec(select(Site).order_by(Site.name)).all())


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
        _delete_run_files(r)
        session.delete(r)
    session.delete(sample)
    session.commit()
    return go("/samples", msg=f"ลบตัวอย่าง {sample.code} และผลการวัดทั้งหมดแล้ว")


@app.get("/samples/{sample_id}/report", response_class=HTMLResponse)
def sample_report(sample_id: int, request: Request, session: Session = Depends(get_session)):
    sample = session.get(Sample, sample_id) or _404()
    runs = session.exec(select(Run).where(Run.sample_id == sample_id).order_by(Run.measured_at)).all()
    cals = {c.id: c for c in session.exec(select(Calibration)).all()}
    final = next((r for r in reversed(runs) if r.qc_status == "VALID"), None)
    return templates.TemplateResponse(request, "report.html", {
        "sample": sample, "runs": runs, "final": final, "cals": cals, "now": datetime.now(),
        "site": session.get(Site, sample.site_id) if sample.site_id else None})


# ---------------------------------------------------------------- ผลการวัด

@app.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request, qc: str = "", level: str = "", session: Session = Depends(get_session)):
    query = select(Run).order_by(Run.measured_at.desc())
    if qc in chem.QC_STATUSES:
        query = query.where(Run.qc_status == qc)
    if level in chem.LEVEL_LABELS:
        query = query.where(Run.level == level)
    runs = session.exec(query.limit(500)).all()
    samples = {s.id: s for s in session.exec(select(Sample)).all()}
    sites = {s.id: s for s in session.exec(select(Site)).all()}
    return render(request, "runs.html", runs=runs, samples=samples, sites=sites, qc=qc, level=level)


@app.get("/runs/new", response_class=HTMLResponse)
def run_new(request: Request, sample_id: str = "", session: Session = Depends(get_session)):
    samples = session.exec(select(Sample).order_by(Sample.created_at.desc())).all()
    return render(request, "run_form.html", samples=samples, sample_id=sample_id,
                  now=datetime.now().replace(second=0, microsecond=0), cal=active_calibration(session))


def _run_from_form(form, run: Run) -> Run:
    run.measured_at = parse_dt(form.get("measured_at")) or datetime.now()
    run.temperature_c = parse_float(form.get("temperature_c"))
    run.reaction_min = parse_float(form.get("reaction_min"))
    run.qc_status = form_str(form, "qc_status") or "VALID"
    run.qc_reason = form_str(form, "qc_reason")
    run.note = form_str(form, "note")
    run.color_channel = form_str(form, "color_channel") or run.color_channel
    for key in ("a_u", "a_o", "a_r", "p_dark_u", "p_dark_o", "p_dark_r", "p_blank_u", "p_blank_o", "p_blank_r",
                "p_sample_u", "p_sample_o", "p_sample_r"):
        if key in form:
            setattr(run, key, parse_float(form.get(key)))
    return run


@app.post("/runs/new")
async def run_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    sid = form_str(form, "sample_id")
    if not sid.isdigit() or not session.get(Sample, int(sid)):
        return go("/runs/new", err="กรุณาเลือกตัวอย่างน้ำ")
    try:
        run = _run_from_form(form, Run(sample_id=int(sid), source="manual"))
        if form_str(form, "mode") == "pixels":
            run.a_u = run.a_o = run.a_r = None
        if None in (run.a_u, run.a_o, run.a_r) and run.p_blank_u is None:
            raise ValidationError("กรอกค่า A* ทั้งสามช่อง หรือกรอกค่าพิกเซล Pblank/Psample")
        finalize_run(session, run)
    except ValidationError as e:
        session.rollback()
        return go(f"/runs/new?sample_id={sid}", err=str(e))
    session.add(run)
    session.commit()
    return go(f"/runs/{run.id}", msg="บันทึกผลการวัดแล้ว")


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_detail(run_id: int, request: Request, session: Session = Depends(get_session)):
    run = session.get(Run, run_id) or _404()
    sample = session.get(Sample, run.sample_id)
    return render(request, "run_detail.html", run=run, sample=sample,
                  site=session.get(Site, sample.site_id) if sample and sample.site_id else None,
                  cal=session.get(Calibration, run.calibration_id) if run.calibration_id else None,
                  species=species_estimates(session, run))


@app.post("/runs/{run_id}/delete")
def run_delete(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id) or _404()
    sample_id = run.sample_id
    _delete_run_files(run)
    session.delete(run)
    session.commit()
    return go(f"/samples/{sample_id}", msg="ลบผลการวัดแล้ว")


def _delete_run_files(run: Run):
    if run.id:
        shutil.rmtree(UPLOAD_DIR / "runs" / str(run.id), ignore_errors=True)


# ---------------------------------------------------------------- วิเคราะห์ภาพ

@app.get("/measure/image", response_class=HTMLResponse)
def measure_image(request: Request, sample_id: str = "", session: Session = Depends(get_session)):
    samples = session.exec(select(Sample).order_by(Sample.created_at.desc())).all()
    return render(request, "measure_image.html", samples=samples, sample_id=sample_id,
                  sites=session.exec(select(Site).order_by(Site.name)).all(), next_code=_next_code(session),
                  now=datetime.now().replace(second=0, microsecond=0))


@app.post("/measure/image")
async def measure_image_save(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    token = form_str(form, "token")
    tmp = UPLOAD_DIR / "tmp" / token
    if not token.isalnum() or not tmp.is_dir():
        return go("/measure/image", err="ไม่พบผลวิเคราะห์ภาพ กรุณากด 'วิเคราะห์' อีกครั้ง")
    sid = form_str(form, "sample_id")
    new_code = form_str(form, "new_code")
    if new_code and not sid:
        # สร้างรหัสตัวอย่างใหม่ได้ในขั้นบันทึก โดยไม่ต้องออกจากหน้าและเสียภาพที่วิเคราะห์ไว้
        site_id = form_str(form, "new_site_id")
        sample = session.exec(select(Sample).where(Sample.code == new_code)).first()
        if sample is None:
            sample = Sample(code=new_code, site_id=int(site_id) if site_id.isdigit() else None,
                            collected_at=datetime.now().replace(second=0, microsecond=0))
            session.add(sample)
            session.flush()
        sid = str(sample.id)
    if not sid.isdigit() or not session.get(Sample, int(sid)):
        return go("/measure/image", err="กรุณาเลือกตัวอย่างน้ำ หรือกรอกรหัสตัวอย่างใหม่")
    try:
        run = _run_from_form(form, Run(sample_id=int(sid), source="image"))
        finalize_run(session, run)
    except ValidationError as e:
        session.rollback()
        return go("/measure/image", err=str(e))
    session.add(run)
    session.commit()
    dest = UPLOAD_DIR / "runs" / str(run.id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(dest))
    for f in dest.iterdir():
        setattr(run, f"img_{f.stem}", f"runs/{run.id}/{f.name}")
    session.add(run)
    session.commit()
    _cleanup_tmp()
    return go(f"/runs/{run.id}", msg="บันทึกผลจากการวิเคราะห์ภาพแล้ว")


def _cleanup_tmp():
    """ลบภาพชั่วคราวที่วิเคราะห์แล้วไม่ได้บันทึก (เก่ากว่า 1 วัน)"""
    tmp = UPLOAD_DIR / "tmp"
    if not tmp.is_dir():
        return
    cutoff = (datetime.now() - timedelta(days=1)).timestamp()
    for d in tmp.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- กราฟแนวโน้ม

@app.get("/trends", response_class=HTMLResponse)
def trends_page(request: Request, session: Session = Depends(get_session)):
    sites = session.exec(select(Site).order_by(Site.basin, Site.name)).all()
    return render(request, "trends.html", sites=sites)


# ---------------------------------------------------------------- สอบเทียบ

KIND_LABELS = {"total": "สารหนูอนินทรีย์รวม (ΔA*_total)", "as5": "As(V) (ΔA*_As(V))", "as3": "As(III) (ΔA*_As(III))"}
templates.env.globals["KIND_LABELS"] = KIND_LABELS


@app.get("/calibrations", response_class=HTMLResponse)
def calibrations_page(request: Request, session: Session = Depends(get_session)):
    cals = session.exec(select(Calibration).order_by(Calibration.calibrated_at.desc())).all()
    return render(request, "calibrations.html", cals=cals, now=datetime.now().replace(second=0, microsecond=0))


@app.post("/calibrations")
async def calibration_create(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    try:
        pts = parse_points(form_str(form, "points"))
        fit = chem.linear_fit(pts)
    except (ValidationError, chem.ChemError) as e:
        return go("/calibrations", err=str(e))
    kind = form_str(form, "kind") or "total"
    if kind not in KIND_LABELS:
        return go("/calibrations", err="ชนิดกราฟไม่ถูกต้อง")
    cal = Calibration(name=form_str(form, "name") or f"กราฟสอบเทียบ {thdate(datetime.now(), False)}", kind=kind,
                      points=form_str(form, "points"), m=fit.m, b=fit.b, r2=fit.r2,
                      range_min=fit.x_min, range_max=fit.x_max, lod=fit.lod, loq=fit.loq,
                      verified=form.get("verified") == "on", note=form_str(form, "note"),
                      calibrated_at=parse_dt(form.get("calibrated_at")) or datetime.now())
    if form.get("activate") == "on":
        _deactivate(session, kind)
        cal.active = True
    session.add(cal)
    session.commit()
    msg = "บันทึกกราฟสอบเทียบแล้ว"
    if cal.active:
        msg += " — ผลที่บันทึกใหม่จะใช้กราฟนี้ (กด 'คำนวณผลเดิมใหม่' ถ้าต้องการปรับผลเก่า)"
    return go("/calibrations", msg=msg)


def _deactivate(session: Session, kind: str):
    for c in session.exec(select(Calibration).where(Calibration.kind == kind)).all():
        c.active = False
        session.add(c)


@app.post("/calibrations/{cal_id}/activate")
def calibration_activate(cal_id: int, session: Session = Depends(get_session)):
    cal = session.get(Calibration, cal_id) or _404()
    _deactivate(session, cal.kind)
    cal.active = True
    session.add(cal)
    session.commit()
    return go("/calibrations", msg=f"ตั้ง '{cal.name}' เป็นกราฟที่ใช้งานแล้ว")


@app.post("/calibrations/{cal_id}/verify")
def calibration_verify(cal_id: int, session: Session = Depends(get_session)):
    cal = session.get(Calibration, cal_id) or _404()
    cal.verified = not cal.verified
    session.add(cal)
    session.commit()
    return go("/calibrations", msg="ยืนยันกราฟแล้ว" if cal.verified else "ยกเลิกการยืนยันแล้ว")


@app.post("/calibrations/{cal_id}/delete")
def calibration_delete(cal_id: int, session: Session = Depends(get_session)):
    cal = session.get(Calibration, cal_id) or _404()
    if session.exec(select(Run).where(Run.calibration_id == cal_id)).first():
        return go("/calibrations", err="ลบไม่ได้ เพราะมีผลการวัดที่คำนวณด้วยกราฟนี้ (ตั้งกราฟอื่นแล้วกด 'คำนวณผลเดิมใหม่' ก่อน)")
    session.delete(cal)
    session.commit()
    return go("/calibrations", msg="ลบกราฟแล้ว")


@app.post("/calibrations/recompute")
def calibration_recompute(session: Session = Depends(get_session)):
    n = recompute_all(session)
    return go("/calibrations", msg=f"คำนวณผลใหม่ {n} รอบด้วยกราฟที่ใช้งานอยู่แล้ว")


# ---------------------------------------------------------------- ข้อมูลผิดปกติ

@app.get("/anomalies", response_class=HTMLResponse)
def anomalies_page(request: Request, show: str = "open", session: Session = Depends(get_session)):
    q = select(Run).where(Run.anomaly_flag == True)  # noqa: E712
    if show != "all":
        q = q.where(Run.anomaly_dismissed == False)  # noqa: E712
    runs = session.exec(q.order_by(Run.measured_at.desc())).all()
    samples = {s.id: s for s in session.exec(select(Sample)).all()}
    sites = {s.id: s for s in session.exec(select(Site)).all()}
    total = session.exec(select(func.count(Run.id))).one()
    return render(request, "anomalies.html", runs=runs, samples=samples, sites=sites, show=show, total=total,
                  min_forest=anomaly.MIN_FOREST)


@app.post("/anomalies/detect")
def anomalies_detect(session: Session = Depends(get_session)):
    n = anomaly.run_detection(session)
    return go("/anomalies", msg=f"ตรวจเสร็จแล้ว พบ {n} รอบที่ควรตรวจสอบ")


@app.post("/anomalies/{run_id}/dismiss")
def anomalies_dismiss(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id) or _404()
    run.anomaly_dismissed = not run.anomaly_dismissed
    session.add(run)
    session.commit()
    return go("/anomalies", msg="อัปเดตแล้ว")


# ---------------------------------------------------------------- นำเข้า/ส่งออก

@app.get("/data", response_class=HTMLResponse)
def data_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "data.html", sites=session.exec(select(Site).order_by(Site.name)).all(),
                  columns=csvio.IMPORT_COLUMNS)


@app.get("/data/template.csv")
def data_template():
    return Response(csvio.template_csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=arseneye_template.csv"})


@app.post("/data/import", response_class=HTMLResponse)
async def data_import(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    f = form.get("file")
    if f is None or not getattr(f, "filename", ""):
        return go("/data", err="กรุณาเลือกไฟล์ CSV")
    raw = await f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp874", errors="replace")  # ไฟล์จาก Excel ภาษาไทยรุ่นเก่า
    n, errors = csvio.import_csv(session, text)
    if errors:
        return render(request, "data.html", sites=session.exec(select(Site).order_by(Site.name)).all(),
                      columns=csvio.IMPORT_COLUMNS, import_errors=errors)
    anomaly.run_detection(session)
    return go("/runs", msg=f"นำเข้าผลการวัด {n} รอบแล้ว")


@app.get("/data/runs.csv")
def data_export(start: str = "", end: str = "", site_id: str = "", session: Session = Depends(get_session)):
    s = parse_dt(start) if start else None
    e = parse_dt(end) if end else None
    if e and e.hour == 0 and e.minute == 0:
        e = e + timedelta(days=1) - timedelta(seconds=1)
    text = csvio.export_runs(session, s, e, int(site_id) if site_id.isdigit() else None)
    name = f"arseneye_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


# ---------------------------------------------------------------- GoGo Board (WebHID)

@app.get("/gogo", response_class=HTMLResponse)
def gogo_page(request: Request):
    return render(request, "gogo.html")


@app.get("/linearity", response_class=HTMLResponse)
def linearity_page(request: Request):
    """ทดสอบว่าเซนเซอร์แสงให้ดัชนีการดูดกลืนเป็นเส้นตรงกับความเข้มข้นหรือไม่ (ก่อนวัดตัวอย่างจริง)"""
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
