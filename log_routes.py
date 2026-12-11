from flask import Blueprint, jsonify, render_template, request

from website.database import connection

logs_bp = Blueprint("logs", __name__)


@logs_bp.get("/logs")
def logs_page():
    return render_template("logs.html", page="logs")


@logs_bp.get("/network")
def network_page():
    return render_template("network.html", page="network")


@logs_bp.get("/api/communication/logs")
def list_logs():
    clauses = []
    params = []
    for key, column in (("type", "event_type"), ("node", None), ("status", "status")):
        value = request.args.get(key, "").strip()
        if not value:
            continue
        if column:
            clauses.append(f"{column} = ?")
            params.append(value)
        else:
            clauses.append("(source = ? OR destination = ?)")
            params.extend((value, value))
    query = request.args.get("q", "").strip()
    if query:
        clauses.append("(event_type LIKE ? OR source LIKE ? OR destination LIKE ? OR details LIKE ? OR event_id LIKE ?)")
        params.extend([f"%{query}%"] * 5)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    try:
        limit = min(500, max(1, int(request.args.get("limit", "200"))))
    except ValueError:
        return jsonify(error="limit must be an integer"), 400
    with connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM communication_logs {where} ORDER BY id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@logs_bp.get("/api/network/status")
def network_status():
    with connection() as conn:
        vehicle = dict(conn.execute("SELECT * FROM vehicle WHERE vehicle_id = 'VEHICLE_01'").fetchone())
        nodes = [dict(row) for row in conn.execute("SELECT * FROM nodes ORDER BY node_id")]
        state = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM system_state")}
    return jsonify({
        "vehicle": vehicle,
        "nodes": nodes,
        "counters": {
            "messages_transmitted": int(state.get("messages_transmitted", 0)),
            "messages_received": int(state.get("messages_received", 0)),
            "ack_successes": int(state.get("ack_successes", 0)),
            "failed_transmissions": int(state.get("failed_transmissions", 0)),
            "retry_count": int(state.get("retry_count", 0)),
        },
        "measurements_note": "RSSI and SNR are not available in simulation mode.",
    })
