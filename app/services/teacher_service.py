from __future__ import annotations

import io
import sqlite3
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from app import config
from app.services.test_service import finalize_attempt_locked, now_tashkent_str


def get_classes_overview(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            c.id,
            c.name,
            c.grade_key,
            c.subject,
            c.teacher_name,
            c.student_file,
            c.question_file,
            (SELECT COUNT(*) FROM students s WHERE s.class_id = c.id) AS students_count,
            (SELECT COUNT(*) FROM questions q WHERE q.class_id = c.id AND q.is_active = 1) AS questions_count
        FROM classes c
        ORDER BY CAST(c.grade_key AS INTEGER), c.name
        """
    ).fetchall()

    result: list[dict[str, Any]] = []
    for r in rows:
        cls_dict = dict(r)
        sessions = conn.execute(
            """
            SELECT
                ts.id, ts.title, ts.duration_minutes, ts.question_count,
                ts.is_active, ts.created_at, ts.closed_at,
                (SELECT COUNT(*) FROM test_attempts ta WHERE ta.session_id = ts.id AND ta.status = 'submitted') AS submitted_count,
                (SELECT COUNT(*) FROM test_attempts ta WHERE ta.session_id = ts.id AND ta.status = 'in_progress') AS in_progress_count,
                (SELECT ROUND(AVG(ta.score), 1) FROM test_attempts ta WHERE ta.session_id = ts.id AND ta.status = 'submitted') AS avg_score
            FROM test_sessions ts
            WHERE ts.class_id = ?
            ORDER BY ts.id DESC
            """,
            (r["id"],),
        ).fetchall()
        sessions_list = []
        for s in sessions:
            sd = dict(s)
            if sd.get("avg_score") is not None:
                sd["avg_score"] = float(sd["avg_score"])
            sessions_list.append(sd)
        active_session = next((s for s in sessions_list if s["is_active"] == 1), None)
        latest_session = active_session or (sessions_list[0] if sessions_list else None)

        cls_dict["sessions"] = sessions_list
        cls_dict["active_session"] = active_session
        cls_dict["latest_session"] = latest_session
        cls_dict["submitted_count"] = latest_session["submitted_count"] if latest_session else 0
        cls_dict["in_progress_count"] = latest_session["in_progress_count"] if latest_session else 0
        cls_dict["avg_score"] = latest_session["avg_score"] if latest_session else None
        result.append(cls_dict)

    return result


def close_session(conn: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        session = conn.execute(
            "SELECT * FROM test_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            raise ValueError("Test sessiyasi topilmadi.")
        if session["is_active"] == 0:
            raise ValueError("Ushbu test allaqachon yopilgan.")

        # Auto-finalize any still in-progress attempts for this session
        ongoing = conn.execute(
            "SELECT * FROM test_attempts WHERE session_id = ? AND status = 'in_progress'",
            (session_id,),
        ).fetchall()
        for att in ongoing:
            finalize_attempt_locked(conn, att)

        closed_at = now_tashkent_str()
        conn.execute(
            "UPDATE test_sessions SET is_active = 0, closed_at = ? WHERE id = ?",
            (closed_at, session_id),
        )
        conn.execute("COMMIT")
        return {
            "ok": True,
            "session_id": session_id,
            "auto_submitted": len(ongoing),
            "closed_at": closed_at,
        }
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def open_new_session(
    conn: sqlite3.Connection,
    class_id: int,
    title: str,
    duration_minutes: int = config.DEFAULT_DURATION_MINUTES,
) -> dict[str, Any]:
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Test nomini kiriting (masalan: 2-BSB).")
    if duration_minutes < 1 or duration_minutes > 180:
        raise ValueError("Test davomiyligi 1 dan 180 daqiqagacha bo'lishi kerak.")

    conn.execute("BEGIN IMMEDIATE")
    try:
        cls = conn.execute("SELECT id, name FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not cls:
            raise ValueError("Sinf topilmadi.")

        active = conn.execute(
            "SELECT id, title FROM test_sessions WHERE class_id = ? AND is_active = 1",
            (class_id,),
        ).fetchone()
        if active:
            raise ValueError(
                f"{cls['name']} sinfida '{active['title']}' testi hali ochiq. "
                "Yangi test ochishdan oldin joriy testni yoping."
            )

        q_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM questions WHERE class_id = ? AND is_active = 1",
            (class_id,),
        ).fetchone()["cnt"]
        if q_count < config.QUESTIONS_PER_TEST:
            raise ValueError(
                f"Savollar yetarli emas ({q_count} ta). Kamida {config.QUESTIONS_PER_TEST} ta savol bo'lishi kerak."
            )

        created_at = now_tashkent_str()
        cur = conn.execute(
            """
            INSERT INTO test_sessions (
                class_id, title, duration_minutes, question_count, is_active, created_at
            )
            VALUES (?, ?, ?, ?, 1, ?)
            """,
            (class_id, clean_title, duration_minutes, config.QUESTIONS_PER_TEST, created_at),
        )
        session_id = cur.lastrowid
        conn.execute("COMMIT")
        return {
            "ok": True,
            "session": {
                "id": session_id,
                "class_id": class_id,
                "class_name": cls["name"],
                "title": clean_title,
                "duration_minutes": duration_minutes,
                "is_active": 1,
                "created_at": created_at,
            },
        }
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def get_results(
    conn: sqlite3.Connection,
    class_id: int | None = None,
    session_id: int | None = None,
    status_filter: str = "all",
    search: str = "",
) -> list[dict[str, Any]]:
    where_clauses: list[str] = []
    params: list[Any] = [config.MAX_SCORE]

    if session_id is not None:
        session_join = (
            "JOIN test_sessions ts ON ts.id = ? AND ts.class_id = s.class_id "
            "LEFT JOIN test_attempts ta ON ta.session_id = ts.id AND ta.student_id = s.id"
        )
        params.append(session_id)
    else:
        # Pick active session if present, else latest session for each class
        session_join = (
            "LEFT JOIN test_sessions ts ON ts.id = ("
            "  SELECT id FROM test_sessions ts2 WHERE ts2.class_id = c.id "
            "  ORDER BY ts2.is_active DESC, ts2.id DESC LIMIT 1"
            ") "
            "LEFT JOIN test_attempts ta ON ta.session_id = ts.id AND ta.student_id = s.id"
        )

    if class_id is not None:
        where_clauses.append("s.class_id = ?")
        params.append(class_id)

    if status_filter == "submitted":
        where_clauses.append("ta.status = 'submitted'")
    elif status_filter == "in_progress":
        where_clauses.append("ta.status = 'in_progress'")
    elif status_filter == "not_started":
        where_clauses.append("ta.id IS NULL")

    if search.strip():
        where_clauses.append("LOWER(s.full_name) LIKE ?")
        params.append(f"%{search.strip().lower()}%")

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    rows = conn.execute(
        f"""
        SELECT
            s.id AS student_id,
            s.order_num,
            s.full_name,
            s.external_id,
            c.id AS class_id,
            c.name AS class_name,
            ts.id AS session_id,
            COALESCE(ts.title, '—') AS session_title,
            ta.id AS attempt_id,
            COALESCE(ta.status, 'not_started') AS status,
            ta.total_questions,
            ta.correct_count,
            ta.wrong_count,
            ta.score,
            COALESCE(ta.max_score, ?) AS max_score,
            ta.started_at,
            ta.submitted_at
        FROM students s
        JOIN classes c ON c.id = s.class_id
        {session_join}
        {where_sql}
        ORDER BY CAST(c.grade_key AS INTEGER), c.name, s.order_num, s.full_name
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_attempt_detail(conn: sqlite3.Connection, attempt_id: int) -> dict[str, Any] | None:
    attempt = conn.execute(
        """
        SELECT ta.*, s.full_name AS student_name, c.name AS class_name, c.subject,
               ts.title AS session_title
        FROM test_attempts ta
        JOIN students s ON s.id = ta.student_id
        JOIN classes c ON c.id = ta.class_id
        JOIN test_sessions ts ON ts.id = ta.session_id
        WHERE ta.id = ?
        """,
        (attempt_id,),
    ).fetchone()
    if not attempt:
        return None

    questions = conn.execute(
        """
        SELECT aq.question_order, q.question_text,
               aq.option_a, aq.option_b, aq.option_c, aq.option_d,
               aq.correct_option, aq.selected_option, aq.is_correct
        FROM attempt_questions aq
        JOIN questions q ON q.id = aq.question_id
        WHERE aq.attempt_id = ?
        ORDER BY aq.question_order ASC
        """,
        (attempt_id,),
    ).fetchall()

    return {
        **dict(attempt),
        "questions": [dict(q) for q in questions],
    }


def export_results_xlsx(
    conn: sqlite3.Connection,
    class_id: int | None = None,
    session_id: int | None = None,
    status_filter: str = "all",
) -> bytes:
    results = get_results(
        conn, class_id=class_id, session_id=session_id, status_filter=status_filter
    )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BSB Natijalar"

    headers = [
        "№",
        "O'quvchi F.I.Sh.",
        "Sinf",
        "Test (BSB)",
        "Holat",
        "Ball",
        "Maksimal ball",
        "To'g'ri javoblar",
        "Noto'g'ri javoblar",
        "Boshlangan vaqt",
        "Topshirilgan vaqt",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    status_labels = {
        "submitted": "Topshirgan",
        "in_progress": "Jarayonda",
        "not_started": "Topshirmagan",
    }

    for idx, r in enumerate(results, start=1):
        st = r["status"]
        ws.append(
            [
                idx,
                r["full_name"],
                r["class_name"],
                r["session_title"],
                status_labels.get(st, st),
                r["score"] if st == "submitted" else None,
                r["max_score"],
                r["correct_count"] if st == "submitted" else None,
                r["wrong_count"] if st == "submitted" else None,
                r["started_at"] or "",
                r["submitted_at"] or "",
            ]
        )

    widths = [6, 34, 10, 14, 16, 10, 15, 16, 18, 22, 22]
    for col_idx, width in enumerate(widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
