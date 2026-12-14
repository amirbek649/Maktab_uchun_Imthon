from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import config
from app.database import get_db
from app.main import app, bootstrap


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_bsb.db"
    data_dir = tmp_path / "data"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "UPLOADS_DIR", data_dir / "uploads")

    bootstrap()
    with TestClient(app) as test_client:
        yield test_client


def test_excel_import_counts_and_pages(client: TestClient):
    res_home = client.get("/")
    assert res_home.status_code == 200
    assert "O‘quvchi" in res_home.text
    assert "O‘qituvchi" in res_home.text

    res_classes = client.get("/api/classes")
    assert res_classes.status_code == 200
    classes = res_classes.json()["classes"]
    by_name = {c["name"]: c for c in classes}

    assert set(by_name.keys()) == {"9-A", "10-A", "11-A"}
    assert by_name["9-A"]["students_count"] == 23
    assert by_name["9-A"]["questions_count"] == 100
    assert by_name["10-A"]["students_count"] == 8
    assert by_name["10-A"]["questions_count"] == 72
    assert by_name["11-A"]["students_count"] == 18
    assert by_name["11-A"]["questions_count"] == 100


def test_class_isolation_and_no_answer_leak(client: TestClient):
    classes = {c["name"]: c for c in client.get("/api/classes").json()["classes"]}
    c9 = classes["9-A"]
    c10 = classes["10-A"]

    s9 = client.get(f"/api/classes/{c9['id']}/students").json()["students"]
    s10 = client.get(f"/api/classes/{c10['id']}/students").json()["students"]
    assert len(s9) == 23
    assert len(s10) == 8
    assert {s["id"] for s in s9}.isdisjoint({s["id"] for s in s10})

    # Student from 9-A cannot start test under 10-A
    bad_start = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": s9[0]["id"]},
    )
    assert bad_start.status_code == 403

    # Start valid test for 10-A student
    start_res = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": s10[0]["id"]},
    )
    assert start_res.status_code == 200
    attempt = start_res.json()
    assert attempt["status"] == "in_progress"
    assert len(attempt["questions"]) == 25

    with get_db() as conn:
        c10_questions = {
            r["question_text"]
            for r in conn.execute(
                "SELECT question_text FROM questions WHERE class_id = ?", (c10["id"],)
            ).fetchall()
        }
        c10_answers = {
            r["correct_answer"].strip()
            for r in conn.execute(
                "SELECT correct_answer FROM questions WHERE class_id = ?", (c10["id"],)
            ).fetchall()
        }

    for q in attempt["questions"]:
        assert q["question_text"] in c10_questions
        assert "correct_option" not in q
        assert "is_correct" not in q
        opts = q["options"]
        assert set(opts.keys()) == {"A", "B", "C", "D"}
        # All 4 options must be distinct and from 10-A answer pool
        opt_values = list(opts.values())
        assert len(set(opt_values)) == 4
        for val in opt_values:
            assert val in c10_answers


