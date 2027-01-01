import os
import unittest
from unittest.mock import patch

from app.routeros import RouterOSClient


class RouterOSClientTests(unittest.TestCase):
    def test_requires_https(self):
        with self.assertRaises(ValueError):
            RouterOSClient("http://192.0.2.1", "api", "secret")

    def test_rejects_embedded_credentials(self):
        with self.assertRaises(ValueError):
            RouterOSClient("https://user:pass@192.0.2.1", "api", "secret")

    def test_rest_base_url(self):
        client = RouterOSClient("https://192.0.2.1:8443/", "api", "secret")
        self.assertEqual(client.base_url, "https://192.0.2.1:8443/rest")


if __name__ == "__main__":
    unittest.main()
