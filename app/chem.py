"""สูตรคำนวณของ ArsenEye: ค่าแสงที่ผ่านสาร → A → ความเข้มข้น

A   = log10[(I0 − Idark) / (I − Idark)]     I0 = แสงผ่าน Blank, I = แสงผ่านสารที่วัด, Idark = ตอนปิดไฟ
k   = A / C                                   จากสารมาตรฐาน (เส้นตรง A = k·C ผ่านจุดศูนย์ หาด้วยกำลังสองน้อยที่สุด)
C   = A / k                                   ความเข้มข้นของตัวอย่าง (หน่วยเดียวกับสารมาตรฐาน คิดเป็นฟอสฟอรัส P)
As  = C × 74.92 / 30.97                       ค่าเทียบเท่าสารหนูจากมวลอะตอม ไม่ใช่การวัดสารหนูจริง
LOD = 3.3·s/k (s = ความกระจายของจุดมาตรฐานรอบเส้น) หรือ 3·σA/k จากความแกว่งของ Blank ใช้ค่าที่สูงกว่า
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

AS_PER_P = 74.92 / 30.97
MIN_LEVELS = 4          # ทีมใช้ 4 ความเข้มข้น (5, 10, 15, 20)
MIN_R2 = 0.99
EQUIV_NOTE = "ค่าเทียบเท่าจากฟอสเฟต ไม่ใช่การวัดสารหนูจริง"
BELOW_LOD_TEXT = "ต่ำกว่าที่เครื่องวัดได้"


def absorbance(i0: Optional[float], i: Optional[float], dark: Optional[float] = 0.0) -> Optional[float]:
    """ค่าการดูดกลืนแสง คืน None ถ้าคำนวณไม่ได้ (ไม่มี Blank หรือแสงไม่มากกว่าตอนปิดไฟ)"""
    if i0 is None or i is None:
        return None
    dark = dark or 0.0
    b, s = i0 - dark, i - dark
    if b <= 0 or s <= 0:
        return None
    return math.log10(b / s)


def fit_origin(points: Sequence[Tuple[float, float]]) -> Optional[dict]:
    """เส้นตรง A = k·C ผ่านจุดศูนย์ จากจุด [(C, A), ...] ต้องมีอย่างน้อย 2 ความเข้มข้น"""
    pts = [(float(x), float(y)) for x, y in points if x is not None and y is not None]
    if len({x for x, _ in pts}) < 2:
        return None
    sxx = sum(x * x for x, _ in pts)
    if sxx == 0:
        return None
    n = len(pts)
    k = sum(x * y for x, y in pts) / sxx
    my = sum(y for _, y in pts) / n
    ss_res = sum((y - k * x) ** 2 for x, y in pts)
    ss_tot = sum((y - my) ** 2 for _, y in pts)
    s = math.sqrt(ss_res / (n - 1)) if n >= 3 else None
    lod = 3.3 * s / k if s is not None and k > 0 else None
    loq = 10 * s / k if s is not None and k > 0 else None
    return {"k": k, "r2": 1 - ss_res / ss_tot if ss_tot > 0 else 1.0, "n": n, "s": s, "lod": lod, "loq": loq,
            "x_min": min(x for x, _ in pts), "x_max": max(x for x, _ in pts)}


def blank_lod(sd: Optional[float], i0: Optional[float], dark: Optional[float], k: float) -> Optional[float]:
    """LOD จากความแกว่งของแสงตอนวัด Blank: σA ≈ σI ÷ ((I0 − Idark)·ln10), LOD = 3·σA ÷ k"""
    if not sd or sd <= 0 or i0 is None or k <= 0:
        return None
    net = i0 - (dark or 0.0)
    if net <= 0:
        return None
    return 3 * sd / (net * math.log(10)) / k


def _mean_sd(vals: List[float]) -> Tuple[Optional[float], Optional[float]]:
    if not vals:
        return None, None
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1)) if len(vals) > 1 else None
    return m, sd


def _reference(readings: list, kind: str, before_id: int):
    """ค่าอ้างอิง (Blank/Dark) ที่ใช้กับค่าที่อ่าน: ตัวล่าสุดก่อนหน้า ถ้ายังไม่เคยวัดใช้ตัวแรกที่วัดทีหลัง"""
    refs = [r for r in readings if r.kind == kind]
    earlier = [r for r in refs if r.id < before_id]
    if earlier:
        return earlier[-1]
    return refs[0] if refs else None


def judge(conc: Optional[float], fit: Optional[dict], lod: Optional[float]) -> Tuple[str, str]:
    """สถานะของความเข้มข้นที่คำนวณได้"""
    if conc is None:
        return "invalid", "คำนวณไม่ได้"
    if conc <= 0 or (lod is not None and conc < lod):
        return "below", BELOW_LOD_TEXT
    if fit and conc > fit["x_max"]:
        return "above", f"สูงกว่าสารมาตรฐานเข้มข้นสุด ({fit['x_max']:g}) ควรเจือจางแล้ววัดใหม่"
    return "ok", ""


def compute(readings: list) -> Dict:
    """คำนวณทุกอย่างจากค่าแสงของการทดลองหนึ่งครั้ง (readings เรียงตาม id)"""
    readings = sorted(readings, key=lambda r: r.id)

    def refs(r):
        blank = _reference(readings, "blank", r.id)
        dark = _reference(readings, "dark", r.id)
        i0 = blank.raw if blank else None
        idark = dark.raw if dark else 0.0
        return blank, i0, idark

    def row(r) -> dict:
        blank, i0, idark = refs(r)
        return {"id": r.id, "kind": r.kind, "conc": r.conc, "label": r.label, "raw": r.raw, "sd": r.sd, "n": r.n,
                "how": r.how, "at": r.created_at.isoformat(timespec="seconds"), "i0": i0, "dark": idark,
                "blank_id": blank.id if blank else None, "a": absorbance(i0, r.raw, idark)}

    darks = [row(r) for r in readings if r.kind == "dark"]
    blanks = [row(r) for r in readings if r.kind == "blank"]
    standards = [row(r) for r in readings if r.kind == "standard"]
    samples = [row(r) for r in readings if r.kind == "sample"]

    # สารมาตรฐาน: รวมค่าที่วัดซ้ำในความเข้มข้นเดียวกัน
    by_level: Dict[float, List[float]] = {}
    for s in standards:
        if s["a"] is not None:
            by_level.setdefault(s["conc"], []).append(s["a"])
    levels = []
    for c in sorted(by_level):
        m, sd = _mean_sd(by_level[c])
        levels.append({"conc": c, "n": len(by_level[c]), "a": m, "sd": sd})

    fit = fit_origin([(s["conc"], s["a"]) for s in standards if s["a"] is not None])
    lod = lod_from = None
    checks = []
    if fit:
        last_blank = next((r for r in reversed(readings) if r.kind == "blank"), None)
        last_dark = next((r for r in reversed(readings) if r.kind == "dark"), None)
        cands = [(fit["lod"], "ความกระจายของสารมาตรฐานรอบเส้น"),
                 (blank_lod(last_blank.sd if last_blank else None, last_blank.raw if last_blank else None,
                            last_dark.raw if last_dark else 0.0, fit["k"]), "ความแกว่งของแสงตอนวัด Blank")]
        cands = [c for c in cands if c[0] is not None]
        if cands:
            lod, lod_from = max(cands, key=lambda c: c[0])
        checks = [
            {"ok": len(levels) >= MIN_LEVELS, "text": f"สารมาตรฐานอย่างน้อย {MIN_LEVELS} ความเข้มข้น (มี {len(levels)})"},
            {"ok": fit["r2"] >= MIN_R2, "text": f"R² ≥ {MIN_R2} (ได้ {fit['r2']:.4f})"},
            {"ok": fit["k"] > 0, "text": "A เพิ่มขึ้นเมื่อเข้มข้นขึ้น"},
        ]
        fit = {**fit, "lod": lod, "lod_from": lod_from, "pass": all(c["ok"] for c in checks), "checks": checks}
    usable = fit is not None and fit["k"] > 0

    for s in samples:
        if s["a"] is None:
            s["status"], s["text"] = "invalid", ("ยังไม่ได้วัด Blank" if s["i0"] is None else "แสงต้องมากกว่าตอนปิดไฟ")
            s["c"] = s["as_eq"] = None
        elif not usable:
            s["status"], s["text"] = "nofit", "วัดสารมาตรฐานอย่างน้อย 2 ความเข้มข้นก่อน"
            s["c"] = s["as_eq"] = None
        else:
            s["c"] = s["a"] / fit["k"]
            s["as_eq"] = s["c"] * AS_PER_P
            s["status"], s["text"] = judge(s["c"], fit, lod)

    # ตัวอย่างชื่อเดียวกัน = วัดซ้ำ รวมเป็นค่าเฉลี่ย
    groups: Dict[str, List[dict]] = {}
    for s in samples:
        groups.setdefault(s["label"], []).append(s)
    sample_groups = []
    for label, rows in groups.items():
        cs = [r["c"] for r in rows if r["c"] is not None]
        m, sd = _mean_sd(cs)
        status, text = judge(m, fit, lod) if m is not None else (rows[-1]["status"], rows[-1]["text"])
        sample_groups.append({"label": label, "n": len(rows), "c": m, "sd": sd,
                              "as_eq": m * AS_PER_P if m is not None else None,
                              "as_sd": sd * AS_PER_P if sd is not None else None, "status": status, "text": text})

    return {"darks": darks, "blanks": blanks, "standards": standards, "levels": levels, "fit": fit,
            "samples": samples, "sample_groups": sample_groups}
