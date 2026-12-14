from __future__ import annotations

import io
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from app import config
from app.importers.xls_biff import read_xls_sheets


@dataclass
class ParsedStudentList:
    class_name: str
    grade_key: str
    subject: str
    teacher_name: str
    students: list[tuple[int, str, str]]  # (order_num, full_name, external_id)
    source_file: str


@dataclass
class ParsedQuestionBank:
    grade_key: str
    questions: list[tuple[int, str, str]]  # (question_num, question_text, correct_answer)
    source_file: str


def _read_workbook_rows(path: Path) -> list[list[Any]]:
    if path.suffix.lower() == ".xls":
        sheets = read_xls_sheets(path)
        for name in sheets:
            if sheets[name]:
                return sheets[name]
        return []
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active
    rows: list[list[Any]] = []
    for r in range(1, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        if any(v is not None for v in vals):
            rows.append(vals)
    return rows


def _extract_grade_key(text: str) -> str:
    m = re.match(r"^\s*(\d+)", text)
    if m:
        return m.group(1)
    m2 = re.search(r"(\d+)", text)
    return m2.group(1) if m2 else text.strip()


def parse_student_file(path: Path, explicit_class_name: str | None = None) -> ParsedStudentList:
    rows = _read_workbook_rows(path)
    class_name = explicit_class_name or ""
    subject = "Informatika va axborot texnologiyalari"
    teacher_name = ""

    # Inspect metadata rows (Kundalik.com format)
    for row in rows[:12]:
        first = str(row[0] or "").strip()
        if first.lower().startswith("sinf:"):
            # e.g. "Sinf: 9-A 2026/2027 o‘quv yili"
            rest = first.split(":", 1)[1].strip()
            token = rest.split()[0] if rest else ""
            if token and not explicit_class_name:
                class_name = token
        elif first.lower().startswith("fan:"):
            subject = first.split(":", 1)[1].strip() or subject
        elif "fio:" in first.lower():
            teacher_name = first.split(":", 1)[1].strip()

    if not class_name:
        # Fallback to filename prefix, e.g. "9-A-Informatika..." -> "9-A"
        m = re.match(r"^(\d+\s*[-_]\s*[A-Za-zА-Яа-яЎўҚқҒғҲҳ]+)", path.stem)
        if m:
            class_name = re.sub(r"\s+", "", m.group(1)).replace("_", "-").upper()
        else:
            class_name = path.stem.split("-")[0].strip()

    # Locate student rows:
    # Either row after header containing "ism" & "familiya", OR rows where col[0] is int & col[1] is name string
    students: list[tuple[int, str, str]] = []
    name_col = 1
    id_col = 2
    order_col = 0

    for row in rows:
        # Try detecting header row if custom spreadsheet
        lowered = [str(c or "").strip().lower() for c in row]
        for idx, cell in enumerate(lowered):
            if "ism" in cell and ("familiya" in cell or "fio" in cell or "o‘quvchi" in cell or "o'quvchi" in cell):
                name_col = idx
                if idx > 0:
                    order_col = idx - 1
                break

    for row in rows:
        if len(row) <= name_col:
            continue
        raw_order = row[order_col] if order_col < len(row) else None
        raw_name = row[name_col]
        raw_ext_id = row[id_col] if id_col < len(row) else ""

        if raw_name is None:
            continue
        name_str = str(raw_name).strip()
        if not name_str:
            continue
        lower_name = name_str.lower()
        if lower_name in ("oy", "son", "o‘quvchining ism va familiyasi", "o'quvchining ism va familiyasi") or any(
            lower_name.startswith(prefix)
            for prefix in ("sinf:", "fan:", "o‘qituvchining fio:", "o'qituvchining fio:")
        ):
            continue

        order_num: int | None = None
        if isinstance(raw_order, (int, float)) and not isinstance(raw_order, bool):
            order_num = int(raw_order)
        elif isinstance(raw_order, str) and raw_order.strip().isdigit():
            order_num = int(raw_order.strip())

        if order_num is None:
            # Support simple 1-column or 2-column student list without order number if it looks like a name
            if len(row) <= 3 and len(name_str.split()) >= 2 and not name_str.isdigit():
                order_num = len(students) + 1
            else:
                continue

        ext_id = str(raw_ext_id or "").strip()
        students.append((order_num, name_str, ext_id))

    if not students:
        raise ValueError(f"{path.name} faylidan o'quvchilar ro'yxati topilmadi")

    grade_key = _extract_grade_key(class_name)
    return ParsedStudentList(
        class_name=class_name,
        grade_key=grade_key,
        subject=subject,
        teacher_name=teacher_name,
        students=students,
        source_file=path.name,
    )


def parse_question_file(path: Path, explicit_grade_key: str | None = None) -> ParsedQuestionBank:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active

    # Detect header row
    header_row = 1
    num_col = 0
    q_col = 1
    a_col = 2
    for r in range(1, min(10, ws.max_row + 1)):
        vals = [str(ws.cell(r, c).value or "").strip().lower() for c in range(1, ws.max_column + 1)]
        if any("savol" in v for v in vals) and any("javob" in v for v in vals):
            header_row = r
            for idx, v in enumerate(vals):
                if "savol" in v:
                    q_col = idx
                elif "javob" in v:
                    a_col = idx
                elif v in ("№", "n", "no", "raqam", "t/r"):
                    num_col = idx
            break

    questions: list[tuple[int, str, str]] = []
    for r in range(header_row + 1, ws.max_row + 1):
        row_vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        if not any(v is not None for v in row_vals):
            continue
        raw_q = row_vals[q_col] if q_col < len(row_vals) else None
        raw_a = row_vals[a_col] if a_col < len(row_vals) else None
        raw_n = row_vals[num_col] if num_col < len(row_vals) else None

        q_text = str(raw_q or "").strip()
        a_text = str(raw_a or "").strip()
        if not q_text or not a_text:
            continue

        if isinstance(raw_n, (int, float)) and not isinstance(raw_n, bool):
            q_num = int(raw_n)
        elif isinstance(raw_n, str) and raw_n.strip().isdigit():
            q_num = int(raw_n.strip())
        else:
            q_num = len(questions) + 1

        questions.append((q_num, q_text, a_text))

    if not questions:
        raise ValueError(f"{path.name} faylidan savollar topilmadi")

    grade_key = explicit_grade_key or _extract_grade_key(path.stem)
    return ParsedQuestionBank(
        grade_key=grade_key,
        questions=questions,
        source_file=path.name,
    )


def upsert_class_data(
    conn: sqlite3.Connection,
    student_list: ParsedStudentList,
    question_bank: ParsedQuestionBank,
    replace_questions: bool = False,
) -> dict[str, Any]:
    """Insert or update a class, its students, and its question bank without removing existing attempts."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        existing_cls = conn.execute(
            "SELECT id FROM classes WHERE name = ?", (student_list.class_name,)
        ).fetchone()

        if existing_cls:
            class_id = existing_cls["id"]
            conn.execute(
                """
                UPDATE classes
                SET grade_key = ?, subject = ?, teacher_name = ?,
                    student_file = ?, question_file = ?
                WHERE id = ?
                """,
                (
                    student_list.grade_key,
                    student_list.subject,
                    student_list.teacher_name,
                    student_list.source_file,
                    question_bank.source_file,
                    class_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO classes (name, grade_key, subject, teacher_name, student_file, question_file)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    student_list.class_name,
                    student_list.grade_key,
                    student_list.subject,
                    student_list.teacher_name,
                    student_list.source_file,
                    question_bank.source_file,
                ),
            )
            class_id = cur.lastrowid

        added_students = 0
        for order_num, full_name, ext_id in student_list.students:
            row = conn.execute(
                "SELECT id FROM students WHERE class_id = ? AND full_name = ?",
                (class_id, full_name),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE students SET external_id = ?, order_num = ? WHERE id = ?",
                    (ext_id, order_num, row["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO students (class_id, external_id, full_name, order_num)
                    VALUES (?, ?, ?, ?)
                    """,
                    (class_id, ext_id, full_name, order_num),
                )
                added_students += 1

        if replace_questions:
            conn.execute(
                "UPDATE questions SET is_active = 0 WHERE class_id = ?",
                (class_id,),
            )

        added_questions = 0
        for q_num, q_text, a_text in question_bank.questions:
            row = conn.execute(
                """
                SELECT id FROM questions
                WHERE class_id = ? AND question_num = ? AND question_text = ?
                """,
                (class_id, q_num, q_text),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE questions SET correct_answer = ?, is_active = 1 WHERE id = ?",
                    (a_text, row["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO questions (class_id, question_num, question_text, correct_answer, is_active)
                    VALUES (?, ?, ?, ?, 1)
                    """,
                    (class_id, q_num, q_text, a_text),
                )
                added_questions += 1

        # Create an initial open session "1-BSB" ONLY if this class has no sessions yet
        has_sessions = conn.execute(
            "SELECT 1 FROM test_sessions WHERE class_id = ? LIMIT 1",
            (class_id,),
        ).fetchone()
        if not has_sessions:
            now_str = datetime.now(ZoneInfo("Asia/Tashkent")).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """
                INSERT INTO test_sessions (
                    class_id, title, duration_minutes, question_count, is_active, created_at
                )
                VALUES (?, '1-BSB', ?, ?, 1, ?)
                """,
                (class_id, config.DEFAULT_DURATION_MINUTES, config.QUESTIONS_PER_TEST, now_str),
            )

        conn.execute("COMMIT")
        return {
            "class_id": class_id,
            "class_name": student_list.class_name,
            "students_total": len(student_list.students),
            "students_added": added_students,
            "questions_total": len(question_bank.questions),
            "questions_added": added_questions,
        }
    except Exception:
        conn.execute("ROLLBACK")
        raise


def update_class_questions(
    conn: sqlite3.Connection,
    class_id: int,
    question_bank: ParsedQuestionBank,
) -> dict[str, Any]:
    """Replace active question bank for an existing class while keeping historical questions intact."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        cls = conn.execute("SELECT id, name FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not cls:
            raise ValueError("Sinf topilmadi.")
        conn.execute("UPDATE questions SET is_active = 0 WHERE class_id = ?", (class_id,))
        conn.execute(
            "UPDATE classes SET question_file = ? WHERE id = ?",
            (question_bank.source_file, class_id),
        )
        for q_num, q_text, a_text in question_bank.questions:
            row = conn.execute(
                """
                SELECT id FROM questions
                WHERE class_id = ? AND question_num = ? AND question_text = ?
                """,
                (class_id, q_num, q_text),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE questions SET correct_answer = ?, is_active = 1 WHERE id = ?",
                    (a_text, row["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO questions (class_id, question_num, question_text, correct_answer, is_active)
                    VALUES (?, ?, ?, ?, 1)
                    """,
                    (class_id, q_num, q_text, a_text),
                )
        conn.execute("COMMIT")
        return {
            "class_id": class_id,
            "class_name": cls["name"],
            "questions_total": len(question_bank.questions),
        }
    except Exception:
        conn.execute("ROLLBACK")
        raise


def generate_student_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Oquvchilar"

    headers = ["№", "O'quvchining ism va familiyasi", "ID (ixtiyoriy)"]
    ws.append(headers)
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, 4):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.append([1, "Aliyev Vali", "100001"])
    ws.append([2, "Karimova Dilnoza", "100002"])
    ws.append([3, "Toshmatov Sardor", "100003"])

    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 36
    ws.column_dimensions["C"].width = 20

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_question_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Savol-javob"

    headers = ["№", "Savol", "Javob"]
    ws.append(headers)
    header_fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, 4):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.append([1, "Kompyuterning asosiy qurilmalari qaysilar?", "Protsessor, operativ xotira, doimiy xotira va kiritish-chiqarish qurilmalari."])
    ws.append([2, "1 bayt necha bitga teng?", "8 bitga teng."])
    ws.append([3, "RAM xotiraning vazifasi nima?", "Joriy ishlayotgan dasturlar va ma'lumotlarni vaqtincha saqlash."])

    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 52
    ws.column_dimensions["C"].width = 52

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def sync_directory_excel_files(
    conn: sqlite3.Connection,
    scan_dirs: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Automatically detect student (.xls) and question (.xlsx) files and sync them to DB."""
    dirs = scan_dirs or [config.BASE_DIR, config.UPLOADS_DIR]
    student_lists: list[ParsedStudentList] = []
    question_banks_by_key: dict[str, ParsedQuestionBank] = {}

    for directory in dirs:
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.name.startswith("~$"):
                continue
            ext = path.suffix.lower()
            if ext == ".xls":
                try:
                    student_lists.append(parse_student_file(path))
                except Exception:
                    continue
            elif ext == ".xlsx":
                # Check if this xlsx is a question bank or a student list
                lower_name = path.name.lower()
                if "savol" in lower_name or "test" in lower_name or "question" in lower_name:
                    try:
                        qb = parse_question_file(path)
                        # Prefer exact class key like "9-A" if present, else grade key "9"
                        m_cls = re.match(r"^(\d+\s*[-_]\s*[A-Za-z]+)", path.stem)
                        if m_cls:
                            cls_key = re.sub(r"\s+", "", m_cls.group(1)).replace("_", "-").upper()
                            question_banks_by_key[cls_key] = qb
                        question_banks_by_key.setdefault(qb.grade_key, qb)
                    except Exception:
                        continue
                elif "student" in lower_name or "o'quvchi" in lower_name or "sinf" in lower_name:
                    try:
                        student_lists.append(parse_student_file(path))
                    except Exception:
                        continue

    results: list[dict[str, Any]] = []
    # Sort classes naturally by grade number then section
    student_lists.sort(
        key=lambda sl: (
            int(sl.grade_key) if sl.grade_key.isdigit() else 999,
            sl.class_name,
        )
    )
    for sl in student_lists:
        qb = question_banks_by_key.get(sl.class_name.upper()) or question_banks_by_key.get(sl.grade_key)
        if not qb:
            continue
        results.append(upsert_class_data(conn, sl, qb))
    return results
