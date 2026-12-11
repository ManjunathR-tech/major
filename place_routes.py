import json
import math
import time

from flask import Blueprint, current_app, jsonify, request

from website.database import connection, set_state, state_value
from website.geocoding import (
    PlaceSearchError,
    fetch_place_results,
    fetch_reverse_place,
    parse_coordinate_query,
)


places_bp = Blueprint("places", __name__)
CACHE_TTL_SECONDS = 24 * 60 * 60
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 120
MIN_REQUEST_INTERVAL_SECONDS = 1.0


def _wait_for_nominatim_slot():
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        last_request = float(state_value(conn, "nominatim_last_request", "0"))
        request_slot = max(time.time(), last_request + MIN_REQUEST_INTERVAL_SECONDS)
        set_state(conn, "nominatim_last_request", request_slot)
    delay = request_slot - time.time()
    if delay > 0:
        time.sleep(delay)


@places_bp.get("/api/places/search")
def search_places():
    query = " ".join(request.args.get("q", "").split())
    try:
        coordinates = parse_coordinate_query(query)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if coordinates is not None:
        latitude, longitude = coordinates
        return jsonify(
            results=[{
                "place_id": "coordinates",
                "display_name": f"Coordinates: {latitude:.6f}, {longitude:.6f}",
                "latitude": latitude,
                "longitude": longitude,
                "category": "Coordinates",
                "type": "location",
            }],
            cached=False,
        )
    if not MIN_QUERY_LENGTH <= len(query) <= MAX_QUERY_LENGTH:
        return jsonify(error="Enter a place name between 2 and 120 characters."), 400

    query_key = query.casefold()
    now = time.time()
    with connection() as conn:
        conn.execute(
            "DELETE FROM place_search_cache WHERE fetched_at < ?",
            (now - CACHE_TTL_SECONDS,),
        )
        cached = conn.execute(
            "SELECT results_json FROM place_search_cache WHERE query_key = ?",
            (query_key,),
        ).fetchone()

    if cached is not None:
        return jsonify(results=json.loads(cached["results_json"]), cached=True)

    try:
        _wait_for_nominatim_slot()
        results = fetch_place_results(query)
    except PlaceSearchError as exc:
        current_app.logger.warning("Place search failed: %s", exc)
        return jsonify(error="Place search is temporarily unavailable. Please try again."), 502

    with connection() as conn:
        conn.execute(
            """
            INSERT INTO place_search_cache(query_key, results_json, fetched_at)
            VALUES (?, ?, ?)
            ON CONFLICT(query_key) DO UPDATE SET
                results_json = excluded.results_json,
                fetched_at = excluded.fetched_at
            """,
            (query_key, json.dumps(results), now),
        )
    return jsonify(results=results, cached=False)


@places_bp.get("/api/places/reverse")
def reverse_place():
    try:
        latitude = float(request.args.get("lat", ""))
        longitude = float(request.args.get("lon", ""))
    except (TypeError, ValueError):
        return jsonify(error="lat and lon must be numeric"), 400
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return jsonify(error="Coordinates are out of range"), 400

    query_key = f"reverse:{latitude:.6f},{longitude:.6f}"
    now = time.time()
    with connection() as conn:
        cached = conn.execute(
            "SELECT results_json FROM place_search_cache WHERE query_key = ?",
            (query_key,),
        ).fetchone()
    if cached is not None:
        return jsonify(result=json.loads(cached["results_json"]), cached=True)

    try:
        _wait_for_nominatim_slot()
        result = fetch_reverse_place(latitude, longitude)
    except PlaceSearchError as exc:
        current_app.logger.warning("Reverse place lookup failed: %s", exc)
        return jsonify(error="Place name lookup is temporarily unavailable."), 502

    with connection() as conn:
        conn.execute(
            """
            INSERT INTO place_search_cache(query_key, results_json, fetched_at)
            VALUES (?, ?, ?)
            ON CONFLICT(query_key) DO UPDATE SET
                results_json = excluded.results_json,
                fetched_at = excluded.fetched_at
            """,
            (query_key, json.dumps(result), now),
        )
    return jsonify(result=result, cached=False)
