import math
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

from website.database import connection, set_state


map_location_bp = Blueprint("map_location", __name__)
_ALLOWED_SOURCES = {"test", "raspberry_pi"}
_SENSOR_FIELDS = {"vibration", "distance_cm", "gps_status"}


def _validate_location(payload):
    if not isinstance(payload, dict):
        raise ValueError("A JSON object with latitude and longitude is required.")
    if isinstance(payload.get("latitude"), bool) or isinstance(payload.get("longitude"), bool):
        raise ValueError("Latitude and longitude must be numeric.")
    try:
        latitude = float(payload["latitude"])
        longitude = float(payload["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Latitude and longitude must be numeric.") from exc
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise ValueError("Coordinates are out of range.")

    source = payload.get("source", "test")
    if not isinstance(source, str) or source not in _ALLOWED_SOURCES:
        raise ValueError("source must be 'test' or 'raspberry_pi'.")

    telemetry = None
    if _SENSOR_FIELDS.intersection(payload):
        if not _SENSOR_FIELDS.issubset(payload):
            raise ValueError("vibration, distance_cm and gps_status must be provided together.")
        vibration = payload["vibration"]
        if isinstance(vibration, bool) or not isinstance(vibration, int) or vibration not in (0, 1):
            raise ValueError("vibration must be 0 or 1.")
        if isinstance(payload["distance_cm"], bool):
            raise ValueError("distance_cm must be a non-negative number.")
        try:
            distance_cm = float(payload["distance_cm"])
        except (TypeError, ValueError) as exc:
            raise ValueError("distance_cm must be a non-negative number.") from exc
        if not math.isfinite(distance_cm) or distance_cm < 0:
            raise ValueError("distance_cm must be a non-negative number.")
        gps_status = payload["gps_status"]
        if not isinstance(gps_status, str) or gps_status.upper() not in {"VALID", "INVALID"}:
            raise ValueError("gps_status must be VALID or INVALID.")
        telemetry = {
            "vibration": vibration,
            "distance_cm": distance_cm,
            "gps_status": gps_status.upper(),
        }
    return latitude, longitude, source, telemetry


@map_location_bp.get("/api/map/location")
def get_map_location():
    with connection() as conn:
        row = conn.execute(
            "SELECT latitude, longitude, source, received_at "
            "FROM live_map_location WHERE id = 1"
        ).fetchone()
    return jsonify(location=dict(row) if row else None)


@map_location_bp.post("/api/map/location")
def update_map_location():
    try:
        latitude, longitude, source, telemetry = _validate_location(
            request.get_json(silent=True)
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    received_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with connection() as conn:
        if telemetry is not None:
            conn.execute(
                """
                UPDATE vehicle
                SET vibration = ?, distance_cm = ?, gps_status = ?, sensor_update = ?
                WHERE vehicle_id = 'VEHICLE_01'
                """,
                (
                    telemetry["vibration"],
                    telemetry["distance_cm"],
                    telemetry["gps_status"],
                    received_at,
                ),
            )

        gps_valid = telemetry is None or telemetry["gps_status"] == "VALID"
        if source == "raspberry_pi":
            set_state(conn, "simulation_running", "0")
        if gps_valid:
            conn.execute(
                """
                UPDATE vehicle
                SET latitude = ?, longitude = ?, location_source = ?, last_update = ?
                WHERE vehicle_id = 'VEHICLE_01'
                """,
                (latitude, longitude, source, received_at),
            )
            conn.execute(
                """
                INSERT INTO live_map_location(id, latitude, longitude, source, received_at)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    source = excluded.source,
                    received_at = excluded.received_at
                """,
                (latitude, longitude, source, received_at),
            )
        location_row = conn.execute(
            "SELECT latitude, longitude, source, received_at "
            "FROM live_map_location WHERE id = 1"
        ).fetchone()
    return jsonify(
        location=dict(location_row) if location_row else None,
        gps_status=telemetry["gps_status"] if telemetry else "VALID",
        telemetry=telemetry,
    )
