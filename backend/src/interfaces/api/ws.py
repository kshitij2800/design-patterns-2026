"""WS /api/ws — the dashboard channel (Phase 12). Browsers only; ESP32s use HTTP or MQTT."""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from application.realtime.connection_manager import dashboard_connections

router = APIRouter()


@router.websocket("/api/ws")
async def dashboard_socket(websocket: WebSocket) -> None:
    # Course mode: no auth, every browser is accepted.
    await dashboard_connections.connect(websocket)
    try:
        while True:
            await websocket.receive_text()     # we only push; incoming text is ignored
    except WebSocketDisconnect:
        pass
    finally:
        dashboard_connections.disconnect(websocket)
