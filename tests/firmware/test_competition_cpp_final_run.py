from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from app.competition.manager import CompetitionSession, CompetitionState
from app.competition.planner import (
    freeze_discovered_map,
    plan_route_from_discovered_map,
    serialize_frozen_map_for_cpp,
)
from app.competition.profiles import get_profile_by_id
from app.compiler.firmware_compiler import firmware_manager
from app.maze.default_mazes import get_builtin_mazes
from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency
from app.models.schemas import CellCoord, CellWalls
from app.simulation.mms_engine import MMSSimulatorEngine
from app.simulation.runner import SimulationSession


def _build_l_corridor_discovered_map():
    """
    Create an open 8x8 ground-truth maze (where direct path (0,0)->(3,3) is 6 cells),
    but calibrate/discover ONLY a 9-cell outer L-path (0,0)->(0,5)->(3,5)->(3,4)
    so the shortcut through (1,0)->(3,0)->(3,3) remains UNKNOWN ('U').
    """
    open8 = create_empty_maze(8, 8, enclosed=True)
    eng = MMSSimulatorEngine(open8)
    # Only walk (0,0)->(0,5)->(3,5)->(3,4) without sensing east from (0,0) into (1,0)
    # Wait: sensing left/right at (0,0) would discover (0,0).e is open; instead construct
    # an L-corridor where (0,0) has NO east wall in truth, but we explicitly keep (0,0).e = None (unknown)
    # by walking North and checking only front wall until (0,5), then turning right!
    for _ in range(5):
        eng.dispatch("wallFront")
        eng.dispatch("wallLeft")
        eng.dispatch("moveForward")
    eng.dispatch("turnRight")
    for _ in range(3):
        eng.dispatch("wallFront")
        eng.dispatch("wallLeft")
        eng.dispatch("moveForward")
    eng.dispatch("turnRight")
    eng.dispatch("wallFront")
    eng.dispatch("moveForward")  # arrives at goal (3,4)
    return open8, eng


def test_cpp_final_run_end_to_end_and_multiple_retries():
    """
    Proves:
    - Real C++ firmware executes in calibration AND in every final attempt.
    - Discovered map is serialized with W/O/U tri-states and restored into C++.
    - Multiple attempts each spawn a fresh C++ process from start=(0,0) N using the same frozen map.
    - Decision trace on every final-run movement originates from C++ Maze_Algorithm::findGoal.
    - Python Dijkstra independently verifies path distance without acting as controller.
    """
    comp = firmware_manager.compile_project("usi-27-default", maze_size=8)
    assert comp.success, comp.stderr

    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")
    prof = get_profile_by_id("iit_jodhpur_prometeo")
    prof.exploration_strategy = "exhaustive"
    prof.max_attempts = 3

    spawned_cmds: list[list[str]] = []
    orig_create_subproc = asyncio.create_subprocess_exec

    async def spy_create_subprocess(*args, **kwargs):
        spawned_cmds.append([str(a) for a in args])
        return await orig_create_subproc(*args, **kwargs)

    async def run_workflow():
        with patch("asyncio.create_subprocess_exec", side_effect=spy_create_subprocess):
            sess = CompetitionSession("comp-e2e-cpp", prof, m8, firmware_project_id="usi-27-default", speed=100)
            sess.reveal_maze()
            await sess.start_calibration(run_firmware=True)
            for _ in range(300):
                if sess.state != CompetitionState.CALIBRATION:
                    break
                await asyncio.sleep(0.05)

            assert sess.state == CompetitionState.READY_FOR_ATTEMPTS, sess.termination_reason
            assert sess.frozen_map is not None
            assert sess.frozen_map.serialized_map_text.startswith("MAZE_HASH ")
            assert "CELL 0 0 1 " in sess.frozen_map.serialized_map_text
            assert sess.saved_route is not None and sess.saved_route.valid

            # Calibration launched 1 C++ process with --calibration-only
            assert len(spawned_cmds) == 1
            assert "--calibration-only" in spawned_cmds[0]

            frozen_before = sess.frozen_map.model_dump()

            for idx in range(1, 4):
                await sess.start_attempt_async()
                for _ in range(300):
                    if sess.state != CompetitionState.ATTEMPT_RUNNING:
                        break
                    await asyncio.sleep(0.03)
                assert len(sess.attempts) == idx
                att = sess.attempts[-1]
                assert att.succeeded is True
                assert att.used_cpp_firmware is True
                assert att.distance_cells == 13
                assert att.execution_time_s > 0.0
                assert att.timing_breakdown is not None
                assert att.timing_breakdown.is_estimated is True
                assert att.route_comparison is not None
                assert att.route_comparison.matches_reference_distance is True
                # Every attempt starts from original (0,0) N
                assert att.trail[0]["x"] == 0 and att.trail[0]["y"] == 0 and att.trail[0]["orientation"] == "N"
                # Decision trace proves C++ Maze_Algorithm::findGoal controlled every step
                assert len(att.decision_trace) > 0
                assert all(
                    ev.get("source_trace")
                    and "src=Maze_Algorithm::findGoal" in ev["source_trace"]
                    and "phase=FINAL_RUN" in ev["source_trace"]
                    for ev in att.decision_trace
                )
                # Frozen map remained identical across retries
                assert sess.frozen_map.model_dump() == frozen_before
                if idx < 3:
                    sess.reset_robot_for_attempt()
                    assert sess.active_attempt_engine.cell_x == 0
                    assert sess.active_attempt_engine.cell_y == 0
                    assert sess.active_attempt_engine.semi_dir == "N"

            assert sess.state == CompetitionState.FINAL_RESULTS
            # 1 calibration C++ process + 3 fresh final-run C++ processes = 4 total subprocesses
            assert len(spawned_cmds) == 4
            for cmd in spawned_cmds[1:]:
                assert "--final-run" in cmd
                assert "--load-map" in cmd
            return sess

    asyncio.run(run_workflow())


