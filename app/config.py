from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("BSB_DATA_DIR", str(BASE_DIR / "data")))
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


def get_secret_key() -> str:
    env_key = os.getenv("BSB_SECRET_KEY")
    if env_key:
        return env_key
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / ".secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    generated = secrets.token_urlsafe(48)
    key_file.write_text(generated, encoding="utf-8")
    return generated
