from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app import config

try:
    import psycopg2
    import psycopg2.extensions
    import psycopg2.extras
except ImportError:  # pragma: no cover
    psycopg2 = None  # type: ignore[assignment]


SCHEMA_SQL_SQLITE = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    grade_key TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT 'Informatika va axborot texnologiyalari',
    teacher_name TEXT NOT NULL DEFAULT '',
    student_file TEXT NOT NULL DEFAULT '',
    question_file TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL,
    order_num INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(class_id, full_name)
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    question_num INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    correct_answer TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(class_id, question_num, question_text)
);

CREATE TABLE IF NOT EXISTS teachers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS test_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 20,
    question_count INTEGER NOT NULL DEFAULT 25,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_active_session_per_class
    ON test_sessions(class_id) WHERE is_active = 1;

CREATE TABLE IF NOT EXISTS test_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_token TEXT NOT NULL UNIQUE,
    session_id INTEGER NOT NULL REFERENCES test_sessions(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'submitted')) DEFAULT 'in_progress',
    total_questions INTEGER NOT NULL DEFAULT 25,
    correct_count INTEGER NOT NULL DEFAULT 0,
    wrong_count INTEGER NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0,
    max_score INTEGER NOT NULL DEFAULT 50,
    current_index INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    started_at_ts REAL NOT NULL DEFAULT 0,
    expires_at_ts REAL NOT NULL DEFAULT 0,
    submitted_at TEXT,
    UNIQUE(session_id, student_id)
);

CREATE TABLE IF NOT EXISTS attempt_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL REFERENCES test_attempts(id) ON DELETE CASCADE,
    question_order INTEGER NOT NULL,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    option_a TEXT NOT NULL,
    option_b TEXT NOT NULL,
    option_c TEXT NOT NULL,
    option_d TEXT NOT NULL,
    correct_option TEXT NOT NULL CHECK (correct_option IN ('A', 'B', 'C', 'D')),
    selected_option TEXT CHECK (selected_option IN ('A', 'B', 'C', 'D') OR selected_option IS NULL),
    is_correct INTEGER CHECK (is_correct IN (0, 1) OR is_correct IS NULL),
    UNIQUE(attempt_id, question_order),
    UNIQUE(attempt_id, question_id)
);

