import unittest

from app.radius_store import _data_limit_bytes


class DataQuotaParserTests(unittest.TestCase):
    def test_unlimited_values(self):
        self.assertIsNone(_data_limit_bytes("غير محدود"))
        self.assertIsNone(_data_limit_bytes("unlimited"))
        self.assertIsNone(_data_limit_bytes("0"))

    def test_decimal_gigabytes(self):
        self.assertEqual(_data_limit_bytes("50GB"), 50_000_000_000)
        self.assertEqual(_data_limit_bytes("1.5 GB"), 1_500_000_000)

    def test_binary_gibibytes(self):
        self.assertEqual(_data_limit_bytes("2GiB"), 2 * 1024 ** 3)

    def test_invalid_quota_is_rejected(self):
        with self.assertRaises(ValueError):
            _data_limit_bytes("some data")


if __name__ == "__main__":
    unittest.main()
