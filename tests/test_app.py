import math
import re

from app import chem

MENU = ["/", "/samples", "/runs", "/gogo", "/linearity", "/calibrations", "/data", "/about"]


def test_menu_pages_load(client):
    for url in MENU + ["/samples/new", "/runs/new"]:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "ArsenEye" in r.text


def test_cut_pages_are_gone(client):
    for url in ["/sites", "/trends", "/anomalies", "/measure/image", "/api/trends", "/api/sites"]:
        assert client.get(url).status_code == 404, url
    assert client.post("/demo/seed").status_code in (404, 405)
    assert client.post("/api/runs", json={}).status_code in (404, 405)
    assert client.post("/data/import").status_code in (404, 405)


def test_gogo_page_has_no_simulate_button(client):
    page = client.get("/gogo").text
    assert "btn-sim" not in page and "โหมดจำลอง</button>" not in page


def test_404(client):
    assert client.get("/samples/99999").status_code == 404
    assert client.get("/api/runs/99999").json()["detail"]


def _new_sample(client, code):
    r = client.post("/samples", data={"code": code, "collector": "ทีม"}, follow_redirects=False)
    assert r.status_code == 303
    return int(r.headers["location"].split("/")[2].split("?")[0])


def _new_run(client, sample_id, **data):
    form = {"sample_id": sample_id, "qc_status": "VALID", **data}
    r = client.post("/runs/new", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def test_run_without_calibration_keeps_a_only(client):
    sid = _new_sample(client, "T-001")
    loc = _new_run(client, sid, i_dark="10", i0="210", i="110")
    run_id = int(loc.split("/")[2].split("?")[0])
    d = client.get(f"/api/runs/{run_id}").json()
    assert d["a"] == round(math.log10(2), 5)
    assert d["result"] == "no_cal" and d["p_ug_l"] is None


def test_run_needs_light_values(client):
    sid = _new_sample(client, "T-002")
    r = client.post("/runs/new", data={"sample_id": sid, "qc_status": "VALID", "i0": "200"}, follow_redirects=False)
    assert "err=" in r.headers["location"]


def test_calibration_flow_number_and_below_lod(client):
    pts = "5, 0.021\n10, 0.039\n15, 0.062\n20, 0.079"
    fit = client.post("/api/calibrations/fit", json={"points": pts}).json()
    assert 0.0039 < fit["k"] < 0.0041 and fit["lod"] > 0
    client.post("/calibrations", data={"name": "test", "points": pts, "activate": "on"})

    sid = _new_sample(client, "T-003")
    # A = log10(200/100) ≈ 0.301 → P ≈ 75 µg P/L
    loc = _new_run(client, sid, i0="200", i="100")
    page = client.get(loc.split("?")[0]).text
    run = client.get(f"/api/runs/{loc.split('/')[2].split('?')[0]}").json()
    assert run["result"] == "ok"
    assert abs(run["as_eq_ug_l"] - run["p_ug_l"] * chem.AS_PER_P) < 0.01
    assert chem.EQUIV_NOTE in page and "µg P/L" in page
    for word in ("ใกล้เกณฑ์", "เกินเกณฑ์"):
        assert word not in page

    # แสงเกือบเท่า Blank → ต่ำกว่า LOD
    loc = _new_run(client, sid, i0="200", i="199.99")
    assert chem.BELOW_LOD_TEXT in client.get(loc.split("?")[0]).text

    # RETRY ไม่คำนวณ P
    r = client.post("/runs/new", data={"sample_id": sid, "qc_status": "RETRY", "qc_reason": "ค่าแสงยังไม่นิ่ง"},
                    follow_redirects=False)
    rid = r.headers["location"].split("/")[2].split("?")[0]
    assert client.get(f"/api/runs/{rid}").json()["result"] == "qc"

    # เปลี่ยนค่า k แล้วคำนวณใหม่
    pts2 = "10, 0.081\n20, 0.159\n30, 0.241"
    k2 = client.post("/api/calibrations/fit", json={"points": pts2}).json()["k"]
    client.post("/calibrations", data={"name": "k2", "points": pts2, "activate": "on"})
    client.post("/calibrations/recompute")
    run = client.get(f"/api/runs/{run['id']}").json()
    assert abs(run["p_ug_l"] - math.log10(2) / k2) < 0.01


def test_calibration_delete_blocked_when_used(client):
    page = client.get("/calibrations").text
    ids = re.findall(r"/calibrations/(\d+)/delete", page)
    # ค่าล่าสุดอยู่บนสุดของตาราง และถูกใช้คำนวณผลอยู่
    r = client.post(f"/calibrations/{ids[0]}/delete", follow_redirects=False)
    assert "err=" in r.headers["location"]


def test_csv_export(client):
    text = client.get("/data/runs.csv").content.decode("utf-8-sig")
    header = text.splitlines()[0]
    assert "I0" in header and "P (µg P/L)" in header and "ไม่ใช่สารหนูจริง" in header
    assert "T-003" in text and chem.BELOW_LOD_TEXT in text
    assert "ΔA" not in text


def test_sample_form_has_only_kept_fields(client):
    page = client.get("/samples/new").text
    for name in ("site_id", "collected_at", "color", "turbidity"):
        assert f'name="{name}"' not in page
