"""Secure RouterOS REST client used by the RADIUS Manager backend.

Only HTTPS endpoints are accepted. Router credentials must never be sent to
browser code; callers should use this module from server-side routes only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen


class RouterOSError(RuntimeError):
    """Safe, user-displayable RouterOS integration error."""


def _fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:  # pragma: no cover - deployment configuration
        raise RouterOSError("مكتبة تشفير بيانات الراوتر غير مثبتة") from exc
    secret = os.getenv("RMP_SESSION_SECRET", "")
    if len(secret) < 32:
        raise RouterOSError("مفتاح تشفير النظام غير مضبوط")
    key = base64.urlsafe_b64encode(hashlib.sha256(
        (secret + ":radius-manager-routeros-v1").encode("utf-8")
    ).digest())
    return Fernet(key)


def encrypt_password(password: str) -> str:
    if not password:
        raise ValueError("RouterOS password is required")
    return _fernet().encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_password(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except Exception as exc:
        raise RouterOSError("تعذر فك تشفير كلمة مرور الراوتر؛ تحقق من مفتاح النظام") from exc


class RouterOSClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: float = 6.0):
        parsed = urlsplit(base_url.strip().rstrip("/"))
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("RouterOS REST URL must be an HTTPS origin without embedded credentials")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("RouterOS REST URL must contain only scheme, host and optional port")
        self.base_url = urlunsplit(("https", parsed.netloc, "/rest", "", ""))
        self.username = username
        self.password = password
        self.timeout = timeout
        self.context = ssl.create_default_context()

    def request(self, method: str, path: str):
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise ValueError("Invalid RouterOS REST path")
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode("ascii")
        req = Request(
            f"{self.base_url}/{path}",
            method=method,
            headers={"Authorization": f"Basic {token}", "Accept": "application/json"},
        )
        try:
            with urlopen(req, timeout=self.timeout, context=self.context) as response:
                raw = response.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise RouterOSError("رفض MikroTik بيانات الدخول أو صلاحيات REST API") from exc
            raise RouterOSError(f"استجابة MikroTik غير ناجحة (HTTP {exc.code})") from exc
        except (URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError) as exc:
            raise RouterOSError("تعذر الاتصال بالراوتر عبر HTTPS؛ تحقق من العنوان والشهادة والجدار الناري") from exc

    def system_resource(self):
        result = self.request("GET", "system/resource")
        if not isinstance(result, dict):
            raise RouterOSError("لم يرجع الراوتر معلومات النظام بالشكل المتوقع")
        return result

    def ppp_active(self):
        result = self.request("GET", "ppp/active")
        if not isinstance(result, list):
            raise RouterOSError("لم يرجع الراوتر قائمة جلسات PPPoE بالشكل المتوقع")
        return result

    def hotspot_active(self):
        result = self.request("GET", "ip/hotspot/active")
        if not isinstance(result, list):
            raise RouterOSError("لم يرجع الراوتر قائمة جلسات HotSpot بالشكل المتوقع")
        return result

    def disconnect(self, service: str, item_id: str):
        if service == "pppoe":
            path = "ppp/active"
        elif service == "hotspot":
            path = "ip/hotspot/active"
        else:
            raise ValueError("Unsupported session service")
        if not item_id or len(item_id) > 64:
            raise ValueError("Invalid RouterOS item id")
        return self.request("DELETE", f"{path}/{quote(item_id, safe='*')}")

    def reboot(self):
        """Request a RouterOS reboot through its authenticated REST API."""
        return self.request("POST", "system/reboot")

    def snapshot(self):
        resource = self.system_resource()
        ppp = self.ppp_active()
        hotspot = self.hotspot_active()
        try:
            total_memory = int(resource.get("total-memory") or 0)
            free_memory = int(resource.get("free-memory") or 0)
            ram_used = round((total_memory - free_memory) * 100 / total_memory) if total_memory > 0 else None
        except (TypeError, ValueError):
            total_memory, free_memory, ram_used = 0, 0, None
        return {
            "identity": resource.get("board-name") or resource.get("platform") or "MikroTik",
            "model": resource.get("board-name") or resource.get("platform") or "MikroTik",
            "version": resource.get("version", "unknown"),
            "uptime": resource.get("uptime", "unknown"),
            "cpu_load": resource.get("cpu-load", "unknown"),
            "ram_used": ram_used,
            "total_memory": total_memory,
            "free_memory": free_memory,
            "pppoe_active": len(ppp),
            "hotspot_active": len(hotspot),
        }
