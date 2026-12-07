import os
import sys
import tempfile
from pathlib import Path

# ใช้ฐานข้อมูลชั่วคราว ไม่แตะข้อมูลจริงใน data/
os.environ["ARSENEYE_DATA"] = tempfile.mkdtemp(prefix="arseneye-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c
