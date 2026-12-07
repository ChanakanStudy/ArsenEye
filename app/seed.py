"""ข้อมูลสาธิต (สมมติขึ้นทั้งหมด ไม่ใช่ผลตรวจจริง) สำหรับลองใช้งานและนำเสนอ

ทุกแถวมี is_demo = True และรหัสตัวอย่างขึ้นต้นด้วย DEMO- จึงลบออกได้ทั้งหมดในคลิกเดียว
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

from sqlmodel import Session, delete, select

from . import chem
from .anomaly import run_detection
from .models import Calibration, Run, Sample, Site
from .services import finalize_run

DEMO_SITES = [
    # ชื่อ, ลุ่มน้ำ, พื้นที่, lat, lng, ค่าสารหนูเฉลี่ยสมมติ (µg/L)
    ("แม่น้ำสาย บ้านหัวฝาย (สาธิต)", "แม่น้ำสาย", "อ.แม่สาย จ.เชียงราย", 20.4285, 99.8826, 18.0),
    ("แม่น้ำกก ท่าตอน (สาธิต)", "แม่น้ำกก", "อ.แม่อาย จ.เชียงใหม่", 20.0606, 99.3640, 9.0),
    ("แม่น้ำกก เมืองเชียงราย (สาธิต)", "แม่น้ำกก", "อ.เมือง จ.เชียงราย", 19.9195, 99.8410, 6.0),
    ("แม่น้ำรวก สบรวก (สาธิต)", "แม่น้ำรวก", "อ.เชียงแสน จ.เชียงราย", 20.3533, 100.0832, 4.0),
    ("บ่อน้ำตื้นชุมชน (สาธิต)", "น้ำใต้ดิน", "อ.แม่จัน จ.เชียงราย", 20.1466, 99.8524, 1.0),
]

CAL_POINTS = [(0, 0.003), (2, 0.015), (5, 0.032), (10, 0.061), (20, 0.124), (40, 0.243)]
RETRY_REASONS = ["แท่น Cuvette ไม่อยู่ในตำแหน่ง (IR Proximity)", "อุณหภูมิอ่างควบคุมไม่อยู่ในช่วงทดลอง",
                 "ภาพอ้างอิงสว่างเกินเกณฑ์", "ข้อมูลส่งกลับจากคอมพิวเตอร์ไม่ครบ"]


def clear_demo(session: Session) -> None:
    demo_samples = [s.id for s in session.exec(select(Sample).where(Sample.is_demo == True)).all()]  # noqa: E712
    if demo_samples:
        session.exec(delete(Run).where(Run.sample_id.in_(demo_samples)))
    session.exec(delete(Sample).where(Sample.is_demo == True))  # noqa: E712
    session.exec(delete(Site).where(Site.is_demo == True))  # noqa: E712
    demo_cals = [c.id for c in session.exec(select(Calibration).where(Calibration.is_demo == True)).all()]  # noqa: E712
    if demo_cals:
        for r in session.exec(select(Run).where(Run.calibration_id.in_(demo_cals))).all():
            r.calibration_id = None
            session.add(r)
    session.exec(delete(Calibration).where(Calibration.is_demo == True))  # noqa: E712
    session.commit()


def _pixels(a: float, rng: random.Random):
    dark = 6 + rng.random() * 3
    blank = 205 + rng.random() * 10
    sample = dark + (blank - dark) / (10 ** a)
    return round(dark, 2), round(blank, 2), round(sample, 2)


def seed_demo(session: Session) -> None:
    clear_demo(session)
    rng = random.Random(2569)

    fit = chem.linear_fit(CAL_POINTS)
    for c in session.exec(select(Calibration).where(Calibration.kind == "total")).all():
        c.active = False
        session.add(c)
    cal = Calibration(name="กราฟสาธิต ΔA*_total (สมมติ)", kind="total",
                      points="\n".join(f"{x},{y}" for x, y in CAL_POINTS),
                      m=fit.m, b=fit.b, r2=fit.r2, range_min=fit.x_min, range_max=fit.x_max, lod=fit.lod, loq=fit.loq,
                      verified=True, active=True, calibrated_at=datetime.now() - timedelta(days=130),
                      note="ค่าสมมติสำหรับสาธิตการทำงานของเว็บเท่านั้น", is_demo=True)
    session.add(cal)
    session.flush()

    start = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) - timedelta(days=120)
    for si, (name, basin, district, lat, lng, base) in enumerate(DEMO_SITES):
        site = Site(name=name, basin=basin, district=district, lat=lat, lng=lng,
                    note="ข้อมูลสาธิต (สมมติ) ไม่ใช่ผลตรวจจริง", is_demo=True)
        session.add(site)
        session.flush()
        for k in range(9):
            collected = start + timedelta(days=14 * k + si, hours=rng.randint(0, 3))
            # ระดับสารหนูสมมติ: ค่าเฉลี่ยของแหล่ง + แนวโน้มตามฤดู + สุ่ม
            conc = max(0.3, base * (1 + 0.35 * math.sin(k / 2.2 + si)) + rng.gauss(0, base * 0.12))
            frac5 = 0.55 + rng.random() * 0.25
            sample = Sample(code=f"DEMO-{si + 1}{k + 1:02d}", site_id=site.id, collected_at=collected,
                            collector="ทีมสาธิต", color=rng.choice(["ใส", "ใส", "ขุ่นเล็กน้อย", "ขุ่น"]),
                            turbidity=rng.choice(["ต่ำ", "ต่ำ", "ปานกลาง"]), is_demo=True)
            session.add(sample)
            session.flush()

            attempts = ["VALID"]
            if rng.random() < 0.18:
                attempts = [rng.choice(["RETRY", "RETRY", "INVALID"]), "VALID"]
            if k == 8 and si == 2:
                attempts = ["RETRY"]  # ตัวอย่างล่าสุดที่ยังรอวัดซ้ำ
            measured = collected + timedelta(hours=3)
            for status in attempts:
                a_r = 0.02 + rng.random() * 0.03                      # สัญญาณพื้นหลัง/ฟอสเฟต
                a_u = a_r + fit.m * conc * frac5 + rng.gauss(0, 0.002)
                a_o = a_r + fit.m * conc + fit.b + rng.gauss(0, 0.002)
                temp = round(26 + rng.gauss(0, 1.2), 1)
                reason = ""
                if status != "VALID":
                    reason = rng.choice(RETRY_REASONS)
                    if "อุณหภูมิ" in reason:
                        temp = round(33.5 + rng.random() * 2, 1)
                run = Run(sample_id=sample.id, measured_at=measured, source="api", temperature_c=temp,
                          reaction_min=12, color_channel="R", qc_status=status, qc_reason=reason)
                for ch, a in (("u", a_u), ("o", a_o), ("r", a_r)):
                    d, b, s = _pixels(a, rng)
                    setattr(run, f"p_dark_{ch}", d)
                    setattr(run, f"p_blank_{ch}", b)
                    setattr(run, f"p_sample_{ch}", s)
                if si == 1 and k == 5:
                    run.p_sample_r = round(run.p_sample_o * 0.82, 2)  # ช่อง R เข้มผิดปกติ → ข้อมูลผิดปกติ
                finalize_run(session, run, cal)
                session.add(run)
                measured += timedelta(minutes=25)
    session.commit()
    run_detection(session)
