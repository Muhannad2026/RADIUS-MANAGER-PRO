import hashlib
import hmac
import os
import secrets
import sqlite3
import subprocess
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("RMP_DB_PATH", "/var/lib/radius-manager-pro/app.db"))
ADMIN_USER = os.getenv("RMP_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("RMP_ADMIN_PASSWORD", "")
SESSION_SECRET = os.getenv("RMP_SESSION_SECRET", "")

app = FastAPI(title="RADIUS MANAGER PRO")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or secrets.token_urlsafe(48), https_only=os.getenv("RMP_COOKIE_SECURE", "true").lower() == "true", same_site="lax")


def db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def password_matches(candidate: str) -> bool:
    # Compare against an environment-provided bootstrap password without storing it in source.
    return bool(ADMIN_PASSWORD) and hmac.compare_digest(candidate, ADMIN_PASSWORD)


def page(body: str, title: str = "RADIUS MANAGER PRO") -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><link rel="stylesheet" href="/static/style.css"></head>
<body><main class="wrap">{body}</main></body></html>""")


@app.get("/health")
def health():
    return {"status": "ok", "service": "radius-manager-pro"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("user") == ADMIN_USER:
        return RedirectResponse("/", status_code=303)
    return page("""<section class="panel narrow"><div class="brand">RADIUS MANAGER PRO</div>
<h1>تسجيل الدخول</h1><p>لوحة إدارة خدمات RADIUS و MikroTik</p>
<form method="post" action="/login"><label>اسم المستخدم</label>
<input name="username" autocomplete="username" required>
<label>كلمة المرور</label><input type="password" name="password" autocomplete="current-password" required>
<button>دخول آمن</button></form></section>""", "تسجيل الدخول")


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    if not ADMIN_PASSWORD or not SESSION_SECRET:
        return page('<section class="panel"><h1>الإعداد غير مكتمل</h1><p>لم يتم ضبط بيانات المسؤول ومفتاح الجلسة في ملف البيئة.</p></section>', "الإعداد غير مكتمل")
    if hmac.compare_digest(username, ADMIN_USER) and password_matches(password):
        request.session.clear()
        request.session["user"] = ADMIN_USER
        return RedirectResponse("/", status_code=303)
    return page('<section class="panel narrow"><h1>تعذر تسجيل الدخول</h1><p>اسم المستخدم أو كلمة المرور غير صحيحة.</p><a href="/login">المحاولة مجدداً</a></section>', "فشل الدخول")


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


def service_state(service: str) -> str:
    try:
        result = subprocess.run(
            ["systemctl", "is-active", service],
            capture_output=True, text=True, timeout=3, check=False
        )
        return result.stdout.strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    if request.session.get("user") != ADMIN_USER:
        return RedirectResponse("/login", status_code=303)
    freeradius = service_state("freeradius")
    mariadb = service_state("mariadb")
    return page(f"""<header><div><div class="brand">RADIUS MANAGER PRO</div><p>لوحة إدارة الشبكة والاشتراكات</p></div>
<form method="post" action="/logout"><button class="secondary">تسجيل الخروج</button></form></header>
<section class="welcome"><h1>مرحباً بك في لوحة التحكم</h1><p>هذه النسخة التأسيسية. سيتم تفعيل إدارة المشتركين والباقات وأجهزة MikroTik في المراحل التالية.</p></section>
<section class="grid"><article class="card"><span>خدمة FreeRADIUS</span><strong>{freeradius}</strong></article>
<article class="card"><span>قاعدة بيانات MariaDB</span><strong>{mariadb}</strong></article>
<article class="card"><span>حالة لوحة التحكم</span><strong class="ok">تعمل</strong></article></section>
<section class="panel"><h2>الوحدات قيد البناء</h2><ul><li>أجهزة MikroTik (NAS)</li><li>مستخدمو HotSpot و PPPoE</li><li>الباقات والسرعات ومدة الاشتراك</li><li>الجلسات والاستهلاك والتقارير</li></ul></section>""", "لوحة التحكم")


@app.get("/static/style.css")
def stylesheet():
    css = (BASE_DIR / "app" / "static" / "style.css").read_text(encoding="utf-8")
    from fastapi.responses import Response
    return Response(css, media_type="text/css")
