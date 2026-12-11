from flask import Blueprint, jsonify, request

from website.communication import transmit_accident
from website.database import connection, log_event, set_state, utc_now
from website.simulation import (
    clear_accident,
    reset_simulation,
    set_ack_failure,
    set_running,
    simulation_status,
)

simulation_bp = Blueprint("simulation", __name__)


@simulation_bp.get("/simulation")
def simulation_page():
    from flask import render_template
    return render_template("simulation.html", page="simulation")


@simulation_bp.get("/api/simulation/status")
def get_simulation_status():
    return jsonify(simulation_status())


@simulation_bp.post("/api/simulation/start")
def start_simulation():
    with connection() as conn:
        vehicle = conn.execute(
            "SELECT location_source FROM vehicle WHERE vehicle_id = 'VEHICLE_01'"
        ).fetchone()
    if vehicle and vehicle["location_source"] == "raspberry_pi":
        return jsonify(error="Live Raspberry Pi GPS is active; simulation cannot be started."), 409
    return jsonify(set_running(True))


@simulation_bp.post("/api/simulation/stop")
def stop_simulation():
    return jsonify(set_running(False))


@simulation_bp.post("/api/simulation/reset")
def reset():
    return jsonify(reset_simulation())


@simulation_bp.post("/api/simulation/clear-accident")
def clear():
    clear_accident()
    return jsonify(status="NORMAL")


@simulation_bp.post("/api/simulation/ack-failure")
def configure_ack_failure():
    payload = request.get_json(silent=True) or {}
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify(error="enabled must be true or false"), 400
    return jsonify(set_ack_failure(enabled))


@simulation_bp.post("/api/simulation/settings")
def configure_settings():
    payload = request.get_json(silent=True) or {}
    retries = payload.get("max_retries")
    if not isinstance(retries, int) or isinstance(retries, bool) or not 0 <= retries <= 10:
        return jsonify(error="max_retries must be an integer from 0 to 10"), 400
    with connection() as conn:
        set_state(conn, "max_retries", retries)
        log_event(conn, "SIMULATION_CONFIGURED", "SYSTEM", None, None,
                  f"Maximum ACK retries set to {retries}.", "info")
    return jsonify(simulation_status())


@simulation_bp.post("/api/simulation/node-status")
def change_node_status():
    payload = request.get_json(silent=True) or {}
    node_id = payload.get("node_id")
    online = payload.get("online")
    if not isinstance(node_id, str) or not isinstance(online, bool):
        return jsonify(error="node_id and boolean online are required"), 400
    with connection() as conn:
        row = conn.execute("SELECT node_id, online FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
        if row is None:
            return jsonify(error="node not found"), 404
        conn.execute(
            "UPDATE nodes SET online = ?, last_communication = ? WHERE node_id = ?",
            (int(online), utc_now(), node_id),
        )
        if bool(row["online"]) != online:
            log_event(conn, "NODE_ONLINE" if online else "NODE_OFFLINE", node_id, None, None,
                      f"Node marked {'online' if online else 'offline'} by simulation control.",
                      "success" if online else "warning")
    return jsonify(node_id=node_id, online=online)


@simulation_bp.post("/api/simulation/accident")
def trigger_accident():
    payload = request.get_json(silent=True) or {}
    force_ack = payload.get("force_ack")
    if force_ack is not None and not isinstance(force_ack, bool):
        return jsonify(error="force_ack must be true or false"), 400
    with connection() as conn:
        vehicle = dict(conn.execute(
            "SELECT * FROM vehicle WHERE vehicle_id = 'VEHICLE_01'"
        ).fetchone())
        nodes = [dict(row) for row in conn.execute("SELECT * FROM nodes ORDER BY node_id")]
        result = transmit_accident(conn, vehicle, nodes, force_ack)
    return jsonify(result)
