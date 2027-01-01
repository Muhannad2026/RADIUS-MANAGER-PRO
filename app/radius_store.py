import os
import re
import hashlib
import hmac
import secrets
from datetime import datetime
from decimal import Decimal, InvalidOperation
from app.routeros import encrypt_password, decrypt_password
import mysql.connector
from mysql.connector import pooling

_pool = None

def connection():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(
            pool_name="rmp_pool", pool_size=5,
            host=os.getenv("RMP_RADIUS_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("RMP_RADIUS_DB_PORT", "3306")),
            user=os.getenv("RMP_RADIUS_DB_USER", "radiusapp"),
            password=os.environ["RMP_RADIUS_DB_PASSWORD"],
            database=os.getenv("RMP_RADIUS_DB_NAME", "radius"),
            autocommit=False,
        )
    return _pool.get_connection()

def list_plans():
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            "SELECT id,name,rate_limit,validity_days,price,data_limit,devices "
            "FROM rmp_plans ORDER BY id DESC"
        )
        return cur.fetchall()
    finally:
        c.close()


def _data_limit_bytes(value):
    text = str(value or "").strip().lower()
    if text in ("", "غير محدود", "unlimited", "none", "0"):
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(b|kb|kib|mb|mib|gb|gib|tb|tib)?", text)
    if not match:
        raise ValueError("حد البيانات يجب أن يكون مثل 50GB أو غير محدود")
    amount = Decimal(match.group(1))
    unit = match.group(2) or "b"
    powers = {
        "b": 1, "kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3, "tb": 1000 ** 4,
        "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4,
    }
    total = int(amount * Decimal(powers[unit]))
    if total <= 0 or total > 2 ** 63 - 1:
        raise ValueError("حد البيانات خارج النطاق المسموح")
    return total


def _integer_value(value, field_name):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"invalid {field_name}")
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"{field_name} must be a whole number")
    return int(number)


