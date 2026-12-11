import logging
import time

import serial
from serial.tools import list_ports

from gateway.config import Config
from gateway.protocol import MessageError, parse_accident_message, parse_sensor_message
from gateway.storage import AccidentStore
from gateway.uploader import publish_vehicle_telemetry

logger = logging.getLogger(__name__)


def detect_serial_port(ports=None) -> str:
    ports = list(list_ports.comports() if ports is None else ports)
    if not ports:
        raise RuntimeError("no serial devices found; connect the Arduino or set SERIAL_PORT")

    usb_ports = [
        port
        for port in ports
        if port.device.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
        or "VID:PID=" in (port.hwid or "").upper()
    ]
    candidates = usb_ports or ports
    if len(candidates) == 1:
        return candidates[0].device
    available = ", ".join(
        f"{port.device} ({port.description})" for port in candidates
    )
    raise RuntimeError(f"multiple serial devices found; set SERIAL_PORT. Available: {available}")


def run_serial_loop(config: Config, store: AccidentStore) -> None:
    while True:
        port = config.serial_port
        try:
            available_ports = list(list_ports.comports())
            if port is None or not any(
                available_port.device == port for available_port in available_ports
            ):
                detected_port = detect_serial_port(available_ports)
                if port is not None and detected_port != port:
                    logger.warning(
                        "Configured serial port %s is unavailable; using detected USB port %s",
                        port,
                        detected_port,
                    )
                port = detected_port
            logger.info("Opening Arduino serial port %s at %s baud", port, config.baud_rate)
            with serial.Serial(port, config.baud_rate, timeout=1) as connection:
                while True:
                    raw_line = connection.readline()
                    if not raw_line:
                        continue
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    if line.split(",", 1)[0].strip().upper() == "DATA":
                        try:
                            reading = parse_sensor_message(line)
                        except MessageError as exc:
                            logger.warning("Ignoring invalid serial message %r: %s", line, exc)
                            continue

                        logger.info(
                            "Received sensor data: vibration=%s distance=%.2f cm GPS=%s "
                            "(%.6f, %.6f)",
                            reading.vibration,
                            reading.distance_cm,
                            reading.gps_status,
                            reading.latitude,
                            reading.longitude,
                        )
                        try:
                            publish_vehicle_telemetry(config.website_url, reading)
                        except (OSError, RuntimeError) as exc:
                            logger.error("Could not publish vehicle telemetry: %s", exc)
                        else:
                            if reading.gps_status == "VALID":
                                logger.info(
                                    "Published valid vehicle GPS location: %.6f, %.6f",
                                    reading.latitude,
                                    reading.longitude,
                                )
                            else:
                                logger.info(
                                    "GPS fix invalid; retaining the last valid vehicle location"
                                )
                        continue

                    try:
                        event = parse_accident_message(line)
                    except MessageError as exc:
                        logger.warning("Ignoring invalid serial message %r: %s", line, exc)
                        continue

                    if store.record_accident(event):
                        logger.info(
                            "Recorded accident %s (%s) at %.6f, %.6f",
                            event.accident_id,
                            event.priority,
                            event.latitude,
                            event.longitude,
                        )
                    else:
                        logger.info("Ignoring duplicate accident %s", event.accident_id)
        except (serial.SerialException, OSError, RuntimeError) as exc:
            logger.error("Serial connection unavailable: %s", exc)
            time.sleep(config.reconnect_seconds)
