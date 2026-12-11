import math
from datetime import datetime, timezone

from website.database import connection, log_event, set_state, state_value, utc_now


def advance_simulation():
    with connection() as conn:
        if state_value(conn, "simulation_running", "0") != "1":
            return
        vehicle = conn.execute(
            "SELECT location_source FROM vehicle WHERE vehicle_id = 'VEHICLE_01'"
        ).fetchone()
        if vehicle and vehicle["location_source"] == "raspberry_pi":
            set_state(conn, "simulation_running", "0")
            return
        now_dt = datetime.now(timezone.utc)
        last_tick = state_value(conn, "simulation_last_tick", "")
        if last_tick:
            elapsed = (now_dt - datetime.fromisoformat(last_tick)).total_seconds()
            if elapsed < current_tick_seconds():
                return
        step = int(state_value(conn, "simulation_step", "0")) + 1
        speed = round(24 + 4 * math.sin(step * 0.07), 1)
        distance_km = speed / 3600 * current_tick_seconds()
        angle = float(state_value(conn, "simulation_angle", "0")) + distance_km / 0.75
        latitude = 12.2958 + 0.006 * math.sin(angle)
        longitude = 76.6394 + 0.008 * math.cos(angle)
        now = utc_now()
        conn.execute(
            """
            UPDATE vehicle SET latitude = ?, longitude = ?, speed_kmh = ?, last_update = ?
            WHERE vehicle_id = 'VEHICLE_01'
            """,
            (latitude, longitude, speed, now),
        )
        set_state(conn, "simulation_step", step)
        set_state(conn, "simulation_angle", angle)
        set_state(conn, "simulation_last_tick", now_dt.isoformat(timespec="seconds"))
        if step % 5 == 0:
            log_event(conn, "GPS_UPDATE", "VEHICLE_01", None, None,
                      f"Simulated position updated to {latitude:.6f}, {longitude:.6f}.", "info")


def current_tick_seconds():
    from flask import current_app

    return current_app.config["SIMULATION_TICK_SECONDS"]


def simulation_status():
    with connection() as conn:
        return {
            "running": state_value(conn, "simulation_running", "0") == "1",
            "ack_failure": state_value(conn, "ack_failure", "0") == "1",
            "max_retries": int(state_value(conn, "max_retries", "2")),
            "last_event_id": state_value(conn, "last_event_id", ""),
        }


def set_running(running):
    with connection() as conn:
        set_state(conn, "simulation_running", "1" if running else "0")
        if running:
            set_state(conn, "simulation_last_tick", "")
        log_event(conn, "SIMULATION_STARTED" if running else "SIMULATION_STOPPED",
                  "SYSTEM", None, None,
                  "Vehicle movement simulation is running." if running else "Vehicle movement simulation stopped.",
                  "success" if running else "info")
    return simulation_status()


def set_ack_failure(enabled):
    with connection() as conn:
        set_state(conn, "ack_failure", "1" if enabled else "0")
        log_event(conn, "ACK_FAILURE_CONFIGURED", "SYSTEM", None, None,
                  "ACK failure simulation enabled." if enabled else "ACK failure simulation disabled.",
                  "warning" if enabled else "success")
    return simulation_status()


def clear_accident():
    with connection() as conn:
        conn.execute(
            "UPDATE vehicle SET status = 'NORMAL', communication_status = 'IDLE', "
            "selected_node_id = NULL WHERE vehicle_id = 'VEHICLE_01'"
        )
        log_event(conn, "ACCIDENT_CLEARED", "SYSTEM", "VEHICLE_01", None,
                  "Vehicle accident indicator cleared.", "success")


def reset_simulation():
    with connection() as conn:
        conn.execute("DELETE FROM communication_logs")
        conn.execute(
            """
            UPDATE vehicle SET
                latitude = CASE WHEN location_source = 'raspberry_pi' THEN latitude ELSE 12.2958 END,
                longitude = CASE WHEN location_source = 'raspberry_pi' THEN longitude ELSE 76.6394 END,
                speed_kmh = 24.0, status = 'NORMAL', communication_status = 'IDLE',
                selected_node_id = NULL, last_update = ?,
                location_source = CASE
                    WHEN location_source = 'raspberry_pi' THEN location_source
                    ELSE 'simulation'
                END
            WHERE vehicle_id = 'VEHICLE_01'
            """,
            (utc_now(),),
        )
        conn.execute(
            """
            UPDATE nodes SET online = 1, messages_received = 0, ack_responses = 0,
                failed_attempts = 0, last_communication = ?
            """,
            (utc_now(),),
        )
        for key, value in {
            "simulation_running": "0",
            "ack_failure": "0",
            "messages_transmitted": "0",
            "messages_received": "0",
            "ack_successes": "0",
            "failed_transmissions": "0",
            "retry_count": "0",
            "simulation_step": "0",
            "simulation_angle": "0",
            "simulation_last_tick": "",
            "last_event_id": "",
        }.items():
            set_state(conn, key, value)
        log_event(conn, "SIMULATION_RESET", "SYSTEM", None, None,
                  "Simulation data reset to its initial state.", "success")
    return simulation_status()
