import sqlite3
from contextlib import contextmanager

from flask import current_app


NODE_SEEDS = (
    ("NODE_01", "North Relay", 12.3045, 76.6510),
    ("NODE_02", "Central Relay", 12.2865, 76.6255),
    ("NODE_03", "East Relay", 12.3120, 76.6320),
)


@contextmanager
def connection():
    database_path = current_app.config["DATABASE"]
    database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(database_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS vehicle (
                vehicle_id TEXT PRIMARY KEY,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                speed_kmh REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'NORMAL',
                communication_status TEXT NOT NULL DEFAULT 'IDLE',
                selected_node_id TEXT,
                last_update TEXT NOT NULL,
                vibration INTEGER,
                distance_cm REAL,
                gps_status TEXT NOT NULL DEFAULT 'UNAVAILABLE',
                location_source TEXT NOT NULL DEFAULT 'simulation',
                sensor_update TEXT
            );

            CREATE TABLE IF NOT EXISTS nodes (
                node_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                online INTEGER NOT NULL DEFAULT 1,
                last_communication TEXT NOT NULL,
                messages_received INTEGER NOT NULL DEFAULT 0,
                ack_responses INTEGER NOT NULL DEFAULT 0,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS communication_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event_type TEXT NOT NULL,
                source TEXT NOT NULL,
                destination TEXT,
                event_id TEXT,
                details TEXT NOT NULL,
                status TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS system_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS place_search_cache (
                query_key TEXT PRIMARY KEY,
                results_json TEXT NOT NULL,
                fetched_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS live_map_location (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('test', 'raspberry_pi')),
                received_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_logs_timestamp
                ON communication_logs(timestamp DESC);
            CREATE INDEX IF NOT EXISTS idx_logs_event_type
                ON communication_logs(event_type);
            """
        )

        vehicle_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(vehicle)")
        }
        for column, definition in (
            ("vibration", "INTEGER"),
            ("distance_cm", "REAL"),
            ("gps_status", "TEXT NOT NULL DEFAULT 'UNAVAILABLE'"),
            ("location_source", "TEXT NOT NULL DEFAULT 'simulation'"),
            ("sensor_update", "TEXT"),
        ):
            if column not in vehicle_columns:
                conn.execute(f"ALTER TABLE vehicle ADD COLUMN {column} {definition}")

        initialized_row = conn.execute(
            "SELECT value FROM system_state WHERE key = 'database_initialized'"
        ).fetchone()
        initialized = initialized_row is not None and initialized_row["value"] == "1"
        now = utc_now()
        vehicle_insert = conn.execute(
            """
            INSERT OR IGNORE INTO vehicle
                (vehicle_id, latitude, longitude, speed_kmh, status,
                 communication_status, selected_node_id, last_update)
            VALUES ('VEHICLE_01', 12.2958, 76.6394, 24.0, 'NORMAL', 'IDLE', NULL, ?)
            """,
            (now,),
        )
        if vehicle_insert.rowcount:
            log_event(conn, "VEHICLE_ONLINE", "SYSTEM", "VEHICLE_01", None,
                      "Simulated vehicle registered and online.", "success")
        existing_nodes = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        if not initialized and existing_nodes == 0:
            for node_id, name, latitude, longitude in NODE_SEEDS:
                inserted = conn.execute(
                    """
                    INSERT OR IGNORE INTO nodes
                        (node_id, name, latitude, longitude, online, last_communication, created_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (node_id, name, latitude, longitude, now, now),
                )
                if inserted.rowcount:
                    log_event(conn, "NODE_ONLINE", node_id, None, None,
                              f"Receiver {name} registered and online.", "success")
        defaults = {
            "simulation_running": "0",
            "ack_failure": "0",
            "max_retries": "2",
            "messages_transmitted": "0",
            "messages_received": "0",
            "ack_successes": "0",
            "failed_transmissions": "0",
            "retry_count": "0",
            "simulation_step": "0",
            "last_event_id": "",
            "database_initialized": "1",
        }
        conn.executemany(
            "INSERT OR IGNORE INTO system_state(key, value) VALUES (?, ?)",
            defaults.items(),
        )


def utc_now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_event(conn, event_type, source, destination, event_id, details, status):
    conn.execute(
        """
        INSERT INTO communication_logs
            (timestamp, event_type, source, destination, event_id, details, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (utc_now(), event_type, source, destination, event_id, details, status),
    )


def state_value(conn, key, default=None):
    row = conn.execute("SELECT value FROM system_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn, key, value):
    conn.execute(
        """
        INSERT INTO system_state(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, str(value)),
    )
