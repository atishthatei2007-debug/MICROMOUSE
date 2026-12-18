from __future__ import annotations

import asyncio
import json
from typing import Any, Dict
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.competition.manager import competition_registry

comp_ws_router = APIRouter()


@comp_ws_router.websocket("/ws/competition/{comp_id}")
async def websocket_competition(websocket: WebSocket, comp_id: str) -> None:
    await websocket.accept()
    try:
        sess = competition_registry.get(comp_id)
    except KeyError:
        await websocket.send_text(json.dumps({"type": "comp_error", "message": f"Competition '{comp_id}' not found."}))
        await websocket.close()
        return

    send_lock = asyncio.Lock()

    async def emit(payload: Dict[str, Any]) -> None:
        async with send_lock:
            try:
                await websocket.send_text(json.dumps(payload))
            except Exception:
                pass

    sess.emit = emit
    await emit({"type": "comp_update", "competition": sess.snapshot()})

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            if msg.get("action") == "ping":
                await emit({"type": "comp_tick", "competition": sess.snapshot()})
            elif msg.get("action") == "speed":
                spd = max(1, min(100, int(msg.get("speed", 80))))
                sess.speed = spd
                if sess.calibration_sim is not None:
                    sess.calibration_sim.set_speed(spd)
                if sess.attempt_sim is not None:
                    sess.attempt_sim.set_speed(spd)
    except WebSocketDisconnect:
        if sess.emit is emit:
            sess.emit = None
