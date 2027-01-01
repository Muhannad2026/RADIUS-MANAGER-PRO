import unittest
from datetime import datetime
from decimal import Decimal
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


    def test_usage_reset_refuses_while_accounting_session_is_open(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [
                    {"username": "subscriber1"},
                    {"active_sessions": 1},
                ]
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.rows.pop(0)

        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.committed = False
                self.rolled_back = False
            def cursor(self, dictionary=False):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                self.rolled_back = True
            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            with self.assertRaises(RuntimeError):
                radius_store.reset_subscriber_usage(7)
        self.assertFalse(conn.committed)
        self.assertTrue(conn.rolled_back)
        self.assertIn("acctstoptime IS NULL", conn.cur.calls[1][0])

    def test_usage_reset_succeeds_after_accounting_session_is_closed(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [
                    {"username": "subscriber1"},
                    {"active_sessions": 0},
                ]
                self.rowcount = 1
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.rows.pop(0)

        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.committed = False
            def cursor(self, dictionary=False):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                pass
            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            radius_store.reset_subscriber_usage(7)
        self.assertTrue(conn.committed)
        self.assertIn("usage_reset_at=NOW()", conn.cur.calls[2][0])


    def test_renewal_refuses_open_accounting_session_without_committing(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [
                    {"username": "subscriber1", "expires_at": datetime(2027, 1, 1),
                     "validity_days": 30, "price": 5000},
                    {"active_sessions": 1},
                ]
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.rows.pop(0)

        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.committed = False
                self.rolled_back = False
            def cursor(self, dictionary=False):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                self.rolled_back = True
            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            with self.assertRaises(RuntimeError):
                radius_store.renew_subscriber_with_invoice(7)
        self.assertFalse(conn.committed)
        self.assertTrue(conn.rolled_back)
        self.assertEqual(len(conn.cur.calls), 2)
        self.assertIn("acctstoptime IS NULL", conn.cur.calls[1][0])

    def test_renewal_resets_usage_and_creates_invoice_in_same_transaction(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [
                    {"username": "subscriber1", "expires_at": datetime(2027, 1, 1),
                     "validity_days": 30, "price": 5000},
                    {"active_sessions": 0},
                ]
                self.lastrowid = 91
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.rows.pop(0)

        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.committed = False
            def cursor(self, dictionary=False):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                pass
            def close(self):
                pass

        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            result = radius_store.renew_subscriber_with_invoice(7)
        self.assertTrue(conn.committed)
        self.assertEqual(result["invoice_id"], 91)
        self.assertEqual(result["invoice_amount"], 5000.0)
        update = next(query for query, _ in conn.cur.calls if "usage_reset_at=NOW()" in query)
        self.assertIn("enabled=1", update)
        self.assertTrue(any("INSERT INTO rmp_invoices" in query for query, _ in conn.cur.calls))



class InvoiceMoneyTests(unittest.TestCase):
    def test_money_amount_uses_two_decimal_places_and_rejects_non_finite_values(self):
        self.assertEqual(radius_store._money_amount("10.235", "amount"), Decimal("10.24"))
        for value in ("NaN", "Infinity", "not-a-number", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    radius_store._money_amount(value, "amount")

    def test_create_invoice_passes_decimal_values_to_database(self):
        class Cursor:
            lastrowid = 44
            def __init__(self):
                self.calls = []
            def execute(self, query, params=None):
                self.calls.append((query, params))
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
            invoice_id = radius_store.create_invoice(7, "100.10", "20.05")
        self.assertEqual(invoice_id, 44)
        self.assertTrue(conn.committed)
        params = conn.cur.calls[0][1]
        self.assertEqual(params[1:3], (Decimal("100.10"), Decimal("20.05")))

    def test_payment_rejects_overpayment_and_missing_invoice(self):
        class Cursor:
            def __init__(self, row):
                self.row = row
                self.calls = []
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.row
        class Connection:
            def __init__(self, row):
                self.cur = Cursor(row)
                self.committed = False
                self.rolled_back = False
            def cursor(self):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                self.rolled_back = True
            def close(self):
                pass
        for row, amount in (((Decimal("100.00"), Decimal("20.00")), "80.01"), (None, "10.00")):
            conn = Connection(row)
            with patch.object(radius_store, "connection", return_value=conn):
                with self.assertRaises(ValueError):
                    radius_store.record_invoice_payment(9, amount)
            self.assertFalse(conn.committed)
            self.assertTrue(conn.rolled_back)
            self.assertEqual(len(conn.cur.calls), 1)

    def test_payment_uses_decimal_arithmetic(self):
        class Cursor:
            def __init__(self):
                self.calls = []
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return (Decimal("100.10"), Decimal("20.05"))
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
            remaining = radius_store.record_invoice_payment(9, "30.05")
        self.assertEqual(remaining, 50.0)
        self.assertEqual(conn.cur.calls[1][1], (Decimal("30.05"), 9))
        self.assertTrue(conn.committed)



class SubscriberServiceChangeTests(unittest.TestCase):
    def test_service_type_change_refuses_open_accounting_session(self):
        class Cursor:
            def __init__(self):
                self.calls = []
                self.rows = [("subscriber1", "pppoe"), (1,)]
            def execute(self, query, params=None):
                self.calls.append((query, params))
            def fetchone(self):
                return self.rows.pop(0)
        class Connection:
            def __init__(self):
                self.cur = Cursor()
                self.rolled_back = False
                self.committed = False
            def cursor(self):
                return self.cur
            def commit(self):
                self.committed = True
            def rollback(self):
                self.rolled_back = True
            def close(self):
                pass
        conn = Connection()
        with patch.object(radius_store, "connection", return_value=conn):
            with self.assertRaises(RuntimeError):
                radius_store.update_subscriber(
                    7, "Subscriber One", 2, datetime(2027, 2, 1),
                    service_type="hotspot",
                )
        self.assertTrue(conn.rolled_back)
        self.assertFalse(conn.committed)
        self.assertEqual(len(conn.cur.calls), 2)
        self.assertIn("acctstoptime IS NULL", conn.cur.calls[1][0])



class PlanValidationTests(unittest.TestCase):
    def test_quota_conversion_preserves_decimal_precision(self):
        self.assertEqual(radius_store._data_limit_bytes("0.1GB"), 100_000_000)
        self.assertEqual(radius_store._data_limit_bytes("1.25GiB"), 1_342_177_280)

    def test_plan_integer_fields_reject_fractional_values(self):
        for value, field in ((2.5, "plan price"), (1.2, "device count"), (30.5, "validity days")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    radius_store._integer_value(value, field)

    def test_create_and_update_plan_reject_fractional_fields_before_database_access(self):
        with patch.object(radius_store, "connection") as connect:
            with self.assertRaises(ValueError):
                radius_store.save_plan("Plan A", "5M/2M", 30.5)
            with self.assertRaises(ValueError):
                radius_store.update_plan(7, "Plan A", "5M/2M", 30, price=10.5)
            with self.assertRaises(ValueError):
                radius_store.update_plan(7, "Plan A", "5M/2M", 30, devices=1.5)
            connect.assert_not_called()

    def test_plan_integer_fields_accept_numeric_strings(self):
        self.assertEqual(radius_store._integer_value("30", "validity days"), 30)
        self.assertEqual(radius_store._integer_value("5000", "plan price"), 5000)


if __name__ == "__main__":
    unittest.main()
