from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import config
from app.auth import ensure_default_teacher
from app.database import get_db, init_db
from app.importers.excel_sync import sync_directory_excel_files
from app.routes import pages, student_api, teacher_api


def bootstrap() -> None:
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

app.include_router(pages.router)
app.include_router(student_api.router)
app.include_router(teacher_api.router)
