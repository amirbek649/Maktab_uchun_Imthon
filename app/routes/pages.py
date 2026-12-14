from __future__ import annotations

from fastapi import APIRouter, Cookie, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app import config
from app.auth import decode_session_token

router = APIRouter()
templates = Jinja2Templates(directory=str(config.BASE_DIR / "app" / "templates"))


@router.get("/", response_class=HTMLResponse)
def home_page(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")


@router.get("/student", response_class=HTMLResponse)
def student_page(request: Request):
    return templates.TemplateResponse(request=request, name="student.html")


@router.get("/teacher/login", response_class=HTMLResponse)
def teacher_login_page(
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=config.SESSION_COOKIE_NAME),
):
    if session_cookie and decode_session_token(session_cookie):
        return RedirectResponse(url="/teacher", status_code=302)
    return templates.TemplateResponse(request=request, name="teacher_login.html")


@router.get("/teacher", response_class=HTMLResponse)
def teacher_dashboard_page(
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=config.SESSION_COOKIE_NAME),
):
    if not session_cookie or not decode_session_token(session_cookie):
        return RedirectResponse(url="/teacher/login", status_code=302)
    return templates.TemplateResponse(request=request, name="teacher.html")
