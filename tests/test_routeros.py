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

    def test_disconnect_uses_correct_service_endpoint(self):
        client = RouterOSClient("https://192.0.2.1", "api", "secret")
        with patch.object(client, "request", return_value=None) as request:
            client.disconnect("pppoe", "*A1")
            request.assert_called_once_with("DELETE", "ppp/active/*A1")
        with patch.object(client, "request", return_value=None) as request:
            client.disconnect("hotspot", "*B2")
            request.assert_called_once_with("DELETE", "ip/hotspot/active/*B2")

    def test_disconnect_rejects_unknown_service_and_empty_id(self):
        client = RouterOSClient("https://192.0.2.1", "api", "secret")
        with self.assertRaises(ValueError):
            client.disconnect("unknown", "*A1")
        with self.assertRaises(ValueError):
            client.disconnect("pppoe", "")


if __name__ == "__main__":
    unittest.main()
