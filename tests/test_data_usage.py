import unittest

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


if __name__ == "__main__":
    unittest.main()
