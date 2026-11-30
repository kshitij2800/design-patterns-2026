from __future__ import annotations
import logging
from uuid import UUID

from application.devices.dto import ActuatorStateDto
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from application.devices.dto import (
    ActuatorStateDto,
    StateTransitionRequestDto,
)

from application.devices.dto import DeviceDto
from application.devices.mappers import devices_to_dtos
from application.devices.family_service import DeviceFamilyService
from application.devices.sampling_service import DeviceSamplingService
from application.devices.actuator_state_service import ActuatorStateService
from application.readings.errors import DeviceNotFoundError as ActuatorDeviceNotFoundError
from domain.actuators.state import IllegalTransitionError, allowed_commands_for
from application.readings.dto import SamplingDto, SamplingUpdateDto
from application.readings.errors import DeviceNotFoundError as SamplingDeviceNotFoundError
from domain.devices.sampling import InvalidSamplingIntervalError
from application.locations.dto import ZoneAssignmentRequestDto
from application.alerts.subscribers import build_event_bus
from application.locations.zone_assignment_service import (
    ZoneAssignmentService,
    DeviceNotFoundError,
    ZoneNotFoundError,
)
from infrastructure.db import get_db
from infrastructure.persistence.device_repository import DeviceRepository
from infrastructure.persistence.actuator_state_repository import ActuatorStateRepository
from pydantic import BaseModel
from application.readings.dto import ReadingDto
from application.readings.service import ReadingIngest
from domain.sensors.errors import SensorReadError
from infrastructure.adapters.sensors.mqtt import MqttSensorAdapter
from infrastructure.adapters.sensors.selector import select_sensor_adapter
from infrastructure.mqtt.subscriber import get_config_publisher
from infrastructure.persistence.reading_repository import ReadingRepository

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api/devices", tags=["devices"])


def get_service(db: Session = Depends(get_db)) -> DeviceFamilyService:
    return DeviceFamilyService(DeviceRepository(db))


def get_assignment_service(db: Session = Depends(get_db)) -> ZoneAssignmentService:
    return ZoneAssignmentService(db)


@router.get("", response_model=list[DeviceDto])
def list_devices(
    family: str | None = None,
    role: str | None = None,
    service: DeviceFamilyService = Depends(get_service),
    db: Session = Depends(get_db),
):
    devices = service.list_devices(device_family=family, role=role)
    actuator_ids = [d.id for d in devices if d.role == "actuator"]
    states = ActuatorStateRepository(db).get_states(actuator_ids)
    return devices_to_dtos(devices, states)


@router.post("/provision", response_model=list[DeviceDto], status_code=201)
def provision_family(
    family: str,
    service: DeviceFamilyService = Depends(get_service),
    db: Session = Depends(get_db),
):
    try:
        devices = service.provision_family(family)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    actuator_ids = [d.id for d in devices if d.role == "actuator"]
    states = ActuatorStateRepository(db).get_states(actuator_ids)
    return devices_to_dtos(devices, states)


@router.patch("/{device_id}/zone")
def assign_zone(
    device_id: UUID,
    body: ZoneAssignmentRequestDto,
    service: ZoneAssignmentService = Depends(get_assignment_service),
):
    try:
        service.assign(device_id, body.zone_id)
    except DeviceNotFoundError:
        raise HTTPException(status_code=404, detail="Device not found")
    except ZoneNotFoundError:
        raise HTTPException(status_code=404, detail="Zone not found")
    return {"device_id": str(device_id), "zone_id": str(body.zone_id) if body.zone_id else None}


def get_sampling_service(db: Session = Depends(get_db)) -> DeviceSamplingService:
    # Phase 12: the retained-config publisher exists only while the MQTT bridge runs.
    return DeviceSamplingService(DeviceRepository(db), get_config_publisher())


@router.patch("/{device_id}/sampling", response_model=SamplingDto)
def update_sampling(
    device_id: UUID,
    body: SamplingUpdateDto,
    service: DeviceSamplingService = Depends(get_sampling_service),
):
    """Set a device's sampling interval and tracking flag.

    simulation: the sampler uses the columns. http: columns only (the device GETs them).
    mqtt: columns, plus a retained message on greenhouse/devices/{id}/config when a broker is set.
    """
    try:
        return service.update(device_id, body)
    except InvalidSamplingIntervalError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except SamplingDeviceNotFoundError:
        raise HTTPException(status_code=404, detail="Device not found")

def get_actuator_state_service(db: Session = Depends(get_db)) -> ActuatorStateService:
    return ActuatorStateService(DeviceRepository(db), ActuatorStateRepository(db), build_event_bus(db))

@router.post("/{device_id}/transition", response_model=ActuatorStateDto)
def transition_device(
    device_id: UUID,
    body: StateTransitionRequestDto,
    service: ActuatorStateService = Depends(get_actuator_state_service),
):
    """Guarded state transition for one actuator. 404 missing actuator, 409 illegal transition."""
    try:
        new_state = service.transition(device_id, body.target)
    except ActuatorDeviceNotFoundError:
        raise HTTPException(status_code=404, detail="Actuator not found")
    except IllegalTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return ActuatorStateDto(
        device_id=device_id,
        state=new_state,
        allowed_commands=allowed_commands_for(new_state),
    )


# ---- Phase 12: device HTTP (protocol "http", e.g. an ESP32). Not a WebSocket. ----

class DeviceReadingBody(BaseModel):
    """Documents the body for Scalar. The Phase 5 translator does the real validation."""
    value: float
    unit: str


_translator = MqttSensorAdapter()


def get_ingest(db: Session = Depends(get_db)) -> ReadingIngest:
    return ReadingIngest(
        DeviceRepository(db), ReadingRepository(db), select_sensor_adapter, build_event_bus(db)
    )


@router.get(
    "/{device_id}/sampling",
    response_model=SamplingDto,
    responses={404: {"description": "Device not found"}},
)
def get_sampling(
    device_id: UUID,
    service: DeviceSamplingService = Depends(get_sampling_service),
):
    """For an HTTP device: the stored interval and tracking flag. The device applies them itself."""
    try:
        return service.get(device_id)
    except SamplingDeviceNotFoundError:
        raise HTTPException(status_code=404, detail="Device not found")


@router.post(
    "/{device_id}/readings",
    response_model=ReadingDto,
    status_code=201,
    responses={404: {"description": "Unknown device (logged and dropped)"},
               400: {"description": "Payload rejected by the translator"}},
)
def post_device_reading(
    device_id: UUID,
    body: DeviceReadingBody,
    db: Session = Depends(get_db),
    ingest: ReadingIngest = Depends(get_ingest),
):
    """Device pushes one reading: Phase 5 translator (source "http") -> ReadingIngest.

    This route never publishes reading.created; ingest does, only when tracking is on.
    """
    device = DeviceRepository(db).get_device(device_id)
    if device is None:
        logger.warning("Device HTTP: unknown device %s, dropped", device_id)
        raise HTTPException(status_code=404, detail="Device not found")
    try:
        reading = _translator.translate(device, body.model_dump(), source="http")
    except SensorReadError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ingest.record(device_id, reading)
