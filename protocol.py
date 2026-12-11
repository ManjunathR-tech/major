import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone


_ACCIDENT_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PRIORITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}


@dataclass(frozen=True)
class AccidentEvent:
    accident_id: str
    latitude: float
    longitude: float
    priority: str
    received_at: str
    raw_message: str

    def to_payload(self) -> dict[str, str | float]:
        return {
            "accident_id": self.accident_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "priority": self.priority,
            "timestamp": self.received_at,
        }


@dataclass(frozen=True)
class SensorReading:
    vibration: int
    distance_cm: float
    latitude: float
    longitude: float
    gps_status: str

    def to_payload(self) -> dict[str, int | float | str]:
        return {
            "vibration": self.vibration,
            "distance_cm": self.distance_cm,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "gps_status": self.gps_status,
            "source": "raspberry_pi",
        }


class MessageError(ValueError):
    """Raised when an Arduino serial message is malformed or out of range."""


def parse_sensor_message(line: str) -> SensorReading:
    raw_message = line.strip()
    fields = raw_message.split(",")
    if len(fields) != 6 or fields[0].strip().upper() != "DATA":
        raise MessageError(
            "expected DATA,<vibration>,<distance_cm>,<latitude>,<longitude>,<gps_status>"
        )

    vibration_text = fields[1].strip()
    if vibration_text not in {"0", "1"}:
        raise MessageError("vibration must be 0 or 1")
    vibration = int(vibration_text)

    try:
        distance_cm = float(fields[2].strip())
        latitude = float(fields[3].strip())
        longitude = float(fields[4].strip())
    except ValueError as exc:
        raise MessageError("distance and coordinates must be numbers") from exc

    if not math.isfinite(distance_cm) or distance_cm < 0:
        raise MessageError("distance must be a finite non-negative number")
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise MessageError("latitude must be between -90 and 90")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise MessageError("longitude must be between -180 and 180")

    gps_status = fields[5].strip().upper()
    if gps_status not in {"VALID", "INVALID"}:
        raise MessageError("GPS status must be VALID or INVALID")

    return SensorReading(
        vibration=vibration,
        distance_cm=distance_cm,
        latitude=latitude,
        longitude=longitude,
        gps_status=gps_status,
    )


def parse_accident_message(line: str) -> AccidentEvent:
    raw_message = line.strip()
    fields = raw_message.split(",")
    if len(fields) != 5 or fields[0].strip().upper() != "ACCIDENT":
        raise MessageError("expected ACCIDENT,<id>,<latitude>,<longitude>,<priority>")

    accident_id = fields[1].strip()
    if not _ACCIDENT_ID.fullmatch(accident_id):
        raise MessageError("accident ID must be 1-64 letters, digits, dots, underscores or hyphens")

    try:
        latitude = float(fields[2].strip())
        longitude = float(fields[3].strip())
    except ValueError as exc:
        raise MessageError("latitude and longitude must be numbers") from exc

    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise MessageError("latitude must be between -90 and 90")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise MessageError("longitude must be between -180 and 180")

    priority = fields[4].strip().upper()
    if priority not in _PRIORITIES:
        raise MessageError(f"priority must be one of {', '.join(sorted(_PRIORITIES))}")

    return AccidentEvent(
        accident_id=accident_id,
        latitude=latitude,
        longitude=longitude,
        priority=priority,
        received_at=datetime.now(timezone.utc).isoformat(),
        raw_message=raw_message,
    )
