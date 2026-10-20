"""Run every test against a throw-away copy of the project data, with the simulator."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
HOME = Path(tempfile.mkdtemp(prefix="dtect-test-"))
shutil.copytree(PROJECT / "recipes", HOME / "recipes")
(HOME / "config").mkdir()
(HOME / "config" / "settings.json").write_text(json.dumps({
    "hardware": {"simulate": True, "heartbeat_s": 0.2},
    "run": {"settle_s": 0.05, "samples": 2, "supply_settle_s": 0.05},
}))
os.environ["DTECT_HOME"] = str(HOME)
sys.path.insert(0, str(PROJECT / "backend"))


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(HOME, ignore_errors=True)
