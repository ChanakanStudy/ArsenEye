import math

import pytest

from app import chem


def test_absorbance_formula():
    assert chem.absorbance(210, 110, 10) == pytest.approx(math.log10(200 / 100))
    assert chem.absorbance(200, 200) == 0


def test_absorbance_rejects_bad_light():
    with pytest.raises(chem.ChemError):
        chem.absorbance(10, 50, 10)      # Blank = dark
    with pytest.raises(chem.ChemError):
        chem.absorbance(200, 5, 10)      # ตัวอย่างต่ำกว่า dark


def test_as_equivalent_uses_atomic_masses():
    assert chem.as_equivalent(30.97) == pytest.approx(74.92)
    assert chem.AS_PER_P == pytest.approx(2.4191, abs=1e-4)


def test_fit_k_through_origin():
    pts = [(5, 0.02), (10, 0.04), (15, 0.06), (20, 0.08)]
    f = chem.fit_k(pts)
    assert f.k == pytest.approx(0.004)
    assert f.r2 == pytest.approx(1.0)
    assert f.lod == pytest.approx(0.0) and f.loq == pytest.approx(0.0)
    assert (f.x_min, f.x_max) == (5, 20)
    assert chem.concentration(0.04, f.k) == pytest.approx(10)


def test_fit_k_lod_from_scatter():
    pts = [(5, 0.021), (10, 0.039), (15, 0.062), (20, 0.079)]
    f = chem.fit_k(pts)
    ss = sum((y - f.k * x) ** 2 for x, y in pts)
    s = math.sqrt(ss / 3)
    assert f.lod == pytest.approx(3.3 * s / f.k) and f.loq == pytest.approx(10 * s / f.k)
    assert f.r2 > 0.99


def test_fit_k_needs_points_and_positive_slope():
    with pytest.raises(chem.ChemError):
        chem.fit_k([(1, 0.1)])
    with pytest.raises(chem.ChemError):
        chem.fit_k([(5, 0.1), (5, 0.2)])
    with pytest.raises(chem.ChemError):
        chem.fit_k([(5, -0.1), (10, -0.2)])


CAL = chem.CalibrationLike(k=0.004, lod=1.0, range_max=20)


def test_interpret_shows_number():
    r = chem.interpret(0.04, "VALID", CAL)              # 10 µg P/L
    assert r.state == "ok" and r.p == pytest.approx(10)
    assert r.as_eq == pytest.approx(10 * 74.92 / 30.97)
    assert r.note == ""


def test_interpret_below_lod_and_negative():
    r = chem.interpret(0.002, "VALID", CAL)             # 0.5 < LOD 1.0
    assert r.state == "below_lod" and r.note == chem.BELOW_LOD_TEXT
    assert chem.interpret(-0.01, "VALID", CAL).state == "below_lod"


def test_interpret_above_range_keeps_number_with_note():
    r = chem.interpret(0.12, "VALID", CAL)              # 30 > 20
    assert r.state == "ok" and r.p == pytest.approx(30) and "สูงกว่าจุดมาตรฐาน" in r.note


@pytest.mark.parametrize("a,qc,cal,state", [
    (0.04, "RETRY", CAL, "qc"),
    (0.04, "INVALID", CAL, "qc"),
    (0.04, "VALID", None, "no_cal"),
    (None, "VALID", CAL, "none"),
])
def test_interpret_without_number(a, qc, cal, state):
    r = chem.interpret(a, qc, cal)
    assert r.state == state and r.p is None and r.as_eq is None