def test_refresh_persistence_grading_and_single_attempt_db_lock(client: TestClient):
    classes = {c["name"]: c for c in client.get("/api/classes").json()["classes"]}
    c9 = classes["9-A"]
    student = client.get(f"/api/classes/{c9['id']}/students").json()["students"][0]

    start_res = client.post(
        "/api/attempts/start",
        json={"class_id": c9["id"], "student_id": student["id"]},
    )
    assert start_res.status_code == 200
    token = start_res.json()["attempt_token"]

    # Look up true answers in DB only for test verification
    with get_db() as conn:
        att_row = conn.execute(
            "SELECT id FROM test_attempts WHERE attempt_token = ?", (token,)
        ).fetchone()
        aq_rows = conn.execute(
            "SELECT question_order, correct_option FROM attempt_questions WHERE attempt_id = ? ORDER BY question_order",
            (att_row["id"],),
        ).fetchall()

    # Answer 20 correctly and 5 wrongly
    for r in aq_rows[:20]:
        resp = client.post(
            f"/api/attempts/{token}/answer",
            json={
                "question_order": r["question_order"],
                "selected_option": r["correct_option"],
                "current_index": r["question_order"] - 1,
            },
        )
        assert resp.status_code == 200

    for r in aq_rows[20:]:
        wrong_opt = "B" if r["correct_option"] != "B" else "A"
        resp = client.post(
            f"/api/attempts/{token}/answer",
            json={
                "question_order": r["question_order"],
                "selected_option": wrong_opt,
                "current_index": 24,
            },
        )
        assert resp.status_code == 200

    # Simulate browser refresh -> GET /api/attempts/{token} & POST /api/attempts/start
    resumed = client.get(f"/api/attempts/{token}").json()
    assert resumed["answered_count"] == 25
    assert resumed["current_index"] == 24

    resumed_via_start = client.post(
        "/api/attempts/start",
        json={"class_id": c9["id"], "student_id": student["id"]},
    ).json()
    assert resumed_via_start["attempt_token"] == token

    # Submit
    sub_res = client.post(f"/api/attempts/{token}/submit")
    assert sub_res.status_code == 200
    summary = sub_res.json()
    assert summary["status"] == "submitted"
    assert summary["correct_count"] == 20
    assert summary["wrong_count"] == 5
    assert summary["score"] == 40
    assert summary["max_score"] == 50

    # Cannot retake via API
    retry_res = client.post(
        "/api/attempts/start",
        json={"class_id": c9["id"], "student_id": student["id"]},
    )
    assert retry_res.status_code == 409

    # Cannot edit answer after submission
    edit_res = client.post(
        f"/api/attempts/{token}/answer",
        json={"question_order": 1, "selected_option": "A"},
    )
    assert edit_res.status_code == 409

    # DB-level UNIQUE(session_id, student_id) constraint prevents second attempt row in same session
    with get_db() as conn:
        session_id = conn.execute(
            "SELECT session_id FROM test_attempts WHERE attempt_token = ?", (token,)
        ).fetchone()["session_id"]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO test_attempts (attempt_token, session_id, student_id, class_id, started_at)
                VALUES ('dup-token', ?, ?, ?, '2026-12-14 20:00:00')
                """,
                (session_id, student["id"], c9["id"]),
            )


def test_teacher_auth_results_and_excel_export(client: TestClient):
    # Protected endpoints reject unauthenticated users
    assert client.get("/api/teacher/overview").status_code == 401
    assert client.get("/api/teacher/results").status_code == 401
    assert client.get("/teacher", follow_redirects=False).status_code == 302

    # Have one student submit a test first
    classes = {c["name"]: c for c in client.get("/api/classes").json()["classes"]}
    c11 = classes["11-A"]
    student = client.get(f"/api/classes/{c11['id']}/students").json()["students"][0]
    token = client.post(
        "/api/attempts/start",
        json={"class_id": c11["id"], "student_id": student["id"]},
    ).json()["attempt_token"]
    client.post(f"/api/attempts/{token}/submit")

    # Wrong password fails
    bad_login = client.post(
        "/api/teacher/login",
        json={"username": config.DEFAULT_TEACHER_USERNAME, "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Valid login succeeds
    login_res = client.post(
        "/api/teacher/login",
        json={
            "username": config.DEFAULT_TEACHER_USERNAME,
            "password": config.DEFAULT_TEACHER_PASSWORD,
        },
    )
    assert login_res.status_code == 200

    # Overview & results
    ov = client.get("/api/teacher/overview").json()["classes"]
    ov11 = next(c for c in ov if c["id"] == c11["id"])
    assert ov11["submitted_count"] == 1

    submitted_rows = client.get(
        f"/api/teacher/results?class_id={c11['id']}&status=submitted"
    ).json()["results"]
    assert len(submitted_rows) == 1
    assert submitted_rows[0]["full_name"] == student["full_name"]

    # Export Excel and verify workbook content
    exp_res = client.get(f"/api/teacher/export.xlsx?class_id={c11['id']}&status=submitted")
    assert exp_res.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(exp_res.content))
    ws = wb.active
    assert ws.max_row == 2
    assert ws.cell(2, 2).value == student["full_name"]
    assert ws.cell(2, 3).value == "11-A"

    # Attempt detail view
    detail_res = client.get(f"/api/teacher/attempts/{submitted_rows[0]['attempt_id']}")
    assert detail_res.status_code == 200
    assert len(detail_res.json()["questions"]) == 25

    # Change password
    pwd_res = client.post(
        "/api/teacher/change-password",
        json={
            "current_password": config.DEFAULT_TEACHER_PASSWORD,
            "new_password": "newpass123",
        },
    )
    assert pwd_res.status_code == 200


def test_upload_new_class(client: TestClient):
    client.post(
        "/api/teacher/login",
        json={
            "username": config.DEFAULT_TEACHER_USERNAME,
            "password": config.DEFAULT_TEACHER_PASSWORD,
        },
    )

    # Create sample .xlsx student list and question bank in memory
    wb_s = openpyxl.Workbook()
    ws_s = wb_s.active
    ws_s.append(["№", "O'quvchining ism va familiyasi", "ID"])
    ws_s.append([1, "Aliyev Vali", "9001"])
    ws_s.append([2, "Karimova Dilnoza", "9002"])
    buf_s = io.BytesIO()
    wb_s.save(buf_s)

    wb_q = openpyxl.Workbook()
    ws_q = wb_q.active
    ws_q.append(["№", "Savol", "Javob"])
    for i in range(1, 26):
        ws_q.append([i, f"8-sinf savol {i}?", f"8-sinf javob {i}"])
    buf_q = io.BytesIO()
    wb_q.save(buf_q)

    res = client.post(
        "/api/teacher/classes/upload",
        data={"class_name": "8-B"},
        files={
            "student_file": (
                "8-B_students.xlsx",
                buf_s.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            "question_file": (
                "8_savol_javob.xlsx",
                buf_q.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        },
    )
    assert res.status_code == 200
    payload = res.json()
    assert payload["class"]["class_name"] == "8-B"
    assert payload["class"]["students_total"] == 2
    assert payload["class"]["questions_total"] == 25

    classes = {c["name"]: c for c in client.get("/api/classes").json()["classes"]}
    assert "8-B" in classes


def test_timer_auto_submit_templates_and_multi_session_lifecycle(client: TestClient, tmp_path: Path):
    import time

    classes = {c["name"]: c for c in client.get("/api/classes").json()["classes"]}
    c10 = classes["10-A"]
    assert c10["active_session_title"] == "1-BSB"
    assert c10["active_duration_minutes"] == 20

    students = client.get(f"/api/classes/{c10['id']}/students").json()["students"]
    st1, st2 = students[0], students[1]

    # 1. Start test for st1 -> check 20 min timer (~1200s)
    start1 = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": st1["id"]},
    ).json()
    assert 1190 <= start1["remaining_seconds"] <= 1200
    assert start1["duration_minutes"] == 20

    # Simulate timeout on server by moving expires_at_ts into the past
    with get_db() as conn:
        conn.execute(
            "UPDATE test_attempts SET expires_at_ts = ? WHERE attempt_token = ?",
            (time.time() - 5, start1["attempt_token"]),
        )

    # Saving an answer after timeout auto-submits and returns 409 with summary
    ans_after_exp = client.post(
        f"/api/attempts/{start1['attempt_token']}/answer",
        json={"question_order": 1, "selected_option": "A"},
    )
    assert ans_after_exp.status_code == 409
    assert ans_after_exp.json()["detail"]["summary"]["status"] == "submitted"
    assert ans_after_exp.json()["detail"]["summary"]["score"] == 0

    # st2 starts 1-BSB and leaves it in_progress
    start2 = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": st2["id"]},
    ).json()
    assert start2["status"] == "in_progress"

    # Teacher logs in
    client.post(
        "/api/teacher/login",
        json={
            "username": config.DEFAULT_TEACHER_USERNAME,
            "password": config.DEFAULT_TEACHER_PASSWORD,
        },
    )

    # Verify .xlsx templates download & parse cleanly
    tpl_s = client.get("/api/teacher/templates/students.xlsx")
    tpl_q = client.get("/api/teacher/templates/questions.xlsx")
    assert tpl_s.status_code == 200
    assert tpl_q.status_code == 200
    wb_s = openpyxl.load_workbook(io.BytesIO(tpl_s.content))
    wb_q = openpyxl.load_workbook(io.BytesIO(tpl_q.content))
    assert wb_s.active.max_row >= 3
    assert wb_q.active.max_row >= 3

    # Cannot open 2-BSB while 1-BSB is still active
    dup_open = client.post(
        "/api/teacher/sessions/open",
        json={"class_id": c10["id"], "title": "2-BSB", "duration_minutes": 20},
    )
    assert dup_open.status_code == 400

    # Close 1-BSB -> auto-submits st2's ongoing attempt!
    s1_id = c10["active_session_id"]
    close_res = client.post(f"/api/teacher/sessions/{s1_id}/close")
    assert close_res.status_code == 200
    assert close_res.json()["auto_submitted"] == 1

    # No student can start a test while class has no active session
    blocked = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": students[2]["id"]},
    )
    assert blocked.status_code == 403

    # Open 2-BSB
    open2 = client.post(
        "/api/teacher/sessions/open",
        json={"class_id": c10["id"], "title": "2-BSB", "duration_minutes": 20},
    )
    assert open2.status_code == 200
    s2_id = open2.json()["session"]["id"]

    # st1 (who finished 1-BSB) CAN now take 2-BSB once!
    start_s2 = client.post(
        "/api/attempts/start",
        json={"class_id": c10["id"], "student_id": st1["id"]},
    )
    assert start_s2.status_code == 200
    assert start_s2.json()["session_title"] == "2-BSB"

    # Historical 1-BSB results are still intact
    hist_res = client.get(
        f"/api/teacher/results?class_id={c10['id']}&session_id={s1_id}&status=submitted"
    )
    assert hist_res.status_code == 200
    assert len(hist_res.json()["results"]) == 2

    # 2-BSB results show st1 in_progress
    cur_res = client.get(
        f"/api/teacher/results?class_id={c10['id']}&session_id={s2_id}&status=in_progress"
    )
    assert cur_res.status_code == 200
    assert len(cur_res.json()["results"]) == 1


def test_vercel_mode_favicon_and_pg_sql_translator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from app.database import _translate_qmarks_to_pg

    assert (
        _translate_qmarks_to_pg("SELECT * FROM t WHERE a = ? AND b = 'x?'")
        == "SELECT * FROM t WHERE a = %s AND b = 'x?'"
    )

    monkeypatch.setattr(config, "IS_VERCEL", True)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "vercel_tmp")
    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path / "vercel_tmp" / "uploads")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "vercel_tmp" / "bsb.db")

    bootstrap()
    with TestClient(app) as c:
        assert c.get("/favicon.ico").status_code == 204
        assert c.get("/").status_code == 200
        c.post(
            "/api/teacher/login",
            json={
                "username": config.DEFAULT_TEACHER_USERNAME,
                "password": config.DEFAULT_TEACHER_PASSWORD,
            },
        )
        ov = c.get("/api/teacher/overview")
        assert ov.status_code == 200
        assert ov.json()["storage_mode"] == "sqlite_ephemeral"


