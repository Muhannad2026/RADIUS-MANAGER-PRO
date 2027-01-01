import unittest
from unittest.mock import MagicMock, patch

from app import main
from app.routeros import RouterOSError


class SubscriberSessionDisconnectTests(unittest.TestCase):
    def setUp(self):
        self.subscriber = {
            "id": 7,
            "username": "subscriber1",
            "service_type": "pppoe",
            "router_id": 2,
        }
        self.router = {"id": 2, "shortname": "router-1"}

    @patch.object(main, "RouterOSClient")
    @patch.object(main.radius_store, "get_routeros_credentials")
    @patch.object(main.radius_store, "list_managed_routers")
    @patch.object(main.radius_store, "list_subscribers")
    def test_disconnects_every_matching_session(
        self, subscribers, routers, credentials, client_class
    ):
        subscribers.return_value = [self.subscriber]
        routers.return_value = [self.router]
        credentials.return_value = {
            "rest_url": "https://192.0.2.1",
            "api_username": "api",
            "api_password": "secret",
        }
        client = MagicMock()
        client.ppp_active.return_value = [
            {".id": "*1", "name": "subscriber1"},
            {".id": "*2", "name": "another-user"},
            {".id": "*3", "name": "subscriber1"},
        ]
        client_class.return_value = client

        result = main.disconnect_subscriber_session(7)

        self.assertTrue(result)
        self.assertEqual(
            [call.args for call in client.disconnect.call_args_list],
            [("pppoe", "*1"), ("pppoe", "*3")],
        )

    @patch.object(main, "RouterOSClient")
    @patch.object(main.radius_store, "get_routeros_credentials")
    @patch.object(main.radius_store, "list_managed_routers")
    @patch.object(main.radius_store, "list_subscribers")
    def test_returns_false_when_no_matching_session_exists(
        self, subscribers, routers, credentials, client_class
    ):
        subscribers.return_value = [self.subscriber]
        routers.return_value = [self.router]
        credentials.return_value = {
            "rest_url": "https://192.0.2.1",
            "api_username": "api",
            "api_password": "secret",
        }
        client = MagicMock()
        client.ppp_active.return_value = [{".id": "*1", "name": "another-user"}]
        client_class.return_value = client

        self.assertFalse(main.disconnect_subscriber_session(7))
        client.disconnect.assert_not_called()

    @patch.object(main.radius_store, "list_managed_routers", return_value=[])
    @patch.object(main.radius_store, "list_subscribers")
    def test_requires_at_least_one_managed_router(self, subscribers, routers):
        subscribers.return_value = [self.subscriber]
        with self.assertRaises(RouterOSError):
            main.disconnect_subscriber_session(7)


if __name__ == "__main__":
    unittest.main()
