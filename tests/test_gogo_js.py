import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="ต้องมี Node.js เพื่อทดสอบโค้ด JavaScript")
def test_gogo_js():
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run(["node", "tests/gogo.test.js"], cwd=root, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
