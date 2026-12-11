import tempfile
import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gateway.protocol import (
    MessageError,
    parse_accident_message,
    parse_sensor_message,
)
from gateway.config import Config
from gateway.serial_reader import detect_serial_port, run_serial_loop
from gateway.storage import AccidentStore
from gateway.uploader import publish_vehicle_telemetry
import serial


class ProtocolTests(unittest.TestCase):
    def test_parses_valid_accident_line(self):
        event = parse_accident_message("ACCIDENT,001,12.2958,76.6394,HIGH")
        self.assertEqual(event.accident_id, "001")
        self.assertEqual(event.latitude, 12.2958)
        self.assertEqual(event.longitude, 76.6394)
        self.assertEqual(event.priority, "HIGH")
        self.assertIn("timestamp", event.to_payload())

    def test_rejects_invalid_coordinates_and_priority(self):
        for line in (
            "ACCIDENT,001,91,76.6394,HIGH",
            "ACCIDENT,001,12.2,181,HIGH",
            "ACCIDENT,001,12.2,76.6,URGENT",
            "ACCIDENT,001,north,76.6,HIGH",
        ):
            with self.subTest(line=line), self.assertRaises(MessageError):
                parse_accident_message(line)

    def test_parses_sensor_message(self):
        reading = parse_sensor_message("DATA,1,86.00,12.296619,76.638397,VALID")
        self.assertEqual(reading.vibration, 1)
        self.assertEqual(reading.distance_cm, 86.0)
        self.assertEqual((reading.latitude, reading.longitude), (12.296619, 76.638397))
        self.assertEqual(reading.gps_status, "VALID")
        self.assertEqual(reading.to_payload()["source"], "raspberry_pi")

    def test_accepts_invalid_gps_fix_without_treating_it_as_a_valid_fix(self):
        reading = parse_sensor_message("DATA,0,99.00,0,0,INVALID")
        self.assertEqual(reading.gps_status, "INVALID")

    def test_rejects_malformed_sensor_data_and_out_of_range_coordinates(self):
        for line in (
            "DATA,2,86,12.3,76.6,VALID",
            "DATA,0,-1,12.3,76.6,VALID",
            "DATA,0,nan,12.3,76.6,VALID",
            "DATA,0,8,91,76.6,VALID",
            "DATA,0,8,12.3,181,VALID",
            "DATA,0,8,12.3,76.6,NO_FIX",
            "DATA,0,8,12.3,76.6",
        ):
            with self.subTest(line=line), self.assertRaises(MessageError):
                parse_sensor_message(line)


class WebsitePublisherTests(unittest.TestCase):
    def test_posts_sensor_payload_to_existing_live_map_api(self):
        reading = parse_sensor_message("DATA,1,86.00,12.296619,76.638397,VALID")
        with patch("gateway.uploader.urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.status = 200

            publish_vehicle_telemetry("http://127.0.0.1:5000", reading)

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:5000/api/map/location")
        self.assertEqual(json.loads(request.data), reading.to_payload())


class SerialReaderTests(unittest.TestCase):
    def test_detects_unique_usb_serial_port_when_other_uart_ports_exist(self):
        ports = (
            SimpleNamespace(device="/dev/ttyAMA0", description="UART", hwid="n/a"),
            SimpleNamespace(device="/dev/ttyS0", description="UART", hwid="n/a"),
            SimpleNamespace(
                device="/dev/ttyUSB1",
                description="USB Serial",
                hwid="USB VID:PID=1A86:7523",
            ),
        )

        self.assertEqual(detect_serial_port(ports), "/dev/ttyUSB1")

    def test_reconnects_after_serial_error_and_publishes_sensor_line(self):
        class StopLoop(Exception):
            pass

        class DisconnectedSerialConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def readline(self):
                raise serial.SerialException("test disconnect")

        class ReconnectedSerialConnection:
            def __init__(self):
                self.lines = iter((
                    b"DATA,1,86.00,12.296619,76.638397,VALID\n",
                ))

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def readline(self):
                try:
                    return next(self.lines)
                except StopIteration as exc:
                    raise StopLoop() from exc

        with tempfile.TemporaryDirectory() as directory:
            config = Config(
                serial_port="/dev/test-serial",
                baud_rate=9600,
                database_path=Path(directory) / "gateway.sqlite3",
                api_url=None,
                api_key=None,
                website_url="http://127.0.0.1:5000",
                reconnect_seconds=1,
                upload_interval_seconds=1,
            )
            store = AccidentStore(config.database_path)
            with (
                patch(
                    "gateway.serial_reader.list_ports.comports",
                    return_value=(
                        SimpleNamespace(
                            device="/dev/test-serial",
                            description="USB Serial",
                            hwid="USB VID:PID=1A86:7523",
                        ),
                    ),
                ),
                patch(
                    "gateway.serial_reader.serial.Serial",
                    side_effect=(
                        DisconnectedSerialConnection(),
                        ReconnectedSerialConnection(),
                    ),
                ) as serial_open,
                patch("gateway.serial_reader.publish_vehicle_telemetry") as publish,
                patch("gateway.serial_reader.time.sleep"),
                self.assertRaises(StopLoop),
            ):
                run_serial_loop(config, store)

        self.assertEqual(serial_open.call_count, 2)
        publish.assert_called_once()
        self.assertEqual(publish.call_args.args[0], config.website_url)
        self.assertEqual(publish.call_args.args[1].gps_status, "VALID")


class StorageTests(unittest.TestCase):
    def test_records_event_once_and_queues_it_for_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AccidentStore(Path(directory) / "gateway.sqlite3")
            event = parse_accident_message("ACCIDENT,001,12.2958,76.6394,HIGH")

            self.assertTrue(store.record_accident(event))
            self.assertFalse(store.record_accident(event))
            due = store.get_due_upload()

            self.assertEqual(due["accident_id"], "001")
            self.assertEqual(due["payload"]["priority"], "HIGH")
            self.assertEqual(store.get_accident("001")["upload_status"], "pending")

    def test_successful_upload_removes_outbox_item(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AccidentStore(Path(directory) / "gateway.sqlite3")
            event = parse_accident_message("ACCIDENT,002,0,0,MEDIUM")
            store.record_accident(event)

            store.mark_uploaded("002")

            self.assertIsNone(store.get_due_upload())
            self.assertEqual(store.get_accident("002")["upload_status"], "uploaded")


if __name__ == "__main__":
    unittest.main()
