import json
import logging
import urllib.error
import urllib.request

from gateway.protocol import SensorReading
from gateway.storage import AccidentStore

logger = logging.getLogger(__name__)


def publish_vehicle_telemetry(website_url: str, reading: SensorReading) -> None:
    request = urllib.request.Request(
        f"{website_url}/api/map/location",
        data=json.dumps(reading.to_payload()).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        if not 200 <= response.status < 300:
            raise urllib.error.HTTPError(
                request.full_url,
                response.status,
                "unexpected HTTP status",
                response.headers,
                None,
            )


def upload_one_due_event(
    store: AccidentStore,
    api_url: str | None,
    api_key: str | None,
) -> bool:
    """Attempt one due upload. Returns True if an event was attempted."""
    if not api_url:
        return False

    item = store.get_due_upload()
    if item is None:
        return False

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        f"{api_url}/api/accidents",
        data=json.dumps(item["payload"]).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            if not 200 <= response.status < 300:
                raise urllib.error.HTTPError(
                    request.full_url, response.status, "unexpected HTTP status", response.headers, None
                )
    except urllib.error.HTTPError as exc:
        retry_after = min(300, 2 ** min(item["attempts"] + 1, 8))
        store.mark_upload_failed(
            item["accident_id"],
            f"HTTP {exc.code}: {exc.reason}",
            retry_after,
        )
        logger.warning("Upload failed for %s: HTTP %s", item["accident_id"], exc.code)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        retry_after = min(300, 2 ** min(item["attempts"] + 1, 8))
        store.mark_upload_failed(item["accident_id"], str(exc), retry_after)
        logger.warning("Upload failed for %s: %s", item["accident_id"], exc)
    else:
        store.mark_uploaded(item["accident_id"])
        logger.info("Uploaded accident %s", item["accident_id"])
    return True
