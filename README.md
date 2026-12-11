# SignalWatch · LoRa accident network simulation dashboard

A modular Flask and SQLite web application for demonstrating the accident response network without Arduino, Raspberry Pi, GPS or SX1278 hardware. This application and its generated data are self-contained in `website/`; it does not change or import the gateway's runtime behavior.

## Run locally

From the project root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r website\requirements.txt
py -m website.app
```

Open `http://127.0.0.1:5000`. On Raspberry Pi OS/Linux, create and activate a virtual environment with `python3 -m venv .venv` and `source .venv/bin/activate`, then install `website/requirements.txt` and run `python -m website.app`.

The application binds to localhost by default. Keep it on localhost for simulation demonstrations. Before any remote deployment, add administrator authentication, CSRF protection, production server configuration and a deployment-specific secret key.

## What's included

- Dark responsive dashboard, live map, node management, network status, communication log and simulation pages.
- Flask JSON APIs backed by `website/data/website.sqlite3` (override with `WEBSITE_DATABASE`).
- Three seed nodes: `NODE_01`, `NODE_02`, and `NODE_03`; create/edit/remove nodes and change their location or online state.
- Simulated vehicle route and GPS updates when movement is started.
- A standalone full-screen live map with a target and up to five comparison locations, a red target marker, and nearest-location calculation by Haversine distance. Place names and coordinates are supported; edited inputs recalculate automatically, and name searches are cached for 24 hours and limited to one uncached provider request per second.
- Automatic live-map centering when a test client or Raspberry Pi posts a GPS update to `/api/map/location`.
- Vehicle GPS and sensor telemetry from the gateway on the same existing endpoint; invalid GPS fixes do not replace the last valid vehicle location.
- Live-map target comparison against five prefilled Mysuru test coordinates, automatically refreshed from the latest Raspberry Pi GPS update.
- Accident event generation with Haversine-based nearest-online-node selection.
- Logical packet fields, all-online-node radio reception visualization, software destination-ID match/ignore behavior, ACK, timeout, retry and failure simulation.
- Persistent event logs and packet/node counters.
- Leaflet/OpenStreetMap map markers, node details, selected-node route line and coordinates.

Simulation telemetry is labeled as simulated; live vehicle GPS and sensor values are read from the Arduino gateway when present. The site does not fabricate RSSI/SNR values and does not claim that a compatible LoRa radio transmits exclusively to one receiver. The software-level destination filter determines which node processes the packet.

## Simulation use

1. Select **Simulation lab** and press **Start** to move the vehicle marker and update its simulated GPS.
2. Use **Trigger accident** to use the configured ACK-failure setting, **Success test** to force a successful ACK, or **Failure test** to force ACK timeouts.
3. The nearest online receiver is assigned. All online simulated nodes receive the compatible radio packet; only the node with the matching destination ID processes it.
4. Configure retry count, enable ACK failure, or disconnect/reconnect a receiver to exercise failure cases.
5. View detailed events in **Communication logs**. **Reset simulation** clears event history and counters and restores node availability while preserving node IDs, names and coordinates.

The ACK timeout/retry sequence is deterministic and represented visually; no physical radio timing is involved.

## API overview

| Route | Purpose |
|---|---|
| `GET /api/dashboard` | Dashboard metrics, vehicle, nodes and recent activity |
| `GET /api/vehicle` / `GET /api/vehicle/location` | Vehicle telemetry |
| `POST /api/vehicle/location` | Set a simulated location |
| `GET /api/map/location` | Read the latest valid test or Raspberry Pi vehicle coordinates |
| `POST /api/map/location` | Publish coordinates and optional sensor readings (`source` is `test` or `raspberry_pi`) |
| `GET /api/places/search?q=Mysore%20Palace` | Search OpenStreetMap place names (cached for 24 hours); accepts `latitude, longitude` directly |
| `GET /api/nodes` | Nodes and distance from vehicle |
| `POST /api/nodes` | Register a node |
| `GET/PATCH/DELETE /api/nodes/<node_id>` | Read, update or remove a node |
| `GET /api/network/status` | Network counters and node status |
| `GET /api/communication/logs` | Filterable persistent event log |
| `GET /api/simulation/status` | Simulation controls state |
| `POST /api/simulation/start` / `stop` / `reset` | Control or reset simulation |
| `POST /api/simulation/accident` | Trigger an accident packet flow |
| `POST /api/simulation/ack-failure` | Configure ACK failure mode |
| `POST /api/simulation/node-status` | Simulate receiver availability |
| `POST /api/simulation/settings` | Configure retry limit (0-10) |
| `POST /api/simulation/clear-accident` | Clear the vehicle accident indicator |

The gateway posts live telemetry as JSON to the existing `POST /api/map/location` route:

```json
{
  "vibration": 1,
  "distance_cm": 86.0,
  "latitude": 12.296619,
  "longitude": 76.638397,
  "gps_status": "VALID",
  "source": "raspberry_pi"
}
```

Sensor fields are stored on the vehicle row in SQLite. An `INVALID` GPS status updates the sensor readings but does not overwrite the vehicle or map coordinates. A valid Raspberry Pi location becomes the dashboard vehicle location; vehicle coordinates, receiver-node locations and user-searched place locations remain separate. The simulator is prevented from replacing active Raspberry Pi coordinates.

The accident upload endpoint from the Raspberry Pi gateway is not provided yet. Accident detection and hospital selection remain out of scope.

To test automatic map updates on Windows, run this in PowerShell while Flask is running:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:5000/api/map/location `
  -Method Post -ContentType 'application/json' `
  -Body '{"latitude":12.2958,"longitude":76.6394,"source":"test"}'
```

The map polls the local endpoint every two seconds and places a marker when a new update arrives. Raspberry Pi code can POST the same JSON shape with `"source":"raspberry_pi"`. This prototype endpoint is intended for local use; add authentication before exposing it beyond localhost.

For the complete Raspberry Pi serial setup, run commands, and hardware checks, see the project-level [README.md](../README.md).

## Test

From the project root:

```powershell
py -m unittest discover -s website\tests -v
```

The tests cover page rendering, the minimal live-map layout and place-search caching, node seeding and management, addressed packet filtering, ACK retry exhaustion and simulation reset behavior.
