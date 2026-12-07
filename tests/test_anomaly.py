from app.anomaly import detect
from app.models import Run


def make(i, sample_id, a_u, a_o, a_r, temp=26.0, qc="VALID"):
    r = Run(id=i, sample_id=sample_id, a_u=a_u, a_o=a_o, a_r=a_r, temperature_c=temp, qc_status=qc)
    r.d_total, r.d_as5, r.d_as3 = a_o - a_r, a_u - a_r, a_o - a_u
    return r


def test_high_site_is_not_flagged_but_outlier_is():
    runs, site_of = [], {}
    i = 0
    for site, level in ((1, 0.03), (2, 0.25)):          # แหล่งที่ 2 มีสารหนูสูงกว่ามาก แต่สม่ำเสมอ
        for k in range(8):
            i += 1
            site_of[i] = site
            runs.append(make(i, i, 0.03 + level * 0.6 + k * 0.001, 0.03 + level + k * 0.001, 0.03 + k * 0.0005))
    i += 1
    site_of[i] = 1
    runs.append(make(i, i, 0.05, 0.06, 0.20))           # A*_R สูงผิดปกติ → ΔA* ติดลบ
    found = detect(runs, site_of)
    assert all(not found[r.id] for r in runs[:-1])
    assert any("ติดลบ" in x for x in found[i])


def test_temperature_rule():
    r = make(1, 1, 0.1, 0.12, 0.03, temp=45)
    assert any("อุณหภูมิ" in x for x in detect([r], {1: 1})[1])
