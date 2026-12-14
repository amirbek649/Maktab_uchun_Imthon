from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from app import config
from app.auth import (
    create_session_token,
    hash_password,
    require_teacher_session,
    verify_password,
)
from app.database import get_db
from app.importers.excel_sync import (
    generate_question_template_xlsx,
    generate_student_template_xlsx,
    parse_question_file,
    parse_student_file,
    sync_directory_excel_files,
    update_class_questions,
    upsert_class_data,
)
from app.services import teacher_service

router = APIRouter(prefix="/api/teacher", tags=["teacher"])


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class OpenSessionRequest(BaseModel):
    class_id: int
    title: str
    duration_minutes: int = Field(default=config.DEFAULT_DURATION_MINUTES, ge=1, le=180)


@router.post("/login")
def teacher_login(body: LoginRequest, request: Request, response: Response):
    with get_db() as conn:
        teacher = conn.execute(
            "SELECT id, username, full_name, password_hash FROM teachers WHERE username = ?",
            (body.username.strip(),),
        ).fetchone()

    if not teacher or not verify_password(body.password, teacher["password_hash"]):
        raise HTTPException(status_code=401, detail="Login yoki parol noto'g'ri.")

    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    token = create_session_token(teacher["id"], teacher["username"])
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=config.SESSION_MAX_AGE_SECONDS,
        path="/",
    )
    return {
        "ok": True,
        "teacher": {
            "id": teacher["id"],
            "username": teacher["username"],
            "full_name": teacher["full_name"],
        },
    }


@router.post("/logout")
def teacher_logout(response: Response):
    response.delete_cookie(key=config.SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def teacher_me(session: dict[str, Any] = Depends(require_teacher_session)):
    with get_db() as conn:
        teacher = conn.execute(
            "SELECT id, username, full_name FROM teachers WHERE id = ?",
            (session["tid"],),
        ).fetchone()
    if not teacher:
        raise HTTPException(status_code=401, detail="O'qituvchi topilmadi.")
    return {"teacher": dict(teacher)}


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    session: dict[str, Any] = Depends(require_teacher_session),
):
    if len(body.new_password) < 4:
        raise HTTPException(
            status_code=400, detail="Yangi parol kamida 4 ta belgidan iborat bo'lishi kerak."
        )
    with get_db() as conn:
        teacher = conn.execute(
            "SELECT id, password_hash FROM teachers WHERE id = ?",
            (session["tid"],),
        ).fetchone()
        if not teacher or not verify_password(body.current_password, teacher["password_hash"]):
            raise HTTPException(status_code=400, detail="Joriy parol noto'g'ri.")
        conn.execute(
            "UPDATE teachers SET password_hash = ? WHERE id = ?",
            (hash_password(body.new_password), teacher["id"]),
        )
    return {"ok": True, "message": "Parol muvaffaqiyatli yangilandi."}


@router.get("/overview")
def teacher_overview(_: dict[str, Any] = Depends(require_teacher_session)):
    with get_db() as conn:
        classes = teacher_service.get_classes_overview(conn)
    return {
        "classes": classes,
        "storage_mode": config.get_storage_mode(),
    }


@router.get("/results")
def teacher_results(
    class_id: int | None = None,
    session_id: int | None = None,
    status: str = "all",
    search: str = "",
    _: dict[str, Any] = Depends(require_teacher_session),
):
    with get_db() as conn:
        results = teacher_service.get_results(
            conn,
            class_id=class_id,
            session_id=session_id,
            status_filter=status,
            search=search,
        )
    return {"results": results}


@router.get("/attempts/{attempt_id}")
def teacher_attempt_detail(
    attempt_id: int,
    _: dict[str, Any] = Depends(require_teacher_session),
):
    with get_db() as conn:
        detail = teacher_service.get_attempt_detail(conn, attempt_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Natija topilmadi.")
    return detail


@router.get("/export.xlsx")
def export_excel(
    class_id: int | None = None,
    session_id: int | None = None,
    status: str = "all",
    _: dict[str, Any] = Depends(require_teacher_session),
):
    with get_db() as conn:
        label = "barcha_sinflar"
        if class_id is not None:
            cls = conn.execute("SELECT name FROM classes WHERE id = ?", (class_id,)).fetchone()
            if cls:
                label = re.sub(r"[^A-Za-z0-9_-]+", "_", cls["name"])
        if session_id is not None:
            sess = conn.execute("SELECT title FROM test_sessions WHERE id = ?", (session_id,)).fetchone()
            if sess:
                label += "_" + re.sub(r"[^A-Za-z0-9_-]+", "_", sess["title"])
        content = teacher_service.export_results_xlsx(
            conn, class_id=class_id, session_id=session_id, status_filter=status
        )
    filename = f"BSB_natijalar_{label}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/templates/students.xlsx")
