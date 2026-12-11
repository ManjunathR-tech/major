from flask import Flask, jsonify, render_template

from website.config import Config
from website.database import init_db
from website.routes.dashboard_routes import dashboard_bp
from website.routes.log_routes import logs_bp
from website.routes.map_location_routes import map_location_bp
from website.routes.node_routes import nodes_bp
from website.routes.place_routes import places_bp
from website.routes.simulation_routes import simulation_bp


def create_app(test_config=None):
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    with app.app_context():
        init_db()

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(places_bp)
    app.register_blueprint(nodes_bp)
    app.register_blueprint(logs_bp)
    app.register_blueprint(map_location_bp)
    app.register_blueprint(simulation_bp)

    @app.get("/api/vehicle/location")
    def vehicle_location():
        from website.routes.dashboard_routes import vehicle_data

        return vehicle_data()

    @app.post("/api/vehicle/location")
    def update_vehicle_location():
        from flask import request
        from website.database import connection, log_event, utc_now

        payload = request.get_json(silent=True) or {}
        if isinstance(payload.get("latitude"), bool) or isinstance(payload.get("longitude"), bool):
            return jsonify(error="latitude and longitude must be numeric"), 400
        try:
            latitude = float(payload["latitude"])
            longitude = float(payload["longitude"])
        except (KeyError, TypeError, ValueError):
            return jsonify(error="latitude and longitude must be numeric"), 400
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            return jsonify(error="coordinates are out of range"), 400
        with connection() as conn:
            conn.execute(
                "UPDATE vehicle SET latitude = ?, longitude = ?, last_update = ? "
                "WHERE vehicle_id = 'VEHICLE_01'",
                (latitude, longitude, utc_now()),
            )
            log_event(conn, "GPS_UPDATE", "VEHICLE_01", None, None,
                      f"Vehicle location updated to {latitude:.6f}, {longitude:.6f}.", "info")
        return jsonify(latitude=latitude, longitude=longitude)

    @app.errorhandler(404)
    def not_found(error):
        from flask import request
        if request.path.startswith("/api/"):
            return jsonify(error="not found"), 404
        return render_template("404.html"), 404

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
