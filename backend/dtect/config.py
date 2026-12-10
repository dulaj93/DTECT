"""
Paths and bench settings.

Settings live in config/settings.json (created with defaults on first run) and
are edited from the Settings screen. DTECT_HOME overrides the project root (used
by the tests); DTECT_SIMULATE=1 forces the hardware simulator.
"""
from __future__ import annotations

import json
import os
import threading
from ipaddress import ip_network
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(os.getenv("DTECT_HOME") or Path(__file__).resolve().parents[2])
CONFIG_DIR = ROOT / "config"
RECIPES_DIR = ROOT / "recipes"
RESULTS_DIR = ROOT / "data" / "results"
WEB_DIR = Path(__file__).resolve().parent / "web"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
_http_lan_subnet = os.getenv("DTECT_HTTP_LAN_SUBNET")
HTTP_LAN_SUBNET = ip_network(_http_lan_subnet) if _http_lan_subnet else None
if HTTP_LAN_SUBNET is not None and not HTTP_LAN_SUBNET.is_private:
    raise ValueError("DTECT_HTTP_LAN_SUBNET must identify a private network")


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HardwareSettings(_Model):
    simulate: bool = False          # use the built-in simulator instead of the bench
    relay_port: str = ""            # "" = auto-detect the controller (PING reply)
    relay_baud: int = 115200
    heartbeat_s: float = 1.0        # PING interval; firmware watchdog trips after 3 s


class MeterSettings(_Model):
    v1_serial: str = ""             # UT61B+ serial on the energizing (input) side
    v2_serial: str = ""             # UT61B+ serial on the measurement side


class SupplySettings(_Model):
    mode: str = "manual"            # "manual" = operator sets the tap; "auto" = 8-ch module
    levels: List[int] = Field(default_factory=lambda: [115, 230, 300, 400, 500, 600])
    v1_tolerance_percent: float = 10.0   # V1 must be this close to the selected level


class TestRunSettings(_Model):
    settle_s: float = 1.0           # hold the route this long before reading
    samples: int = 4                # V2 readings averaged per step (must agree, see below)
    stable_tolerance_percent: float = 1.0   # those readings must lie within this % of their mean …
    stable_min_delta_v: float = 0.02        # … or within this many volts (low readings)
    stable_timeout_s: float = 2.0   # give up waiting for a steady reading after this long
    phase_check: bool = True
    phase_samples: int = 5          # PHASE readings averaged (each = 100 ms of input samples)
    phase_threshold_percent: float = 50.0   # average share of HIGH samples needed for "in phase"
    supply_settle_s: float = 3.0    # wait after switching the supply before checking V1
    pass_confirmations: int = 2     # a step PASSes only after this many passing checks
    fail_confirmations: int = 3     # … and FAILs only after this many failing checks


class Settings(_Model):
    station_name: str = "DTECT-1"
    hardware: HardwareSettings = Field(default_factory=HardwareSettings)
    meters: MeterSettings = Field(default_factory=MeterSettings)
    supply: SupplySettings = Field(default_factory=SupplySettings)
    run: TestRunSettings = Field(default_factory=TestRunSettings)


_lock = threading.Lock()
_settings: Optional[Settings] = None


def simulator_forced() -> bool:
    return os.getenv("DTECT_SIMULATE", "").lower() in ("1", "true", "yes")


def load_settings() -> Settings:
    global _settings
    with _lock:
        if _settings is None:
            if SETTINGS_FILE.exists():
                _settings = Settings.model_validate_json(SETTINGS_FILE.read_text("utf-8"))
            else:
                defaults = Settings()
                _write(defaults)
                _settings = defaults
            if simulator_forced():
                _settings.hardware.simulate = True
        return _settings


def save_settings(new: Settings) -> Settings:
    global _settings
    with _lock:
        _write(new)
        _settings = new
        return new


def _write(s: Settings) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_DIR, suffix=".tmp", delete=False)
    staged = Path(file.name)
    try:
        with file:
            json.dump(s.model_dump(), file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        staged.replace(SETTINGS_FILE)
    finally:
        staged.unlink(missing_ok=True)
