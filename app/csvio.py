"""ส่งออกการทดลองหนึ่งครั้งเป็น CSV (UTF-8 พร้อม BOM เพื่อให้ Excel แสดงภาษาไทยได้)"""
from __future__ import annotations

import csv
import io


def _f(v, d=4):
    return "" if v is None else round(v, d)


def export_experiment(st: dict) -> str:
    e, u, fit = st["experiment"], st["experiment"]["unit"], st["fit"]
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(["การทดลอง", e["name"] or f"การทดลอง #{e['id']}"])
    w.writerow(["วันที่", e["created_at"].replace("T", " ")])
    w.writerow(["หน่วยความเข้มข้น", u])
    if e.get("note"):
        w.writerow(["บันทึก", e["note"]])
    w.writerow(["หมายเหตุ", "ค่าเทียบเท่าจากฟอสเฟต ไม่ใช่การวัดสารหนูจริง"])
    w.writerow([])

    w.writerow(["ค่าอ้างอิง", "ค่าแสง", "SD", "วิธีอ่าน", "เวลา"])
    for r in st["darks"]:
        w.writerow(["Dark (ปิดไฟ)", _f(r["raw"], 2), _f(r["sd"], 2), r["how"], r["at"]])
    for r in st["blanks"]:
        w.writerow(["Blank (I0)", _f(r["raw"], 2), _f(r["sd"], 2), r["how"], r["at"]])
    w.writerow([])

    w.writerow([f"สารมาตรฐาน ({u})", "ค่าแสง I", "SD", "I0 ที่ใช้", "Dark ที่ใช้", "A", "วิธีอ่าน", "เวลา"])
    for r in st["standards"]:
        w.writerow([r["conc"], _f(r["raw"], 2), _f(r["sd"], 2), _f(r["i0"], 2), _f(r["dark"], 2), _f(r["a"], 5),
                    r["how"], r["at"]])
    if fit:
        w.writerow([])
        w.writerow(["เส้นตรง", "A = k·C"])
        w.writerow(["k", _f(fit["k"], 6)])
        w.writerow(["R²", _f(fit["r2"], 5)])
        w.writerow([f"LOD ({u})", _f(fit["lod"], 4), fit["lod_from"] or ""])
        w.writerow([f"LOQ ({u})", _f(fit["loq"], 4)])
    w.writerow([])

    w.writerow(["ตัวอย่าง", "ค่าแสง I", "SD", "I0 ที่ใช้", "Dark ที่ใช้", "A", f"ความเข้มข้น ({u})",
                f"ค่าเทียบ As ({u})", "ผล", "วิธีอ่าน", "เวลา"])
    for r in st["samples"]:
        below = r["status"] == "below"
        w.writerow([r["label"], _f(r["raw"], 2), _f(r["sd"], 2), _f(r["i0"], 2), _f(r["dark"], 2), _f(r["a"], 5),
                    "" if below else _f(r["c"], 4), "" if below else _f(r["as_eq"], 4), r["text"] or "วัดได้",
                    r["how"], r["at"]])
    if any(g["n"] > 1 for g in st["sample_groups"]):
        w.writerow([])
        w.writerow(["สรุปตัวอย่าง", "จำนวนครั้ง", f"ความเข้มข้นเฉลี่ย ({u})", "SD", f"ค่าเทียบ As เฉลี่ย ({u})", "ผล"])
        for g in st["sample_groups"]:
            below = g["status"] == "below"
            w.writerow([g["label"], g["n"], "" if below else _f(g["c"], 4), "" if below else _f(g["sd"], 4),
                        "" if below else _f(g["as_eq"], 4), g["text"] or "วัดได้"])
    return buf.getvalue()
