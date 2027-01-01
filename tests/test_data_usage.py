import unittest
from unittest.mock import patch

from app import radius_store
from app.radius_store import _data_limit_bytes


class DataLimitParsingTests(unittest.TestCase):
    def test_unlimited_values(self):
        for value in ("", None, "غير محدود", "unlimited", "0"):
            with self.subTest(value=value):
                self.assertIsNone(_data_limit_bytes(value))

    def test_decimal_units(self):
        self.assertEqual(_data_limit_bytes("50GB"), 50_000_000_000)
        self.assertEqual(_data_limit_bytes("1.5 TB"), 1_500_000_000_000)

    def test_binary_units(self):
        self.assertEqual(_data_limit_bytes("2GiB"), 2 * 1024 ** 3)
        self.assertEqual(_data_limit_bytes("512MiB"), 512 * 1024 ** 2)

    def test_bare_number_means_bytes(self):
        self.assertEqual(_data_limit_bytes("1024"), 1024)

    def test_rejects_invalid_or_out_of_range_values(self):
        for value in ("-1GB", "10PB", "abc", "0.0GB", "999999999999999999999TB"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _data_limit_bytes(value)

    def test_usage_query_includes_input_output_and_gigawords_since_reset(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [
                    {"id": 7, "username": "subscriber1", "enabled": 1,
                     "service_type": "pppoe", "router_id": 2,
                     "usage_reset_at": "2027-01-01 00:00:00", "data_limit": "1GB"},
                    {"used_bytes": 1_500_000_000},
                ]
                self.index = 0

            def execute(self, query, params=None):
                self.calls.append((query, params))

            def fetchall(self):
                row = self.rows[self.index]
                self.index += 1
                return [row] if self.index == 1 else []

            def fetchone(self):
                return self.rows[1]

        class Connection:
            def __init__(self):
                self.cur = Cursor()

            def cursor(self, dictionary=False):
                return self.cur

            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            result = radius_store.list_subscriber_usage()

        self.assertEqual(result[0]["used_bytes"], 1_500_000_000)
        self.assertTrue(result[0]["over_limit"])
        self.assertEqual(result[0]["usage_percent"], 100.0)
        usage_sql, params = conn.cur.calls[1]
        self.assertIn("acctinputgigawords", usage_sql)
        self.assertIn("acctoutputgigawords", usage_sql)
        self.assertIn("acctstarttime >= %s", usage_sql)
        self.assertEqual(params, ("subscriber1", "2027-01-01 00:00:00"))


if __name__ == "__main__":
    unittest.main()