def test_no_ground_truth_leakage_and_unknown_passage_rejection():
    """
    Proves:
    - Final-run C++ firmware receives ONLY the frozen discovered map (with W/O/U states).
    - Even when ground-truth maze has an open 6-cell shortcut (0,0)->(1,0)->(3,0)->(3,3),
      if that shortcut is UNKNOWN ('U') in the frozen map and allow_unknown_in_final_run=False,
      the C++ firmware refuses to cross unknown edges and strictly follows the 9-cell verified path.
    - When no verified path exists in the frozen map, C++ final-run fails cleanly rather than
      leaking ground truth.
    """
    open8, eng = _build_l_corridor_discovered_map()
    assert eng.known_walls[0][0]["e"] is None  # Unknown passage in frozen map!

    prof = get_profile_by_id("iit_jodhpur_prometeo")
    prof.allow_unknown_in_final_run = False

    sess = CompetitionSession("comp-leak-check", prof, open8, firmware_project_id="usi-27-default", speed=100)
    sess.reveal_maze()
    asyncio.run(sess.start_calibration(run_firmware=False))
    sess.calibration_engine = eng
    sess.end_calibration_sync(timed_out=False)

    assert sess.state == CompetitionState.READY_FOR_ATTEMPTS
    assert sess.frozen_map is not None
    assert "CELL 0 0 1 O U U W" in serialize_frozen_map_for_cpp(sess.frozen_map)

    # Execute real C++ final run
    att = sess.execute_attempt_sync()
    assert att.succeeded is True
    assert att.used_cpp_firmware is True
    # Must take the 9-cell discovered path, NOT the 6-cell unknown ground-truth shortcut through (1,0)!
    assert att.distance_cells == 9
    assert all((pt["x"], pt["y"]) != (1, 0) for pt in att.trail), f"Leaked ground truth through (1,0): {att.trail}"

    # Now test failed run when frozen map has NO verified path to goal (even though ground truth is open!)
    empty_eng = MMSSimulatorEngine(open8)
    frozen_empty = freeze_discovered_map(
        open8, empty_eng.known_walls, empty_eng.visited_cells, "usi-27-default", "b", 5.0, allow_unknown_passages=False
    )
    map_file = Path(firmware_manager.compile_project("usi-27-default", 8).executable_path).parent / "empty_test.mapdata"
    map_file.write_text(serialize_frozen_map_for_cpp(frozen_empty, allow_unknown=False), encoding="utf-8")
    try:
        async def run_blocked():
            s = SimulationSession(
                "leak-blocked",
                open8,
                "usi-27-default",
                8,
                exploration_rounds=0,
                speed=100,
                extra_cli_args=["--final-run", "--load-map", str(map_file)],
                freeze_known_walls=True,
                initial_known_walls=frozen_empty.known_walls,
                started_mode="FINAL_RUN",
            )
            return await s.run()

        res = asyncio.run(run_blocked())
        assert res["status"] == "FAILED" or res["state"]["stats"]["solved"] is False
    finally:
        map_file.unlink(missing_ok=True)