def save_plan(name, rate_limit, validity_days, price=0, data_limit="غير محدود", devices=1):
    name = str(name or "").strip()
    rate_limit = str(rate_limit or "").strip()
    validity_days = _integer_value(validity_days, "validity days")
    price = _integer_value(price, "plan price")
    devices = _integer_value(devices, "device count")
    data_limit = str(data_limit or "غير محدود").strip()
    if not name or len(name) > 80 or not rate_limit or len(rate_limit) > 64:
        raise ValueError("invalid plan details")
    if not 1 <= validity_days <= 3650:
        raise ValueError("invalid plan validity")
    if price < 0 or not 1 <= devices <= 1000:
        raise ValueError("invalid plan price or device count")
    _data_limit_bytes(data_limit)
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "INSERT INTO rmp_plans(name,rate_limit,validity_days,price,data_limit,devices) "
            "VALUES(%s,%s,%s,%s,%s,%s)",
            (name, rate_limit, validity_days, price, data_limit, devices),
        )
        plan_id = cur.lastrowid
        group_name = f"plan_{plan_id}"
        cur.execute(
            "INSERT INTO radgroupreply(groupname,attribute,op,value) "
            "VALUES(%s,'Mikrotik-Rate-Limit',':=',%s)",
            (group_name, rate_limit),
        )
        cur.execute("UPDATE rmp_plans SET radius_group=%s WHERE id=%s", (group_name, plan_id))
        cur.execute(
            "INSERT INTO radgroupcheck(groupname,attribute,op,value) VALUES(%s,'Simultaneous-Use',':=',%s)",
            (group_name, str(devices)),
        )
        # Data quotas are enforced from FreeRADIUS accounting for both PPPoE and HotSpot.
        c.commit()
        return plan_id
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def update_plan(plan_id, name, rate_limit, validity_days, price=0, data_limit="غير محدود", devices=1):
    name = str(name or "").strip()
    rate_limit = str(rate_limit or "").strip()
    validity_days = _integer_value(validity_days, "validity days")
    price = _integer_value(price, "plan price")
    devices = _integer_value(devices, "device count")
    data_limit = str(data_limit or "غير محدود").strip()
    if not name or len(name) > 80 or not rate_limit or len(rate_limit) > 64:
        raise ValueError("invalid plan details")
    if not 1 <= validity_days <= 3650 or price < 0 or not 1 <= devices <= 1000:
        raise ValueError("invalid plan limits")
    _data_limit_bytes(data_limit)
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT radius_group FROM rmp_plans WHERE id=%s", (plan_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("plan not found")
        group_name = row[0] or f"plan_{plan_id}"
        cur.execute(
            """UPDATE rmp_plans
               SET name=%s,rate_limit=%s,validity_days=%s,price=%s,data_limit=%s,devices=%s,radius_group=%s
               WHERE id=%s""",
            (name, rate_limit, validity_days, price, data_limit, devices, group_name, plan_id),
        )
        cur.execute(
            "DELETE FROM radgroupreply WHERE groupname=%s AND attribute='Mikrotik-Rate-Limit'",
            (group_name,),
        )
        cur.execute(
            """INSERT INTO radgroupreply(groupname,attribute,op,value)
               VALUES(%s,'Mikrotik-Rate-Limit',':=',%s)""",
            (group_name, rate_limit),
        )
        cur.execute(
            "DELETE FROM radgroupcheck WHERE groupname=%s AND attribute='Simultaneous-Use'",
            (group_name,),
        )
        cur.execute(
            "INSERT INTO radgroupcheck(groupname,attribute,op,value) VALUES(%s,'Simultaneous-Use',':=',%s)",
            (group_name, str(devices)),
        )
        cur.execute(
            "DELETE FROM radgroupreply WHERE groupname=%s AND attribute='Mikrotik-Total-Limit'",
            (group_name,),
        )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def delete_plan(plan_id):
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT radius_group FROM rmp_plans WHERE id=%s", (plan_id,))
        row = cur.fetchone()
        if not row:
            return False
        cur.execute("SELECT COUNT(*) FROM rmp_subscribers WHERE plan_id=%s", (plan_id,))
        if int(cur.fetchone()[0]) > 0:
            raise ValueError("لا يمكن حذف باقة مرتبطة بمشتركين")
        if row[0]:
            cur.execute("DELETE FROM radgroupreply WHERE groupname=%s", (row[0],))
            cur.execute("DELETE FROM radgroupcheck WHERE groupname=%s", (row[0],))
        cur.execute("DELETE FROM rmp_plans WHERE id=%s", (plan_id,))
        deleted = cur.rowcount > 0
        c.commit()
        return deleted
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def list_subscribers():
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT s.id,s.username,s.full_name,s.plan_id,s.expires_at,s.enabled,s.created_at,
                      s.service_type,s.phone,s.router_id,s.framed_ip,s.mac_address,s.usage_reset_at,
                      p.name AS plan_name,p.price AS plan_price,p.rate_limit,p.data_limit
               FROM rmp_subscribers s
               LEFT JOIN rmp_plans p ON p.id=s.plan_id
               ORDER BY s.id DESC"""
        )
        return cur.fetchall()
    finally:
        c.close()

def save_subscriber(username, password, full_name, plan_id, expires_at, service_type="pppoe",
                    phone="", router_id=None, framed_ip="", mac_address=""):
    if service_type not in ("pppoe", "hotspot"):
        raise ValueError("invalid service type")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT radius_group FROM rmp_plans WHERE id=%s", (plan_id,))
        plan = cur.fetchone()
        if not plan or not plan[0]:
            raise ValueError("الباقة غير موجودة أو غير مهيأة")
        cur.execute(
            """INSERT INTO rmp_subscribers
               (username,full_name,plan_id,expires_at,enabled,service_type,phone,router_id,framed_ip,mac_address)
               VALUES(%s,%s,%s,%s,1,%s,%s,%s,%s,%s)""",
            (username, full_name, plan_id, expires_at, service_type, phone or None,
             router_id or None, framed_ip or None, mac_address or None),
        )
        subscriber_id = cur.lastrowid
        cur.execute(
            "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Cleartext-Password',':=',%s)",
            (username, password),
        )
        cur.execute(
            "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Expiration',':=',%s)",
            (username, expires_at.strftime("%d %b %Y %H:%M:%S")),
        )
        # RouterOS sends Service-Type in RADIUS Access-Request:
        # Framed-User for PPPoE and Login-User for HotSpot.
        radius_service_type = "Framed-User" if service_type == "pppoe" else "Login-User"
        cur.execute(
            "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Service-Type',':=',%s)",
            (username, radius_service_type),
        )
        cur.execute(
            "INSERT INTO radusergroup(username,groupname,priority) VALUES(%s,%s,1)",
            (username, plan[0]),
        )
        c.commit()
        return subscriber_id
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def update_subscriber(subscriber_id, full_name, plan_id, expires_at, password=None,
                      service_type="pppoe", phone=None, router_id=None, framed_ip=None, mac_address=None,
                      clear_router=False):
    """Update subscriber profile and synchronize its FreeRADIUS credentials."""
    if service_type not in ("pppoe", "hotspot"):
        raise ValueError("invalid service type")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "SELECT username,service_type FROM rmp_subscribers WHERE id=%s FOR UPDATE",
            (subscriber_id,),
        )
        subscriber = cur.fetchone()
        if not subscriber:
            raise ValueError("subscriber not found")
        username, previous_service_type = subscriber
        if previous_service_type != service_type:
            cur.execute(
                "SELECT COUNT(*) FROM radacct WHERE username=%s AND acctstoptime IS NULL",
                (username,),
            )
            if int(cur.fetchone()[0] or 0):
                raise RuntimeError(
                    "لا يمكن تغيير نوع الخدمة قبل إغلاق الجلسة القديمة في سجلات FreeRADIUS"
                )
        cur.execute("SELECT radius_group FROM rmp_plans WHERE id=%s", (plan_id,))
        plan = cur.fetchone()
        if not plan or not plan[0]:
            raise ValueError("plan not found or not configured")
        if clear_router:
            cur.execute(
                """UPDATE rmp_subscribers
                   SET full_name=%s,plan_id=%s,expires_at=%s,service_type=%s,
                       phone=COALESCE(%s,phone),router_id=NULL,
                       framed_ip=COALESCE(%s,framed_ip),mac_address=COALESCE(%s,mac_address)
                   WHERE id=%s""",
                (full_name, plan_id, expires_at, service_type, phone,
                 framed_ip, mac_address, subscriber_id),
            )
        else:
            cur.execute(
                """UPDATE rmp_subscribers
                   SET full_name=%s,plan_id=%s,expires_at=%s,service_type=%s,
                       phone=COALESCE(%s,phone),router_id=COALESCE(%s,router_id),
                       framed_ip=COALESCE(%s,framed_ip),mac_address=COALESCE(%s,mac_address)
                   WHERE id=%s""",
                (full_name, plan_id, expires_at, service_type, phone,
                 router_id, framed_ip, mac_address, subscriber_id),
            )
        cur.execute(
            "DELETE FROM radcheck WHERE username=%s AND attribute='Expiration'",
            (username,),
        )
        cur.execute(
            "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Expiration',':=',%s)",
            (username, expires_at.strftime("%d %b %Y %H:%M:%S")),
        )
        # Keep the FreeRADIUS service constraint synchronized with the selected access type.
        cur.execute(
            "DELETE FROM radcheck WHERE username=%s AND attribute='Service-Type'",
            (username,),
        )
        radius_service_type = "Framed-User" if service_type == "pppoe" else "Login-User"
        cur.execute(
            "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Service-Type',':=',%s)",
            (username, radius_service_type),
        )
        if password:
            cur.execute(
                "DELETE FROM radcheck WHERE username=%s AND attribute='Cleartext-Password'",
                (username,),
            )
            cur.execute(
                "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Cleartext-Password',':=',%s)",
                (username, password),
            )
        cur.execute("DELETE FROM radusergroup WHERE username=%s", (username,))
        cur.execute(
            "INSERT INTO radusergroup(username,groupname,priority) VALUES(%s,%s,1)",
            (username, plan[0]),
        )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def delete_subscriber(subscriber_id):
    c=connection()
    try:
        cur=c.cursor()
        cur.execute("SELECT username FROM rmp_subscribers WHERE id=%s",(subscriber_id,))
        row=cur.fetchone()
        if not row: return
        username = row[0]
        cur.execute("SELECT COUNT(*) FROM rmp_invoices WHERE subscriber_id=%s", (subscriber_id,))
        if int(cur.fetchone()[0]) > 0:
            raise ValueError("لا يمكن حذف مشترك لديه فواتير محفوظة؛ أوقف حسابه بدلاً من حذف سجله")
        for table in ("radcheck", "radreply", "radusergroup"):
            cur.execute(f"DELETE FROM {table} WHERE username=%s", (username,))
        cur.execute("DELETE FROM rmp_subscribers WHERE id=%s", (subscriber_id,))
        c.commit()
    except: c.rollback(); raise
    finally: c.close()


# MikroTik / NAS client management. FreeRADIUS SQL reads these records from the standard "nas" table.
def list_nas():
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute("SELECT id,nasname,shortname,type,ports,description FROM nas ORDER BY id DESC")
        return cur.fetchall()
    finally:
        c.close()


def save_nas(nasname, shortname, secret, description="", nas_type="other"):
    if not secret or len(secret) > 60:
        raise ValueError("RADIUS secret must be 1-60 characters")
    if not str(nasname).strip() or len(str(nasname)) > 128:
        raise ValueError("invalid NAS address")
    if not str(shortname).strip() or len(str(shortname)) > 64:
        raise ValueError("invalid NAS name")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "INSERT INTO nas (nasname,shortname,type,ports,secret,server,community,description) "
            "VALUES (%s,%s,%s,0,%s,'', '',%s)",
            (nasname.strip(), shortname.strip(), nas_type, secret, (description or "")[:255]),
        )
        nas_id = cur.lastrowid
        c.commit()
        return nas_id
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def update_nas(nas_id, nasname, shortname, description="", nas_type="other", secret=None):
    if not str(nasname).strip() or len(str(nasname)) > 128:
        raise ValueError("invalid NAS address")
    if not str(shortname).strip() or len(str(shortname)) > 64:
        raise ValueError("invalid NAS name")
    if secret is not None and (not secret or len(secret) > 60):
        raise ValueError("RADIUS secret must be 1-60 characters")
    c = connection()
    try:
        cur = c.cursor()
        if secret is None:
            cur.execute(
                "UPDATE nas SET nasname=%s,shortname=%s,type=%s,description=%s WHERE id=%s",
                (nasname.strip(), shortname.strip(), nas_type, (description or "")[:255], nas_id),
            )
        else:
            cur.execute(
                "UPDATE nas SET nasname=%s,shortname=%s,type=%s,description=%s,secret=%s WHERE id=%s",
                (nasname.strip(), shortname.strip(), nas_type, (description or "")[:255], secret, nas_id),
            )
        if cur.rowcount == 0:
            cur.execute("SELECT id FROM nas WHERE id=%s", (nas_id,))
            if not cur.fetchone():
                raise ValueError("NAS not found")
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def delete_nas(nas_id):
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT COUNT(*) FROM rmp_subscribers WHERE router_id=%s", (nas_id,))
        if int(cur.fetchone()[0]) > 0:
            raise ValueError("لا يمكن حذف الراوتر لأنه مرتبط بمشتركين")
        cur.execute("DELETE FROM rmp_nas_management WHERE nas_id=%s", (nas_id,))
        cur.execute("DELETE FROM nas WHERE id=%s", (nas_id,))
        deleted = cur.rowcount
        c.commit()
        return deleted > 0
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def list_subscriber_usage():
    """Aggregate 64-bit FreeRADIUS accounting counters since each subscriber's usage reset."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT s.id,s.username,s.enabled,s.service_type,s.router_id,s.usage_reset_at,
                      p.data_limit
               FROM rmp_subscribers s
               JOIN rmp_plans p ON p.id=s.plan_id"""
        )
        subscribers = cur.fetchall()
        if not subscribers:
            return []
        result = []
        for subscriber in subscribers:
            reset_at = subscriber.get("usage_reset_at")
            cur.execute(
                """SELECT COALESCE(SUM(
                          CAST(COALESCE(acctinputgigawords,0) AS DECIMAL(30,0))*4294967296
                        + CAST(COALESCE(acctinputoctets,0) AS DECIMAL(30,0))
                        + CAST(COALESCE(acctoutputgigawords,0) AS DECIMAL(30,0))*4294967296
                        + CAST(COALESCE(acctoutputoctets,0) AS DECIMAL(30,0))
                       ),0) AS used_bytes
                   FROM radacct
                   WHERE username=%s AND acctstarttime >= %s""",
                (subscriber["username"], reset_at),
            )
            used = int(cur.fetchone()["used_bytes"] or 0)
            limit = _data_limit_bytes(subscriber.get("data_limit"))
            subscriber["used_bytes"] = used
            subscriber["data_limit_bytes"] = limit
            subscriber["usage_percent"] = min(100.0, (used / limit * 100.0)) if limit else 0.0
            subscriber["over_limit"] = bool(limit is not None and used >= limit)
            result.append(subscriber)
        return result
    finally:
        c.close()


def list_over_limit_subscribers():
    return [item for item in list_subscriber_usage() if item["over_limit"]]


def reset_subscriber_usage(subscriber_id):
    """Start a new accounting period only after FreeRADIUS has closed old sessions."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            "SELECT username FROM rmp_subscribers WHERE id=%s FOR UPDATE",
            (subscriber_id,),
        )
        subscriber = cur.fetchone()
        if not subscriber:
            raise ValueError("subscriber not found")
        cur.execute(
            "SELECT COUNT(*) AS active_sessions FROM radacct "
            "WHERE username=%s AND acctstoptime IS NULL",
            (subscriber["username"],),
        )
        active_sessions = int(cur.fetchone()["active_sessions"] or 0)
        if active_sessions:
            raise RuntimeError(
                "لا يمكن تصفير الاستهلاك قبل وصول سجل إيقاف الجلسة إلى FreeRADIUS"
            )
        cur.execute(
            "UPDATE rmp_subscribers SET usage_reset_at=NOW() WHERE id=%s",
            (subscriber_id,),
        )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def list_sessions(limit=200):
    """Return the latest accounting sessions recorded by FreeRADIUS."""
    limit = max(1, min(int(limit), 500))
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """
            SELECT radacctid, username, nasipaddress, framedipaddress,
                   acctstarttime, acctupdatetime, acctstoptime,
                   acctsessiontime, acctinputoctets, acctoutputoctets
            FROM radacct
            ORDER BY radacctid DESC
            LIMIT %s
            """,
            (limit,),
        )
        return cur.fetchall()
    finally:
        c.close()

