import bz2
from contextlib import contextmanager
import hmac
import logging
import os
import secrets
import sqlite3
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("RMP_DB_PATH", "/var/lib/radius-manager-pro/app.db"))
ADMIN_USER = os.getenv("RMP_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("RMP_ADMIN_PASSWORD", "")
SESSION_SECRET = os.getenv("RMP_SESSION_SECRET", "")
logger = logging.getLogger("radius_manager_pro")

app = FastAPI(title="RADIUS MANAGER PRO")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or secrets.token_urlsafe(48), https_only=os.getenv("RMP_COOKIE_SECURE", "true").lower() == "true", same_site="lax", max_age=8 * 60 * 60)


def db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LOCKOUT_SECONDS = 15 * 60


@contextmanager
def _login_attempt_connection():
    conn = db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rmp_login_attempts (
                client_ip TEXT PRIMARY KEY,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                window_started REAL NOT NULL,
                blocked_until REAL NOT NULL DEFAULT 0
            )
            """
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def login_lockout_remaining(client_ip: str, now: float | None = None) -> int:
    now = time.time() if now is None else now
    with _login_attempt_connection() as conn:
        row = conn.execute(
            "SELECT failed_attempts, window_started, blocked_until "
            "FROM rmp_login_attempts WHERE client_ip = ?",
            (client_ip,),
        ).fetchone()
        if row is None:
            return 0
        if row["blocked_until"] > now:
            return max(1, int(row["blocked_until"] - now + 0.999))
        if now - row["window_started"] >= LOGIN_WINDOW_SECONDS:
            conn.execute("DELETE FROM rmp_login_attempts WHERE client_ip = ?", (client_ip,))
        return 0


def record_failed_login(client_ip: str, now: float | None = None) -> int:
    now = time.time() if now is None else now
    with _login_attempt_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT failed_attempts, window_started, blocked_until "
            "FROM rmp_login_attempts WHERE client_ip = ?",
            (client_ip,),
        ).fetchone()
        if row is None or now - row["window_started"] >= LOGIN_WINDOW_SECONDS:
            attempts = 1
            window_started = now
        else:
            attempts = int(row["failed_attempts"]) + 1
            window_started = float(row["window_started"])
        blocked_until = now + LOGIN_LOCKOUT_SECONDS if attempts >= LOGIN_MAX_ATTEMPTS else 0
        conn.execute(
            "INSERT INTO rmp_login_attempts "
            "(client_ip, failed_attempts, window_started, blocked_until) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(client_ip) DO UPDATE SET "
            "failed_attempts=excluded.failed_attempts, "
            "window_started=excluded.window_started, blocked_until=excluded.blocked_until",
            (client_ip, attempts, window_started, blocked_until),
        )
        return LOGIN_LOCKOUT_SECONDS if blocked_until else 0


def clear_login_failures(client_ip: str) -> None:
    with _login_attempt_connection() as conn:
        conn.execute("DELETE FROM rmp_login_attempts WHERE client_ip = ?", (client_ip,))


def password_matches(candidate: str) -> bool:
    # Compare against an environment-provided bootstrap password without storing it in source.
    return bool(ADMIN_PASSWORD) and hmac.compare_digest(candidate, ADMIN_PASSWORD)


def page(body: str, title: str = "RADIUS MANAGER PRO") -> HTMLResponse:
    admin_titles = {"لوحة التحكم", "إدارة الباقات", "إدارة المشتركين", "تعديل المشترك", "إدارة أجهزة MikroTik", "إعداد الراوتر", "تحديث النظام", "جاري تحديث النظام", "الجلسات والاستهلاك", "الجلسات الحية", "اختبار اتصال MikroTik"}
    if title in admin_titles:
        links = [
            ("/", "لوحة التحكم", "⌂"),
            ("/subscribers", "إدارة المشتركين", "♙"),
            ("/plans", "الباقات والسرعات", "◈"),
            ("/nas", "أجهزة MikroTik", "▣"),
            ("/routers", "ربط الراوترات", "⌁"),
            ("/settings/router-setup", "وضع إعداد الراوتر", "⚙"),
            ("/sessions/live", "الجلسات الحية", "◉"),
            ("/sessions", "الجلسات والاستهلاك", "◷"),
        ]
        active = {
            "لوحة التحكم": "لوحة التحكم",
            "إدارة المشتركين": "إدارة المشتركين",
            "تعديل المشترك": "إدارة المشتركين",
            "إدارة الباقات": "الباقات والسرعات",
            "إدارة أجهزة MikroTik": "أجهزة MikroTik",
            "اختبار اتصال MikroTik": "ربط الراوترات",
            "إعداد الراوتر": "وضع إعداد الراوتر",
            "الجلسات الحية": "الجلسات الحية",
            "الجلسات والاستهلاك": "الجلسات والاستهلاك",
        }.get(title, "")
        nav = "".join(
            f'<a class="nav-link{" active" if label == active else ""}" href="{href}"><span class="nav-icon" aria-hidden="true">{symbol}</span><span>{label}</span></a>'
            for href, label, symbol in links
        )
        shell_start = f"""<button class="drawer-toggle" type="button" aria-label="فتح القائمة" aria-expanded="false" onclick="toggleDrawer()">☰</button>
<div class="drawer-backdrop" id="drawerBackdrop" onclick="closeDrawer()"></div>
<aside class="sidebar" id="sidebar"><div class="sidebar-brand"><span class="brand-mark">R</span><div><strong>RADIUS</strong><small>MANAGER PRO</small></div><button class="drawer-close" type="button" aria-label="إغلاق القائمة" onclick="closeDrawer()">×</button></div>
<div class="sidebar-caption">القائمة الرئيسية</div><nav class="sidebar-nav">{nav}</nav>
<div class="sidebar-bottom"><span class="online-dot"></span><span>لوحة الإدارة</span><form method="post" action="/logout"><button class="sidebar-logout" type="submit">تسجيل الخروج</button></form></div></aside>
<div class="main-content">{body}</div>
<script>
function toggleDrawer(){{const s=document.getElementById('sidebar');const b=document.getElementById('drawerBackdrop');const open=!s.classList.contains('open');s.classList.toggle('open',open);b.classList.toggle('show',open);document.querySelector('.drawer-toggle').setAttribute('aria-expanded',String(open));}}
function closeDrawer(){{document.getElementById('sidebar').classList.remove('open');document.getElementById('drawerBackdrop').classList.remove('show');document.querySelector('.drawer-toggle').setAttribute('aria-expanded','false');}}
document.addEventListener('keydown',e=>{{if(e.key==='Escape')closeDrawer();}});
</script>"""
    else:
        shell_start = body
    safe_title = escape(str(title))
    return HTMLResponse(f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_title}</title><link rel="stylesheet" href="/static/style.css"></head>
<body><main class="wrap{" app-shell" if title in admin_titles else ""}">{shell_start}</main></body></html>""")


