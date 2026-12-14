"""Environment-backed configuration for the scanner."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))

PUBLIC_IP = os.getenv("PUBLIC_IP", "127.0.0.1")
PORT = int(os.getenv("PORT", "18765"))
AUTH_TOKEN = os.getenv("AUTH_TOKEN", "change_me")
NOTIFY_TYPE = os.getenv("NOTIFY_TYPE", "none").lower()
NOTIFY_URL = os.getenv("NOTIFY_URL", "")
NOTIFY_TOKEN = os.getenv("NOTIFY_TOKEN", "")
SCAN_INTERVAL_MIN = max(10, int(os.getenv("SCAN_INTERVAL_MIN", "10")))
DATABASE_PATH = os.getenv("DATABASE_PATH", str(ROOT / "data" / "items.db"))
BROWSER_PROFILE = os.getenv("BROWSER_PROFILE", str(ROOT / "data" / "browser_profile"))
TARGET_CITY = os.getenv("TARGET_CITY", "Moscow")
TARGET_VOLTAGE = int(os.getenv("TARGET_VOLTAGE", "72"))
TARGET_SERIES = int(os.getenv("TARGET_SERIES", "20"))
BASE_WH = int(os.getenv("BASE_WH", "2400"))
MAX_TARGET_WH = int(os.getenv("MAX_TARGET_WH", "12000"))
BASE_RESALE_RUB = int(os.getenv("BASE_RESALE_RUB", "24000"))
CUSTOMS_THRESHOLD_RUB = int(os.getenv("CUSTOMS_THRESHOLD_RUB", "20000"))
CUSTOMS_RATE = float(os.getenv("CUSTOMS_RATE", "0.15"))
WEAK_BMS_LIMIT_A = int(os.getenv("WEAK_BMS_LIMIT_A", "60"))
WEAK_BMS_COST_RUB = int(os.getenv("WEAK_BMS_COST_RUB", "6500"))
MISSING_CHARGER_COST_RUB = int(os.getenv("MISSING_CHARGER_COST_RUB", "4000"))
DIY_BMS_COST_RUB = int(os.getenv("DIY_BMS_COST_RUB", "7500"))
DIY_CHARGER_COST_RUB = int(os.getenv("DIY_CHARGER_COST_RUB", "4000"))
DIY_SUPPLIES_COST_RUB = int(os.getenv("DIY_SUPPLIES_COST_RUB", "2500"))
DONOR_REBUILD_COST_RUB = int(os.getenv("DONOR_REBUILD_COST_RUB", "10000"))
SEARCH_DELAY_MIN = float(os.getenv("SEARCH_DELAY_MIN", "5"))
SEARCH_DELAY_MAX = float(os.getenv("SEARCH_DELAY_MAX", "15"))
SEARCH_DELAY_MIN = max(1.0, SEARCH_DELAY_MIN)
SEARCH_DELAY_MAX = max(SEARCH_DELAY_MIN, SEARCH_DELAY_MAX)
VNC_DISPLAY = os.getenv("VNC_DISPLAY", ":99")
