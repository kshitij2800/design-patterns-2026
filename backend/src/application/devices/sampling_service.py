from __future__ import annotations
from collections.abc import Callable
from uuid import UUID

from application.readings.dto import SamplingDto, SamplingUpdateDto
from application.readings.errors import DeviceNotFoundError
from domain.devices.entity import Device
from domain.devices.sampling import validate_sampling_interval
from infrastructure.persistence.device_repository import DeviceRepository

# Phase 12: sends {sampling_interval_seconds, tracking_enabled} to an MQTT device.
# Injected by the router only when a broker is configured; None otherwise.
ConfigPublisher = Callable[[Device], None]


def _to_dto(device: Device) -> SamplingDto:
    return SamplingDto(
        device_id=device.id,
        sampling_interval_seconds=device.sampling_interval_seconds,
        tracking_enabled=device.tracking_enabled,
    )


class DeviceSamplingService:
    def __init__(self, repo: DeviceRepository, publish_config: ConfigPublisher | None = None) -> None:
        self._repo = repo
        self._publish_config = publish_config

    def get(self, device_id: UUID) -> SamplingDto:
        """GET /api/devices/{id}/sampling: the stored columns, nothing else."""
        device = self._repo.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError(str(device_id))
        return _to_dto(device)

    def update(self, device_id: UUID, body: SamplingUpdateDto) -> SamplingDto:
        validate_sampling_interval(body.sampling_interval_seconds)  # raises InvalidSamplingIntervalError
        device = self._repo.update_sampling(
            device_id, body.sampling_interval_seconds, body.tracking_enabled
        )
        if device is None:
            raise DeviceNotFoundError(str(device_id))
        # simulation / http: columns only. mqtt + broker configured: also push retained config.
        if device.protocol == "mqtt" and self._publish_config is not None:
            self._publish_config(device)
        return _to_dto(device)
