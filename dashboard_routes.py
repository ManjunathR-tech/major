from flask import Blueprint, jsonify, render_template

from website.communication import haversine_km
from website.database import connection, state_value
from website.simulation import advance_simulation

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.get("/")
def dashboard_page():
    return render_template("dashboard.html", page="dashboard")


@dashboard_bp.get("/map")
def map_page():
    return render_template("live_map.html")


@dashboard_bp.get("/api/dashboard")
def dashboard_data():
    advance_simulation()
    with connection() as conn:
        vehicle = dict(conn.execute("SELECT * FROM vehicle WHERE vehicle_id = 'VEHICLE_01'").fetchone())
        nodes = [dict(row) for row in conn.execute("SELECT * FROM nodes ORDER BY node_id")]
        for node in nodes:
            node["online"] = bool(node["online"])
            node["distance_km"] = round(haversine_km(
                vehicle["latitude"], vehicle["longitude"], node["latitude"], node["longitude"]
            ), 3)
        counters = {
            key: int(state_value(conn, key, "0"))
            for key in ("messages_transmitted", "messages_received", "ack_successes",
                        "failed_transmissions", "retry_count")
        }
        recent_logs = [dict(row) for row in conn.execute(
            "SELECT * FROM communication_logs ORDER BY id DESC LIMIT 8"
        )]
        active = conn.execute(
            "SELECT COUNT(*) FROM vehicle WHERE status = 'ACCIDENT'"
        ).fetchone()[0]
    total_attempts = counters["ack_successes"] + counters["failed_transmissions"]
    counters["ack_success_rate"] = round(
        100 * counters["ack_successes"] / total_attempts, 1
    ) if total_attempts else 100.0
    return jsonify({
        "system_status": "ONLINE",
        "vehicle": vehicle,
        "nodes": nodes,
        "counters": counters,
        "active_emergencies": active,
        "online_nodes": sum(node["online"] for node in nodes),
        "offline_nodes": sum(not node["online"] for node in nodes),
        "total_nodes": len(nodes),
        "recent_logs": recent_logs,
    })


@dashboard_bp.get("/api/vehicle")
def vehicle_data():
    advance_simulation()
    with connection() as conn:
        row = conn.execute("SELECT * FROM vehicle WHERE vehicle_id = 'VEHICLE_01'").fetchone()
    return jsonify(dict(row))
