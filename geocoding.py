import json
import math
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
REQUEST_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_RESULTS = 8
_COORDINATE_QUERY = re.compile(
    r"^\s*(?:lat(?:itude)?\s*[:=]\s*)?"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
    r"\s*(?:,|\s)\s*"
    r"(?:lon(?:gitude)?\s*[:=]\s*)?"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$",
    re.IGNORECASE,
)


class PlaceSearchError(Exception):
    pass


def fetch_reverse_place(latitude, longitude):
    parameters = urlencode({
        "lat": latitude,
        "lon": longitude,
        "format": "jsonv2",
        "addressdetails": 1,
        "zoom": 18,
    })
    request = Request(
        f"{NOMINATIM_REVERSE_URL}?{parameters}",
        headers={
            "Accept": "application/json",
            "User-Agent": "SignalWatchCollegePrototype/0.1 (OpenStreetMap reverse geocoding)",
        },
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise PlaceSearchError(
            f"OpenStreetMap reverse lookup returned HTTP {exc.code}."
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise PlaceSearchError("Could not reach OpenStreetMap reverse lookup.") from exc

    if len(body) > MAX_RESPONSE_BYTES:
        raise PlaceSearchError("OpenStreetMap returned too much reverse lookup data.")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlaceSearchError("OpenStreetMap returned invalid reverse lookup data.") from exc
    if not isinstance(payload, dict):
        raise PlaceSearchError("OpenStreetMap returned an unexpected reverse lookup response.")

    display_name = payload.get("display_name")
    if not isinstance(display_name, str) or not display_name.strip():
        raise PlaceSearchError("OpenStreetMap did not find a place name.")
    return {
        "place_id": str(payload.get("place_id", "")),
        "display_name": display_name.strip(),
        "latitude": latitude,
        "longitude": longitude,
        "category": payload.get("category") or payload.get("type"),
        "type": payload.get("type"),
    }


def parse_coordinate_query(query):
    match = _COORDINATE_QUERY.fullmatch(query)
    if not match:
        return None
    latitude, longitude = map(float, match.groups())
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90.")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180.")
    return latitude, longitude


def fetch_place_results(query):
    parameters = urlencode({
        "q": query,
        "format": "jsonv2",
        "addressdetails": 1,
        "limit": MAX_RESULTS,
    })
    request = Request(
        f"{NOMINATIM_URL}?{parameters}",
        headers={
            "Accept": "application/json",
            "User-Agent": "SignalWatchCollegePrototype/0.1 (OpenStreetMap place search)",
        },
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise PlaceSearchError(
            f"OpenStreetMap place search returned HTTP {exc.code}."
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise PlaceSearchError("Could not reach OpenStreetMap place search.") from exc

    if len(body) > MAX_RESPONSE_BYTES:
        raise PlaceSearchError("OpenStreetMap returned too much place data.")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlaceSearchError("OpenStreetMap returned invalid place data.") from exc
    if not isinstance(payload, list):
        raise PlaceSearchError("OpenStreetMap returned an unexpected place response.")

    results = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        display_name = item.get("display_name")
        if not isinstance(display_name, str) or not display_name.strip():
            continue
        try:
            latitude = float(item["lat"])
            longitude = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            continue
        place_type = item.get("type")
        category = item.get("category") or item.get("class")
        results.append({
            "place_id": str(item.get("place_id", "")),
            "display_name": display_name.strip(),
            "latitude": latitude,
            "longitude": longitude,
            "category": category if isinstance(category, str) else None,
            "type": place_type if isinstance(place_type, str) else None,
        })
        if len(results) >= MAX_RESULTS:
            break
    return results
