from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from app import config
from app.auth import ensure_default_teacher
from app.database import get_db, init_db
from app.importers.excel_sync import sync_directory_excel_files
from app.routes import pages, student_api, teacher_api


def bootstrap() -> None:
    if getattr(config, "IS_VERCEL", False) and not config.get_database_url():
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)

    db_url = config.get_database_url()
    if db_url:
        # Coordinate concurrent cold-start initialization across serverless instances
        with get_db() as lock_conn:
            lock_conn.execute("SELECT pg_advisory_lock(9482716)")
            try:
                init_db()
                with get_db() as conn:
                    ensure_default_teacher(conn)
                    has_classes = conn.execute("SELECT 1 FROM classes LIMIT 1").fetchone()
                    if not has_classes:
                        sync_directory_excel_files(conn)
            finally:
                lock_conn.execute("SELECT pg_advisory_unlock(9482716)")
    else:
        init_db()
        with get_db() as conn:
            ensure_default_teacher(conn)
            sync_directory_excel_files(conn)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bootstrap()
    yield


app = FastAPI(
    title="BSB — Elektron baholash platformasi",
    lifespan=lifespan,
)

app.mount(
    "/static",
    StaticFiles(directory=str(config.BASE_DIR / "app" / "static")),
    name="static",
)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


app.include_router(pages.router)
app.include_router(student_api.router)
app.include_router(teacher_api.router)
