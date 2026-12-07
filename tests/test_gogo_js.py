import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="ต้องมี Node.js เพื่อทดสอบโค้ด JavaScript")
@pytest.mark.parametrize("script", ["tests/gogo.test.js", "tests/linearity.test.js"])
def test_js(script):
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run(["node", script], cwd=root, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
