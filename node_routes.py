import re

from flask import Blueprint, jsonify, render_template, request

from website.database import connection, log_event, utc_now
from website.communication import haversine_km

nodes_bp = Blueprint("nodes", __name__)
_NODE_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


@nodes_bp.get("/nodes")
def nodes_page():
    return render_template("nodes.html", page="nodes")


def _validate_node_payload(payload, creating=False):
    if not isinstance(payload, dict):
        raise ValueError("JSON object required")
    raw_node_id = payload.get("node_id", "") if creating else ""
    if creating and not isinstance(raw_node_id, str):
        raise ValueError("node_id must be text")
    node_id = raw_node_id.strip() if creating else None
    name = payload.get("name")
    if isinstance(payload.get("latitude"), bool) or isinstance(payload.get("longitude"), bool):
        raise ValueError("latitude and longitude must be numeric")
    try:
        latitude = float(payload["latitude"])
        longitude = float(payload["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("latitude and longitude must be numeric") from exc
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("coordinates are out of range")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise ValueError("name must contain 1-60 characters")
    if creating and not _NODE_ID.fullmatch(node_id):
        raise ValueError("node_id must contain 1-32 letters, digits, underscores or hyphens")
    online = payload.get("online", True)
    if not isinstance(online, bool):
        raise ValueError("online must be true or false")
    return node_id, name.strip(), latitude, longitude, online


@nodes_bp.get("/api/nodes")
def list_nodes():
    with connection() as conn:
        vehicle = conn.execute(
            "SELECT latitude, longitude FROM vehicle WHERE vehicle_id = 'VEHICLE_01'"
        ).fetchone()
        rows = conn.execute("SELECT * FROM nodes ORDER BY node_id").fetchall()
    result = []
    for row in rows:
        node = dict(row)
        node["online"] = bool(node["online"])
        node["distance_km"] = round(haversine_km(
            vehicle["latitude"], vehicle["longitude"], node["latitude"], node["longitude"]
        ), 3)
        result.append(node)
    return jsonify(result)


@nodes_bp.post("/api/nodes")
def create_node():
    try:
        node_id, name, latitude, longitude, online = _validate_node_payload(request.get_json(silent=True), True)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    now = utc_now()
    try:
        with connection() as conn:
            conn.execute(
                """
                INSERT INTO nodes(node_id, name, latitude, longitude, online, last_communication, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (node_id, name, latitude, longitude, int(online), now, now),
            )
            log_event(conn, "NODE_ONLINE" if online else "NODE_OFFLINE", node_id, None, None,
                      f"Node {name} registered.", "success" if online else "warning")
    except Exception as exc:
        if "UNIQUE constraint failed" in str(exc):
            return jsonify(error="node_id already exists"), 409
        raise
    return jsonify(node_id=node_id, name=name), 201


@nodes_bp.get("/api/nodes/<node_id>")
def get_node(node_id):
    with connection() as conn:
        row = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
        logs = conn.execute(
            "SELECT * FROM communication_logs WHERE source = ? OR destination = ? "
            "ORDER BY id DESC LIMIT 50", (node_id, node_id)
        ).fetchall()
    if row is None:
        return jsonify(error="node not found"), 404
    node = dict(row)
    node["online"] = bool(node["online"])
    node["history"] = [dict(log) for log in logs]
    return jsonify(node)


@nodes_bp.patch("/api/nodes/<node_id>")
def update_node(node_id):
    payload = request.get_json(silent=True)
    try:
        _, name, latitude, longitude, online = _validate_node_payload(payload)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    with connection() as conn:
        previous = conn.execute("SELECT online FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
        if previous is None:
            return jsonify(error="node not found"), 404
        conn.execute(
            "UPDATE nodes SET name = ?, latitude = ?, longitude = ?, online = ?, last_communication = ? "
            "WHERE node_id = ?",
            (name, latitude, longitude, int(online), utc_now(), node_id),
        )
        if bool(previous["online"]) != online:
            log_event(conn, "NODE_ONLINE" if online else "NODE_OFFLINE", node_id, None, None,
                      f"Node status changed to {'online' if online else 'offline'}.",
                      "success" if online else "warning")
        else:
            log_event(conn, "NODE_UPDATED", node_id, None, None,
                      "Node configuration updated.", "info")
    return jsonify(node_id=node_id, name=name, latitude=latitude, longitude=longitude, online=online)


@nodes_bp.delete("/api/nodes/<node_id>")
def delete_node(node_id):
    with connection() as conn:
        row = conn.execute("SELECT name FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
        if row is None:
            return jsonify(error="node not found"), 404
        conn.execute("DELETE FROM nodes WHERE node_id = ?", (node_id,))
        conn.execute(
            "UPDATE vehicle SET selected_node_id = NULL WHERE selected_node_id = ?",
            (node_id,),
        )
        log_event(conn, "NODE_REMOVED", node_id, None, None, f"Node {row['name']} removed.", "warning")
    return "", 204
