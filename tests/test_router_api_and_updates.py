import asyncio
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request

from app import main, radius_store


ROOT = Path(__file__).resolve().parents[1]


def _make_request(role="admin", body=None):
    raw_body = json.dumps(body or {}).encode("utf-8")
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": raw_body, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/routers",
        "headers": [(b"content-type", b"application/json")],
        "session": {"user": "admin", "user_id": 0, "role": role},
    }
    return Request(scope, receive)


class RouterApiFreeRadiusRestartTests(unittest.TestCase):
    @patch.object(main, "_restart_freeradius", return_value=True)
    @patch.object(main.radius_store, "save_nas", return_value=11)
    def test_create_router_restarts_freeradius(self, save_nas, restart):
        req = _make_request(body={"name": "R1", "ip": "192.0.2.10", "secret": "strongsecret"})
        resp = asyncio.run(main.api_create_router(req))
        self.assertEqual(resp.status_code, 201)
        payload = json.loads(resp.body)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["freeradius_restarted"])
        save_nas.assert_called_once()
        restart.assert_called_once()

    @patch.object(main, "_restart_freeradius", return_value=False)
    @patch.object(main.radius_store, "update_nas")
    def test_update_router_reports_restart_failure(self, update_nas, restart):
        req = _make_request(body={"name": "R1", "ip": "192.0.2.10"})
        payload = asyncio.run(main.api_update_router(req, 5))
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["freeradius_restarted"])
        self.assertIn("warning", payload)
        update_nas.assert_called_once()
        restart.assert_called_once()

    @patch.object(main, "_restart_freeradius", return_value=True)
    @patch.object(main.radius_store, "delete_nas", return_value=False)
    def test_delete_missing_router_skips_restart(self, delete_nas, restart):
        req = _make_request()
        payload = main.api_delete_router(req, 99)
        self.assertFalse(payload["deleted"])
        self.assertTrue(payload["freeradius_restarted"])
        delete_nas.assert_called_once_with(99)
        restart.assert_not_called()

    @patch.object(main, "_restart_freeradius", return_value=True)
    @patch.object(main.radius_store, "delete_nas", return_value=True)
    def test_delete_router_restarts_freeradius(self, delete_nas, restart):
        req = _make_request()
        payload = main.api_delete_router(req, 5)
        self.assertTrue(payload["deleted"])
        self.assertTrue(payload["freeradius_restarted"])
        delete_nas.assert_called_once_with(5)
        restart.assert_called_once()


class SubscriberEditHelpersTests(unittest.TestCase):
    def test_allows_future_expiry(self):
        future = datetime.now() + timedelta(days=5)
        self.assertTrue(main._expiry_allowed_for_edit(future, None))

    def test_allows_expired_subscriber_when_expiry_unchanged(self):
        past = datetime.now() - timedelta(days=10)
        self.assertTrue(main._expiry_allowed_for_edit(past, past))
        self.assertTrue(main._expiry_allowed_for_edit(past.replace(hour=0, minute=0, second=0), past, date_only=True))

    def test_rejects_backdating_to_different_past_date(self):
        old_past = datetime.now() - timedelta(days=10)
        other_past = datetime.now() - timedelta(days=20)
        self.assertFalse(main._expiry_allowed_for_edit(other_past, old_past))
        self.assertFalse(main._expiry_allowed_for_edit(other_past, old_past, date_only=True))

    def test_update_subscriber_clears_router_when_requested(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [("subscriber1", "pppoe"), ("plan_2",)]

            def execute(self, query, params=None):
                self.calls.append((query, params))

            def fetchone(self):
                return self.rows.pop(0)

        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.committed = False

            def cursor(self):
                return self.cur

            def commit(self):
                self.committed = True

            def rollback(self):
                pass

            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            radius_store.update_subscriber(
                7, "Subscriber One", 2, datetime(2027, 2, 1),
                service_type="pppoe", clear_router=True,
            )
        self.assertTrue(conn.committed)
        update_sql, update_params = conn.cur.calls[2]
        self.assertIn("router_id=NULL", update_sql)
        self.assertEqual(len(update_params), 8)


class ReleaseDetailsAssetTests(unittest.TestCase):
    def test_release_details_are_rendered_in_update_panel(self):
        script = (ROOT / "app" / "static" / "dashboard-integration.js").read_text(encoding="utf-8")
        self.assertIn("rmpGithubReleaseDetails", script)
        self.assertIn("releaseDetailsHtml()", script)
        self.assertIn("freeradius_restarted === false", script)

    def test_readme_defaults_to_main_and_has_no_literal_newlines(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("\\n\\n", readme)
        self.assertIn("`main`", readme)


if __name__ == "__main__":
    unittest.main()