CREATE INDEX IF NOT EXISTS idx_students_class ON students(class_id);
CREATE INDEX IF NOT EXISTS idx_questions_class ON questions(class_id, is_active);
CREATE INDEX IF NOT EXISTS idx_sessions_class ON test_sessions(class_id, is_active);
CREATE INDEX IF NOT EXISTS idx_attempts_session_status ON test_attempts(session_id, status);
CREATE INDEX IF NOT EXISTS idx_attempt_questions_attempt ON attempt_questions(attempt_id, question_order);
"""

SCHEMA_STATEMENTS_PG = [
    """
    CREATE TABLE IF NOT EXISTS classes (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        grade_key TEXT NOT NULL,
        subject TEXT NOT NULL DEFAULT 'Informatika va axborot texnologiyalari',
        teacher_name TEXT NOT NULL DEFAULT '',
        student_file TEXT NOT NULL DEFAULT '',
        question_file TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS students (
        id SERIAL PRIMARY KEY,
        class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
        external_id TEXT NOT NULL DEFAULT '',
        full_name TEXT NOT NULL,
        order_num INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::TEXT,
        UNIQUE(class_id, full_name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS questions (
        id SERIAL PRIMARY KEY,
        class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
        question_num INTEGER NOT NULL,
        question_text TEXT NOT NULL,
        correct_answer TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::TEXT,
        UNIQUE(class_id, question_num, question_text)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS teachers (
        id SERIAL PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS test_sessions (
        id SERIAL PRIMARY KEY,
        class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        duration_minutes INTEGER NOT NULL DEFAULT 20,
        question_count INTEGER NOT NULL DEFAULT 25,
        is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
        created_at TEXT NOT NULL,
        closed_at TEXT
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_active_session_per_class
        ON test_sessions(class_id) WHERE is_active = 1
    """,
    """
    CREATE TABLE IF NOT EXISTS test_attempts (
        id SERIAL PRIMARY KEY,
        attempt_token TEXT NOT NULL UNIQUE,
        session_id INTEGER NOT NULL REFERENCES test_sessions(id) ON DELETE CASCADE,
        student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
        class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
        status TEXT NOT NULL CHECK (status IN ('in_progress', 'submitted')) DEFAULT 'in_progress',
        total_questions INTEGER NOT NULL DEFAULT 25,
        correct_count INTEGER NOT NULL DEFAULT 0,
        wrong_count INTEGER NOT NULL DEFAULT 0,
        score INTEGER NOT NULL DEFAULT 0,
        max_score INTEGER NOT NULL DEFAULT 50,
        current_index INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL,
        started_at_ts DOUBLE PRECISION NOT NULL DEFAULT 0,
        expires_at_ts DOUBLE PRECISION NOT NULL DEFAULT 0,
        submitted_at TEXT,
        UNIQUE(session_id, student_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS attempt_questions (
        id SERIAL PRIMARY KEY,
        attempt_id INTEGER NOT NULL REFERENCES test_attempts(id) ON DELETE CASCADE,
        question_order INTEGER NOT NULL,
        question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct_option TEXT NOT NULL CHECK (correct_option IN ('A', 'B', 'C', 'D')),
        selected_option TEXT CHECK (selected_option IN ('A', 'B', 'C', 'D') OR selected_option IS NULL),
        is_correct INTEGER CHECK (is_correct IN (0, 1) OR is_correct IS NULL),
        UNIQUE(attempt_id, question_order),
        UNIQUE(attempt_id, question_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_students_class ON students(class_id)",
    "CREATE INDEX IF NOT EXISTS idx_questions_class ON questions(class_id, is_active)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_class ON test_sessions(class_id, is_active)",
    "CREATE INDEX IF NOT EXISTS idx_attempts_session_status ON test_attempts(session_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_attempt_questions_attempt ON attempt_questions(attempt_id, question_order)",
]


def _translate_qmarks_to_pg(sql: str) -> str:
    """Replace ? parameter placeholders with %s outside single-quoted literals."""
    out: list[str] = []
    in_quote = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < len(sql) and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class PgCursorWrapper:
    def __init__(self, cur: Any, lastrowid: int | None = None):
        self._cur = cur
        self.lastrowid = lastrowid

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cur.fetchall()


class PgConnectionWrapper:
    def __init__(self, raw_conn: Any):
        self._conn = raw_conn
        self.is_postgres = True

    @property
    def in_transaction(self) -> bool:
        return self._conn.info.transaction_status != psycopg2.extensions.TRANSACTION_STATUS_IDLE

    def execute(self, sql: str, params: Any = ()) -> PgCursorWrapper:
        stripped = sql.strip()
        upper = stripped.upper()

        if upper in ("BEGIN", "BEGIN IMMEDIATE", "BEGIN EXCLUSIVE"):
            cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("BEGIN")
            return PgCursorWrapper(cur)
        if upper == "COMMIT":
            cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("COMMIT")
            return PgCursorWrapper(cur)
        if upper == "ROLLBACK":
            cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("ROLLBACK")
            return PgCursorWrapper(cur)

        pg_sql = _translate_qmarks_to_pg(stripped)
        wants_id = upper.startswith("INSERT INTO") and "RETURNING" not in upper
        if wants_id:
            pg_sql = pg_sql.rstrip(";") + " RETURNING id"

        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(pg_sql, tuple(params) if params is not None else ())
        lastrowid = None
        if wants_id:
            row = cur.fetchone()
            if row and "id" in row:
                lastrowid = row["id"]
        return PgCursorWrapper(cur, lastrowid=lastrowid)

    def close(self) -> None:
        self._conn.close()


def _connect_sqlite(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or config.DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if not config.IS_VERCEL:
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        except sqlite3.OperationalError:
            pass
    conn.execute("PRAGMA busy_timeout = 10000;")
    return conn


def connect(db_path: Path | None = None) -> Any:
    db_url = config.get_database_url()
    if db_path is None and db_url:
        if psycopg2 is None:
            raise RuntimeError("psycopg2-binary kutubxonasi o'rnatilmagan")
        raw_conn = psycopg2.connect(db_url, connect_timeout=10)
        raw_conn.autocommit = True
        return PgConnectionWrapper(raw_conn)
    return _connect_sqlite(db_path)


@contextmanager
def get_db(db_path: Path | None = None) -> Iterator[Any]:
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def _migrate_sqlite_if_needed(conn: sqlite3.Connection) -> None:
    q_cols = {r["name"] for r in conn.execute("PRAGMA table_info(questions)").fetchall()}
    if q_cols and "is_active" not in q_cols:
        conn.execute("ALTER TABLE questions ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1;")

    ta_cols = {r["name"] for r in conn.execute("PRAGMA table_info(test_attempts)").fetchall()}
    if ta_cols and "session_id" not in ta_cols:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS test_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL DEFAULT 20,
                question_count INTEGER NOT NULL DEFAULT 25,
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                created_at TEXT NOT NULL,
                closed_at TEXT
            );
            """
        )
        classes = conn.execute("SELECT id FROM classes").fetchall()
        class_to_session: dict[int, int] = {}
        for cls in classes:
            row = conn.execute(
                "SELECT id FROM test_sessions WHERE class_id = ? ORDER BY id ASC LIMIT 1",
                (cls["id"],),
            ).fetchone()
            if row:
                class_to_session[cls["id"]] = row["id"]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO test_sessions (class_id, title, duration_minutes, question_count, is_active, created_at)
                    VALUES (?, '1-BSB', ?, ?, 1, datetime('now'))
                    """,
                    (cls["id"], config.DEFAULT_DURATION_MINUTES, config.QUESTIONS_PER_TEST),
                )
                class_to_session[cls["id"]] = cur.lastrowid

        old_attempts = conn.execute("SELECT * FROM test_attempts").fetchall()
        old_aq = conn.execute("SELECT * FROM attempt_questions").fetchall()

        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("DROP TABLE attempt_questions;")
        conn.execute("DROP TABLE test_attempts;")
        conn.executescript(SCHEMA_SQL_SQLITE)

        for a in old_attempts:
            sid = class_to_session.get(a["class_id"])
            if sid is None:
                continue
            conn.execute(
                """
                INSERT INTO test_attempts (
                    id, attempt_token, session_id, student_id, class_id, status,
                    total_questions, correct_count, wrong_count, score, max_score,
                    current_index, started_at, started_at_ts, expires_at_ts, submitted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (
                    a["id"],
                    a["attempt_token"],
                    sid,
                    a["student_id"],
                    a["class_id"],
                    a["status"],
                    a["total_questions"],
                    a["correct_count"],
                    a["wrong_count"],
                    a["score"],
                    a["max_score"],
                    a["current_index"],
                    a["started_at"],
                    a["submitted_at"],
                ),
            )
        for q in old_aq:
            conn.execute(
                """
                INSERT INTO attempt_questions (
                    id, attempt_id, question_order, question_id,
                    option_a, option_b, option_c, option_d,
                    correct_option, selected_option, is_correct
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    q["id"],
                    q["attempt_id"],
                    q["question_order"],
                    q["question_id"],
                    q["option_a"],
                    q["option_b"],
                    q["option_c"],
                    q["option_d"],
                    q["correct_option"],
                    q["selected_option"],
                    q["is_correct"],
                ),
            )
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db(db_path: Path | None = None) -> None:
    with get_db(db_path) as conn:
        if getattr(conn, "is_postgres", False):
            for stmt in SCHEMA_STATEMENTS_PG:
                conn.execute(stmt)
        else:
            _migrate_sqlite_if_needed(conn)
            conn.executescript(SCHEMA_SQL_SQLITE)
