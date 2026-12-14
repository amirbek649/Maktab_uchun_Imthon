from __future__ import annotations

from typing import Any

import bcrypt
from fastapi import Cookie, HTTPException, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app import config


def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except Exception:
        return False


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.get_secret_key(), salt="bsb-teacher-auth")


def create_session_token(teacher_id: int, username: str) -> str:
    return _get_serializer().dumps({"tid": teacher_id, "username": username})


def decode_session_token(token: str) -> dict[str, Any] | None:
    try:
        data = _get_serializer().loads(token, max_age=config.SESSION_MAX_AGE_SECONDS)
        if isinstance(data, dict) and "tid" in data and "username" in data:
            return data
        return None
    except (BadSignature, SignatureExpired):
        return None


def ensure_default_teacher(conn: Any) -> None:
    row = conn.execute("SELECT id FROM teachers LIMIT 1").fetchone()
    if row:
        return
    try:
        conn.execute(
            """
            INSERT INTO teachers (username, full_name, password_hash)
            VALUES (?, ?, ?)
            """,
            (
                config.DEFAULT_TEACHER_USERNAME,
                config.DEFAULT_TEACHER_NAME,
                hash_password(config.DEFAULT_TEACHER_PASSWORD),
            ),
        )
    except Exception:
        # Another concurrent instance may have inserted it simultaneously
        pass


def require_teacher_session(
    session_cookie: str | None = Cookie(default=None, alias=config.SESSION_COOKIE_NAME),
) -> dict[str, Any]:
    if not session_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="O'qituvchi sifatida tizimga kiring",
        )
    payload = decode_session_token(session_cookie)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessiya muddati tugagan yoki yaroqsiz. Qayta kiring.",
        )
    return payload
