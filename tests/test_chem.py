import math
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import chem

T0 = datetime(2026, 12, 10, 9, 0, 0)


def reading(id, kind, raw, conc=None, label="", sd=None):
    return SimpleNamespace(id=id, kind=kind, raw=raw, conc=conc, label=label, sd=sd, n=None, how="manual",
                           created_at=T0 + timedelta(seconds=id))


def light_for(a, i0=1000.0, dark=0.0):
    """ค่าแสงที่จะให้ A ตามต้องการ"""
    return dark + (i0 - dark) / 10 ** a


def test_absorbance():
    assert chem.absorbance(1000, 100) == pytest.approx(1.0)
    assert chem.absorbance(1000, 1000) == pytest.approx(0.0)
    assert chem.absorbance(1010, 110, dark=10) == pytest.approx(1.0)
    assert chem.absorbance(None, 100) is None
    assert chem.absorbance(1000, 0) is None
    assert chem.absorbance(1000, 5, dark=10) is None


def test_fit_origin_perfect_line():
    fit = chem.fit_origin([(5, 0.1), (10, 0.2), (15, 0.3), (20, 0.4)])
    assert fit["k"] == pytest.approx(0.02)
    assert fit["r2"] == pytest.approx(1.0)
    assert fit["n"] == 4 and fit["x_max"] == 20
    assert fit["lod"] == pytest.approx(0.0, abs=1e-9)


def test_fit_origin_needs_two_levels():
    assert chem.fit_origin([]) is None
    assert chem.fit_origin([(5, 0.1), (5, 0.11)]) is None
    assert chem.fit_origin([(5, 0.1), (10, 0.2)])["s"] is None  # 2 จุด ยังหา LOD ไม่ได้


def test_fit_origin_noisy_gives_lod():
    fit = chem.fit_origin([(5, 0.105), (10, 0.195), (15, 0.305), (20, 0.398)])
    assert 0.019 < fit["k"] < 0.021
    assert fit["r2"] > 0.99
    assert fit["lod"] == pytest.approx(3.3 * fit["s"] / fit["k"])
    assert fit["loq"] == pytest.approx(10 * fit["s"] / fit["k"])


def test_blank_lod():
    # σI = 2 บน I0 = 1000 → σA = 2/(1000·ln10), LOD = 3σA/k
    assert chem.blank_lod(2, 1000, 0, 0.02) == pytest.approx(3 * 2 / (1000 * math.log(10)) / 0.02)
    assert chem.blank_lod(None, 1000, 0, 0.02) is None
    assert chem.blank_lod(2, 1000, 0, 0) is None


def test_judge():
    fit = {"x_max": 20}
    assert chem.judge(None, fit, 0.5)[0] == "invalid"
    assert chem.judge(-0.1, fit, 0.5) == ("below", chem.BELOW_LOD_TEXT)
    assert chem.judge(0.3, fit, 0.5) == ("below", chem.BELOW_LOD_TEXT)
    assert chem.judge(12, fit, 0.5) == ("ok", "")
    assert chem.judge(25, fit, 0.5)[0] == "above"


def test_as_equivalent_factor():
    assert chem.AS_PER_P == pytest.approx(74.92 / 30.97)
    assert chem.BELOW_LOD_TEXT == "ต่ำกว่าที่เครื่องวัดได้"


def standard_set(start_id=2, k=0.02, i0=1000.0):
    return [reading(start_id + i, "standard", light_for(k * c, i0), conc=c) for i, c in enumerate([5, 10, 15, 20])]


def test_compute_full_flow():
    rs = [reading(1, "blank", 1000.0)] + standard_set() + [
        reading(10, "sample", light_for(0.02 * 12), label="A"),
        reading(11, "sample", light_for(0.02 * 13), label="A"),
        reading(12, "sample", light_for(0.02 * 30), label="B"),
    ]
    st = chem.compute(rs)
    assert st["fit"]["k"] == pytest.approx(0.02)
    assert st["fit"]["pass"] is True
    assert [l["conc"] for l in st["levels"]] == [5, 10, 15, 20]
    a1, a2, b = st["samples"]
    assert a1["c"] == pytest.approx(12) and a1["status"] == "ok"
    assert a1["as_eq"] == pytest.approx(12 * chem.AS_PER_P)
    assert b["status"] == "above"
    ga = st["sample_groups"][0]
    assert ga["label"] == "A" and ga["n"] == 2
    assert ga["c"] == pytest.approx(12.5)
    assert ga["sd"] == pytest.approx(math.sqrt(0.5))


def test_compute_uses_latest_blank_before_each_reading():
    rs = [reading(1, "blank", 1000.0)] + standard_set() + [
        reading(10, "blank", 900.0),                       # แสงเลื่อน วัด Blank ใหม่
        reading(11, "sample", light_for(0.02 * 10, i0=900.0), label="S"),
    ]
    st = chem.compute(rs)
    s = st["samples"][0]
    assert s["i0"] == 900.0 and s["blank_id"] == 10
    assert s["c"] == pytest.approx(10)
    assert all(x["i0"] == 1000.0 for x in st["standards"])


def test_compute_blank_measured_after_is_used():
    rs = standard_set(start_id=1) + [reading(9, "blank", 1000.0)]
    st = chem.compute(rs)
    assert all(x["i0"] == 1000.0 for x in st["standards"])
    assert st["fit"]["k"] == pytest.approx(0.02)


def test_compute_dark_subtracted():
    rs = [reading(1, "dark", 50.0), reading(2, "blank", 1050.0),
          reading(3, "standard", light_for(0.1, 1050, 50), conc=5),
          reading(4, "standard", light_for(0.2, 1050, 50), conc=10)]
    st = chem.compute(rs)
    assert st["fit"]["k"] == pytest.approx(0.02)
    assert st["fit"]["pass"] is False  # มีแค่ 2 ระดับ


def test_compute_sample_states():
    st = chem.compute([reading(1, "sample", 500.0, label="x")])
    assert st["samples"][0]["status"] == "invalid"
    assert st["samples"][0]["text"] == "ยังไม่ได้วัด Blank"
    st = chem.compute([reading(1, "blank", 1000.0), reading(2, "sample", 500.0, label="x")])
    assert st["samples"][0]["status"] == "nofit"
    assert st["fit"] is None


def test_compute_below_lod_uses_blank_noise():
    rs = [reading(1, "blank", 1000.0, sd=20.0)] + standard_set() + [
        reading(10, "sample", light_for(0.02 * 0.5), label="low")]
    st = chem.compute(rs)
    assert st["fit"]["lod_from"] == "ความแกว่งของแสงตอนวัด Blank"
    assert st["fit"]["lod"] > 0.5
    assert st["samples"][0]["status"] == "below"
    assert st["sample_groups"][0]["status"] == "below"