@app.get("/health")
def health():
    return {"status": "ok", "service": "radius-manager-pro"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("user"):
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
    client_ip = request.client.host if request.client else "unknown"
    lockout_remaining = login_lockout_remaining(client_ip)
    if lockout_remaining:
        response = page(
            '<section class="panel narrow"><h1>محاولات دخول كثيرة</h1>'
            '<p>تم إيقاف محاولات تسجيل الدخول مؤقتاً. حاول لاحقاً.</p></section>',
            "تسجيل الدخول",
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(lockout_remaining)
        return response

    user = None
    if hmac.compare_digest(username, ADMIN_USER) and password_matches(password):
        user = {"id": 0, "username": ADMIN_USER, "role": "admin"}
    else:
        try:
            user = radius_store.authenticate_admin_user(username, password)
        except Exception:
            logger.exception("Operator login database lookup failed")
    if user:
        clear_login_failures(client_ip)
        request.session.clear()
        request.session["user"] = user["username"]
        request.session["user_id"] = user["id"]
        request.session["role"] = user["role"]
        return RedirectResponse("/", status_code=303)
    lockout_seconds = record_failed_login(client_ip)
    if lockout_seconds:
        response = page(
            '<section class="panel narrow"><h1>محاولات دخول كثيرة</h1>'
            '<p>تم إيقاف محاولات تسجيل الدخول مؤقتاً. حاول بعد 15 دقيقة.</p></section>',
            "تسجيل الدخول",
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(lockout_seconds)
        return response
    return page('<section class="panel narrow"><h1>تعذر تسجيل الدخول</h1><p>اسم المستخدم أو كلمة المرور غير صحيحة أو أن الحساب موقوف.</p><a href="/login">المحاولة مجدداً</a></section>', "فشل الدخول")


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


def _restart_freeradius() -> bool:
    try:
        subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/rmp-privileged-action", "restart-freeradius"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Could not restart FreeRADIUS: %s", type(exc).__name__)
        return False


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    if not require_staff(request):
        return RedirectResponse("/login", status_code=303)
    original_design = BASE_DIR / "app" / "static" / "dashboard.html.bz2"
    if original_design.is_file():
        try:
            html = bz2.decompress(original_design.read_bytes()).decode("utf-8")
            integration = '<script src="/static/dashboard-integration.js"></script>'
            html = html.replace("</body>", integration + "\n</body>")
            return HTMLResponse(html)
        except Exception:
            logger.exception("Could not load the original dashboard design")
            raise HTTPException(status_code=500, detail="تعذر تحميل واجهة النظام الأصلية")
    freeradius = service_state("freeradius")
    mariadb = service_state("mariadb")
    return page(f"""<header><div><div class="brand">RADIUS MANAGER PRO</div><p>لوحة إدارة الشبكة والاشتراكات</p></div>
<form method="post" action="/logout"><button class="secondary">تسجيل الخروج</button></form></header>
<section class="welcome"><h1>مرحباً بك في لوحة التحكم</h1><p>يمكنك إدارة المشتركين والباقات وأجهزة MikroTik من الأقسام أدناه.</p></section>
<section class="grid"><article class="card"><span>خدمة FreeRADIUS</span><strong>{freeradius}</strong></article>
<article class="card"><span>قاعدة بيانات MariaDB</span><strong>{mariadb}</strong></article>
<article class="card"><span>حالة لوحة التحكم</span><strong class="ok">تعمل</strong></article></section>
<section class="panel"><h2>إدارة النظام</h2><p><a href="/subscribers">إدارة المشتركين</a>　|　<a href="/plans">إدارة الباقات</a>　|　<a href="/nas">أجهزة MikroTik (NAS)</a></p><p>دعم HotSpot وPPPoE عبر FreeRADIUS.</p></section>
<section class="panel"><h2>تحديث النظام</h2><form method="post" action="/admin/update"><button type="submit">تحديث النظام</button></form></section>""", "لوحة التحكم")

@app.get("/static/style.css")
def stylesheet():
    css = (BASE_DIR / "app" / "static" / "style.css").read_text(encoding="utf-8")
    from fastapi.responses import Response
    return Response(css, media_type="text/css")


@app.get("/static/dashboard-integration.js")
def dashboard_integration_script():
    script_path = BASE_DIR / "app" / "static" / "dashboard-integration.js"
    if not script_path.is_file():
        raise HTTPException(status_code=404, detail="dashboard integration script not installed")
    from fastapi.responses import Response
    return Response(script_path.read_text(encoding="utf-8"), media_type="application/javascript; charset=utf-8")


# MariaDB-backed management for subscriber accounts and speed plans.
from datetime import datetime
from html import escape
from app import radius_store


def require_roles(request: Request, allowed_roles):
    return bool(request.session.get("user")) and request.session.get("role") in set(allowed_roles)


def require_staff(request: Request):
    return require_roles(request, {"admin", "sales", "support", "accountant"})


def require_admin(request: Request):
    return require_roles(request, {"admin"})


def _expiry_allowed_for_edit(new_expiry: datetime, current_expiry, date_only: bool = False) -> bool:
    now = datetime.now(new_expiry.tzinfo) if getattr(new_expiry, "tzinfo", None) is not None else datetime.now()
    if new_expiry > now:
        return True
    if current_expiry is None or not hasattr(current_expiry, "strftime"):
        return False
    if date_only:
        return new_expiry.date() == current_expiry.date()
    return new_expiry.strftime("%Y-%m-%dT%H:%M") == current_expiry.strftime("%Y-%m-%dT%H:%M")


@app.get("/plans", response_class=HTMLResponse)
def plans_page(request: Request):
    if not require_roles(request, ["admin","sales","support","accountant"]):
        return RedirectResponse("/login", status_code=303)
    try:
        plans = radius_store.list_plans()
        rows = "".join(
            f"<tr><td>{p['id']}</td><td>{escape(p['name'])}</td><td>{escape(p['rate_limit'])}</td><td>{p['validity_days']} يوم</td></tr>"
            for p in plans
        ) or "<tr><td colspan='4'>لا توجد باقات بعد</td></tr>"
        body = f"""<section class="panel"><a href="/">الرئيسية</a><h1>إدارة الباقات</h1>
<form method="post" action="/plans"><label>اسم الباقة</label><input name="name" maxlength="80" required>
<label>السرعة (مثال: 5M/2M)</label><input name="rate_limit" placeholder="5M/2M" required>
<label>مدة الاشتراك بالأيام</label><input name="validity_days" type="number" min="1" max="3650" required>
<button>إضافة الباقة</button></form>
<table><tr><th>#</th><th>الباقة</th><th>السرعة</th><th>المدة</th></tr>{rows}</table></section>"""
        return page(body, "إدارة الباقات")
    except Exception:
        return page('<section class="panel"><h1>تعذر الاتصال بقاعدة RADIUS</h1><p>تحقق من إعدادات قاعدة البيانات في ملف البيئة.</p><a href="/">عودة</a></section>')


@app.post("/plans")
def create_plan(request: Request, name: str = Form(...), rate_limit: str = Form(...), validity_days: int = Form(...)):
    if not require_admin(request):
        return RedirectResponse("/login", status_code=303)
    if not name.strip() or not rate_limit.strip() or not 1 <= validity_days <= 3650:
        return page('<section class="panel">بيانات الباقة غير صحيحة. <a href="/plans">عودة</a></section>')
    try:
        radius_store.save_plan(name.strip(), rate_limit.strip(), validity_days)
    except Exception:
        return page('<section class="panel">تعذرت إضافة الباقة. تحقق من عدم تكرار الاسم وإعداد قاعدة البيانات. <a href="/plans">عودة</a></section>')
    return RedirectResponse("/plans", status_code=303)


@app.get("/subscribers", response_class=HTMLResponse)
def subscribers_page(request: Request):
    if not require_roles(request, ["admin","sales","support","accountant"]):
        return RedirectResponse("/login", status_code=303)
    try:
        plans = radius_store.list_plans()
        subscribers = radius_store.list_subscribers()
        options = "".join(f"<option value='{p['id']}'>{escape(p['name'])} — {escape(p['rate_limit'])}</option>" for p in plans)
        rows = "".join(
            f"<tr><td>{s['id']}</td><td>{escape(s['username'])}</td><td>{escape(s['full_name'])}</td><td>{escape(s['plan_name'] or '-')}</td><td>{'PPPoE' if s.get('service_type') == 'pppoe' else 'HotSpot'}</td><td>{s['expires_at']}</td><td>{'فعال' if s['enabled'] else 'موقوف'}</td><td><a href='/subscribers/{s['id']}/edit'>تعديل</a> <form method='post' action='/subscribers/{s['id']}/renew' style='display:inline'><button type='submit'>تجديد</button></form> <form method='post' action='/subscribers/{s['id']}/toggle' style='display:inline'><button class='secondary' type='submit'>{'إيقاف' if s['enabled'] else 'تفعيل'}</button></form> <form method='post' action='/subscribers/{s['id']}/delete' style='display:inline' onsubmit='return confirm(&quot;هل تريد حذف المشترك نهائياً؟&quot;);'><button class='secondary' type='submit'>حذف</button></form></td></tr>"
        ) or "<tr><td colspan='8'>لا يوجد مشتركون</td></tr>"
        body = f"""<section class="panel"><a href="/">الرئيسية</a><h1>إدارة المشتركين</h1>
<form method="post" action="/subscribers"><label>اسم المستخدم</label><input name="username" maxlength="64" required>
<label>كلمة المرور</label><input name="password" type="password" minlength="8" required>
<label>الاسم</label><input name="full_name" maxlength="120" required>
<label>نوع الخدمة</label><select name="service_type" required><option value="pppoe">PPPoE</option><option value="hotspot">HotSpot</option></select>
<label>الباقة</label><select name="plan_id" required>{options}</select>
<label>تاريخ انتهاء الاشتراك</label><input name="expires_at" type="datetime-local" required>
<button {'disabled' if not plans else ''}>إضافة مشترك</button></form>
<table><tr><th>#</th><th>المستخدم</th><th>الاسم</th><th>الباقة</th><th>الخدمة</th><th>الانتهاء</th><th>الحالة</th><th>إجراءات</th></tr>{rows}</table></section>"""
        return page(body, "إدارة المشتركين")
    except Exception:
        logger.exception("Failed to load RADIUS subscribers page")
        return page('<section class="panel"><h1>تعذر الاتصال بقاعدة RADIUS</h1><p>تم تسجيل تفاصيل الخطأ في سجل الخدمة لمراجعته.</p><a href="/">عودة</a></section>')


@app.post("/subscribers")
def create_subscriber(request: Request, username: str = Form(...), password: str = Form(...), full_name: str = Form(...), plan_id: int = Form(...), expires_at: str = Form(...), service_type: str = Form("pppoe")):
    if not require_roles(request, ["admin","sales"]):
        return RedirectResponse("/login", status_code=303)
    try:
        expiry = datetime.fromisoformat(expires_at)
        if not username.strip() or len(password) < 8 or not full_name.strip() or expiry <= datetime.now():
            raise ValueError("invalid subscriber")
        radius_store.save_subscriber(username.strip(), password, full_name.strip(), plan_id, expiry, service_type)
    except Exception:
        return page('<section class="panel"><h1>تعذرت إضافة المشترك</h1><p>تحقق من البيانات، وتأكد من عدم تكرار اسم المستخدم وأن قاعدة البيانات جاهزة.</p><a href="/subscribers">عودة</a></section>')
    return RedirectResponse("/subscribers", status_code=303)



@app.get("/subscribers/{subscriber_id}/edit", response_class=HTMLResponse)
def edit_subscriber_page(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","sales","support","accountant"]):
        return RedirectResponse("/login", status_code=303)
    try:
        subscriber = next((item for item in radius_store.list_subscribers() if item["id"] == subscriber_id), None)
        if subscriber is None:
            return page('<section class="panel"><h1>المشترك غير موجود</h1><a href="/subscribers">عودة</a></section>', "تعديل المشترك")
        plans = radius_store.list_plans()
        options = "".join(
            f'<option value="{p["id"]}" {"selected" if p["id"] == subscriber["plan_id"] else ""}>{escape(p["name"])} — {escape(p["rate_limit"])}</option>'
            for p in plans
        )
        expiry = subscriber["expires_at"].strftime("%Y-%m-%dT%H:%M") if hasattr(subscriber["expires_at"], "strftime") else str(subscriber["expires_at"]).replace(" ", "T")[:16]
        body = f"""<section class="panel"><a href="/subscribers">العودة إلى المشتركين</a><h1>تعديل المشترك: {escape(subscriber["username"])}</h1>
<form method="post" action="/subscribers/{subscriber_id}/edit">
<label>اسم المستخدم</label><input value="{escape(subscriber["username"])}" disabled>
<label>الاسم الكامل</label><input name="full_name" maxlength="120" value="{escape(subscriber["full_name"])}" required>
<label>كلمة مرور جديدة (اتركها فارغة دون تغيير)</label><input name="password" type="password" minlength="8" autocomplete="new-password">
<label>نوع الخدمة</label><select name="service_type" required><option value="pppoe" {"selected" if subscriber.get("service_type") == "pppoe" else ""}>PPPoE</option><option value="hotspot" {"selected" if subscriber.get("service_type") == "hotspot" else ""}>HotSpot</option></select>
<label>الباقة</label><select name="plan_id" required>{options}</select>
<label>تاريخ انتهاء الاشتراك</label><input name="expires_at" type="datetime-local" value="{escape(expiry)}" required>
<button type="submit">حفظ التعديلات</button></form></section>"""
        return page(body, "تعديل المشترك")
    except Exception:
        return page('<section class="panel"><h1>تعذر تحميل بيانات المشترك</h1><a href="/subscribers">عودة</a></section>', "تعديل المشترك")


@app.post("/subscribers/{subscriber_id}/edit")
def edit_subscriber(request: Request, subscriber_id: int, full_name: str = Form(...), password: str = Form(""), plan_id: int = Form(...), expires_at: str = Form(...), service_type: str = Form("pppoe")):
    if not require_roles(request, ["admin","sales"]):
        return RedirectResponse("/login", status_code=303)
    try:
        current = next((item for item in radius_store.list_subscribers() if item["id"] == subscriber_id), None)
        if current is None:
            raise ValueError("subscriber not found")
        expiry = datetime.fromisoformat(expires_at)
        if (
            not full_name.strip()
            or len(full_name.strip()) > 120
            or (password and len(password) < 8)
            or not _expiry_allowed_for_edit(expiry, current.get("expires_at"))
        ):
            raise ValueError("invalid subscriber details")
        radius_store.update_subscriber(subscriber_id, full_name.strip(), plan_id, expiry, password or None, service_type)
    except Exception:
        return page('<section class="panel"><h1>تعذر حفظ التعديلات</h1><p>تحقق من الاسم وكلمة المرور والباقة وتاريخ الانتهاء.</p><a href="/subscribers">عودة</a></section>', "تعديل المشترك")
    return RedirectResponse("/subscribers", status_code=303)


@app.post("/subscribers/{subscriber_id}/toggle")
def toggle_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        current = next((item for item in radius_store.list_subscribers() if item["id"] == subscriber_id), None)
        if current is None:
            raise ValueError("subscriber not found")
        radius_store.set_subscriber_enabled(subscriber_id, not bool(current["enabled"]))
    except Exception:
        return page('<section class="panel"><h1>تعذر تغيير حالة المشترك</h1><a href="/subscribers">عودة</a></section>', "إدارة المشتركين")
    return RedirectResponse("/subscribers", status_code=303)


@app.post("/subscribers/{subscriber_id}/renew")
def renew_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","sales"]):
        return RedirectResponse("/login", status_code=303)
    try:
        # Do not reopen authentication or reset accounting while an old session
        # may still be active on an unreachable router.
        disconnect_subscriber_session(subscriber_id)
        radius_store.renew_subscriber_with_invoice(subscriber_id)
    except Exception:
        logger.exception("Subscriber renewal or session reset failed")
        return page('<section class="panel"><h1>تعذر إكمال تجديد الاشتراك</h1><p>لم يتم تأكيد فصل الجلسة القديمة أو إعادة ضبط الاستهلاك. تحقق من اتصال الراوتر ثم أعد المحاولة.</p><a href="/subscribers">عودة</a></section>', "إدارة المشتركين")
    return RedirectResponse("/subscribers", status_code=303)


@app.post("/subscribers/{subscriber_id}/delete")
def remove_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    try:
        radius_store.delete_subscriber(subscriber_id)
    except Exception:
        return page('<section class="panel">تعذر حذف المشترك. <a href="/subscribers">عودة</a></section>')
    return RedirectResponse("/subscribers", status_code=303)



@app.get("/nas", response_class=HTMLResponse)
def nas_page(request: Request):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        devices = radius_store.list_nas()
        rows = "".join(
            f"<tr><td>{d['id']}</td><td>{escape(d['nasname'])}</td><td>{escape(d['shortname'] or '')}</td><td>{escape(d['type'] or 'other')}</td><td>{escape(d['description'] or '')}</td><td><form method='post' action='/nas/{d['id']}/delete' onsubmit=\"return confirm('حذف هذا الجهاز من قائمة RADIUS؟');\"><button class='secondary' type='submit'>حذف</button></form></td></tr>"
            for d in devices
        ) or "<tr><td colspan='6'>لا توجد أجهزة مضافة بعد</td></tr>"
        body = f"""<section class="panel"><a href="/">الرئيسية</a><h1>إدارة أجهزة MikroTik (NAS)</h1>
<p>أضف عنوان الراوتر والمفتاح المشترك نفسه الذي ستضعه في إعدادات RADIUS على MikroTik.</p>
<form method="post" action="/nas">
<label>عنوان الراوتر IP أو اسم المضيف</label><input name="nasname" maxlength="128" placeholder="203.0.113.10" required>
<label>اسم الجهاز</label><input name="shortname" maxlength="32" placeholder="MikroTik-Branch-01" required>
<label>RADIUS Shared Secret</label><input name="secret" type="password" minlength="8" maxlength="60" autocomplete="new-password" required>
<label>نوع الجهاز</label><select name="nas_type"><option value="other">MikroTik</option></select>
<label>الوصف (اختياري)</label><input name="description" maxlength="200" placeholder="الفرع الرئيسي">
<button type="submit">إضافة الجهاز</button></form>
<h2>الأجهزة المسجلة</h2><table><tr><th>#</th><th>العنوان</th><th>الاسم</th><th>النوع</th><th>الوصف</th><th>إجراء</th></tr>{rows}</table></section>"""
        return page(body, "إدارة أجهزة MikroTik")
    except Exception:
        return page('<section class="panel"><h1>تعذر تحميل أجهزة NAS</h1><p>تحقق من اتصال قاعدة بيانات RADIUS ووجود جدول nas القياسي.</p><a href="/">عودة</a></section>', "أجهزة MikroTik")


@app.post("/nas")
def create_nas(request: Request, nasname: str = Form(...), shortname: str = Form(...), secret: str = Form(...), description: str = Form(""), nas_type: str = Form("other")):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    import ipaddress
    import re
    address = nasname.strip()
    if not address or len(address) > 128 or len(shortname.strip()) > 32 or len(secret) < 8 or len(secret) > 60:
        return page('<section class="panel"><h1>بيانات غير صحيحة</h1><p>تحقق من العنوان والاسم، واجعل المفتاح المشترك 8 أحرف على الأقل.</p><a href="/nas">عودة</a></section>')
    try:
        try:
            ipaddress.ip_address(address)
        except ValueError:
            if not re.fullmatch(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", address):
                raise ValueError("invalid NAS address")
        if nas_type != "other":
            raise ValueError("invalid NAS type")
        radius_store.save_nas(address, shortname.strip(), secret, description.strip()[:200], nas_type)
    except Exception:
        return page('<section class="panel"><h1>تعذرت إضافة الجهاز</h1><p>قد يكون العنوان مسجلاً مسبقاً أو توجد مشكلة في قاعدة البيانات.</p><a href="/nas">عودة</a></section>')
    if not _restart_freeradius():
        return page('<section class="panel"><h1>تم حفظ الجهاز لكن تعذرت إعادة تشغيل FreeRADIUS</h1><p>تحقق من إعداد الخدمة ثم أعد تشغيلها.</p><a href="/nas">العودة</a></section>')
    return RedirectResponse("/nas", status_code=303)


@app.post("/nas/{nas_id}/delete")
def remove_nas(request: Request, nas_id: int):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    try:
        radius_store.delete_nas(nas_id)
    except Exception:
        return page('<section class="panel">تعذر حذف الجهاز. <a href="/nas">عودة</a></section>')
    if not _restart_freeradius():
        return page('<section class="panel"><h1>تم حذف الجهاز لكن تعذرت إعادة تشغيل FreeRADIUS</h1><p>تحقق من إعداد الخدمة ثم أعد تشغيلها.</p><a href="/nas">العودة</a></section>')
    return RedirectResponse("/nas", status_code=303)



@app.get("/sessions", response_class=HTMLResponse)
def sessions_page(request: Request):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        sessions = radius_store.list_sessions(200)
        active_count = sum(1 for item in sessions if item.get("acctstoptime") is None)
        def display_time(value):
            return escape(value.strftime("%Y-%m-%d %H:%M:%S")) if value else "—"
        def display_bytes(value):
            size = float(int(value or 0))
            for unit in ("B", "KB", "MB", "GB", "TB"):
                if size < 1024 or unit == "TB":
                    return f"{size:.1f} {unit}"
                size /= 1024
            return "0 B"
        def display_usage_percent(item):
            if item.get("data_limit_bytes") is None:
                return "غير محدود"
            return f"{float(item.get('usage_percent') or 0):.1f}%"
        usage = radius_store.list_subscriber_usage()
        usage_rows = "".join(
            "<tr>"
            f"<td>{escape(str(item.get('username') or ''))}</td>"
            f"<td>{escape(str(item.get('data_limit') or 'غير محدود'))}</td>"
            f"<td>{display_bytes(item.get('used_bytes'))}</td>"
            f"<td>{display_bytes(item.get('data_limit_bytes') - item.get('used_bytes')) if item.get('data_limit_bytes') is not None else '—'}</td>"
            f"<td>{display_usage_percent(item)}</td>"
            f"<td>{'تجاوز الحد' if item.get('over_limit') else ('موقوف' if not item.get('enabled') else 'ضمن الحد')}</td>"
            "</tr>"
            for item in usage
        ) or "<tr><td colspan='6'>لا توجد بيانات استهلاك للمشتركين.</td></tr>"
        rows = "".join(
            "<tr>"
            f"<td>{escape(str(item.get('username') or ''))}</td>"
            f"<td>{escape(str(item.get('nasipaddress') or '—'))}</td>"
            f"<td>{escape(str(item.get('framedipaddress') or '—'))}</td>"
            f"<td>{display_time(item.get('acctstarttime'))}</td>"
            f"<td>{'نشطة' if item.get('acctstoptime') is None else 'منتهية'}</td>"
            f"<td>{display_bytes(item.get('acctinputoctets'))}</td>"
            f"<td>{display_bytes(item.get('acctoutputoctets'))}</td></tr>"
            for item in sessions
        ) or "<tr><td colspan='7'>لا توجد سجلات جلسات حتى الآن</td></tr>"
        body = f"""<section class="panel"><h1>الجلسات والاستهلاك</h1>
<p>سجلات المحاسبة التي يستقبلها FreeRADIUS من أجهزة MikroTik. آخر 200 جلسة.</p>
<div class="grid"><article class="card"><span>الجلسات النشطة ضمن السجلات المعروضة</span><strong>{active_count}</strong></article>
<article class="card"><span>إجمالي السجلات المعروضة</span><strong>{len(sessions)}</strong></article></div>
<h2>استهلاك المشتركين وحدود الباقات</h2>
<p>يُحسب مجموع التحميل والرفع من سجلات المحاسبة منذ بداية فترة الاستخدام الحالية.</p>
<table><tr><th>المشترك</th><th>حد الباقة</th><th>المستخدم</th><th>المتبقي</th><th>النسبة</th><th>الحالة</th></tr>{usage_rows}</table>
<h2>سجلات الجلسات</h2>
<table><tr><th>المستخدم</th><th>جهاز NAS</th><th>IP المشترك</th><th>بداية الجلسة</th><th>الحالة</th><th>التحميل</th><th>الرفع</th></tr>{rows}</table>
<p>تعتمد دقة الحالة والاستهلاك على وصول رسائل Accounting من الراوتر إلى FreeRADIUS.</p></section>"""
        return page(body, "الجلسات والاستهلاك")
    except Exception:
        return page('<section class="panel"><h1>تعذر تحميل سجلات الجلسات</h1><p>تحقق من وجود جدول radacct وتفعيل Accounting على أجهزة MikroTik.</p><a href="/">العودة إلى الرئيسية</a></section>', "الجلسات والاستهلاك")


@app.post("/admin/update")
def update_system(request: Request):
    if not require_roles(request, ["admin"]):
        return JSONResponse({"status": "unauthorized"}, status_code=401)
    updater = BASE_DIR / "scripts" / "update.sh"
    if not updater.is_file():
        return JSONResponse(
            {"status": "failed", "message": "ملف التحديث غير موجود على الخادم."},
            status_code=503,
        )
    try:
        result = subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/rmp-privileged-action", "update"],
            capture_output=True, text=True, timeout=10, check=False
        )
        if result.returncode != 0:
            logger.error(
                "Could not start update service: %s",
                (result.stderr or result.stdout or "unknown error")[-1200:],
            )
            return JSONResponse(
                {"status": "failed", "message": "تعذر بدء مهمة التحديث على الخادم."},
                status_code=503,
            )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("Could not start update service")
        return JSONResponse(
            {"status": "failed", "message": "تعذر تشغيل مهمة التحديث."},
            status_code=503,
        )
    return JSONResponse({"status": "running"}, status_code=202)


@app.get("/admin/update/available")
def available_system_update(request: Request):
    if not require_roles(request, ["admin"]):
        return JSONResponse({"available": False}, status_code=401)
    release_version = "2.6.0"
    installed_version_file = Path(__file__).resolve().parent.parent / ".installed-version"
    try:
        installed_version = installed_version_file.read_text(encoding="utf-8").strip()
    except OSError:
        installed_version = ""
    if installed_version == release_version:
        return {"available": False, "version": release_version}
    return {
        "available": True,
        "version": release_version,
        "title": "تحسينات التحديث وإدارة النظام",
        "features": [
            "عرض إشعار التحديث الجديد في الصفحة الرئيسية فقط.",
            "عرض تفاصيل المميزات والإصلاحات قبل بدء التحديث."
        ],
        "fixes": [
            "تحسين عرض حالة التحديث ومنع إظهار سجل التنفيذ داخل لوحة التحكم."
        ],
        "improvements": [
            "تحسين وضوح تجربة التحديث ومتابعة تقدمه."
        ]
    }


@app.get("/admin/update/status")
def update_system_status(request: Request):
    if not require_roles(request, ["admin"]):
        return JSONResponse({"status": "unauthorized"}, status_code=401)
    log_path = Path("/var/log/radius-manager-pro-update.log")
    try:
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        log_lines = log_text.splitlines()
        # Determine the most recent terminal marker across the complete log.
        # Older updater versions may have written a completion marker without
        # the matching start marker, so a standalone completion is still valid.
        start_indices = [
            i for i, line in enumerate(log_lines)
            if "===== Update started:" in line
        ]
        complete_indices = [
            i for i, line in enumerate(log_lines)
            if "===== Update completed:" in line
        ]
        failure_indices = [
            i for i, line in enumerate(log_lines)
            if (
                "===== Update failed:" in line
                or "ERROR:" in line
                or "Traceback (most recent call last):" in line
            )
        ]
        latest_start = max(start_indices, default=-1)
        latest_complete = max(complete_indices, default=-1)
        latest_failure = max(failure_indices, default=-1)
        active_state_result = subprocess.run(
            ["systemctl", "show", "--property=ActiveState", "--value",
             "radius-manager-pro-update.service"],
            capture_output=True, text=True, timeout=3, check=False
        )
        active_state = active_state_result.stdout.strip()
        active = active_state in {"active", "activating", "reloading", "deactivating"}
        if active:
            status = "running"
        elif latest_complete >= 0 and latest_complete > latest_failure and latest_complete > latest_start:
            status = "success"
        elif latest_start >= 0 and latest_start > max(latest_complete, latest_failure):
            status = "failed"
        elif latest_complete >= 0 and latest_complete > latest_failure:
            status = "success"
        elif latest_failure >= 0:
            status = "failed"
        else:
            status = "unknown"
        progress_path = Path("/run/radius-manager-pro-update.progress")
        progress = {"percent": 0, "stage": "بانتظار بدء التحديث"}
        if progress_path.is_file():
            try:
                parts = progress_path.read_text(encoding="utf-8").strip().split("|", 2)
                if len(parts) == 3:
                    progress = {"percent": max(0, min(100, int(parts[0]))), "stage": parts[1]}
            except (OSError, ValueError):
                pass
        if status == "success":
            progress = {"percent": 100, "stage": "اكتمل التحديث بنجاح"}
        elif status == "failed":
            progress["stage"] = "فشل التحديث"
        return {"status": status, "percent": progress["percent"], "stage": progress["stage"]}
    except (OSError, subprocess.SubprocessError):
        logger.exception("Could not read update status")
        return JSONResponse({"status": "unknown", "percent": 0, "stage": "تعذر قراءة حالة التحديث."}, status_code=200)


# Read-only data feed for the original RADIUS MANAGER PRO dashboard.
@app.get("/api/dashboard-data")
def dashboard_data(request: Request):
    if not require_roles(request, ["admin","sales","support","accountant"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        plans = radius_store.list_plans()
        subscribers = radius_store.list_subscribers()
        usage_rows = radius_store.list_subscriber_usage()
        usage_by_id = {int(item['id']): item for item in usage_rows}
        routers = radius_store.list_managed_routers()
        current_role = request.session.get("role")
        sessions = radius_store.list_sessions(500) if current_role in ("admin", "support") else []
        invoices = radius_store.list_invoices(500) if current_role in ("admin", "sales", "accountant") else []
        admin_users = radius_store.list_admin_users() if current_role == "admin" else []
        dashboard_settings = radius_store.get_dashboard_settings()

        def iso(value):
            if value is None:
                return None
            if hasattr(value, "isoformat"):
                try:
                    return value.isoformat(sep=" ")
                except TypeError:
                    return value.isoformat()
            return str(value)

        active_usernames = {
            str(item.get("username") or "")
            for item in sessions
            if item.get("acctstoptime") is None
        }
        now = datetime.now()
        plan_rows = []
        for p in plans:
            rate_parts = str(p.get("rate_limit") or "0/0").split("/", 1)
            plan_rows.append({
                "id": int(p["id"]), "name": p["name"], "rate_limit": p["rate_limit"],
                "validity_days": int(p["validity_days"]),
                "duration": int(p["validity_days"]),
                "price": float(p.get("price") or 0),
                "data_limit": p.get("data_limit") or "غير محدود",
                "dataLimit": p.get("data_limit") or "غير محدود",
                "devices": int(p.get("devices") or 1),
                "download": rate_parts[0],
                "upload": rate_parts[1] if len(rate_parts) > 1 else rate_parts[0],
            })
        subscriber_rows = []
        for s in subscribers:
            expiry = s.get("expires_at")
            enabled = bool(s.get("enabled"))
            expiry_now = (
                datetime.now(expiry.tzinfo)
                if expiry is not None and getattr(expiry, "tzinfo", None) is not None
                else now
            )
            expired = bool(expiry and expiry < expiry_now)
            username = str(s.get("username") or "")
            service_type = s.get("service_type") or "pppoe"
            subscriber_rows.append({
                "id": int(s["id"]), "username": username, "full_name": s["full_name"],
                "fullName": s["full_name"],
                "plan_id": int(s["plan_id"]) if s.get("plan_id") is not None else None,
                "packageId": int(s["plan_id"]) if s.get("plan_id") is not None else None,
                "plan_name": s.get("plan_name") or "غير محدد",
                "expires_at": iso(expiry), "endDate": iso(expiry).split(" ")[0] if expiry else None,
                "startDate": iso(s.get("created_at")).split(" ")[0] if s.get("created_at") else "",
                "enabled": enabled,
                "status": "disabled" if not enabled else ("expired" if expired else "active"),
                "online": username in active_usernames,
                "service_type": service_type,
                "type": "PPPoE" if service_type == "pppoe" else "Hotspot",
                "phone": s.get("phone") or "",
                "router_id": s.get("router_id"),
                "routerId": s.get("router_id"),
                "ip": s.get("framed_ip") or "",
                "mac": s.get("mac_address") or "",
                "plan_price": float(s.get("plan_price") or 0),
                "rate_limit": s.get("rate_limit") or "",
                "data_limit": s.get("data_limit") or "غير محدود",
                "usage_reset_at": iso(s.get("usage_reset_at")),
                "used_bytes": int(usage_by_id.get(int(s["id"]), {}).get("used_bytes") or 0),
                "data_limit_bytes": usage_by_id.get(int(s["id"]), {}).get("data_limit_bytes"),
                "usage_percent": float(usage_by_id.get(int(s["id"]), {}).get("usage_percent") or 0),
                "remaining_bytes": max(0, int(usage_by_id.get(int(s["id"]), {}).get("data_limit_bytes") or 0) - int(usage_by_id.get(int(s["id"]), {}).get("used_bytes") or 0)) if usage_by_id.get(int(s["id"]), {}).get("data_limit_bytes") is not None else None
            })
        router_rows = [{
            "id": int(r["id"]), "name": r["shortname"], "ip": r["nasname"],
            "configured": bool(r.get("rest_url")),
            "status": "offline",
            "model": "MikroTik",
            "version": "—",
            "api_username": r.get("api_username"),
            "apiUser": r.get("api_username"),
            "cpu": 0, "ram": 0, "uptime": "—"
        } for r in routers]
        session_rows = [{
            "id": int(s["radacctid"]), "username": s["username"],
            "nas_ip": s.get("nasipaddress"), "framed_ip": s.get("framedipaddress"),
            "started": iso(s.get("acctstarttime")), "updated": iso(s.get("acctupdatetime")),
            "stopped": iso(s.get("acctstoptime")), "session_seconds": s.get("acctsessiontime"),
            "input_octets": int(s.get("acctinputoctets") or 0),
            "output_octets": int(s.get("acctoutputoctets") or 0)
        } for s in sessions]
        user_rows = ([{
            "id": 0, "name": "مدير النظام", "username": ADMIN_USER,
            "role": "مدير النظام", "role_key": "admin",
            "status": "active", "enabled": True, "last_login": None
        }] if current_role == "admin" else [])
        role_labels = {
            "admin": "مدير النظام", "sales": "موظف مبيعات",
            "support": "دعم فني", "accountant": "محاسب"
        }
        user_rows.extend([{
            "id": int(u["id"]), "name": u["full_name"], "username": u["username"],
            "role": role_labels.get(u["role"], u["role"]), "role_key": u["role"],
            "status": "active" if u["enabled"] else "disabled",
            "enabled": bool(u["enabled"]), "last_login": iso(u.get("last_login")),
            "lastLogin": iso(u.get("last_login"))
        } for u in admin_users if u["username"] != ADMIN_USER])
        invoice_rows = [{
            "id": int(i["id"]),
            "subscriber_id": int(i["subscriber_id"]),
            "subscriberId": int(i["subscriber_id"]),
            "username": i["username"],
            "full_name": i["full_name"],
            "fullName": i["full_name"],
            "amount": float(i["amount"]),
            "paid": float(i["paid"]),
            "remaining": float(i["amount"]) - float(i["paid"]),
            "date": iso(i["invoice_date"]),
            "method": i["method"],
            "notes": i.get("notes") or ""
        } for i in invoices]
        return {
            "source": "freeradius-mariadb",
            "services": {"freeradius": service_state("freeradius"), "mariadb": service_state("mariadb")},
            "plans": plan_rows, "subscribers": subscriber_rows,
            "routers": router_rows, "accounting_sessions": session_rows,
            "invoices": invoice_rows, "users": user_rows, "settings": dashboard_settings,
            "capabilities": {
                "plans": "live", "subscribers": "live", "routers": "nas_registry",
                "accounting_sessions": "live", "router_live_status": "requires_routeros_api",
                "invoices": "live" if current_role in ("admin", "sales", "accountant") else "restricted",
                "users": "live" if current_role == "admin" else "restricted", "settings": "live"
            }
        }
    except Exception:
        logger.exception("Dashboard data API failed")
        raise HTTPException(status_code=503, detail="RADIUS database unavailable")


@app.get("/api/settings")
def api_get_settings(request: Request):
    if not require_staff(request):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        settings = radius_store.get_dashboard_settings()
        settings.update({
            "radiusServer": settings.get("radiusServer") or os.getenv("RMP_RADIUS_SERVER", ""),
            "authPort": int(os.getenv("RMP_RADIUS_AUTH_PORT", "1812")),
            "acctPort": int(os.getenv("RMP_RADIUS_ACCT_PORT", "1813")),
            "coaPort": int(os.getenv("RMP_RADIUS_COA_PORT", "3799")),
        })
        return settings
    except Exception:
        logger.exception("Dashboard settings read failed")
        raise HTTPException(status_code=503, detail="تعذر قراءة الإعدادات")


@app.put("/api/settings")
async def api_save_settings(request: Request):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        payload = await request.json()
        radius_store.set_dashboard_settings(
            currency=payload.get("currency", "IQD"),
            language=payload.get("language", "ar"),
            api_timeout=payload.get("apiTimeout", 5),
            radius_server=payload.get("radiusServer"),
        )
        return {"ok": True, "settings": radius_store.get_dashboard_settings()}
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Dashboard settings save failed")
        raise HTTPException(status_code=503, detail="تعذر حفظ الإعدادات")


@app.get("/api/users")
def api_list_users(request: Request):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    role_labels = {
        "admin": "مدير النظام", "sales": "موظف مبيعات",
        "support": "دعم فني", "accountant": "محاسب"
    }
    users = [{
        "id": 0, "name": "مدير النظام", "username": ADMIN_USER,
        "role": role_labels["admin"], "role_key": "admin",
        "enabled": True, "last_login": None
    }]
    users.extend([{
        "id": int(u["id"]), "name": u["full_name"], "username": u["username"],
        "role": role_labels.get(u["role"], u["role"]), "role_key": u["role"],
        "enabled": bool(u["enabled"]),
        "last_login": u["last_login"].isoformat(sep=" ") if u.get("last_login") else None
    } for u in radius_store.list_admin_users() if u["username"] != ADMIN_USER])
    return {"users": users}


@app.post("/api/users")
async def api_create_user(request: Request):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        payload = await request.json()
        user_id = radius_store.create_admin_user(
            payload["name"], payload["username"], payload["password"], payload["role"]
        )
        return JSONResponse({"ok": True, "id": user_id}, status_code=201)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid user data")
    except Exception:
        logger.exception("Operator creation API failed")
        raise HTTPException(status_code=409, detail="اسم المستخدم مستخدم مسبقاً أو تعذر حفظ الحساب")


@app.put("/api/users/{user_id}")
async def api_update_user(request: Request, user_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    if user_id == 0:
        raise HTTPException(status_code=409, detail="لا يمكن تعديل حساب المسؤول الأساسي من هنا")
    try:
        payload = await request.json()
        radius_store.update_admin_user(
            user_id, payload["name"], payload["role"],
            payload.get("enabled", True), payload.get("password") or None
        )
        return {"ok": True, "id": user_id}
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid user data")
    except Exception:
        logger.exception("Operator update API failed")
        raise HTTPException(status_code=503, detail="تعذر تحديث حساب المستخدم")


@app.delete("/api/users/{user_id}")
def api_delete_user(request: Request, user_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    if user_id == 0 or user_id == request.session.get("user_id"):
        raise HTTPException(status_code=409, detail="لا يمكن حذف حساب المسؤول الأساسي أو الحساب المستخدم حالياً")
    try:
        return {"ok": True, "deleted": radius_store.delete_admin_user(user_id)}
    except Exception:
        logger.exception("Operator deletion API failed")
        raise HTTPException(status_code=503, detail="تعذر حذف حساب المستخدم")


@app.post("/api/invoices")
async def api_create_invoice(request: Request):
    if not require_roles(request, ["admin","sales","accountant"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        payload = await request.json()
        invoice_id = radius_store.create_invoice(
            subscriber_id=int(payload.get("subscriber_id") or payload.get("subscriberId")),
            amount=payload["amount"],
            paid=payload.get("paid", 0),
            method=str(payload.get("method") or "غير محدد"),
            notes=str(payload.get("notes") or ""),
        )
        return JSONResponse({"ok": True, "id": invoice_id}, status_code=201)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid invoice data")
    except Exception:
        logger.exception("Invoice creation failed")
        raise HTTPException(status_code=503, detail="تعذر حفظ الفاتورة")


@app.post("/api/invoices/{invoice_id}/payments")
async def api_record_invoice_payment(request: Request, invoice_id: int):
    if not require_roles(request, ["admin","accountant"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        remaining = radius_store.record_invoice_payment(invoice_id, payload.get("amount"))
        return {"ok": True, "invoice_id": invoice_id, "remaining": remaining}
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid payment")
    except Exception:
        logger.exception("Invoice payment failed")
        raise HTTPException(status_code=503, detail="تعذر تسجيل الدفعة")


# JSON API consumed by the original PRO dashboard.
@app.post("/api/plans")
async def api_create_plan(request: Request):
    if not require_roles(request, ["admin"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        payload = await request.json()
        plan_id = radius_store.save_plan(
            name=str(payload["name"]).strip(),
            rate_limit=str(payload.get("rate_limit") or f'{payload.get("download", "5M")}/{payload.get("upload", "2M")}').strip(),
            validity_days=payload.get("validity_days", payload.get("duration", 30)),
            price=payload.get("price", 0),
            data_limit=str(payload.get("data_limit") or payload.get("dataLimit") or "غير محدود"),
            devices=payload.get("devices", 1),
        )
        return JSONResponse({"ok": True, "id": plan_id}, status_code=201)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid plan data")
    except Exception:
        logger.exception("Plan creation API failed")
        raise HTTPException(status_code=503, detail="تعذر حفظ الباقة")


@app.put("/api/plans/{plan_id}")
async def api_update_plan(request: Request, plan_id: int):
    if not require_roles(request, ["admin"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        payload = await request.json()
        rate_limit = str(payload.get("rate_limit") or f'{payload.get("download", "5M")}/{payload.get("upload", "2M")}').strip()
        radius_store.update_plan(
            plan_id,
            str(payload["name"]).strip(),
            rate_limit,
            payload.get("validity_days", payload.get("duration", 30)),
            payload.get("price", 0),
            str(payload.get("data_limit") or payload.get("dataLimit") or "غير محدود"),
            payload.get("devices", 1),
        )
        return {"ok": True, "id": plan_id}
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid plan data")
    except Exception:
        logger.exception("Plan update API failed")
        raise HTTPException(status_code=503, detail="تعذر تحديث الباقة")


@app.delete("/api/plans/{plan_id}")
def api_delete_plan(request: Request, plan_id: int):
    if not require_roles(request, ["admin"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        deleted = radius_store.delete_plan(plan_id)
        return {"ok": True, "deleted": deleted}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.exception("Plan deletion API failed")
        raise HTTPException(status_code=503, detail="تعذر حذف الباقة")


@app.post("/api/subscribers")
async def api_create_subscriber(request: Request):
    if not require_roles(request, ["admin","sales"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        payload = await request.json()
        username = str(payload["username"]).strip()
        password = str(payload["password"])
        full_name = str(payload["full_name"] if "full_name" in payload else payload["fullName"]).strip()
        plan_id = int(payload["plan_id"] if "plan_id" in payload else payload["packageId"])
        expiry_value = payload.get("expires_at") or payload.get("endDate")
        expiry = datetime.fromisoformat(str(expiry_value))
        service_type = str(payload.get("service_type") or payload.get("type") or "pppoe").lower()
        service_type = "hotspot" if service_type == "hotspot" else ("pppoe" if service_type == "pppoe" else service_type)
        if not username or len(username) > 64 or len(password) < 8 or not full_name or expiry <= datetime.now():
            raise ValueError("invalid subscriber details")
        subscriber_id = radius_store.save_subscriber(
            username, password, full_name, plan_id, expiry, service_type,
            phone=payload.get("phone") if "phone" in payload else None,
            router_id=payload.get("router_id") if "router_id" in payload else payload.get("routerId"),
            framed_ip=payload.get("ip") if "ip" in payload else payload.get("framed_ip"),
            mac_address=payload.get("mac") if "mac" in payload else payload.get("mac_address"),
        )
        if str(payload.get("status") or "active") == "disabled":
            radius_store.set_subscriber_enabled(subscriber_id, False)
        return JSONResponse({"ok": True, "id": subscriber_id}, status_code=201)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid subscriber data")
    except Exception:
        logger.exception("Subscriber creation API failed")
        raise HTTPException(status_code=503, detail="تعذر حفظ المشترك")


@app.put("/api/subscribers/{subscriber_id}")
async def api_update_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","sales"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        payload = await request.json()
        current = next(
            (item for item in radius_store.list_subscribers() if int(item["id"]) == subscriber_id),
            None,
        )
        if current is None:
            raise ValueError("subscriber not found")
        full_name = str(payload.get("full_name") or payload.get("fullName") or "").strip()
        expiry_raw = str(payload.get("expires_at") or payload.get("endDate"))
        expiry = datetime.fromisoformat(expiry_raw)
        password = str(payload.get("password") or "")
        service_type = str(
            payload.get("service_type") or payload.get("type") or current.get("service_type") or "pppoe"
        ).lower()
        if service_type not in ("pppoe", "hotspot"):
            raise ValueError("invalid service type")
        date_only = "T" not in expiry_raw and " " not in expiry_raw
        if (
            not full_name
            or len(full_name) > 120
            or (password and len(password) < 8)
            or not _expiry_allowed_for_edit(expiry, current.get("expires_at"), date_only=date_only)
        ):
            raise ValueError("invalid subscriber details")
        router_was_supplied = "router_id" in payload or "routerId" in payload
        requested_router_id = payload.get("router_id") if "router_id" in payload else payload.get("routerId")
        if requested_router_id == "":
            requested_router_id = None
        old_router_id = current.get("router_id")
        clear_router = router_was_supplied and requested_router_id is None
        router_changed = router_was_supplied and (
            (requested_router_id is None and old_router_id is not None)
            or (
                requested_router_id is not None
                and (old_router_id is None or int(requested_router_id) != int(old_router_id))
            )
        )
        service_changed = service_type != (current.get("service_type") or "pppoe")
        if service_changed or router_changed:
            # Disconnect through the subscriber's current router/service before
            # changing its RADIUS identity or management target.
            disconnect_subscriber_session(subscriber_id)
        radius_store.update_subscriber(
            subscriber_id, full_name,
            int(payload.get("plan_id") or payload.get("packageId")),
            expiry, password or None, service_type,
            phone=payload.get("phone") if "phone" in payload else None,
            router_id=requested_router_id if router_was_supplied else None,
            framed_ip=payload.get("ip") if "ip" in payload else payload.get("framed_ip"),
            mac_address=payload.get("mac") if "mac" in payload else payload.get("mac_address"),
            clear_router=clear_router,
        )
        if "status" in payload:
            enabled = str(payload["status"]) != "disabled"
            radius_store.set_subscriber_enabled(subscriber_id, enabled)
            if not enabled:
                disconnect_subscriber_session(subscriber_id)
        return {"ok": True, "id": subscriber_id}
    except RouterOSError as exc:
        logger.warning("Subscriber update blocked because router state is unknown for %s: %s", subscriber_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="تعذر التأكد من فصل الجلسة من الراوتر؛ قد تكون بعض التعديلات قد حُفظت")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "invalid subscriber data")
    except Exception:
        logger.exception("Subscriber update API failed")
        raise HTTPException(status_code=503, detail="تعذر تحديث المشترك")


@app.post("/api/subscribers/{subscriber_id}/renew")
def api_renew_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","sales"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        # Disconnect first; the store transaction refuses renewal until the
        # corresponding Accounting-Stop has reached FreeRADIUS.
        disconnected = disconnect_subscriber_session(subscriber_id)
        result = radius_store.renew_subscriber_with_invoice(subscriber_id)
        return {
            "ok": True,
            "expires_at": result["expires_at"].isoformat(sep=" "),
            "invoice_id": result["invoice_id"],
            "invoice_amount": result["invoice_amount"],
            "session_reset": bool(disconnected),
            "usage_reset": True,
        }
    except RouterOSError as exc:
        logger.warning("Subscriber renewal blocked by RouterOS state for %s: %s", subscriber_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="تعذر التأكد من فصل جلسة المشترك؛ لم يتم التجديد")
    except RuntimeError as exc:
        logger.info("Subscriber renewal waiting for accounting stop for %s", subscriber_id)
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.exception("Subscriber renewal API failed")
        raise HTTPException(status_code=400, detail="تعذر تجديد الاشتراك")


@app.post("/api/subscribers/{subscriber_id}/toggle")
def api_toggle_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin","support"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        current = next((s for s in radius_store.list_subscribers() if int(s["id"]) == subscriber_id), None)
        if current is None:
            raise ValueError("subscriber not found")
        enabled = not bool(current["enabled"])
        radius_store.set_subscriber_enabled(subscriber_id, enabled)
        disconnected = False
        if not enabled:
            disconnected = disconnect_subscriber_session(subscriber_id)
        return {"ok": True, "enabled": enabled, "disconnected_sessions": 1 if disconnected else 0}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RouterOSError as exc:
        logger.warning("Subscriber status changed but router disconnect is pending for %s: %s", subscriber_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="تم إيقاف تسجيل الدخول، لكن تعذر تأكيد فصل الجلسة الحالية من الراوتر")
    except Exception:
        logger.exception("Subscriber status API failed")
        raise HTTPException(status_code=400, detail="تعذر تغيير حالة المشترك")


@app.delete("/api/subscribers/{subscriber_id}")
def api_delete_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, ["admin"]):
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        # Do not remove RADIUS credentials while a live session may still be
        # active or the router state cannot be verified.
        disconnect_subscriber_session(subscriber_id)
        radius_store.delete_subscriber(subscriber_id)
        return {"ok": True, "id": subscriber_id}
    except RouterOSError as exc:
        logger.warning("Subscriber deletion blocked because router state is unknown for %s: %s", subscriber_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="تعذر التأكد من فصل جلسة المشترك؛ لم يتم حذف الحساب")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.exception("Subscriber deletion API failed")
        raise HTTPException(status_code=503, detail="تعذر حذف المشترك")


# RouterOS live management. Credentials are decrypted only inside this server process.
from app.routeros import RouterOSClient, RouterOSError




@app.get("/settings/router-setup", response_class=HTMLResponse)
def router_setup_settings_page(request: Request):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    try:
        mode = radius_store.get_router_setup_mode()
        automatic_selected = "selected" if mode == "automatic" else ""
        manual_selected = "selected" if mode == "manual" else ""
        body = f"""<section class='panel'><a href='/'>الرئيسية</a><h1>اختيار طريقة إعداد MikroTik</h1>
<p>اختر الطريقة التي تناسب مسؤول الشبكة. يمكن تغيير الاختيار لاحقاً.</p>
<form method='post' action='/settings/router-setup'>
<label for='router_setup_mode'>طريقة الإعداد</label>
<select id='router_setup_mode' name='router_setup_mode' required>
<option value='manual' {manual_selected}>يدوي — إعداد الراوتر يتم خارج اللوحة</option>
<option value='automatic' {automatic_selected}>تلقائي — تجهيز إعدادات الراوتر من خلال معالج اللوحة</option>
</select>
<button type='submit'>حفظ الاختيار</button></form>
<p><strong>تنبيه:</strong> اختيار التلقائي يحفظ تفضيلك. قبل تنفيذ أي تغيير على الراوتر، سيطلب النظام تحديد الواجهات ومجمعات العناوين ومراجعة ملخص التغييرات وتأكيد تطبيقها.</p>
<p>في الوضع اليدوي تبقى إدارة الحسابات والمصادقة والسرعات عبر RADIUS دون أن تعدّل اللوحة إعدادات PPPoE أو HotSpot على الراوتر.</p></section>"""
        return page(body, "إعداد الراوتر")
    except Exception:
        logger.exception("Failed to load router setup settings")
        return page("<section class='panel'><h1>تعذر تحميل إعدادات الراوتر</h1><p>تحقق من تطبيق ترحيل قاعدة البيانات رقم 003.</p><a href='/'>عودة</a></section>", "إعداد الراوتر")


@app.post("/settings/router-setup")
def save_router_setup_settings(request: Request, router_setup_mode: str = Form(...)):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    if router_setup_mode not in ("automatic", "manual"):
        return page("<section class='panel'>اختيار غير صالح. <a href='/settings/router-setup'>عودة</a></section>", "إعداد الراوتر")
    try:
        radius_store.set_router_setup_mode(router_setup_mode)
    except Exception:
        logger.exception("Failed to save router setup mode")
        return page("<section class='panel'><h1>تعذر حفظ الاختيار</h1><p>تحقق من تطبيق ترحيل قاعدة البيانات رقم 003.</p><a href='/settings/router-setup'>عودة</a></section>", "إعداد الراوتر")
    return RedirectResponse("/settings/router-setup", status_code=303)

@app.get("/routers", response_class=HTMLResponse)
def routers_page(request: Request):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        routers = radius_store.list_managed_routers()
        rows = []
        for router in routers:
            configured = bool(router.get("rest_url"))
            rows.append(
                "<tr><td>" + escape(str(router["shortname"])) + "</td><td>" +
                escape(str(router["nasname"])) + "</td><td>" +
                ("مهيأ" if configured else "غير مربوط") + "</td><td>" +
                f'<form method="post" action="/routers/{router["id"]}/configure">' +
                '<input name="rest_url" placeholder="https://192.0.2.1:443" required>' +
                '<input name="api_username" placeholder="API username" required>' +
                '<input name="api_password" type="password" placeholder="API password" required>' +
                '<button>حفظ بيانات API</button></form>' +
                (f'<form method="post" action="/routers/{router["id"]}/test"><button class="secondary">اختبار الاتصال</button></form>' if configured else '') +
                "</td></tr>"
            )
        body = "<section class='panel'><a href='/'>الرئيسية</a><h1>إدارة الراوترات الفعلية</h1>" + \
               "<p>استخدم حساب RouterOS مخصصاً بصلاحيات قراءة/إدارة محدودة، وفعّل REST عبر HTTPS فقط. لا تستخدم حساب admin الرئيسي.</p>" + \
               "<table><tr><th>الجهاز</th><th>عنوان NAS</th><th>الحالة</th><th>الإعداد والاختبار</th></tr>" + \
               ("".join(rows) or "<tr><td colspan='4'>أضف جهازاً أولاً من صفحة أجهزة MikroTik</td></tr>") + "</table></section>"
        return page(body, "إدارة أجهزة MikroTik")
    except Exception:
        logger.exception("Failed to load RouterOS management page")
        return page("<section class='panel'><h1>تعذر تحميل أجهزة الراوتر</h1></section>", "إدارة أجهزة MikroTik")


@app.post("/routers/{nas_id}/configure")
def configure_router(request: Request, nas_id: int, rest_url: str = Form(...),
                     api_username: str = Form(...), api_password: str = Form(...)):
    if not require_roles(request, ["admin"]):
        return RedirectResponse("/login", status_code=303)
    if not api_username.strip() or len(api_username) > 64 or not api_password:
        return page("<section class='panel'>بيانات API غير صحيحة. <a href='/routers'>عودة</a></section>", "إدارة أجهزة MikroTik")
    try:
        radius_store.save_routeros_credentials(nas_id, rest_url.strip(), api_username.strip(), api_password)
    except Exception as exc:
        logger.warning("RouterOS credential save failed for NAS %s: %s", nas_id, type(exc).__name__)
        return page("<section class='panel'>تعذر حفظ بيانات الراوتر. تأكد من HTTPS وإعدادات قاعدة البيانات. <a href='/routers'>عودة</a></section>", "إدارة أجهزة MikroTik")
    return RedirectResponse("/routers", status_code=303)


@app.post("/routers/{nas_id}/test", response_class=HTMLResponse)
def test_router(request: Request, nas_id: int):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        credentials = radius_store.get_routeros_credentials(nas_id)
        if not credentials:
            raise RouterOSError("لم يتم إعداد بيانات API لهذا الراوتر")
        client = RouterOSClient(credentials["rest_url"], credentials["api_username"], credentials["api_password"])
        snapshot = client.snapshot()
        body = "<section class='panel'><h1>نجح الاتصال بالراوتر</h1><p>الجهاز: " + escape(str(snapshot["identity"])) + "</p><p>RouterOS: " + escape(str(snapshot["version"])) + "</p><p>مدة التشغيل: " + escape(str(snapshot["uptime"])) + "</p><p>CPU: " + escape(str(snapshot["cpu_load"])) + "%</p><p>جلسات PPPoE: " + str(snapshot["pppoe_active"]) + "</p><p>جلسات HotSpot: " + str(snapshot["hotspot_active"]) + "</p><a href='/routers'>عودة</a></section>"
        return page(body, "اختبار اتصال MikroTik")
    except Exception as exc:
        logger.warning("RouterOS connection test failed for NAS %s: %s", nas_id, type(exc).__name__)
        return page("<section class='panel'><h1>فشل الاتصال</h1><p>تحقق من HTTPS والمنفذ والشهادة وصلاحيات الحساب وقواعد الجدار الناري.</p><a href='/routers'>عودة</a></section>", "اختبار اتصال MikroTik")


@app.get("/sessions/live", response_class=HTMLResponse)
def live_sessions_page(request: Request):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    cards = []
    try:
        for router in radius_store.list_managed_routers():
            credentials = radius_store.get_routeros_credentials(router["id"])
            if not credentials:
                continue
            client = RouterOSClient(credentials["rest_url"], credentials["api_username"], credentials["api_password"])
            for service, sessions in (("pppoe", client.ppp_active()), ("hotspot", client.hotspot_active())):
                for session in sessions:
                    item_id = str(session.get(".id", ""))
                    username = escape(str(session.get("name", session.get("user", "—"))))
                    address = escape(str(session.get("address", session.get("caller-id", "—"))))
                    cards.append("<tr><td>" + escape(router["shortname"]) + "</td><td>" + ("PPPoE" if service == "pppoe" else "HotSpot") + "</td><td>" + username + "</td><td>" + address + "</td><td>" + escape(str(session.get("uptime", "—"))) + "</td><td>" +
                        f'<form method="post" action="/sessions/live/disconnect"><input type="hidden" name="nas_id" value="{router["id"]}"><input type="hidden" name="service" value="{service}"><input type="hidden" name="item_id" value="{escape(item_id)}"><button class="secondary">فصل</button></form></td></tr>')
        body = "<section class='panel'><h1>الجلسات الحية من MikroTik</h1><p>هذه الجلسات مقروءة مباشرة من الراوتر وليست من سجلات Accounting.</p><table><tr><th>الراوتر</th><th>الخدمة</th><th>المستخدم</th><th>العنوان</th><th>المدة</th><th>إجراء</th></tr>" + ("".join(cards) or "<tr><td colspan='6'>لا توجد جلسات أو لا توجد أجهزة مربوطة.</td></tr>") + "</table></section>"
        return page(body, "الجلسات الحية")
    except Exception:
        logger.exception("Live RouterOS session query failed")
        return page("<section class='panel'><h1>تعذر قراءة الجلسات الحية</h1><p>تحقق من اتصال الراوتر وصلاحيات API.</p><a href='/'>عودة</a></section>", "الجلسات الحية")


@app.get("/api/me")
def api_current_user(request: Request):
    if not require_staff(request):
        raise HTTPException(status_code=401, detail="authentication required")
    return {
        "username": request.session.get("user"),
        "user_id": request.session.get("user_id"),
        "role": request.session.get("role"),
    }


def disconnect_subscriber_session(subscriber_id):
    subscriber = next(
        (item for item in radius_store.list_subscribers() if int(item["id"]) == int(subscriber_id)),
        None,
    )
    if subscriber is None:
        raise ValueError("subscriber not found")
    username = str(subscriber["username"])
    service = subscriber.get("service_type") or "pppoe"
    routers = radius_store.list_managed_routers()
    matching_routers = [
        router for router in routers
        if not subscriber.get("router_id") or int(router["id"]) == int(subscriber["router_id"])
    ]
    if subscriber.get("router_id") and not matching_routers:
        raise RouterOSError("الراوتر المحدد للمشترك غير مسجل")
    checked_router = False
    disconnected = False
    for router in matching_routers:
        credentials = radius_store.get_routeros_credentials(router["id"])
        if not credentials:
            # A missing management configuration is not proof that no session exists.
            # Require every candidate router to be reachable/configured before renewal
            # can safely treat a missing active session as a confirmed clean state.
            raise RouterOSError("بيانات ربط أحد الراوترات غير مكتملة؛ تعذر التأكد من حالة الجلسة")
        client = RouterOSClient(
            credentials["rest_url"], credentials["api_username"], credentials["api_password"]
        )
        active = client.ppp_active() if service == "pppoe" else client.hotspot_active()
        checked_router = True
        for session in active:
            session_username = str(session.get("name") or session.get("user") or "")
            item_id = str(session.get(".id") or "")
            if session_username == username and item_id:
                client.disconnect(service, item_id)
                disconnected = True
    if not checked_router:
        raise RouterOSError("لا يوجد راوتر مهيأ للاتصال الإداري؛ تعذر التأكد من حالة الجلسة")
    return disconnected


@app.post("/api/subscribers/{subscriber_id}/disconnect")
def api_disconnect_subscriber(request: Request, subscriber_id: int):
    if not require_roles(request, {"admin", "support"}):
        raise HTTPException(status_code=403, detail="support permission required")
    try:
        disconnected = disconnect_subscriber_session(subscriber_id)
        return {"ok": True, "disconnected": disconnected}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception:
        logger.exception("Subscriber disconnect failed for %s", subscriber_id)
        raise HTTPException(status_code=502, detail="تعذر فصل جلسة المشترك من الراوتر")


@app.post("/api/routers")
async def api_create_router(request: Request):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        payload = await request.json()
        nas_id = radius_store.save_nas(
            str(payload.get("ip") or payload.get("nasname") or "").strip(),
            str(payload.get("name") or payload.get("shortname") or "").strip(),
            str(payload.get("radius_secret") or payload.get("secret") or ""),
            str(payload.get("description") or ""),
            str(payload.get("type") or "other"),
        )
        restarted = _restart_freeradius()
        body = {"ok": True, "id": nas_id, "freeradius_restarted": restarted}
        if not restarted:
            body["warning"] = "تم حفظ الجهاز لكن تعذرت إعادة تشغيل FreeRADIUS"
        return JSONResponse(body, status_code=201)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("NAS creation API failed")
        raise HTTPException(status_code=409, detail="تعذر إضافة الراوتر؛ تحقق من تكرار العنوان")


@app.put("/api/routers/{nas_id}")
async def api_update_router(request: Request, nas_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        payload = await request.json()
        radius_store.update_nas(
            nas_id,
            str(payload.get("ip") or payload.get("nasname") or "").strip(),
            str(payload.get("name") or payload.get("shortname") or "").strip(),
            str(payload.get("description") or ""),
            str(payload.get("type") or "other"),
            payload.get("radius_secret") or payload.get("secret") or None,
        )
        restarted = _restart_freeradius()
        body = {"ok": True, "id": nas_id, "freeradius_restarted": restarted}
        if not restarted:
            body["warning"] = "تم تحديث الجهاز لكن تعذرت إعادة تشغيل FreeRADIUS"
        return body
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception:
        logger.exception("NAS update API failed")
        raise HTTPException(status_code=503, detail="تعذر تحديث بيانات الراوتر")


@app.delete("/api/routers/{nas_id}")
def api_delete_router(request: Request, nas_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        deleted = radius_store.delete_nas(nas_id)
        restarted = _restart_freeradius() if deleted else True
        body = {"ok": True, "deleted": deleted, "freeradius_restarted": restarted}
        if not restarted:
            body["warning"] = "تم حذف الجهاز لكن تعذرت إعادة تشغيل FreeRADIUS"
        return body
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.exception("NAS deletion API failed")
        raise HTTPException(status_code=503, detail="تعذر حذف الراوتر")


@app.put("/api/routers/{nas_id}/credentials")
async def api_save_router_credentials(request: Request, nas_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        payload = await request.json()
        radius_store.save_routeros_credentials(
            nas_id,
            str(payload["rest_url"]).strip(),
            str(payload["api_username"]).strip(),
            str(payload["api_password"]),
        )
        return {"ok": True, "id": nas_id, "credentials_saved": True}
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("RouterOS credentials API failed for NAS %s", nas_id)
        raise HTTPException(status_code=503, detail="تعذر حفظ بيانات اتصال الراوتر")


@app.post("/api/routers/{nas_id}/sync")
def api_sync_router(request: Request, nas_id: int):
    if not require_roles(request, {"admin", "support"}):
        raise HTTPException(status_code=403, detail="router support permission required")
    try:
        credentials = radius_store.get_routeros_credentials(nas_id)
        if not credentials:
            raise ValueError("router is not configured")
        client = RouterOSClient(
            credentials["rest_url"], credentials["api_username"], credentials["api_password"]
        )
        return {"ok": True, **client.snapshot()}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception:
        logger.exception("RouterOS sync failed for NAS %s", nas_id)
        raise HTTPException(status_code=502, detail="تعذر مزامنة بيانات الراوتر")


@app.get("/api/routers/live")
def api_live_router_status(request: Request):
    if not require_roles(request, ["admin","support"]):
        raise HTTPException(status_code=401, detail="authentication required")
    results = []
    for router in radius_store.list_managed_routers():
        item = {
            "id": int(router["id"]),
            "name": router["shortname"],
            "ip": router["nasname"],
            "configured": bool(router.get("rest_url")),
        }
        try:
            credentials = radius_store.get_routeros_credentials(router["id"])
            if not credentials:
                item.update({"status": "unconfigured"})
            else:
                client = RouterOSClient(
                    credentials["rest_url"],
                    credentials["api_username"],
                    credentials["api_password"],
                )
                snapshot = client.snapshot()
                item.update({
                    "status": "online",
                    "identity": snapshot["identity"],
                    "model": snapshot["model"],
                    "version": snapshot["version"],
                    "uptime": snapshot["uptime"],
                    "cpu_load": snapshot["cpu_load"],
                    "cpu": snapshot["cpu_load"],
                    "ram": snapshot["ram_used"],
                    "ram_used": snapshot["ram_used"],
                    "free_memory": snapshot["free_memory"],
                    "pppoe_active": snapshot["pppoe_active"],
                    "hotspot_active": snapshot["hotspot_active"],
                })
        except Exception as exc:
            logger.info("Router %s status unavailable: %s", router["id"], type(exc).__name__)
            item.update({"status": "offline"})
        results.append(item)
    return {"routers": results}


@app.post("/api/routers/{nas_id}/reboot")
def api_reboot_router(request: Request, nas_id: int):
    if not require_roles(request, {"admin"}):
        raise HTTPException(status_code=403, detail="administrator permission required")
    try:
        credentials = radius_store.get_routeros_credentials(nas_id)
        if not credentials:
            raise ValueError("router is not configured")
        client = RouterOSClient(
            credentials["rest_url"],
            credentials["api_username"],
            credentials["api_password"],
        )
        client.reboot()
        logger.warning("Administrator %s requested reboot for NAS %s",
                       request.session.get("user"), nas_id)
        return {"ok": True, "nas_id": nas_id, "status": "reboot_requested"}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception:
        logger.exception("Router reboot request failed for NAS %s", nas_id)
        raise HTTPException(status_code=502, detail="تعذر إرسال أمر إعادة التشغيل إلى الراوتر")


@app.post("/sessions/live/disconnect")
def disconnect_live_session(request: Request, nas_id: int, service: str = Form(...), item_id: str = Form(...)):
    if not require_roles(request, ["admin","support"]):
        return RedirectResponse("/login", status_code=303)
    try:
        credentials = radius_store.get_routeros_credentials(nas_id)
        if not credentials:
            raise RouterOSError("الراوتر غير مربوط")
        client = RouterOSClient(credentials["rest_url"], credentials["api_username"], credentials["api_password"])
        client.disconnect(service, item_id)
    except Exception as exc:
        logger.warning("Live session disconnect failed for NAS %s: %s", nas_id, type(exc).__name__)
        return page("<section class='panel'><h1>تعذر فصل الجلسة</h1><a href='/sessions/live'>عودة</a></section>", "الجلسات الحية")
    return RedirectResponse("/sessions/live", status_code=303)
