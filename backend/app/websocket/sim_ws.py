from __future__ import annotations

import asyncio
import json
import uuid
from typing import Dict
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.models.schemas import MazeData
from app.simulation.runner import SimulationSession

ws_router = APIRouter()
active_sessions: Dict[str, SimulationSession] = {}


@ws_router.websocket("/ws/simulate")
async def websocket_simulate(websocket: WebSocket) -> None:
    await websocket.accept()
    session_id = uuid.uuid4().hex
    session: SimulationSession | None = None
    run_task: asyncio.Task | None = None
    send_lock = asyncio.Lock()

    async def emit(payload: Dict) -> None:
        async with send_lock:
            try:
                await websocket.send_text(json.dumps(payload))
            except Exception:
                pass

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            action = msg.get("action")

            if action == "start":
                if session is not None:
                    await session.stop()
                    if run_task and not run_task.done():
                        try:
                            await run_task
                        except asyncio.CancelledError:
                            pass

                maze = MazeData.model_validate(msg["maze"])
                project_id = msg.get("project_id", "usi-27-default")
                profile_size = int(msg.get("maze_size_profile", maze.width))
                rounds = int(msg.get("exploration_rounds", 2))
                speed = int(msg.get("speed", 50))
                step_mode = bool(msg.get("step_mode", False))
                strict_usi_parity = bool(msg.get("strict_usi_parity", False))

                session = SimulationSession(
                    session_id=session_id,
                    maze=maze,
                    project_id=project_id,
                    maze_size_profile=profile_size,
                    exploration_rounds=rounds,
                    speed=speed,
                    step_mode=step_mode,
                    emit=emit,
                    strict_usi_parity=strict_usi_parity,
                )
                active_sessions[session_id] = session
                run_task = asyncio.create_task(session.run())

            elif action == "pause" and session is not None:
                session.pause()
                await emit({"type": "status", "status": "PAUSED", "state": session.engine.snapshot()})

            elif action == "resume" and session is not None:
                session.resume()
                await emit({"type": "status", "status": "RUNNING", "state": session.engine.snapshot()})

            elif action == "step" and session is not None:
                session.step_forward()

            elif action == "speed" and session is not None:
                session.set_speed(int(msg.get("speed", 50)))

            elif action == "reset_signal" and session is not None:
                session.trigger_reset_signal()

            elif action == "stop" and session is not None:
                await session.stop()
                if run_task and not run_task.done():
                    try:
                        await run_task
                    except asyncio.CancelledError:
                        pass
                await emit({"type": "status", "status": "STOPPED", "state": session.engine.snapshot()})

    except WebSocketDisconnect:
        pass
    finally:
        if session is not None:
            await session.stop()
            active_sessions.pop(session_id, None)