def test_failed_attempt_collision_reported_correctly():
    """If the ground-truth maze has an obstacle blocking a frozen path, C++ crashes and reports CRASHED."""
    m8 = create_empty_maze(8, 8, enclosed=True)
    eng = MMSSimulatorEngine(m8)
    for _ in range(3):
        eng.dispatch("wallFront"); eng.dispatch("wallLeft"); eng.dispatch("wallRight")
        eng.dispatch("moveForward")
    eng.dispatch("turnRight")
    for _ in range(3):
        eng.dispatch("wallFront"); eng.dispatch("wallLeft"); eng.dispatch("wallRight")
        eng.dispatch("moveForward")

    prof = get_profile_by_id("iit_jodhpur_prometeo")
    sess = CompetitionSession("comp-crash", prof, m8, firmware_project_id="usi-27-default", speed=100)
    sess.reveal_maze()
    asyncio.run(sess.start_calibration(run_firmware=False))
    sess.calibration_engine = eng
    sess.end_calibration_sync(timed_out=False)

    # Inject a physical wall right in front of start (0,0)->(0,1) after freezing to trigger collision on first move
    sess.maze.walls[0][0].n = True
    sess.maze.walls[0][1].s = True

    att = sess.execute_attempt_sync()
    assert att.succeeded is False
    assert att.status == "CRASHED"
    assert att.collisions == 1
    assert att.final_score is None


def test_timing_independent_of_animation_speed_and_route_opts():
    """
    Proves:
    - Changing frontend animation speed (e.g. 20 vs 100) does NOT change simulated execution_time_s.
    - Configurable C++ route optimization modes (fewest_turns, balanced) run inside C++ findGoal().
    """
    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")

    async def run_at_speed(spd: int, route_opt: str):
        prof = get_profile_by_id("iit_jodhpur_prometeo")
        prof.exploration_strategy = "exhaustive"
        prof.route_optimization = route_opt  # type: ignore[assignment]
        # Run calibration quickly at speed=100, then vary animation speed ONLY for the final attempt
        sess = CompetitionSession(f"comp-spd-{spd}-{route_opt}", prof, m8, speed=100)
        sess.reveal_maze()
        await sess.start_calibration(run_firmware=True)
        for _ in range(300):
            if sess.state != CompetitionState.CALIBRATION:
                break
            await asyncio.sleep(0.03)
        assert sess.state == CompetitionState.READY_FOR_ATTEMPTS
        sess.speed = spd
        await sess.start_attempt_async()
        for _ in range(600):
            if sess.state != CompetitionState.ATTEMPT_RUNNING:
                break
            await asyncio.sleep(0.03)
        return sess.attempts[-1]

    att_fast = asyncio.run(run_at_speed(100, "shortest_distance"))
    att_slow = asyncio.run(run_at_speed(35, "shortest_distance"))
    assert att_fast.succeeded and att_slow.succeeded
    assert att_fast.execution_time_s == att_slow.execution_time_s
    assert att_fast.distance_cells == att_slow.distance_cells == 13
    assert att_fast.turns == att_slow.turns

    att_turns = asyncio.run(run_at_speed(100, "fewest_turns"))
    assert att_turns.succeeded
    assert att_turns.used_cpp_firmware is True
    assert all("route_opt=fewest_turns" in (e.get("source_trace") or "") for e in att_turns.decision_trace)


def test_strict_usi_parity_and_original_firmware_unchanged():
    """
    Proves:
    - Original hardware files in robot/firmware/ remain untouched (no simulation shims).
    - Strict USI-27 parity mode runs (0,0) N with 2 exploration rounds + final run.
    """
    fw_dir = Path(__file__).resolve().parents[2] / "robot" / "firmware"
    ino = (fw_dir / "Simple_Run_Micromouse_V1.ino").read_text(encoding="utf-8")
    algo = (fw_dir / "Maze_Algorithm.cpp").read_text(encoding="utf-8")
    motion = (fw_dir / "Motion_Planner.cpp").read_text(encoding="utf-8")
    sensors = (fw_dir / "IR_Sensors.cpp").read_text(encoding="utf-8")

    for src in (ino, algo, motion, sensors):
        assert "SIMULATION_MODE" not in src
        assert "g_finalRunMode" not in src
        assert "hal_wall" not in src
    assert "void setup()" in ino and "Exploration_Rounds" in ino
    assert "moveForward_gyro" in motion
    assert "lookupTable" in sensors

    # Classic 8x8 matches original (0,0) N assumptions (N open, E/S/W walled)
    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")

    async def run_strict():
        s = SimulationSession(
            "strict-parity",
            m8,
            "usi-27-default",
            8,
            exploration_rounds=2,
            speed=100,
            strict_usi_parity=True,
        )
        return await s.run()

    res = asyncio.run(run_strict())
    assert res["status"] == "COMPLETED"
    assert res["state"]["stats"]["run_count"] >= 3
