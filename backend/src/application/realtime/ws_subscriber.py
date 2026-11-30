"""EventBus -> dashboard WebSocket (Phase 12).

Only forwards events that already happened. No Strategy, Command or Adapter logic here,
and no alert rules: alert.created comes from AlertPersistenceSubscriber.
"""
from __future__ import annotations
from dataclasses import fields
from datetime import datetime
from uuid import UUID

from application.realtime.connection_manager import ConnectionManager, dashboard_connections
from domain.events.bus import EventBus
from domain.events.events import ActuatorStateChanged, AlertCreated, ReadingCreated


def _json_value(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _payload(event) -> dict:
    return {f.name: _json_value(getattr(event, f.name)) for f in fields(event)}


class DashboardSubscriber:
    """Turns bus events into {"type", "payload"} messages for every open dashboard."""

    def __init__(self, connections: ConnectionManager) -> None:
        self._connections = connections

    def on_reading(self, event: ReadingCreated) -> None:
        # device_id, location_id, zone_id, value, unit, source, recorded_at
        self._send("reading.created", _payload(event))

    def on_alert(self, event: AlertCreated) -> None:
        payload = _payload(event)
        payload["id"] = payload.pop("alert_id")                  # the alerts row id
        payload["event_type"] = payload.pop("alert_event_type")
        self._send("alert.created", payload)

    def on_state(self, event: ActuatorStateChanged) -> None:
        self._send("actuator.state_changed", _payload(event))

    def _send(self, message_type: str, payload: dict) -> None:
        self._connections.publish({"type": message_type, "payload": payload})


_dashboard = DashboardSubscriber(dashboard_connections)


def subscribe_dashboard(bus: EventBus) -> None:
    """Attach the one dashboard forwarder to a bus (called from build_event_bus)."""
    bus.subscribe(ReadingCreated, _dashboard.on_reading)
    bus.subscribe(AlertCreated, _dashboard.on_alert)
    bus.subscribe(ActuatorStateChanged, _dashboard.on_state)
