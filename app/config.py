from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))

if os.getenv("BSB_DATA_DIR"):
    DATA_DIR = Path(os.getenv("BSB_DATA_DIR", ""))
elif IS_VERCEL:
    DATA_DIR = Path("/tmp/bsb_data")
else:
    DATA_DIR = BASE_DIR / "data"

UPLOADS_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.getenv("BSB_DB_PATH", str(DATA_DIR / "bsb.db")))

QUESTIONS_PER_TEST = 25
POINTS_PER_QUESTION = 2
MAX_SCORE = QUESTIONS_PER_TEST * POINTS_PER_QUESTION
DEFAULT_DURATION_MINUTES = 20

DEFAULT_TEACHER_USERNAME = os.getenv("BSB_TEACHER_USERNAME", "teacher")
DEFAULT_TEACHER_PASSWORD = os.getenv("BSB_TEACHER_PASSWORD", "bsb2026")
DEFAULT_TEACHER_NAME = os.getenv(
    "BSB_TEACHER_NAME", "Samandar Ulug'bek o'g'li Abdurahmonov"
)

SESSION_COOKIE_NAME = "bsb_teacher_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 12  # 12 hours


def get_database_url() -> str:
    for key in ("BSB_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL", "POSTGRES_PRISMA_URL"):
        val = (os.getenv(key) or "").strip()
        if val:
            if val.startswith("postgres://"):
                val = "postgresql://" + val[len("postgres://") :]
            return val
    return ""


def get_storage_mode() -> str:
    if get_database_url():
        return "postgres"
    if IS_VERCEL:
        return "sqlite_ephemeral"
    return "sqlite_local"


def get_secret_key() -> str:
    env_key = (os.getenv("BSB_SECRET_KEY") or "").strip()
    if env_key:
        return env_key
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        key_file = DATA_DIR / ".secret_key"
        if key_file.exists():
            return key_file.read_text(encoding="utf-8").strip()
        generated = secrets.token_urlsafe(48)
        key_file.write_text(generated, encoding="utf-8")
        return generated
    except OSError:
        # Fallback if filesystem is read-only
        seed = get_database_url() or os.getenv("VERCEL_PROJECT_ID") or "bsb-default-secret"
        return f"bsb-fallback-{seed}"