def set_subscriber_enabled(subscriber_id, enabled):
    """Enable or reject authentication for a subscriber in FreeRADIUS."""
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT username FROM rmp_subscribers WHERE id=%s", (subscriber_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("subscriber not found")
        username = row[0]
        if enabled:
            cur.execute(
                "DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'",
                (username,),
            )
        else:
            cur.execute(
                "DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'",
                (username,),
            )
            cur.execute(
                "INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Auth-Type',':=','Reject')",
                (username,),
            )
        cur.execute(
            "UPDATE rmp_subscribers SET enabled=%s WHERE id=%s",
            (1 if enabled else 0, subscriber_id),
        )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def expire_due_subscribers():
    """Atomically disable all currently enabled subscribers whose expiry has passed."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT id,username,service_type,router_id
               FROM rmp_subscribers
               WHERE enabled=1 AND expires_at <= NOW()
               FOR UPDATE"""
        )
        expired = cur.fetchall()
        for subscriber in expired:
            username = subscriber["username"]
            cur.execute(
                "DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'",
                (username,),
            )
            cur.execute(
                "INSERT INTO radcheck(username,attribute,op,value) "
                "VALUES(%s,'Auth-Type',':=','Reject')",
                (username,),
            )
            cur.execute(
                "UPDATE rmp_subscribers SET enabled=0 WHERE id=%s AND enabled=1",
                (subscriber["id"],),
            )
        c.commit()
        return expired
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def list_expired_disabled_subscribers():
    """Return expired disabled accounts so failed router disconnects can be retried."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT id,username,service_type,router_id
               FROM rmp_subscribers
               WHERE enabled=0 AND expires_at <= NOW()"""
        )
        return cur.fetchall()
    finally:
        c.close()


