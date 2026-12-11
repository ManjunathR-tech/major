import math
import uuid

from website.database import log_event, set_state, state_value, utc_now


def haversine_km(lat1, lon1, lat2, lon2):
    earth_radius_km = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    value = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * earth_radius_km * math.asin(math.sqrt(min(1, value)))


def transmit_accident(conn, vehicle, nodes, force_ack=None):
    event_id = f"ACCIDENT_{uuid.uuid4().hex[:8].upper()}"
    eligible = [node for node in nodes if node["online"]]
    ranked = sorted(
        (
            (haversine_km(vehicle["latitude"], vehicle["longitude"],
                          node["latitude"], node["longitude"]), node)
            for node in eligible
        ),
        key=lambda item: item[0],
    )

    conn.execute(
        "UPDATE vehicle SET status = 'ACCIDENT', communication_status = 'WAITING_ACK' WHERE vehicle_id = ?",
        (vehicle["vehicle_id"],),
    )
    log_event(
        conn, "ACCIDENT_DETECTED", vehicle["vehicle_id"], None, event_id,
        "Simulated vehicle accident detected.", "warning",
    )
    if not ranked:
        conn.execute(
            "UPDATE vehicle SET communication_status = 'FAILED', selected_node_id = NULL "
            "WHERE vehicle_id = ?",
            (vehicle["vehicle_id"],),
        )
        set_state(conn, "failed_transmissions", int(state_value(conn, "failed_transmissions", "0")) + 1)
        log_event(conn, "COMMUNICATION_FAILED", vehicle["vehicle_id"], None, event_id,
                  "No online receiver nodes are available.", "failed")
        return {"event_id": event_id, "selected_node": None, "distance_km": None,
                "attempts": 0, "success": False, "packet": None, "flow": []}

    distance, destination = ranked[0]
    timestamp = utc_now()
    packet = {
        "SOURCE_ID": vehicle["vehicle_id"],
        "DESTINATION_ID": destination["node_id"],
        "MESSAGE_TYPE": "ACCIDENT",
        "EVENT_ID": event_id,
        "LATITUDE": vehicle["latitude"],
        "LONGITUDE": vehicle["longitude"],
        "TIMESTAMP": timestamp,
    }
    conn.execute(
        "UPDATE vehicle SET selected_node_id = ? WHERE vehicle_id = ?",
        (destination["node_id"], vehicle["vehicle_id"]),
    )
    log_event(conn, "DESTINATION_SELECTED", vehicle["vehicle_id"], destination["node_id"],
              event_id, f"Nearest online node selected at {distance:.2f} km.", "success")
    set_state(conn, "messages_transmitted",
              int(state_value(conn, "messages_transmitted", "0")) + 1)
    log_event(conn, "PACKET_TRANSMITTED", vehicle["vehicle_id"], destination["node_id"],
              event_id, "Addressed accident packet transmitted; radio broadcast may be heard by multiple nodes.", "info")

    flow = [{"step": "transmitted", "destination": destination["node_id"]}]
    for node in nodes:
        if not node["online"]:
            continue
        conn.execute(
            "UPDATE nodes SET messages_received = messages_received + 1, last_communication = ? "
            "WHERE node_id = ?",
            (utc_now(), node["node_id"]),
        )
        set_state(conn, "messages_received",
                  int(state_value(conn, "messages_received", "0")) + 1)
        log_event(conn, "PACKET_RECEIVED", vehicle["vehicle_id"], node["node_id"],
                  event_id, "Node radio received the compatible packet.", "info")
        if node["node_id"] == destination["node_id"]:
            log_event(conn, "DESTINATION_MATCHED", node["node_id"], destination["node_id"],
                      event_id, "Destination ID matches; this node processes the packet.", "success")
            flow.append({"step": "matched", "node_id": node["node_id"]})
        else:
            log_event(conn, "PACKET_IGNORED", node["node_id"], destination["node_id"],
                      event_id, f"Destination is {destination['node_id']}; this node ignores the packet.", "info")
            flow.append({"step": "ignored", "node_id": node["node_id"]})

    retries = max(0, int(state_value(conn, "max_retries", "2")))
    should_ack = force_ack if force_ack is not None else state_value(conn, "ack_failure", "0") != "1"
    attempts = 0
    while attempts <= retries:
        attempts += 1
        if should_ack:
            conn.execute(
                "UPDATE nodes SET ack_responses = ack_responses + 1, last_communication = ? "
                "WHERE node_id = ?",
                (utc_now(), destination["node_id"]),
            )
            set_state(conn, "ack_successes",
                      int(state_value(conn, "ack_successes", "0")) + 1)
            log_event(conn, "ACK_RECEIVED", destination["node_id"], vehicle["vehicle_id"],
                      event_id, f"ACK received for attempt {attempts}.", "success")
            log_event(conn, "COMMUNICATION_SUCCESS", vehicle["vehicle_id"],
                      destination["node_id"], event_id, "Destination acknowledged the accident packet.",
                      "success")
            flow.extend([{"step": "ack", "attempt": attempts},
                         {"step": "success", "node_id": destination["node_id"]}])
            conn.execute(
                "UPDATE vehicle SET communication_status = 'SUCCESS' WHERE vehicle_id = ?",
                (vehicle["vehicle_id"],),
            )
            set_state(conn, "last_event_id", event_id)
            return {"event_id": event_id, "selected_node": dict(destination),
                    "distance_km": round(distance, 3), "attempts": attempts,
                    "success": True, "packet": packet, "flow": flow}

        log_event(conn, "ACK_TIMEOUT", vehicle["vehicle_id"], destination["node_id"],
                  event_id, f"No ACK received before timeout on attempt {attempts}.", "warning")
        conn.execute(
            "UPDATE nodes SET failed_attempts = failed_attempts + 1 WHERE node_id = ?",
            (destination["node_id"],),
        )
        if attempts <= retries:
            set_state(conn, "retry_count",
                      int(state_value(conn, "retry_count", "0")) + 1)
            log_event(conn, "RETRY", vehicle["vehicle_id"], destination["node_id"],
                      event_id, f"Retrying addressed packet ({attempts}/{retries}).", "warning")
            flow.append({"step": "retry", "attempt": attempts})

    set_state(conn, "failed_transmissions",
              int(state_value(conn, "failed_transmissions", "0")) + 1)
    log_event(conn, "COMMUNICATION_FAILED", vehicle["vehicle_id"], destination["node_id"],
              event_id, f"ACK not received after {attempts} attempts.", "failed")
    conn.execute(
        "UPDATE vehicle SET communication_status = 'FAILED' WHERE vehicle_id = ?",
        (vehicle["vehicle_id"],),
    )
    flow.append({"step": "failed", "attempts": attempts})
    set_state(conn, "last_event_id", event_id)
    return {"event_id": event_id, "selected_node": dict(destination),
            "distance_km": round(distance, 3), "attempts": attempts,
            "success": False, "packet": packet, "flow": flow}
