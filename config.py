import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "local-simulation-only-change-before-deployment")
    DATABASE = Path(os.getenv("WEBSITE_DATABASE", BASE_DIR / "data" / "website.sqlite3"))
    POLL_INTERVAL_MS = 2500
    SIMULATION_TICK_SECONDS = 2
