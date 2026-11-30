import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from scalar_fastapi import get_scalar_api_reference
from interfaces.api.devices import router as devices_router
from interfaces.api.locations import router as locations_router


from infrastructure.settings import settings
from interfaces.api.health import router as health_router
from interfaces.api.sensors import router as sensors_router
from interfaces.api.automation import router as automation_router
from interfaces.api.overview import router as overview_router
from interfaces.background.sampler_loop import run_sampler_forever
from interfaces.api.actuators import router as actuators_router
from interfaces.api.commands import router as commands_router
from interfaces.api.alerts import router as alerts_router
from interfaces.api.ws import router as ws_router
from application.realtime.connection_manager import dashboard_connections
from infrastructure.mqtt.subscriber import start_mqtt, stop_mqtt



@asynccontextmanager
async def lifespan(app: FastAPI):
    # Phase 12: bus handlers run in worker threads; WebSocket sends happen on this loop.
    dashboard_connections.bind_loop(asyncio.get_running_loop())
    task = None
    if settings.sampler_enabled:
        task = asyncio.create_task(run_sampler_forever())
    start_mqtt(settings.mqtt_broker_url)          # no-op when MQTT_BROKER_URL is unset
    yield
    stop_mqtt()
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    lifespan=lifespan,
    title="Smart Greenhouse API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(health_router)
app.include_router(sensors_router)
app.include_router(locations_router)
app.include_router(devices_router)
app.include_router(automation_router)
app.include_router(overview_router)
app.include_router(actuators_router)
app.include_router(commands_router)
app.include_router(alerts_router)   # Phase 12: moved here from health.py
app.include_router(ws_router)       # WS /api/ws, dashboard only

# Discovery root
@app.get("/", include_in_schema=False)
def root():
    return JSONResponse({
        "message": "Smart Greenhouse API",
        "api_reference": "/scalar",
        "openapi": "/openapi.json",
    })


# Scalar UI
@app.get("/scalar", include_in_schema=False)
def scalar_ui():
    return get_scalar_api_reference(
        openapi_url="/openapi.json",
        title="Smart Greenhouse API",
    )