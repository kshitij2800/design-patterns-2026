"""Optional MQTT bridge (Phase 12). Started from main.py only when MQTT_BROKER_URL is set.

Inbound:  greenhouse/devices/{device_id}/reading  {"value": 0.41, "unit": "vwc"}
          -> Phase 5 translator (source "mqtt") -> ReadingIngest.record
             (ingest publishes reading.created; this module never publishes domain events)
Outbound: greenhouse/devices/{device_id}/config   retained {"sampling_interval_seconds", "tracking_enabled"}
"""
from __future__ import annotations
import json
import logging
from urllib.parse import urlparse
from uuid import UUID

from application.alerts.subscribers import build_event_bus
from application.readings.service import ReadingIngest
from domain.devices.entity import Device
from domain.sensors.errors import SensorReadError
from infrastructure.adapters.sensors.mqtt import MqttSensorAdapter
from infrastructure.adapters.sensors.selector import select_sensor_adapter
from infrastructure.db import SessionLocal
from infrastructure.persistence.device_repository import DeviceRepository
from infrastructure.persistence.reading_repository import ReadingRepository

logger = logging.getLogger(__name__)

TOPIC_PREFIX = "greenhouse/devices"        # a channel name, not a column
READING_TOPIC = f"{TOPIC_PREFIX}/+/reading"

_translator = MqttSensorAdapter()


def reading_topic(device_id: UUID | str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/reading"


def config_topic(device_id: UUID | str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/config"


def device_id_from_topic(topic: str) -> UUID | None:
    parts = topic.split("/")
    if len(parts) != 4 or "/".join(parts[:2]) != TOPIC_PREFIX or parts[3] != "reading":
        return None
    try:
        return UUID(parts[2])
    except ValueError:
        return None


def handle_reading_message(topic: str, raw: bytes) -> None:
    """One broker message -> translator -> ingest. Bad topic, payload or device: log and drop."""
    device_id = device_id_from_topic(topic)
    if device_id is None:
        logger.warning("MQTT: ignoring topic %s", topic)
        return
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        logger.warning("MQTT: payload on %s is not JSON", topic)
        return
    if not isinstance(payload, dict):
        logger.warning("MQTT: payload on %s is not an object", topic)
        return

    session = SessionLocal()
    try:
        devices = DeviceRepository(session)
        device = devices.get_device(device_id)
        if device is None:
            logger.warning("MQTT: unknown device %s, dropped", device_id)
            return
        try:
            reading = _translator.translate(device, payload, source="mqtt")
        except SensorReadError as e:
            logger.warning("MQTT: bad payload for %s: %s", device_id, e)
            return
        ingest = ReadingIngest(devices, ReadingRepository(session), select_sensor_adapter,
                               build_event_bus(session))
        ingest.record(device_id, reading)
    finally:
        session.close()


class MqttBridge:
    """Owns the paho client: subscribes to readings, publishes retained config."""

    def __init__(self, broker_url: str) -> None:
        import paho.mqtt.client as mqtt   # imported here so the app runs without a broker

        url = urlparse(broker_url)
        self._host = url.hostname or "localhost"
        self._port = url.port or 1883
        self._client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

    def start(self) -> None:
        self._client.connect_async(self._host, self._port)   # retries in the background
        self._client.loop_start()
        logger.info("MQTT bridge connecting to %s:%s", self._host, self._port)

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def publish_config(self, device: Device) -> None:
        body = {
            "sampling_interval_seconds": device.sampling_interval_seconds,
            "tracking_enabled": device.tracking_enabled,
        }
        self._client.publish(config_topic(device.id), json.dumps(body), qos=1, retain=True)

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        client.subscribe(READING_TOPIC, qos=1)
        logger.info("MQTT bridge subscribed to %s", READING_TOPIC)

    def _on_message(self, client, userdata, msg) -> None:
        try:
            handle_reading_message(msg.topic, msg.payload)
        except Exception:
            logger.exception("MQTT: failed to ingest message on %s", msg.topic)


_bridge: MqttBridge | None = None


def start_mqtt(broker_url: str | None) -> MqttBridge | None:
    """Called from the app lifespan. No URL -> nothing starts."""
    global _bridge
    if not broker_url:
        return None
    _bridge = MqttBridge(broker_url)
    _bridge.start()
    return _bridge


def stop_mqtt() -> None:
    global _bridge
    if _bridge is not None:
        _bridge.stop()
        _bridge = None


def get_config_publisher():
    """The sampling PATCH gets this; None when no broker is configured."""
    return _bridge.publish_config if _bridge is not None else None
