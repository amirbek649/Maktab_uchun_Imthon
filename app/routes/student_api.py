from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.database import get_db
from app.services import test_service

router = APIRouter(prefix="/api", tags=["student"])


class StartAttemptRequest(BaseModel):
    class_id: int
    student_id: int


class SaveAnswerRequest(BaseModel):
    question_order: int = Field(ge=1)
    selected_option: str
    current_index: int | None = None


class NavigateRequest(BaseModel):
    current_index: int = Field(ge=0)


@router.get("/classes")
def list_classes():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.name, c.subject,
                   (SELECT COUNT(*) FROM students s WHERE s.class_id = c.id) AS students_count,
                   (SELECT COUNT(*) FROM questions q WHERE q.class_id = c.id AND q.is_active = 1) AS questions_count,
                   ts.id AS active_session_id,
                   ts.title AS active_session_title,
                   ts.duration_minutes AS active_duration_minutes
            FROM classes c
            LEFT JOIN test_sessions ts ON ts.class_id = c.id AND ts.is_active = 1
            ORDER BY CAST(c.grade_key AS INTEGER), c.name
            """
        ).fetchall()
    return {"classes": [dict(r) for r in rows]}


@router.get("/classes/{class_id}/students")
def list_class_students(class_id: int):
    with get_db() as conn:
        cls = conn.execute("SELECT id, name FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not cls:
            raise HTTPException(status_code=404, detail="Sinf topilmadi.")
        active_session = conn.execute(
            "SELECT id, title, duration_minutes FROM test_sessions WHERE class_id = ? AND is_active = 1 LIMIT 1",
            (class_id,),
        ).fetchone()
        active_sid = active_session["id"] if active_session else -1

        rows = conn.execute(
            """
            SELECT s.id, s.order_num, s.full_name,
                   CASE WHEN ta.status = 'submitted' THEN 1 ELSE 0 END AS has_submitted,
                   CASE WHEN ta.status = 'in_progress' THEN 1 ELSE 0 END AS in_progress
            FROM students s
            LEFT JOIN test_attempts ta ON ta.student_id = s.id AND ta.session_id = ?
            WHERE s.class_id = ?
            ORDER BY s.order_num ASC, s.full_name ASC
            """,
            (active_sid, class_id),
        ).fetchall()
    return {
        "class": dict(cls),
        "active_session": dict(active_session) if active_session else None,
        "students": [
            {
                "id": r["id"],
                "order_num": r["order_num"],
                "full_name": r["full_name"],
                "has_submitted": bool(r["has_submitted"]),
                "in_progress": bool(r["in_progress"]),
            }
            for r in rows
        ],
    }


@router.post("/attempts/start")
def start_attempt(body: StartAttemptRequest):
    with get_db() as conn:
        try:
            return test_service.start_or_resume_attempt(
                conn, class_id=body.class_id, student_id=body.student_id
            )
        except test_service.AttemptAlreadySubmittedError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"message": exc.message, **exc.payload},
            )
        except test_service.TestError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/attempts/{attempt_token}")
def get_attempt(attempt_token: str):
    with get_db() as conn:
        try:
            return test_service.get_attempt_state(conn, attempt_token)
        except test_service.TestError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/attempts/{attempt_token}/answer")
def save_answer(attempt_token: str, body: SaveAnswerRequest):
    with get_db() as conn:
        try:
            return test_service.save_answer(
                conn,
                attempt_token=attempt_token,
                question_order=body.question_order,
                selected_option=body.selected_option,
                current_index=body.current_index,
            )
        except test_service.TestError as exc:
            if exc.payload:
                raise HTTPException(
                    status_code=exc.status_code,
                    detail={"message": exc.message, **exc.payload},
                )
            raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/attempts/{attempt_token}/navigate")
def navigate_question(attempt_token: str, body: NavigateRequest):
    with get_db() as conn:
        try:
            return test_service.update_current_index(
                conn, attempt_token=attempt_token, current_index=body.current_index
            )
        except test_service.TestError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/attempts/{attempt_token}/submit")
def submit_attempt(attempt_token: str):
    with get_db() as conn:
        try:
            return test_service.submit_attempt(conn, attempt_token)
        except test_service.TestError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message)
