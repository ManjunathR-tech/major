import logging
import os
import threading
import time

from gateway.config import Config
from gateway.serial_reader import run_serial_loop
from gateway.storage import AccidentStore
from gateway.uploader import upload_one_due_event


def _upload_loop(config: Config, store: AccidentStore) -> None:
    while True:
        try:
            upload_one_due_event(store, config.api_url, config.api_key)
        except OSError:
            logging.exception("Unexpected local storage or upload error")
        time.sleep(config.upload_interval_seconds)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = Config.from_environment()
    if config.baud_rate <= 0:
        raise ValueError("BAUD_RATE must be positive")
    if config.reconnect_seconds <= 0 or config.upload_interval_seconds <= 0:
        raise ValueError("RECONNECT_SECONDS and UPLOAD_INTERVAL_SECONDS must be positive")

    store = AccidentStore(config.database_path)
    threading.Thread(
        target=_upload_loop,
        args=(config, store),
        name="accident-uploader",
        daemon=True,
    ).start()
    logging.info("Gateway ready; database: %s", config.database_path)
    run_serial_loop(config, store)


if __name__ == "__main__":
    main()
