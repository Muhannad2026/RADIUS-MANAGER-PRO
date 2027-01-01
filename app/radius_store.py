import os
from datetime import datetime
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
    c=connection()
    try:
        cur=c.cursor(dictionary=True)
        cur.execute("SELECT id,name,rate_limit,validity_days FROM rmp_plans ORDER BY id DESC")
        return cur.fetchall()
    finally: c.close()

def save_plan(name, rate_limit, validity_days):
    c=connection()
    try:
        cur=c.cursor()
        cur.execute("INSERT INTO rmp_plans(name,rate_limit,validity_days) VALUES(%s,%s,%s)",(name,rate_limit,validity_days))
        gid=f"plan_{cur.lastrowid}"
        cur.execute("INSERT INTO radgroupreply(groupname,attribute,op,value) VALUES(%s,'Mikrotik-Rate-Limit',':=',%s)",(gid,rate_limit))
        cur.execute("UPDATE rmp_plans SET radius_group=%s WHERE id=%s",(gid,cur.lastrowid))
        c.commit()
    except: c.rollback(); raise
    finally: c.close()

def list_subscribers():
    c=connection()
    try:
        cur=c.cursor(dictionary=True)
        cur.execute("""SELECT s.id,s.username,s.full_name,s.expires_at,s.enabled,p.name AS plan_name
                       FROM rmp_subscribers s LEFT JOIN rmp_plans p ON p.id=s.plan_id ORDER BY s.id DESC""")
        return cur.fetchall()
    finally: c.close()

def save_subscriber(username,password,full_name,plan_id,expires_at):
    c=connection()
    try:
        cur=c.cursor()
        cur.execute("SELECT radius_group FROM rmp_plans WHERE id=%s",(plan_id,))
        p=cur.fetchone()
        if not p: raise ValueError("الباقة غير موجودة")
        cur.execute("INSERT INTO rmp_subscribers(username,full_name,plan_id,expires_at,enabled) VALUES(%s,%s,%s,%s,1)",(username,full_name,plan_id,expires_at))
        cur.execute("INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Cleartext-Password',':=',%s)",(username,password))
        cur.execute("INSERT INTO radcheck(username,attribute,op,value) VALUES(%s,'Expiration',':=',%s)",(username,expires_at.strftime("%d %b %Y %H:%M:%S")))
        cur.execute("INSERT INTO radusergroup(username,groupname,priority) VALUES(%s,%s,1)",(username,p[0]))
        c.commit()
    except: c.rollback(); raise
    finally: c.close()

def delete_subscriber(subscriber_id):
    c=connection()
    try:
        cur=c.cursor()
        cur.execute("SELECT username FROM rmp_subscribers WHERE id=%s",(subscriber_id,))
        row=cur.fetchone()
        if not row: return
        username=row[0]
        for table in ("radcheck","radreply","radusergroup"):
            cur.execute(f"DELETE FROM {table} WHERE username=%s",(username,))
        cur.execute("DELETE FROM rmp_subscribers WHERE id=%s",(subscriber_id,))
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
    c = connection()
    try:
        cur = c.cursor()
        cur.execute(
            "INSERT INTO nas (nasname,shortname,type,ports,secret,server,community,description) "
            "VALUES (%s,%s,%s,0,%s,'', '',%s)",
            (nasname, shortname, nas_type, secret, description),
        )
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
        cur.execute("DELETE FROM nas WHERE id=%s", (nas_id,))
        deleted = cur.rowcount
        c.commit()
        return deleted > 0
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
