import math

import cv2
import numpy as np
import pytest

from app import imaging


def strip(values, h=120, w=300, noise=0):
    """ภาพสามแถบแนวตั้ง แต่ละแถบมีค่าช่องสีแดงตามที่กำหนด"""
    img = np.zeros((h, w, 3), np.uint8)
    for i, v in enumerate(values):
        img[:, i * w // 3:(i + 1) * w // 3, 2] = v
        img[:, i * w // 3:(i + 1) * w // 3, 0] = 180
    return img


def test_analyze_known_values():
    dark, blank, sample = strip([10, 10, 10]), strip([210, 210, 210]), strip([110, 60, 160])
    rois = imaging.default_rois(300, 120)
    res = imaging.analyze(sample, blank, rois, dark, "R")
    assert res.a_u == pytest.approx(math.log10(200 / 100), abs=1e-4)
    assert res.a_o == pytest.approx(math.log10(200 / 50), abs=1e-4)
    assert res.a_r == pytest.approx(math.log10(200 / 150), abs=1e-4)
    assert res.d_total == pytest.approx(res.a_o - res.a_r, abs=1e-4)
    assert res.suggested_qc == "VALID"


def test_analyze_flags_saturation_and_dark_blank():
    res = imaging.analyze(strip([255, 100, 100]), strip([255, 200, 200]), imaging.default_rois(300, 120))
    assert res.suggested_qc == "RETRY"
    assert any("อิ่มตัว" in w for w in res.warnings)
    res = imaging.analyze(strip([5, 5, 5]), strip([15, 15, 15]), imaging.default_rois(300, 120))
    assert any("มืดเกินไป" in w for w in res.warnings)


def test_size_mismatch():
    with pytest.raises(imaging.ImageError):
        imaging.analyze(strip([100] * 3, w=300), strip([200] * 3, w=330), imaging.default_rois(300, 120))


def test_decode_png_roundtrip():
    ok, buf = cv2.imencode(".png", strip([1, 2, 3]))
    assert imaging.decode(buf.tobytes()).shape == (120, 300, 3)
    with pytest.raises(imaging.ImageError):
        imaging.decode(b"not an image")
