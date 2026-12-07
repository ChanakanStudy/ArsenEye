"""อ่านค่าสีจากภาพ U/O/R และคำนวณดัชนี A*

ภาพหนึ่งชุดประกอบด้วย
  dark   = ภาพเมื่อปิด LED (ไม่บังคับ ถ้าไม่มีจะใช้ Pdark = 0)
  blank  = ภาพภาชนะที่บรรจุ Blank ของแต่ละช่อง
  sample = ภาพภาชนะที่บรรจุตัวอย่าง U/O/R หลังเกิดสี
ทั้งสามภาพต้องถ่ายจากตำแหน่งกล้องเดิม ROI จึงใช้พิกัดเดียวกันได้
สารประกอบสีน้ำเงินดูดกลืนแสงสีแดง ค่าตั้งต้นจึงใช้ช่องสี R ของภาพ
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import cv2
import numpy as np

from . import chem

CHANNELS = ("u", "o", "r")
CHANNEL_NAMES = {"u": "Untreated (U)", "o": "Oxidized (O)", "r": "Reduced (R)"}
COLOR_INDEX = {"B": 0, "G": 1, "R": 2}


class ImageError(ValueError):
    pass


@dataclass
class Roi:
    x: int
    y: int
    w: int
    h: int


@dataclass
class ChannelResult:
    p_dark: float
    p_blank: float
    p_sample: float
    cv_sample: float          # สัมประสิทธิ์การกระจายของพิกเซลใน ROI (ความสม่ำเสมอ)
    a_star: Optional[float]


@dataclass
class AnalysisResult:
    color: str
    channels: Dict[str, ChannelResult]
    a_u: Optional[float]
    a_o: Optional[float]
    a_r: Optional[float]
    d_total: Optional[float]
    d_as5: Optional[float]
    d_as3: Optional[float]
    warnings: List[str] = field(default_factory=list)
    suggested_qc: str = "VALID"


def decode(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ImageError("อ่านไฟล์ภาพไม่ได้ (รองรับ JPG/PNG)")
    return img


def plane(img: np.ndarray, color: str) -> np.ndarray:
    if color == "gray":
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float64)
    if color not in COLOR_INDEX:
        raise ImageError("ช่องสีต้องเป็น R, G, B หรือ gray")
    return img[:, :, COLOR_INDEX[color]].astype(np.float64)


def crop(p: np.ndarray, roi: Roi) -> np.ndarray:
    h, w = p.shape[:2]
    x0, y0 = max(0, int(roi.x)), max(0, int(roi.y))
    x1, y1 = min(w, int(roi.x + roi.w)), min(h, int(roi.y + roi.h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ImageError("ROI เล็กเกินไปหรืออยู่นอกภาพ")
    return p[y0:y1, x0:x1]


def default_rois(width: int, height: int) -> Dict[str, Roi]:
    """แบ่งภาพเป็นสามส่วนตามแนวนอน ใช้ ROI ตรงกลางของแต่ละส่วน"""
    third = width / 3
    rw, rh = int(third * 0.4), int(height * 0.3)
    out = {}
    for i, ch in enumerate(CHANNELS):
        cx = int(third * i + third / 2)
        out[ch] = Roi(cx - rw // 2, int(height / 2 - rh / 2), rw, rh)
    return out


def analyze(sample: np.ndarray, blank: np.ndarray, rois: Dict[str, Roi],
            dark: Optional[np.ndarray] = None, color: str = "R") -> AnalysisResult:
    if sample.shape[:2] != blank.shape[:2] or (dark is not None and dark.shape[:2] != sample.shape[:2]):
        raise ImageError("ภาพทั้งหมดต้องมีขนาดเท่ากัน (ถ่ายจากกล้องและตำแหน่งเดิม)")
    ps, pb = plane(sample, color), plane(blank, color)
    pd = plane(dark, color) if dark is not None else None
    warnings: List[str] = []
    qc = "VALID"
    channels: Dict[str, ChannelResult] = {}

    for ch in CHANNELS:
        if ch not in rois:
            raise ImageError(f"ไม่ได้กำหนด ROI ของช่อง {ch.upper()}")
        s, b = crop(ps, rois[ch]), crop(pb, rois[ch])
        d = float(crop(pd, rois[ch]).mean()) if pd is not None else 0.0
        s_mean, b_mean = float(s.mean()), float(b.mean())
        cv = float(s.std() / s_mean) if s_mean > 0 else 0.0
        name = CHANNEL_NAMES[ch]

        if (s >= 250).mean() > 0.01 or (b >= 250).mean() > 0.01:
            warnings.append(f"{name}: มีพิกเซลสว่างอิ่มตัว ควรลดแสงหรือค่ารับแสงของกล้อง")
            qc = "RETRY"
        if b_mean - d < 20:
            warnings.append(f"{name}: ภาพ Blank มืดเกินไป (Pblank − Pdark < 20)")
            qc = "RETRY"
        if cv > 0.15:
            warnings.append(f"{name}: สีใน ROI ไม่สม่ำเสมอ (อาจมีฟองอากาศ เงา หรือแสงสะท้อน)")
            qc = "RETRY"
        try:
            a = chem.a_star(b_mean, s_mean, d)
        except chem.ChemError as e:
            warnings.append(f"{name}: {e}")
            qc = "INVALID"
            a = None
        if a is not None and a < -0.02:
            warnings.append(f"{name}: ตัวอย่างสว่างกว่า Blank (A* ติดลบ) ตรวจสอบภาพ Blank")
        channels[ch] = ChannelResult(round(d, 2), round(b_mean, 2), round(s_mean, 2), round(cv, 4),
                                     round(a, 5) if a is not None else None)

    a_u, a_o, a_r = (channels[c].a_star for c in CHANNELS)
    d_total = d_as5 = d_as3 = None
    if None not in (a_u, a_o, a_r):
        dl = chem.deltas(a_u, a_o, a_r)
        d_total, d_as5, d_as3 = round(dl.total, 5), round(dl.as5, 5), round(dl.as3, 5)
    if dark is None:
        warnings.append("ไม่มีภาพมืด ระบบใช้ Pdark = 0")
    return AnalysisResult(color, channels, a_u, a_o, a_r, d_total, d_as5, d_as3, warnings, qc)
