from __future__ import annotations

import random
import secrets
import sqlite3
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app import config

TASHKENT_TZ = ZoneInfo("Asia/Tashkent")
_RNG = random.SystemRandom()
OPTION_LETTERS = ("A", "B", "C", "D")


class TestError(Exception):
    def __init__(self, message: str, status_code: int = 400, payload: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.payload = payload or {}


class AttemptAlreadySubmittedError(TestError):
    def __init__(self, summary: dict[str, Any]):
        super().__init__(
            "Siz ushbu testni allaqachon topshirgansiz. Qayta topshirish mumkin emas.",
            status_code=409,
            payload={"summary": summary},
        )


def now_tashkent_str() -> str:
    return datetime.now(TASHKENT_TZ).strftime("%Y-%m-%d %H:%M:%S")


def finalize_attempt_locked(conn: sqlite3.Connection, attempt_row: sqlite3.Row) -> sqlite3.Row:
    """Grade and finalize an in_progress attempt inside an active transaction."""
    if attempt_row["status"] == "submitted":
        return attempt_row

    q_rows = conn.execute(
        "SELECT id, correct_option, selected_option FROM attempt_questions WHERE attempt_id = ?",
        (attempt_row["id"],),
    ).fetchall()

    correct_count = 0
    for q in q_rows:
        is_corr = 1 if (q["selected_option"] == q["correct_option"]) else 0
        correct_count += is_corr
        conn.execute(
            "UPDATE attempt_questions SET is_correct = ? WHERE id = ?",
            (is_corr, q["id"]),
        )

    total_q = len(q_rows)
    wrong_count = total_q - correct_count
    score = correct_count * config.POINTS_PER_QUESTION
    submitted_at = now_tashkent_str()

    conn.execute(
        """
        UPDATE test_attempts
        SET status = 'submitted',
            correct_count = ?,
            wrong_count = ?,
            score = ?,
            submitted_at = ?
        WHERE id = ?
        """,
        (correct_count, wrong_count, score, submitted_at, attempt_row["id"]),
    )

    return conn.execute(
        "SELECT * FROM test_attempts WHERE id = ?", (attempt_row["id"],)
    ).fetchone()


def _is_expired(attempt_row: sqlite3.Row) -> bool:
    exp = float(attempt_row["expires_at_ts"] or 0)
    return exp > 0 and time.time() >= exp


def _build_attempt_response(conn: sqlite3.Connection, attempt_row: sqlite3.Row) -> dict[str, Any]:
    student = conn.execute(
        "SELECT s.id, s.full_name, c.id AS class_id, c.name AS class_name, c.subject "
        "FROM students s JOIN classes c ON c.id = s.class_id WHERE s.id = ?",
        (attempt_row["student_id"],),
    ).fetchone()

    session = conn.execute(
        "SELECT id, title, duration_minutes, is_active FROM test_sessions WHERE id = ?",
        (attempt_row["session_id"],),
    ).fetchone()

    if attempt_row["status"] == "submitted":
        return {
            "attempt_token": attempt_row["attempt_token"],
            "status": "submitted",
            "session_id": attempt_row["session_id"],
            "session_title": session["title"] if session else "BSB",
            "student_id": student["id"],
            "student_name": student["full_name"],
            "class_id": student["class_id"],
            "class_name": student["class_name"],
            "subject": student["subject"],
            "total_questions": attempt_row["total_questions"],
            "correct_count": attempt_row["correct_count"],
            "wrong_count": attempt_row["wrong_count"],
            "score": attempt_row["score"],
            "max_score": attempt_row["max_score"],
            "started_at": attempt_row["started_at"],
            "submitted_at": attempt_row["submitted_at"],
        }

    # IMPORTANT: Never select or expose correct_option / is_correct while test is in progress!
    q_rows = conn.execute(
        """
        SELECT aq.question_order, aq.option_a, aq.option_b, aq.option_c, aq.option_d,
               aq.selected_option, q.question_text
        FROM attempt_questions aq
        JOIN questions q ON q.id = aq.question_id
        WHERE aq.attempt_id = ?
        ORDER BY aq.question_order ASC
        """,
        (attempt_row["id"],),
    ).fetchall()

    questions_payload = [
        {
            "order": r["question_order"],
            "question_text": r["question_text"],
            "options": {
                "A": r["option_a"],
                "B": r["option_b"],
                "C": r["option_c"],
                "D": r["option_d"],
            },
            "selected_option": r["selected_option"],
        }
        for r in q_rows
    ]

    answered_count = sum(1 for r in q_rows if r["selected_option"] is not None)
    exp = float(attempt_row["expires_at_ts"] or 0)
    remaining_seconds = max(0, int(exp - time.time())) if exp > 0 else 0

    return {
        "attempt_token": attempt_row["attempt_token"],
        "status": "in_progress",
        "session_id": attempt_row["session_id"],
        "session_title": session["title"] if session else "BSB",
        "duration_minutes": session["duration_minutes"] if session else config.DEFAULT_DURATION_MINUTES,
        "remaining_seconds": remaining_seconds,
        "expires_at_ts": exp,
        "student_id": student["id"],
        "student_name": student["full_name"],
        "class_id": student["class_id"],
        "class_name": student["class_name"],
        "subject": student["subject"],
        "total_questions": attempt_row["total_questions"],
        "answered_count": answered_count,
        "max_score": attempt_row["max_score"],
        "points_per_question": config.POINTS_PER_QUESTION,
        "current_index": attempt_row["current_index"],
        "started_at": attempt_row["started_at"],
        "questions": questions_payload,
    }


def start_or_resume_attempt(
    conn: sqlite3.Connection, class_id: int, student_id: int
) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        student = conn.execute(
            "SELECT id, class_id, full_name FROM students WHERE id = ?",
            (student_id,),
        ).fetchone()
        if not student:
            raise TestError("O'quvchi topilmadi.", status_code=404)
        if student["class_id"] != class_id:
            raise TestError(
                "Tanlangan o'quvchi ushbu sinfga tegishli emas.", status_code=403
            )

        active_session = conn.execute(
            "SELECT * FROM test_sessions WHERE class_id = ? AND is_active = 1 LIMIT 1",
            (class_id,),
        ).fetchone()
        if not active_session:
            raise TestError(
                "Ushbu sinf uchun hozirda faol test ochilmagan. O'qituvchi yangi test ochishini kuting.",
                status_code=403,
            )

        existing = conn.execute(
            "SELECT * FROM test_attempts WHERE session_id = ? AND student_id = ?",
            (active_session["id"], student_id),
        ).fetchone()
        if existing:
            if existing["status"] == "in_progress" and _is_expired(existing):
                existing = finalize_attempt_locked(conn, existing)
            payload = _build_attempt_response(conn, existing)
            conn.execute("COMMIT")
            if existing["status"] == "submitted":
                raise AttemptAlreadySubmittedError(payload)
            return payload

        all_questions = conn.execute(
            "SELECT id, question_text, correct_answer FROM questions WHERE class_id = ? AND is_active = 1",
            (class_id,),
        ).fetchall()

        q_count = active_session["question_count"] or config.QUESTIONS_PER_TEST
        if len(all_questions) < q_count:
            raise TestError(
                f"Ushbu sinf bazasida yetarli faol savol mavjud emas ({len(all_questions)} ta). "
                f"Kamida {q_count} ta savol kerak.",
                status_code=400,
            )

        distinct_answers = list(
            {q["correct_answer"].strip() for q in all_questions if q["correct_answer"].strip()}
        )
        if len(distinct_answers) < 4:
            raise TestError(
                "4 ta javob variantini tuzish uchun sinf bazasida kamida 4 ta har xil javob bo'lishi kerak.",
                status_code=400,
            )

        selected_questions = _RNG.sample(list(all_questions), q_count)
        _RNG.shuffle(selected_questions)

        attempt_token = secrets.token_urlsafe(24)
        started_at = now_tashkent_str()
        now_ts = time.time()
        duration_minutes = active_session["duration_minutes"] or config.DEFAULT_DURATION_MINUTES
        expires_at_ts = now_ts + (duration_minutes * 60)

        cur = conn.execute(
            """
            INSERT INTO test_attempts (
                attempt_token, session_id, student_id, class_id, status,
                total_questions, max_score, current_index,
                started_at, started_at_ts, expires_at_ts
            )
            VALUES (?, ?, ?, ?, 'in_progress', ?, ?, 0, ?, ?, ?)
            """,
            (
                attempt_token,
                active_session["id"],
                student_id,
                class_id,
                q_count,
                q_count * config.POINTS_PER_QUESTION,
                started_at,
                now_ts,
                expires_at_ts,
            ),
        )
        attempt_id = cur.lastrowid

        for idx, q in enumerate(selected_questions, start=1):
            correct_text = q["correct_answer"].strip()
            distractor_pool = [ans for ans in distinct_answers if ans != correct_text]
            wrong_three = _RNG.sample(distractor_pool, 3)

            options_list = [
                (correct_text, True),
                (wrong_three[0], False),
                (wrong_three[1], False),
                (wrong_three[2], False),
            ]
            _RNG.shuffle(options_list)

            correct_letter = next(
                OPTION_LETTERS[i]
                for i, (_, is_corr) in enumerate(options_list)
                if is_corr
            )

            conn.execute(
                """
                INSERT INTO attempt_questions (
                    attempt_id, question_order, question_id,
                    option_a, option_b, option_c, option_d, correct_option
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attempt_id,
                    idx,
                    q["id"],
                    options_list[0][0],
                    options_list[1][0],
                    options_list[2][0],
                    options_list[3][0],
                    correct_letter,
                ),
            )

        attempt_row = conn.execute(
            "SELECT * FROM test_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
        payload = _build_attempt_response(conn, attempt_row)
        conn.execute("COMMIT")
        return payload
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def get_attempt_state(conn: sqlite3.Connection, attempt_token: str) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        attempt_row = conn.execute(
            "SELECT * FROM test_attempts WHERE attempt_token = ?", (attempt_token,)
        ).fetchone()
        if not attempt_row:
            raise TestError("Test urinishi topilmadi.", status_code=404)

        if attempt_row["status"] == "in_progress" and _is_expired(attempt_row):
            attempt_row = finalize_attempt_locked(conn, attempt_row)

        payload = _build_attempt_response(conn, attempt_row)
        conn.execute("COMMIT")
        return payload
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def save_answer(
    conn: sqlite3.Connection,
    attempt_token: str,
    question_order: int,
    selected_option: str,
    current_index: int | None = None,
) -> dict[str, Any]:
    opt = selected_option.strip().upper()
    if opt not in OPTION_LETTERS:
        raise TestError("Noto'g'ri javob varianti (A, B, C yoki D bo'lishi kerak).")

    conn.execute("BEGIN IMMEDIATE")
    try:
        attempt = conn.execute(
            "SELECT * FROM test_attempts WHERE attempt_token = ?", (attempt_token,)
        ).fetchone()
        if not attempt:
            raise TestError("Test urinishi topilmadi.", status_code=404)

        if attempt["status"] != "in_progress":
            raise TestError(
                "Test allaqachon yakunlangan, javobni o'zgartirib bo'lmaydi.",
                status_code=409,
            )

        if _is_expired(attempt):
            finalized = finalize_attempt_locked(conn, attempt)
            summary = _build_attempt_response(conn, finalized)
            conn.execute("COMMIT")
            raise TestError(
                "Ajratilgan vaqt tugadi. Test avtomatik yakunlandi.",
                status_code=409,
                payload={"summary": summary},
            )

        q_row = conn.execute(
            "SELECT id FROM attempt_questions WHERE attempt_id = ? AND question_order = ?",
            (attempt["id"], question_order),
        ).fetchone()
        if not q_row:
            raise TestError("Savol topilmadi.", status_code=404)

        conn.execute(
            "UPDATE attempt_questions SET selected_option = ? WHERE id = ?",
            (opt, q_row["id"]),
        )
        if current_index is not None and 0 <= current_index < attempt["total_questions"]:
            conn.execute(
                "UPDATE test_attempts SET current_index = ? WHERE id = ?",
                (current_index, attempt["id"]),
            )

        answered_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM attempt_questions WHERE attempt_id = ? AND selected_option IS NOT NULL",
            (attempt["id"],),
        ).fetchone()["cnt"]
        conn.execute("COMMIT")
        return {
            "ok": True,
            "question_order": question_order,
            "selected_option": opt,
            "answered_count": answered_count,
        }
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def update_current_index(
    conn: sqlite3.Connection, attempt_token: str, current_index: int
) -> dict[str, Any]:
    attempt = conn.execute(
        "SELECT id, status, total_questions, expires_at_ts FROM test_attempts WHERE attempt_token = ?",
        (attempt_token,),
    ).fetchone()
    if not attempt:
        raise TestError("Test urinishi topilmadi.", status_code=404)
    if attempt["status"] != "in_progress" or _is_expired(attempt):
        return {"ok": False}
    if 0 <= current_index < attempt["total_questions"]:
        conn.execute(
            "UPDATE test_attempts SET current_index = ? WHERE id = ?",
            (current_index, attempt["id"]),
        )
    return {"ok": True, "current_index": current_index}


def submit_attempt(conn: sqlite3.Connection, attempt_token: str) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        attempt = conn.execute(
            "SELECT * FROM test_attempts WHERE attempt_token = ?", (attempt_token,)
        ).fetchone()
        if not attempt:
            raise TestError("Test urinishi topilmadi.", status_code=404)

        finalized = finalize_attempt_locked(conn, attempt)
        payload = _build_attempt_response(conn, finalized)
        conn.execute("COMMIT")
        return payload
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
