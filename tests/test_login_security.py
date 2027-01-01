import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import main


class LoginRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "auth-test.db"
        self.path_patch = patch.object(main, "DB_PATH", self.db_path)
        self.path_patch.start()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def test_locks_after_five_failed_attempts(self):
        for attempt in range(1, main.LOGIN_MAX_ATTEMPTS):
            self.assertEqual(main.record_failed_login("192.0.2.10", now=1000 + attempt), 0)
        self.assertEqual(
            main.record_failed_login("192.0.2.10", now=1005),
            main.LOGIN_LOCKOUT_SECONDS,
        )
        self.assertGreater(main.login_lockout_remaining("192.0.2.10", now=1006), 0)

    def test_lockout_expires_after_fifteen_minutes(self):
        for attempt in range(main.LOGIN_MAX_ATTEMPTS):
            main.record_failed_login("192.0.2.11", now=2000 + attempt)
        self.assertEqual(
            main.login_lockout_remaining(
                "192.0.2.11", now=2000 + main.LOGIN_LOCKOUT_SECONDS + 5
            ),
            0,
        )

    def test_successful_login_reset_clears_attempts(self):
        main.record_failed_login("192.0.2.12", now=3000)
        main.record_failed_login("192.0.2.12", now=3001)
        main.clear_login_failures("192.0.2.12")
        self.assertEqual(main.login_lockout_remaining("192.0.2.12", now=3002), 0)

    def test_attempts_are_isolated_by_client_ip(self):
        for attempt in range(main.LOGIN_MAX_ATTEMPTS):
            main.record_failed_login("192.0.2.13", now=4000 + attempt)
        self.assertEqual(main.login_lockout_remaining("192.0.2.14", now=4006), 0)


if __name__ == "__main__":
    unittest.main()
