import math

import pytest

from app import chem


def test_a_star_formula():
    assert chem.a_star(210, 110, 10) == pytest.approx(math.log10(200 / 100))
    assert chem.a_star(200, 200) == 0


def test_a_star_rejects_bad_pixels():
    with pytest.raises(chem.ChemError):
        chem.a_star(10, 50, 10)      # blank = dark
    with pytest.raises(chem.ChemError):
        chem.a_star(200, 5, 10)      # sample < dark


def test_deltas():
    d = chem.deltas(a_u=0.12, a_o=0.18, a_r=0.04)
    assert d.total == pytest.approx(0.14)
    assert d.as5 == pytest.approx(0.08)
    assert d.as3 == pytest.approx(0.06)


def test_linear_fit_exact_line():
    pts = [(0, 0.01), (10, 0.07), (20, 0.13), (40, 0.25)]
    f = chem.linear_fit(pts)
    assert f.m == pytest.approx(0.006)
    assert f.b == pytest.approx(0.01)
    assert f.r2 == pytest.approx(1.0)
    assert (f.x_min, f.x_max) == (0, 40)
    assert chem.concentration(0.07, f.m, f.b) == pytest.approx(10)


def test_linear_fit_needs_points():
    with pytest.raises(chem.ChemError):
        chem.linear_fit([(1, 0.1)])
    with pytest.raises(chem.ChemError):
        chem.linear_fit([(5, 0.1), (5, 0.2)])


CAL = chem.CalibrationLike(m=0.006, b=0.0, range_min=0, range_max=40, verified=True, loq=1.0)


def test_interpret_shows_number_only_when_all_conditions_met():
    r = chem.interpret(0.072, "VALID", CAL)            # 12 µg/L
    assert r.show_number and r.level == "high" and r.estimate == pytest.approx(12)
    assert chem.interpret(0.036, "VALID", CAL).level == "near"
    assert chem.interpret(0.012, "VALID", CAL).level == "low"


@pytest.mark.parametrize("delta,qc,cal,level", [
    (0.072, "RETRY", CAL, "unknown"),
    (0.072, "INVALID", CAL, "unknown"),
    (0.072, "VALID", None, "unknown"),
    (None, "VALID", CAL, "unknown"),
])
def test_interpret_unknown(delta, qc, cal, level):
    r = chem.interpret(delta, qc, cal)
    assert r.level == level and not r.show_number


def test_interpret_hides_number_if_unverified_or_out_of_range():
    unverified = chem.CalibrationLike(0.006, 0.0, 0, 40, verified=False)
    r = chem.interpret(0.072, "VALID", unverified)
    assert r.level == "high" and not r.show_number
    r = chem.interpret(0.5, "VALID", CAL)             # ~83 µg/L > ช่วง 40
    assert r.level == "high" and not r.show_number
    r = chem.interpret(0.003, "VALID", CAL)           # 0.5 µg/L < LOQ
    assert r.level == "low" and not r.show_number