def renew_subscriber(subscriber_id):
    """Extend expiry by the assigned plan duration from the later of now/current expiry."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT s.username,s.expires_at,p.validity_days
               FROM rmp_subscribers s JOIN rmp_plans p ON p.id=s.plan_id
               WHERE s.id=%s""",
            (subscriber_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("subscriber not found")
        base = row["expires_at"]
        now = datetime.now(base.tzinfo) if getattr(base, "tzinfo", None) is not None else datetime.now()
        if base < now:
            base = now
        cur.execute(
            "SELECT COUNT(*) AS active_sessions FROM radacct "
            "WHERE username=%s AND acctstoptime IS NULL",
            (row["username"],),
        )
        if int(cur.fetchone()["active_sessions"] or 0):
            raise RuntimeError(
                "لا يمكن التجديد قبل إغلاق الجلسة القديمة في سجلات FreeRADIUS؛ أعد المحاولة بعد وصول Accounting-Stop"
            )
        new_expiry = base + __import__("datetime").timedelta(days=int(row["validity_days"]))
        cur.execute(
            "UPDATE rmp_subscribers SET expires_at=%s,enabled=1,usage_reset_at=NOW() WHERE id=%s",
            (new_expiry, subscriber_id),
        )
        cur.execute(
            "UPDATE radcheck SET value=%s WHERE username=%s AND attribute='Expiration'",
            (new_expiry.strftime("%d %b %Y %H:%M:%S"), row["username"]),
        )
        cur.execute(
            "DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'",
            (row["username"],),
        )
        c.commit()
        return new_expiry
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def renew_subscriber_with_invoice(subscriber_id):
    """Renew a subscriber and create its unpaid invoice in one MariaDB transaction."""
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT s.username,s.expires_at,p.validity_days,p.price
               FROM rmp_subscribers s JOIN rmp_plans p ON p.id=s.plan_id
               WHERE s.id=%s FOR UPDATE""",
            (subscriber_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("subscriber not found")
        base = row["expires_at"]
        now = datetime.now(base.tzinfo) if getattr(base, "tzinfo", None) is not None else datetime.now()
        if base < now:
            base = now
        cur.execute(
            "SELECT COUNT(*) AS active_sessions FROM radacct "
            "WHERE username=%s AND acctstoptime IS NULL",
            (row["username"],),
        )
        if int(cur.fetchone()["active_sessions"] or 0):
            raise RuntimeError(
                "لا يمكن التجديد قبل إغلاق الجلسة القديمة في سجلات FreeRADIUS؛ أعد المحاولة بعد وصول Accounting-Stop"
            )
        new_expiry = base + __import__("datetime").timedelta(days=int(row["validity_days"]))
        cur.execute(
            "UPDATE rmp_subscribers SET expires_at=%s,enabled=1,usage_reset_at=NOW() WHERE id=%s",
            (new_expiry, subscriber_id),
        )
        cur.execute(
            "UPDATE radcheck SET value=%s WHERE username=%s AND attribute='Expiration'",
            (new_expiry.strftime("%d %b %Y %H:%M:%S"), row["username"]),
        )
        cur.execute(
            "DELETE FROM radcheck WHERE username=%s AND attribute='Auth-Type'",
            (row["username"],),
        )
        amount = _money_amount(row.get("price") or 0, "invoice amount")
        invoice_id = None
        if amount > 0:
            cur.execute(
                """INSERT INTO rmp_invoices(subscriber_id,amount,paid,invoice_date,method,notes)
                   VALUES(%s,%s,0,CURDATE(),%s,%s)""",
                (int(subscriber_id), amount, "غير محدد", "تجديد اشتراك - بانتظار الدفع"),
            )
            invoice_id = cur.lastrowid
        c.commit()
        return {"expires_at": new_expiry, "invoice_id": invoice_id, "invoice_amount": float(amount)}
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


# Encrypted RouterOS REST credentials, separate from RADIUS shared secrets.
def save_routeros_credentials(nas_id, rest_url, api_username, api_password):
    from app.routeros import RouterOSClient
    RouterOSClient(rest_url, api_username, api_password)
    token = encrypt_password(api_password)
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("INSERT INTO rmp_nas_management(nas_id,rest_url,api_username,encrypted_password) VALUES(%s,%s,%s,%s) ON DUPLICATE KEY UPDATE rest_url=VALUES(rest_url),api_username=VALUES(api_username),encrypted_password=VALUES(encrypted_password)", (nas_id, rest_url.rstrip('/'), api_username, token))
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def get_routeros_credentials(nas_id):
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute("SELECT rest_url,api_username,encrypted_password FROM rmp_nas_management WHERE nas_id=%s", (nas_id,))
        row = cur.fetchone()
        if not row:
            return None
        row['api_password'] = decrypt_password(row.pop('encrypted_password'))
        return row
    finally:
        c.close()


def list_managed_routers():
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute("SELECT n.id,n.nasname,n.shortname,m.rest_url,m.api_username FROM nas n LEFT JOIN rmp_nas_management m ON m.nas_id=n.id ORDER BY n.id DESC")
        return cur.fetchall()
    finally:
        c.close()


def get_router_setup_mode():
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("SELECT setting_value FROM rmp_settings WHERE setting_key='router_setup_mode'")
        row = cur.fetchone()
        return row[0] if row and row[0] in ("automatic", "manual") else "manual"
    finally:
        c.close()


def set_router_setup_mode(mode):
    if mode not in ("automatic", "manual"):
        raise ValueError("invalid router setup mode")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "INSERT INTO rmp_settings(setting_key,setting_value) VALUES('router_setup_mode',%s) "
            "ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)",
            (mode,),
        )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


# Persistent billing records used by the original dashboard.
def list_invoices(limit=500):
    limit = max(1, min(int(limit), 2000))
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """SELECT i.id,i.subscriber_id,i.amount,i.paid,i.invoice_date,i.method,i.notes,
                      s.username,s.full_name
               FROM rmp_invoices i
               JOIN rmp_subscribers s ON s.id=i.subscriber_id
               ORDER BY i.invoice_date DESC,i.id DESC
               LIMIT %s""",
            (limit,),
        )
        return cur.fetchall()
    finally:
        c.close()


def _money_amount(value, field_name):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"invalid {field_name}")
    if not amount.is_finite():
        raise ValueError(f"invalid {field_name}")
    return amount


def create_invoice(subscriber_id, amount, paid=0, method="غير محدد", notes=""):
    amount = _money_amount(amount, "invoice amount")
    paid = _money_amount(paid, "paid amount")
    if amount < 0 or paid < 0 or paid > amount:
        raise ValueError("invalid invoice amounts")
    if not method or len(method) > 80:
        raise ValueError("invalid payment method")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            """INSERT INTO rmp_invoices
               (subscriber_id,amount,paid,invoice_date,method,notes)
               VALUES(%s,%s,%s,CURDATE(),%s,%s)""",
            (int(subscriber_id), amount, paid, method, (notes or "")[:500]),
        )
        invoice_id = cur.lastrowid
        c.commit()
        return invoice_id
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def record_invoice_payment(invoice_id, payment_amount=None):
    if payment_amount is not None:
        payment_amount = _money_amount(payment_amount, "payment amount")
        if payment_amount <= 0:
            raise ValueError("payment must be positive")
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "SELECT amount,paid FROM rmp_invoices WHERE id=%s FOR UPDATE",
            (int(invoice_id),),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("invoice not found")
        remaining = Decimal(str(row[0])) - Decimal(str(row[1]))
        amount_to_pay = remaining if payment_amount is None else payment_amount
        if amount_to_pay <= 0:
            raise ValueError("invoice has no remaining balance")
        if amount_to_pay > remaining:
            raise ValueError("payment exceeds invoice balance")
        cur.execute(
            "UPDATE rmp_invoices SET paid=paid+%s WHERE id=%s",
            (amount_to_pay, int(invoice_id)),
        )
        c.commit()
        return float(remaining - amount_to_pay)
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


# Operator accounts use salted PBKDF2 hashes; plaintext passwords are never stored.
_ADMIN_ROLES = {"admin", "sales", "support", "accountant"}
_ADMIN_HASH_ITERATIONS = 310000


def _hash_admin_password(password):
    if not isinstance(password, str) or len(password) < 10 or len(password) > 256:
        raise ValueError("كلمة المرور يجب أن تكون بين 10 و256 حرفاً")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ADMIN_HASH_ITERATIONS)
    return "pbkdf2_sha256$" + str(_ADMIN_HASH_ITERATIONS) + "$" + salt.hex() + "$" + digest.hex()


def _verify_admin_password(password, encoded):
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError, AttributeError):
        return False


def authenticate_admin_user(username, password):
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            "SELECT id,full_name,username,password_hash,role,enabled "
            "FROM rmp_admin_users WHERE username=%s LIMIT 1",
            (username,),
        )
        user = cur.fetchone()
        if not user or not user["enabled"] or not _verify_admin_password(password, user["password_hash"]):
            return None
        cur2 = c.cursor()
        cur2.execute("UPDATE rmp_admin_users SET last_login=NOW() WHERE id=%s", (user["id"],))
        c.commit()
        return {
            "id": int(user["id"]), "full_name": user["full_name"],
            "username": user["username"], "role": user["role"]
        }
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def list_admin_users():
    c = connection()
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            "SELECT id,full_name,username,role,enabled,last_login,created_at "
            "FROM rmp_admin_users ORDER BY id"
        )
        return cur.fetchall()
    finally:
        c.close()


def create_admin_user(full_name, username, password, role):
    full_name = str(full_name).strip()
    username = str(username).strip()
    if not full_name or len(full_name) > 120 or not username or len(username) > 64:
        raise ValueError("بيانات المستخدم غير صحيحة")
    if role not in _ADMIN_ROLES:
        raise ValueError("دور المستخدم غير صالح")
    password_hash = _hash_admin_password(password)
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "INSERT INTO rmp_admin_users(full_name,username,password_hash,role,enabled) "
            "VALUES(%s,%s,%s,%s,1)",
            (full_name, username, password_hash, role),
        )
        user_id = cur.lastrowid
        c.commit()
        return user_id
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def update_admin_user(user_id, full_name, role, enabled, password=None):
    if role not in _ADMIN_ROLES or not str(full_name).strip() or len(str(full_name)) > 120:
        raise ValueError("بيانات المستخدم غير صحيحة")
    c = connection()
    try:
        cur = c.cursor()
        if password:
            password_hash = _hash_admin_password(password)
            cur.execute(
                "UPDATE rmp_admin_users SET full_name=%s,role=%s,enabled=%s,password_hash=%s WHERE id=%s",
                (str(full_name).strip(), role, int(bool(enabled)), password_hash, user_id),
            )
        else:
            cur.execute(
                "UPDATE rmp_admin_users SET full_name=%s,role=%s,enabled=%s WHERE id=%s",
                (str(full_name).strip(), role, int(bool(enabled)), user_id),
            )
        if cur.rowcount == 0:
            cur.execute("SELECT id FROM rmp_admin_users WHERE id=%s", (user_id,))
            if not cur.fetchone():
                raise ValueError("user not found")
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def delete_admin_user(user_id):
    c = connection()
    try:
        cur = c.cursor()
        cur.execute("DELETE FROM rmp_admin_users WHERE id=%s", (user_id,))
        deleted = cur.rowcount > 0
        c.commit()
        return deleted
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


_DASHBOARD_SETTING_DEFAULTS = {
    "currency": "IQD",
    "language": "ar",
    "api_timeout": "5",
    "radius_server": "",
}


def get_dashboard_settings():
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "SELECT setting_key,setting_value FROM rmp_settings "
            "WHERE setting_key IN ('currency','language','api_timeout','radius_server')"
        )
        values = dict(_DASHBOARD_SETTING_DEFAULTS)
        values.update({key: value for key, value in cur.fetchall()})
        return {
            "currency": values["currency"],
            "language": values["language"],
            "apiTimeout": int(values["api_timeout"]),
            "radiusServer": values["radius_server"],
        }
    finally:
        c.close()


def set_dashboard_settings(currency="IQD", language="ar", api_timeout=5, radius_server=None):
    if currency not in ("IQD", "USD"):
        raise ValueError("unsupported currency")
    if language not in ("ar", "en"):
        raise ValueError("unsupported language")
    api_timeout = int(api_timeout)
    if not 1 <= api_timeout <= 60:
        raise ValueError("API timeout must be between 1 and 60 seconds")
    if radius_server is not None and (len(str(radius_server)) > 255 or "\n" in str(radius_server)):
        raise ValueError("invalid RADIUS server address")
    c = connection()
    try:
        cur = c.cursor()
        for key, value in (
            ("currency", currency),
            ("language", language),
            ("api_timeout", str(api_timeout)),
            ("radius_server", str(radius_server or "").strip()),
        ):
            cur.execute(
                "INSERT INTO rmp_settings(setting_key,setting_value) VALUES(%s,%s) "
                "ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)",
                (key, value),
            )
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
