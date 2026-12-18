from __future__ import annotations

import asyncio
from fastapi.testclient import TestClient

from app.compiler.firmware_compiler import firmware_manager
from app.main import app
from app.maze.default_mazes import get_builtin_mazes
from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency
from app.models.schemas import CellCoord
from app.simulation.runner import SimulationSession


def _build_corridor_and_deadend_maze():
    # 8x8 maze with a forced dead end at (0,3) before turning East to reach center (3,3)
    m = create_empty_maze(8, 8, enclosed=True)
    # Wall off east of column 0 for y=0..2 so robot goes North to y=3, hits dead end at y=4,
    # turns back, and finds opening at y=2 east!
    m.walls[0][0].e = True
    m.walls[0][1].e = True
    m.walls[0][2].e = False  # escape east at (0,2)
    m.walls[0][3].e = True
    m.walls[0][3].n = True   # dead end at (0,3)
    return enforce_boundary_and_consistency(m)


def test_compile_and_solve_8x8_navigation_cases():
    comp = firmware_manager.compile_project("usi-27-default", maze_size=8)
    assert comp.success, comp.stderr

    presets = get_builtin_mazes()
    classic8 = next(p for p in presets if p.id == "preset-8x8-classic")
    loop8 = next(p for p in presets if p.id == "preset-8x8-loop")
    open8 = create_empty_maze(8, 8, enclosed=True)
    deadend8 = _build_corridor_and_deadend_maze()

    for label, maze in [
        ("open", open8),
        ("deadend", deadend8),
        ("classic", classic8),
        ("loop", loop8),
    ]:
        async def run_one():
            s = SimulationSession(
                session_id=f"test-{label}",
                maze=maze,
                project_id="usi-27-default",
                maze_size_profile=8,
                exploration_rounds=2,
                speed=100,
            )
            return await s.run()

        res = asyncio.run(run_one())
        st = res["state"]["stats"]
        assert res["status"] == "COMPLETED", f"{label} failed: {res}"
        assert st["solved"] is True
        assert st["goal_reached"] is True
        assert st["run_count"] >= 3  # 2 exploration rounds to centre + final run
        assert st["best_run_distance"] is not None and st["best_run_distance"] > 0


def test_16x16_generalized_firmware_and_mismatch_guard():
    comp16 = firmware_manager.compile_project("usi-27-default", maze_size=16)
    assert comp16.success, comp16.stderr

    presets = get_builtin_mazes()
    m16 = next(p for p in presets if p.width == 16)

    # Attempting to run 16x16 maze against 8x8 profile must fail with clear warning
    async def run_mismatch():
        s = SimulationSession("mismatch", m16, "usi-27-default", maze_size_profile=8, exploration_rounds=1)
        return await s.run()

    mismatch_res = asyncio.run(run_mismatch())
    assert mismatch_res["status"] == "FAILED"
    assert "do not match" in mismatch_res["error"]

    # Running 16x16 maze against 16x16 profile succeeds
    async def run_16():
        s = SimulationSession("ok16", m16, "usi-27-default", maze_size_profile=16, exploration_rounds=1, speed=100)
        return await s.run()

    ok_res = asyncio.run(run_16())
    assert ok_res["status"] == "COMPLETED"
    assert ok_res["state"]["stats"]["solved"] is True


def test_pause_resume_step_and_websocket_e2e():
    client = TestClient(app)
    presets = client.get("/api/mazes/presets").json()
    m8 = presets[0]

    with client.websocket_connect("/ws/simulate") as ws:
        ws.send_json({
            "action": "start",
            "maze": m8,
            "project_id": "usi-27-default",
            "maze_size_profile": 8,
            "exploration_rounds": 1,
            "speed": 90,
            "step_mode": True,
        })

        # Wait for started + PAUSED
        saw_started = False
        saw_paused = False
        for _ in range(15):
            msg = ws.receive_json()
            if msg["type"] == "started":
                saw_started = True
            if msg["type"] == "status" and msg.get("status") == "PAUSED":
                saw_paused = True
                break
        assert saw_started and saw_paused

        # Single-step one logical move
        ws.send_json({"action": "step"})
        step_msg = None
        for _ in range(10):
            msg = ws.receive_json()
            if msg["type"] == "step":
                step_msg = msg
                break
        assert step_msg is not None

        # Change speed and resume to completion
        ws.send_json({"action": "speed", "speed": 100})
        ws.send_json({"action": "resume"})

        finished_msg = None
        for _ in range(1000):
            msg = ws.receive_json()
            if msg["type"] == "finished":
                finished_msg = msg
                break
        assert finished_msg is not None
        assert finished_msg["status"] == "COMPLETED"
        assert finished_msg["state"]["stats"]["solved"] is True