def download_student_template(_: dict[str, Any] = Depends(require_teacher_session)):
    content = generate_student_template_xlsx()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="shablon_oquvchilar.xlsx"'},
    )


@router.get("/templates/questions.xlsx")
def download_question_template(_: dict[str, Any] = Depends(require_teacher_session)):
    content = generate_question_template_xlsx()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="shablon_savollar.xlsx"'},
    )


@router.post("/sessions/open")
def open_test_session(
    body: OpenSessionRequest,
    _: dict[str, Any] = Depends(require_teacher_session),
):
    with get_db() as conn:
        try:
            return teacher_service.open_new_session(
                conn,
                class_id=body.class_id,
                title=body.title,
                duration_minutes=body.duration_minutes,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sessions/{session_id}/close")
def close_test_session(
    session_id: int,
    _: dict[str, Any] = Depends(require_teacher_session),
):
    with get_db() as conn:
        try:
            return teacher_service.close_session(conn, session_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sync")
def sync_excel_files(_: dict[str, Any] = Depends(require_teacher_session)):
    with get_db() as conn:
        synced = sync_directory_excel_files(conn)
    return {"ok": True, "synced": synced}


@router.post("/classes/{class_id}/questions")
async def upload_class_questions(
    class_id: int,
    question_file: UploadFile = File(...),
    _: dict[str, Any] = Depends(require_teacher_session),
):
    q_ext = Path(question_file.filename or "").suffix.lower()
    if q_ext != ".xlsx":
        raise HTTPException(status_code=400, detail="Savollar fayli .xlsx formatida bo'lishi kerak.")

    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    batch_id = uuid.uuid4().hex[:8]
    q_path = config.UPLOADS_DIR / f"{batch_id}_questions_{Path(question_file.filename).name}"
    q_path.write_bytes(await question_file.read())

    try:
        parsed_questions = parse_question_file(q_path)
        if len(parsed_questions.questions) < config.QUESTIONS_PER_TEST:
            raise ValueError(
                f"Savollar soni ({len(parsed_questions.questions)}) kamida {config.QUESTIONS_PER_TEST} ta bo'lishi kerak."
            )
        with get_db() as conn:
            res = update_class_questions(conn, class_id=class_id, question_bank=parsed_questions)
        return {"ok": True, "updated": res}
    except Exception as exc:
        q_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/classes/upload")
async def upload_new_class(
    class_name: str = Form(default=""),
    student_file: UploadFile = File(...),
    question_file: UploadFile = File(...),
    _: dict[str, Any] = Depends(require_teacher_session),
):
    s_ext = Path(student_file.filename or "").suffix.lower()
    q_ext = Path(question_file.filename or "").suffix.lower()
    if s_ext not in (".xls", ".xlsx"):
        raise HTTPException(status_code=400, detail="O'quvchilar fayli .xls yoki .xlsx bo'lishi kerak.")
    if q_ext != ".xlsx":
        raise HTTPException(status_code=400, detail="Savollar fayli .xlsx formatida bo'lishi kerak.")

    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    batch_id = uuid.uuid4().hex[:8]
    s_path = config.UPLOADS_DIR / f"{batch_id}_students_{Path(student_file.filename).name}"
    q_path = config.UPLOADS_DIR / f"{batch_id}_questions_{Path(question_file.filename).name}"

    s_path.write_bytes(await student_file.read())
    q_path.write_bytes(await question_file.read())

    try:
        parsed_students = parse_student_file(s_path, explicit_class_name=class_name.strip() or None)
        parsed_questions = parse_question_file(q_path, explicit_grade_key=parsed_students.grade_key)
        if len(parsed_questions.questions) < config.QUESTIONS_PER_TEST:
            raise ValueError(
                f"Savollar soni ({len(parsed_questions.questions)}) kamida {config.QUESTIONS_PER_TEST} ta bo'lishi kerak."
            )
        with get_db() as conn:
            res = upsert_class_data(conn, parsed_students, parsed_questions, replace_questions=True)
        return {"ok": True, "class": res}
    except Exception as exc:
        s_path.unlink(missing_ok=True)
        q_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))
