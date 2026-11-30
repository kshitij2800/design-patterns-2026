"""Phase 12: dashboard WebSocket fan-out, device HTTP, MQTT ingest, route convergence."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import create_engine, text

from application.alerts.subscribers import build_event_bus
from application.devices.sampling_service import DeviceSamplingService
from application.readings.dto import SamplingUpdateDto
from application.readings.sampler import SimulationSampler
from application.readings.service import ReadingIngest
from infrastructure.adapters.sensors.selector import select_sensor_adapter
from infrastructure.mqtt.subscriber import device_id_from_topic, handle_reading_message
from infrastructure.persistence.device_repository import DeviceRepository
from infrastructure.persistence.reading_repository import ReadingRepository


# ---------- helpers ----------

def sql(migrated_db, statement, **params):
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        result = conn.execute(text(statement), params)
        value = result.scalar() if result.returns_rows else None
    engine.dispose()
    return value


def add_sensor(migrated_db, protocol: str, *, zone: bool = True, tracking: bool = True,
               interval: int = 5) -> dict:
    """A moisture sensor with the given protocol, optionally in a zone (low 0.20)."""
    loc = str(sql(migrated_db, "INSERT INTO locations (name) VALUES ('GH') RETURNING id"))
    zone_id = str(sql(
        migrated_db,
        "INSERT INTO zones (location_id, name, moisture_threshold_low, moisture_threshold_high) "
        "VALUES (:l, 'Bench', 0.20, 0.40) RETURNING id", l=loc,
    ))
    device = str(sql(
        migrated_db,
        "INSERT INTO devices (device_type, role, display_name, default_config, location_id, zone_id, "
        "sampling_interval_seconds, tracking_enabled) "
        "VALUES ('moisture_sensor', 'sensor', :n, CAST(:cfg AS jsonb), :l, :z, :i, :t) RETURNING id",
        n=f"{protocol} sensor", cfg=f'{{"protocol": "{protocol}"}}',
        l=loc if zone else None, z=zone_id if zone else None, i=interval, t=tracking,
    ))
    return {"loc": loc, "zone": zone_id, "device": device}


def readings_for(migrated_db, device_id: str, source: str) -> int:
    return sql(migrated_db, "SELECT count(*) FROM sensor_readings WHERE device_id = :d AND source = :s",
               d=device_id, s=source)


# ---------- route convergence ----------

def test_every_documented_route_is_under_api(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert paths, "OpenAPI must stay enabled for Scalar"
    # REST is under /api; /health may stay unprefixed (guided check)
    others = [p for p in paths if not p.startswith("/api/") and p != "/health"]
    assert others == [], others
    assert "/api/devices/{device_id}/sampling" in paths
    assert "get" in paths["/api/devices/{device_id}/sampling"]
    assert "/api/devices/{device_id}/readings" in paths
    assert client.get("/health").status_code == 200


# ---------- WebSocket fan-out ----------

def test_manual_read_pushes_reading_created_with_zone(client, migrated_db):
    s = add_sensor(migrated_db, "simulation")
    with client.websocket_connect("/api/ws") as ws:
        assert client.post(f"/api/sensors/{s['device']}/read").status_code == 201
        msg = ws.receive_json()

    assert msg["type"] == "reading.created"
    p = msg["payload"]
    assert p["device_id"] == s["device"]
    assert p["zone_id"] == s["zone"] and p["location_id"] == s["loc"]
    assert p["source"] == "simulation"
    assert {"value", "unit", "recorded_at"} <= p.keys()


def test_tracking_off_stores_row_but_sends_no_frame(client, migrated_db):
    off = add_sensor(migrated_db, "simulation", tracking=False)
    on = add_sensor(migrated_db, "simulation")
    with client.websocket_connect("/api/ws") as ws:
        client.post(f"/api/sensors/{off['device']}/read")
        client.post(f"/api/sensors/{on['device']}/read")
        first = ws.receive_json()

    assert first["payload"]["device_id"] == on["device"]     # nothing was sent for `off`
    assert readings_for(migrated_db, off["device"], "simulation") == 1


def test_sampler_tick_pushes_frame(client, db_session, migrated_db):
    s = add_sensor(migrated_db, "simulation")
    devices, readings = DeviceRepository(db_session), ReadingRepository(db_session)
    ingest = ReadingIngest(devices, readings, select_sensor_adapter, build_event_bus(db_session))
    sampler = SimulationSampler(devices, readings, ingest, select_sensor_adapter)

    with client.websocket_connect("/api/ws") as ws:
        sampler.run_once(datetime.now(timezone.utc))
        msg = ws.receive_json()

    assert msg["type"] == "reading.created"
    assert msg["payload"]["device_id"] == s["device"]


def test_low_reading_pushes_alert_created(client, migrated_db):
    s = add_sensor(migrated_db, "http")
    with client.websocket_connect("/api/ws") as ws:
        client.post(f"/api/devices/{s['device']}/readings", json={"value": 0.05, "unit": "vwc"})
        types = {ws.receive_json()["type"]: None for _ in range(2)}  # reading + alert
    assert set(types) == {"reading.created", "alert.created"}


def test_alert_created_payload(client, migrated_db):
    s = add_sensor(migrated_db, "http")
    with client.websocket_connect("/api/ws") as ws:
        client.post(f"/api/devices/{s['device']}/readings", json={"value": 0.05, "unit": "vwc"})
        msgs = [ws.receive_json(), ws.receive_json()]
    alert = next(m for m in msgs if m["type"] == "alert.created")["payload"]
    assert alert["event_type"] == "threshold.crossed"
    assert alert["severity"] == "warning"
    assert alert["zone_id"] == s["zone"] and alert["device_id"] == s["device"]
    assert UUID(alert["id"])


def test_transition_pushes_actuator_state_changed(client):
    devices = client.post("/api/devices/provision", params={"family": "simulation"}).json()
    pump = next(d["id"] for d in devices if d["device_type"] == "water_pump")
    with client.websocket_connect("/api/ws") as ws:
        assert client.post(f"/api/devices/{pump}/transition", json={"target": "running"}).status_code == 200
        msg = ws.receive_json()
    assert msg == {
        "type": "actuator.state_changed",
        "payload": {"device_id": pump, "location_id": None, "zone_id": None, "state": "running"},
    }


# ---------- device HTTP ----------

def test_device_http_get_sampling_then_post_reading(client, migrated_db):
    s = add_sensor(migrated_db, "http", interval=30)

    r = client.get(f"/api/devices/{s['device']}/sampling")
    assert r.status_code == 200
    assert r.json()["sampling_interval_seconds"] == 30 and r.json()["tracking_enabled"] is True

    with client.websocket_connect("/api/ws") as ws:
        r = client.post(f"/api/devices/{s['device']}/readings", json={"value": 0.33, "unit": "vwc"})
        msg = ws.receive_json()

    assert r.status_code == 201 and r.json()["source"] == "http"
    assert readings_for(migrated_db, s["device"], "http") == 1
    assert msg["type"] == "reading.created" and msg["payload"]["source"] == "http"


def test_device_http_tracking_off_stores_without_frame(client, migrated_db):
    off = add_sensor(migrated_db, "http", tracking=False)
    on = add_sensor(migrated_db, "simulation")
    with client.websocket_connect("/api/ws") as ws:
        assert client.post(f"/api/devices/{off['device']}/readings",
                           json={"value": 0.3, "unit": "vwc"}).status_code == 201
        client.post(f"/api/sensors/{on['device']}/read")
        assert ws.receive_json()["payload"]["device_id"] == on["device"]
    assert readings_for(migrated_db, off["device"], "http") == 1


def test_device_http_unknown_device_404(client):
    missing = uuid4()
    assert client.get(f"/api/devices/{missing}/sampling").status_code == 404
    assert client.post(f"/api/devices/{missing}/readings",
                       json={"value": 1, "unit": "vwc"}).status_code == 404


def test_simulation_sampler_skips_http_and_mqtt(db_session, migrated_db):
    http = add_sensor(migrated_db, "http")
    mqtt = add_sensor(migrated_db, "mqtt")
    devices, readings = DeviceRepository(db_session), ReadingRepository(db_session)
    ingest = ReadingIngest(devices, readings, select_sensor_adapter, build_event_bus(db_session))
    SimulationSampler(devices, readings, ingest, select_sensor_adapter).run_once(datetime.now(timezone.utc))
    assert sql(migrated_db, "SELECT count(*) FROM sensor_readings WHERE device_id IN (:a, :b)",
               a=http["device"], b=mqtt["device"]) == 0


# ---------- sampling PATCH per protocol ----------

def test_sampling_patch_publishes_config_only_for_mqtt(db_session, migrated_db):
    sent = []
    service = DeviceSamplingService(DeviceRepository(db_session), sent.append)
    body = SamplingUpdateDto(sampling_interval_seconds=30, tracking_enabled=True)

    service.update(UUID(add_sensor(migrated_db, "http")["device"]), body)
    service.update(UUID(add_sensor(migrated_db, "simulation")["device"]), body)
    assert sent == []                                     # columns only

    mqtt = add_sensor(migrated_db, "mqtt")["device"]
    service.update(UUID(mqtt), body)
    assert [str(d.id) for d in sent] == [mqtt]
    assert (sent[0].sampling_interval_seconds, sent[0].tracking_enabled) == (30, True)


def test_sampling_patch_without_broker_still_works(client, migrated_db):
    s = add_sensor(migrated_db, "mqtt")                   # no MQTT_BROKER_URL in tests
    r = client.patch(f"/api/devices/{s['device']}/sampling",
                     json={"sampling_interval_seconds": 60, "tracking_enabled": False})
    assert r.status_code == 200
    assert client.get(f"/api/devices/{s['device']}/sampling").json()["sampling_interval_seconds"] == 60


# ---------- MQTT message path (no broker) ----------

def test_topic_parsing():
    d = uuid4()
    assert device_id_from_topic(f"greenhouse/devices/{d}/reading") == d
    assert device_id_from_topic(f"greenhouse/devices/{d}/config") is None
    assert device_id_from_topic("greenhouse/devices/not-a-uuid/reading") is None


def test_mqtt_message_goes_through_translator_and_ingest(client, migrated_db):
    s = add_sensor(migrated_db, "mqtt")
    with client.websocket_connect("/api/ws") as ws:
        handle_reading_message(f"greenhouse/devices/{s['device']}/reading", b'{"value": 0.41, "unit": "vwc"}')
        msg = ws.receive_json()
    assert readings_for(migrated_db, s["device"], "mqtt") == 1
    assert msg["payload"]["source"] == "mqtt"


def test_mqtt_unknown_device_and_bad_payload_are_dropped(client, migrated_db):
    s = add_sensor(migrated_db, "mqtt")
    handle_reading_message(f"greenhouse/devices/{uuid4()}/reading", b'{"value": 0.4, "unit": "vwc"}')
    handle_reading_message(f"greenhouse/devices/{s['device']}/reading", b"not json")
    handle_reading_message(f"greenhouse/devices/{s['device']}/reading", b'{"value": "x", "unit": "vwc"}')
    assert sql(migrated_db, "SELECT count(*) FROM sensor_readings") == 0
