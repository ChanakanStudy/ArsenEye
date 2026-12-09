import re

import pytest

from app import chem

MENU = ["/", "/history", "/gogo", "/help"]


def light_for(a, i0=1000.0):
    return i0 / 10 ** a


def test_menu_pages_load(client):
    for url in MENU:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "ArsenEye" in r.text


def test_removed_pages_are_gone(client):
    for url in ["/samples", "/runs", "/runs/new", "/calibrations", "/data", "/linearity", "/about",
                "/sites", "/trends", "/api/runs/1"]:
        assert client.get(url).status_code == 404, url


def test_gogo_page_has_no_simulate_button(client):
    page = client.get("/gogo").text
    assert "btn-sim" not in page and "โหมดจำลอง</button>" not in page


def test_lab_page_shows_steps_and_warning(client):
    page = client.get("/").text
    for text in ["วัด Blank", "วัดสารมาตรฐาน", "วัดตัวอย่าง", chem.EQUIV_NOTE]:
        assert text in page


def _new_exp(client):
    r = client.post("/experiments/new", follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/").text
    return int(re.search(r"/experiments/(\d+)/export\.csv", page).group(1))


def _post(client, exp, **body):
    r = client.post(f"/api/experiments/{exp}/readings", json={"how": "manual", **body})
    assert r.status_code == 200, r.text
    return r.json()


def test_measure_flow_computes_concentration(client):
    exp = _new_exp(client)
    st = client.get(f"/api/experiments/{exp}").json()
    assert st["experiment"]["levels"] == [5, 10, 15, 20]
    assert st["fit"] is None and st["samples"] == []

    _post(client, exp, kind="blank", raw=1000)
    for c in [5, 10, 15, 20]:
        st = _post(client, exp, kind="standard", conc=c, raw=light_for(0.02 * c))
    assert st["fit"]["k"] == pytest.approx(0.02)
    assert st["fit"]["pass"] is True

    st = _post(client, exp, kind="sample", label="บ่อ 1", raw=light_for(0.02 * 8))
    s = st["samples"][-1]
    assert s["label"] == "บ่อ 1" and s["status"] == "ok"
    assert s["c"] == pytest.approx(8)
    assert s["as_eq"] == pytest.approx(8 * 74.92 / 30.97)

    st = _post(client, exp, kind="sample", raw=light_for(0.02 * 9))
    assert st["samples"][-1]["label"] == "ตัวอย่าง 2"  # ไม่ใส่ชื่อ ตั้งให้เอง

    # ลบค่าที่วัดผิด แล้วผลคำนวณใหม่
    wrong = _post(client, exp, kind="standard", conc=20, raw=light_for(0.9))
    assert wrong["fit"]["r2"] < 0.99
    rid = wrong["standards"][-1]["id"]
    st = client.delete(f"/api/readings/{rid}").json()
    assert st["fit"]["r2"] == pytest.approx(1.0)

    csv = client.get(f"/experiments/{exp}/export.csv")
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert "บ่อ 1" in csv.text and chem.EQUIV_NOTE in csv.text

    assert "บ่อ 1" in client.get("/history").text


def test_below_lod_shows_text_and_csv_leaves_number_blank(client):
    exp = _new_exp(client)
    _post(client, exp, kind="blank", raw=1000, sd=20)
    for c in [5, 10, 15, 20]:
        _post(client, exp, kind="standard", conc=c, raw=light_for(0.02 * c))
    st = _post(client, exp, kind="sample", label="ต่ำ", raw=light_for(0.02 * 0.3))
    assert st["samples"][-1]["status"] == "below"
    assert st["samples"][-1]["text"] == chem.BELOW_LOD_TEXT
    row = next(l for l in client.get(f"/experiments/{exp}/export.csv").text.splitlines() if l.startswith("ต่ำ,"))
    assert chem.BELOW_LOD_TEXT in row and ",0.3" not in row


def test_patch_experiment(client):
    exp = _new_exp(client)
    st = client.patch(f"/api/experiments/{exp}", json={"name": "กลุ่ม 3", "levels": "2, 4, 8", "unit": "ppm",
                                                        "sample_ms": 99999}).json()
    e = st["experiment"]
    assert e["name"] == "กลุ่ม 3" and e["levels"] == [2, 4, 8] and e["unit"] == "ppm"
    assert e["sample_ms"] == 20000
    # การทดลองใหม่ใช้ชุดความเข้มข้นเดิมต่อ
    nxt = _new_exp(client)
    assert client.get(f"/api/experiments/{nxt}").json()["experiment"]["levels"] == [2, 4, 8]


def test_bad_readings_rejected(client):
    exp = _new_exp(client)
    url = f"/api/experiments/{exp}/readings"
    assert client.post(url, json={"kind": "x", "raw": 1}).status_code == 422
    assert client.post(url, json={"kind": "standard", "raw": 1}).status_code == 422
    assert client.post(url, json={"kind": "standard", "raw": 1, "conc": 0}).status_code == 422
    assert client.post("/api/experiments/99999/readings", json={"kind": "blank", "raw": 1}).status_code == 404
    assert client.delete("/api/readings/99999").status_code == 404


def test_old_experiment_page_and_delete(client):
    old = _new_exp(client)
    _new_exp(client)
    assert "กำลังดูการทดลองเก่า" in client.get(f"/experiments/{old}").text
    r = client.post(f"/experiments/{old}/delete", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/history")
    assert client.get(f"/experiments/{old}").status_code == 404
    assert client.get("/experiments/99999").status_code == 404


def test_name_note_and_history_search(client):
    r = client.post("/experiments/new", data={"name": "กลุ่ม 7 น้ำแม่กก"}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/").text
    assert "กลุ่ม 7 น้ำแม่กก" in page and 'id="exp-note"' in page
    exp = int(re.search(r"/experiments/(\d+)/export\.csv", page).group(1))
    st = client.patch(f"/api/experiments/{exp}", json={"name": "กลุ่ม 7 น้ำแม่กก รอบ 2",
                                                        "note": "ผู้วัด: ต้น, เก็บน้ำ 8 ธ.ค."}).json()
    assert st["experiment"]["note"] == "ผู้วัด: ต้น, เก็บน้ำ 8 ธ.ค."
    hist = client.get("/history").text
    assert "กลุ่ม 7 น้ำแม่กก รอบ 2" in hist and "ผู้วัด: ต้น" in hist and 'id="q"' in hist
    csv = client.get(f"/experiments/{exp}/export.csv")
    assert "filename*=UTF-8''" in csv.headers["content-disposition"]
    assert "ผู้วัด: ต้น" in csv.text


def test_blank_name_gets_default(client):
    client.post("/experiments/new", data={"name": "   "}, follow_redirects=False)
    assert re.search(r'id="exp-name" value="การทดลองที่ \d+"', client.get("/").text)
