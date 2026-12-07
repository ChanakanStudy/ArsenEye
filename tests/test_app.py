import re

import cv2

from tests.test_imaging import strip


def test_pages_load_empty(client):
    for url in ["/", "/sites", "/samples", "/runs", "/measure/image", "/trends", "/calibrations",
                "/anomalies", "/data", "/about", "/samples/new", "/runs/new"]:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "ArsenEye" in r.text


def test_404(client):
    assert client.get("/samples/99999").status_code == 404
    assert client.get("/api/runs/99999").json()["detail"]


def test_api_run_without_calibration_shows_level_unknown(client):
    r = client.post("/api/runs", json={"sample_code": "T-001", "a_u": 0.1, "a_o": 0.15, "a_r": 0.03,
                                      "temperature_c": 27})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["d_total"] == 0.12 and d["level"] == "unknown" and d["conc_estimate"] is None


def test_calibration_flow_and_number_rules(client):
    pts = "0,0\n10,0.06\n20,0.12\n40,0.24"
    fit = client.post("/api/calibrations/fit", json={"points": pts}).json()
    assert abs(fit["m"] - 0.006) < 1e-9
    # ยังไม่ยืนยัน → ไม่แสดงตัวเลข
    client.post("/calibrations", data={"name": "test", "kind": "total", "points": pts, "activate": "on"})
    d = client.post("/api/runs", json={"sample_code": "T-002", "a_u": 0.05, "a_o": 0.10, "a_r": 0.028}).json()
    assert d["level"] == "high" and d["conc_shown"] is False and d["conc_estimate"] is None
    # ยืนยันกราฟแล้วคำนวณใหม่ → แสดงตัวเลข 12 µg/L
    page = client.get("/calibrations").text
    cal_id = int(re.search(r'/calibrations/(\d+)/verify', page).group(1))
    client.post(f"/calibrations/{cal_id}/verify")
    client.post("/calibrations/recompute")
    run = client.get(f"/api/runs/{d['id']}").json()
    assert run["conc_shown"] is True and abs(run["conc_estimate"] - 12.0) < 0.01


def test_api_rejects_bad_qc(client):
    r = client.post("/api/runs", json={"sample_code": "T-003", "a_u": 0.1, "a_o": 0.1, "a_r": 0.1, "qc_status": "MAYBE"})
    assert r.status_code == 422


def test_csv_import_all_or_nothing(client):
    good = "sample_code,site_name,measured_at,a_u,a_o,a_r,qc_status\nC-1,ทดสอบ CSV,2026-11-20 10:00,0.1,0.14,0.03,VALID\n"
    bad = good + "C-2,ทดสอบ CSV,ไม่ใช่วันที่,0.1,0.14,0.03,VALID\n"
    r = client.post("/data/import", files={"file": ("x.csv", bad.encode(), "text/csv")})
    assert "ยังไม่ได้นำเข้า" in r.text
    assert "C-1" not in client.get("/samples").text
    r = client.post("/data/import", files={"file": ("x.csv", good.encode(), "text/csv")}, follow_redirects=False)
    assert r.status_code == 303
    assert "C-1" in client.get("/samples").text
    csv_text = client.get("/data/runs.csv").content.decode("utf-8-sig")
    assert "C-1" in csv_text and "ΔA*_total" in csv_text


def test_image_analyze_and_save(client):
    def png(img):
        return cv2.imencode(".png", img)[1].tobytes()
    files = {"sample": ("s.png", png(strip([110, 60, 160])), "image/png"),
             "blank": ("b.png", png(strip([210, 210, 210])), "image/png"),
             "dark": ("d.png", png(strip([10, 10, 10])), "image/png")}
    r = client.post("/api/analyze", files=files, data={"color": "R"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["suggested_qc"] == "VALID" and a["d_total"] > 0
    sample_id = client.post("/samples", data={"code": "IMG-1"}, follow_redirects=False).headers["location"].split("/")[2].split("?")[0]
    form = {"token": a["token"], "sample_id": sample_id, "qc_status": "VALID", "color_channel": "R"}
    for ch in "uor":
        c = a["channels"][ch]
        form.update({f"p_dark_{ch}": c["p_dark"], f"p_blank_{ch}": c["p_blank"], f"p_sample_{ch}": c["p_sample"], f"a_{ch}": c["a_star"]})
    r = client.post("/measure/image", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/runs/")
    page = client.get(r.headers["location"].split("?")[0]).text
    assert "/uploads/runs/" in page


def test_demo_seed_and_anomaly(client):
    client.post("/demo/seed")
    assert "DEMO-" in client.get("/samples").text
    assert client.get("/trends").status_code == 200
    t = client.get("/api/trends?metric=d_total").json()
    assert len(t["series"]) >= 5
    assert "อุณหภูมิ" in client.get("/anomalies").text or "A*" in client.get("/anomalies").text
    sid = re.search(r'href="/samples/(\d+)">DEMO-', client.get("/samples").text).group(1)
    assert "พิมพ์" in client.get(f"/samples/{sid}/report").text
    client.post("/demo/clear")
    assert "DEMO-" not in client.get("/samples").text
