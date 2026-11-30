# Smart Greenhouse

A three-tier greenhouse monitoring app: FastAPI backend, PostgreSQL database, React + TypeScript frontend.

## Prerequisites
- Python 3.11+
- Node.js 20 LTS
- Docker Desktop

## First-time setup

```bash
# 1. Copy environment file
cp .env.example .env

# 2. Start the database
docker compose up -d

# 3. Install backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 4. Run Alembic baseline
alembic upgrade head

# 5. Install frontend
cd ../frontend
npm install
```

## Daily start

**Terminal 1 — Database:**
```bash
docker compose up -d
```

**Terminal 2 — Backend:**
```bash
cd backend
source .venv/bin/activate
PYTHONPATH=src uvicorn src.main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 3 — Frontend:**
```bash
cd frontend
npm run dev
```

## URLs

| Service | URL |
|---|---|
| UI | http://localhost:5173 |
| Dashboard | http://localhost:5173/dashboard |
| Health check | http://localhost:8000/health |
| API docs (Scalar) | http://localhost:8000/scalar |
| OpenAPI schema | http://localhost:8000/openapi.json |
| Dashboard WebSocket | ws://localhost:8000/api/ws |

## Live updates (Phase 12)

**Simulation alone is enough for the course demo.** No ESP32 and no broker are needed.
All REST routes live under `/api` (only `/health` stays unprefixed); Scalar at `/scalar` lists them.

1. Start without the broker: `docker compose up -d` (Postgres, backend, frontend; Mosquitto stays off).
   Migrate: `docker compose exec backend alembic upgrade head`. The `schema_hardening` revision seeds
   (idempotently) *Demo Greenhouse → Demo Bench* with **Demo Moisture (live)**, a simulation sensor
   with `sampling_interval_seconds = 5` and tracking on, plus *Demo Pump*.
2. Open http://localhost:5173/dashboard. The header shows **Live: connected**. Within about 5 s the
   *Demo Moisture (live)* card and the *Demo Bench* zone in Overview change value by themselves,
   with no "Read now" and no refresh.

**Dashboard WebSocket:** `ws://localhost:8000/api/ws` (derived in the UI from `VITE_API_BASE_URL`).
It is for browsers only; devices never connect to it. Every message is `{"type", "payload"}`:

| type | payload |
|---|---|
| `reading.created` | `device_id`, `location_id`, `zone_id`, `value`, `unit`, `source`, `recorded_at` |
| `alert.created` | `id`, `device_id`, `location_id`, `zone_id`, `severity`, `message`, `event_type`, `created_at` |
| `actuator.state_changed` | `device_id`, `location_id`, `zone_id`, `state` |

Ids are UUID strings. `zone_id` / `location_id` are `null` for an unassigned device. No
`reading.created` is sent for a device with tracking off (the row is still stored).

**Fallback:** if the socket is down, the header shows **Live: down** (or *connecting* while it retries),
sensor cards poll `GET /api/sensors/{id}/readings?limit=1` every 3 s, and the Events feed polls
`GET /api/alerts` every 5 s. Both polls stop again once the socket reconnects.

**Schema note:** the `schema_hardening` revision adds the indexes live traffic hits:
`alerts (status, created_at DESC)` and `alerts (location_id, created_at DESC)` for the alerts list,
next to the existing `sensor_readings (device_id, recorded_at DESC)` (latest reading per device) and
`command_log (created_at DESC)`. Device FKs now have explicit `ON DELETE`: readings and actuator state
`CASCADE`; execution and command logs `RESTRICT`.

### Device HTTP smoke test (`protocol: http`, e.g. an ESP32)

```bash
curl http://localhost:8000/api/devices/<device_id>/sampling
# {"device_id": "...", "sampling_interval_seconds": 5, "tracking_enabled": true}

curl -X POST http://localhost:8000/api/devices/<device_id>/readings \
     -H "Content-Type: application/json" -d '{"value": 0.33, "unit": "vwc"}'
# 201: stored with source "http"; a reading.created frame follows when tracking is on
```

The device applies the interval itself and posts on its own clock. The backend never polls the
device and never pushes config to it. Unknown device → logged, 404.

### Optional MQTT (`protocol: mqtt`)

The broker is a Compose **profile**, so a normal `docker compose up` does not start it. To try it:

```bash
docker compose build backend          # installs paho-mqtt
MQTT_BROKER_URL=mqtt://mosquitto:1883 docker compose --profile mqtt up -d
```

| Topic | Direction | Body |
|---|---|---|
| `greenhouse/devices/{device_id}/reading` | device → backend | `{"value": 0.41, "unit": "vwc"}` |
| `greenhouse/devices/{device_id}/config` | backend → device, **retained** | `{"sampling_interval_seconds": 30, "tracking_enabled": true}` |

The ESP32 on the broker path follows the retained config message, which is published when
`PATCH /api/devices/{id}/sampling` targets a `protocol=mqtt` device while a broker is configured.

Smoke test (broker profile running, `<device_id>` is a device with `"protocol": "mqtt"`):

```bash
docker compose exec mosquitto mosquitto_pub -t greenhouse/devices/<device_id>/reading -m '{"value": 0.41, "unit": "vwc"}'
```

Expect a new `sensor_readings` row with `source = mqtt` and, when tracking is on, a `reading.created` frame.
Stop it with `docker compose --profile mqtt down` and run `docker compose up -d` again (no `MQTT_BROKER_URL`).

## Phases
See [docs/phases/README.md](docs/phases/README.md) for phase order.