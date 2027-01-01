#!/usr/bin/env python3
"""Enforce subscriber expiry and data quotas, then disconnect active RouterOS sessions."""
import logging

from app import radius_store
from app.routeros import RouterOSClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("rmp-expiration")


def disconnect_enforced_subscriber(subscriber, routers):
    username = str(subscriber["username"])
    service = subscriber.get("service_type") or "pppoe"
    disconnected = 0
    for router in routers:
        if subscriber.get("router_id") and int(router["id"]) != int(subscriber["router_id"]):
            continue
        credentials = radius_store.get_routeros_credentials(router["id"])
        if not credentials:
            logger.warning(
                "Router %s has no RouterOS management credentials; disconnect is pending",
                router["id"],
            )
            continue
        try:
            client = RouterOSClient(
                credentials["rest_url"],
                credentials["api_username"],
                credentials["api_password"],
            )
            sessions = client.ppp_active() if service == "pppoe" else client.hotspot_active()
            for session in sessions:
                active_username = str(session.get("name") or session.get("user") or "")
                item_id = str(session.get(".id") or "")
                if active_username == username and item_id:
                    client.disconnect(service, item_id)
                    disconnected += 1
        except Exception:
            # Keep the subscriber rejected in RADIUS; the next timer run retries
            # disconnection for expired, already-disabled subscribers.
            logger.exception("Could not disconnect expired subscriber %s on router %s", username, router["id"])
    return disconnected


def main():
    newly_expired = radius_store.expire_due_subscribers()
    # Retry disconnects on subsequent runs if a router was temporarily offline.
    pending = radius_store.list_expired_disabled_subscribers()
    over_limit = radius_store.list_over_limit_subscribers()
    for subscriber in over_limit:
        if subscriber.get("enabled"):
            radius_store.set_subscriber_enabled(int(subscriber["id"]), False)
        logger.info(
            "Data limit reached for subscriber %s: used=%s limit=%s",
            subscriber["username"], subscriber["used_bytes"], subscriber["data_limit_bytes"],
        )
    by_id = {int(item["id"]): item for item in newly_expired}
    by_id.update({int(item["id"]): item for item in pending})
    by_id.update({int(item["id"]): item for item in over_limit})
    if not by_id:
        logger.info("No subscribers require expiry or quota enforcement")
        return
    routers = radius_store.list_managed_routers()
    for subscriber in by_id.values():
        count = disconnect_enforced_subscriber(subscriber, routers)
        logger.info(
            "Subscriber enforcement %s: disconnected sessions=%s",
            subscriber["username"],
            count,
        )


if __name__ == "__main__":
    main()
