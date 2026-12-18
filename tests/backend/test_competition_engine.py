from __future__ import annotations

import asyncio
import pytest
from fastapi.testclient import TestClient

from app.competition.manager import (
    CompetitionLockError,
    CompetitionSession,
    CompetitionState,
    InvalidTransitionError,
)
from app.competition.planner import (
    FrozenDiscoveredMap,
    freeze_discovered_map,
    plan_route_from_discovered_map,
)
from app.competition.profiles import get_competition_profiles, get_profile_by_id
from app.competition.scoring import AttemptScoreInput, score_attempt
from app.main import app
from app.maze.default_mazes import get_builtin_mazes
from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency
from app.models.schemas import CellCoord
from app.simulation.mms_engine import MMSSimulatorEngine


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


def _populate_known_path_open8(eng: MMSSimulatorEngine) -> None:
    """Discover a 6-cell L-path (0,0)->(0,3)->(3,3) while leaving (1,0)->(3,0)->(3,3) unexplored."""
    # North from (0,0) to (0,3)
    for _ in range(3):
        eng.dispatch("wallFront")
        eng.dispatch("wallLeft")
        eng.dispatch("wallRight")
        eng.dispatch("moveForward")
    # Turn East and go to (3,3)
    eng.dispatch("turnRight")
    for _ in range(3):
        eng.dispatch("wallFront")
        eng.dispatch("wallLeft")
        eng.dispatch("wallRight")
        eng.dispatch("moveForward")


def test_competition_profiles_and_meshmerize_guard():
    profiles = get_competition_profiles()
    ids = {p.id for p in profiles}
    assert {"iit_jodhpur_prometeo", "iit_bombay_meshmerize", "custom_competition"} <= ids

    p_iitj = get_profile_by_id("iit_jodhpur_prometeo")
    assert p_iitj.calibration_seconds == 300.0
    assert p_iitj.competition_seconds == 600.0
    assert p_iitj.max_attempts == 5
    assert p_iitj.allows_wall_micromouse_firmware is True

    p_mesh = get_profile_by_id("iit_bombay_meshmerize")
    assert p_mesh.category == "line_maze"
    assert p_mesh.calibration_seconds == 180.0
    assert p_mesh.competition_seconds == 150.0
    assert p_mesh.max_attempts == 3
    assert p_mesh.allows_wall_micromouse_firmware is False

    # Meshmerize must refuse running USI-27 wall-sensing Micromouse firmware
    m8 = create_empty_maze(8, 8, enclosed=True)
    sess = CompetitionSession("mesh-1", p_mesh, m8, clock=FakeClock())
    with pytest.raises(ValueError, match="line_maze"):
        sess.reveal_maze()


def test_timers_manual_calibration_timeout_locks_and_five_attempts():
    clk = FakeClock(100.0)
    prof = get_profile_by_id("iit_jodhpur_prometeo")
    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")

    sess = CompetitionSession("comp-t1", prof, m8, clock=clk)
    assert sess.state == CompetitionState.COMPETITION_SETUP
    assert sess.calibration_remaining_s() == 300.0
    assert sess.competition_remaining_s() == 600.0

    # Invalid direct jump to CALIBRATION before reveal
    with pytest.raises(InvalidTransitionError):
        asyncio.run(sess.start_calibration(run_firmware=False))

    sess.reveal_maze()
    assert sess.state == CompetitionState.MAZE_REVEALED
    # Restrictions lock maze/firmware edits during active competition
    with pytest.raises(CompetitionLockError):
        sess.update_maze(m8)

    asyncio.run(sess.start_calibration(run_firmware=False))
    assert sess.state == CompetitionState.CALIBRATION

    # Advance 120s into 5-minute calibration -> 180s left; competition timer NOT started yet!
    clk.advance(120.0)
    assert sess.calibration_remaining_s() == 180.0
    assert sess.competition_remaining_s() == 600.0

    # Test calibration timeout at 300s when no path discovered -> FAILED
    clk.advance(185.0)
    sess.check_timers_sync()
    assert sess.calibration_timed_out is True
    assert sess.state == CompetitionState.FAILED

    # Now test calibration timeout WITH a valid discovered path -> freezes map & enters READY_FOR_ATTEMPTS
    clk2 = FakeClock(0.0)
    open8 = create_empty_maze(8, 8, enclosed=True)
    sess2 = CompetitionSession("comp-t2", prof, open8, clock=clk2)
    sess2.reveal_maze()
    asyncio.run(sess2.start_calibration(run_firmware=False))
    assert sess2.calibration_engine is not None
    # Walk a longer path (0,0)->(0,5)->(3,5)->(3,4) = 9 cells while (0,0)->(3,3) is 6 cells (unexplored shortcut!)
    eng = sess2.calibration_engine
    for _ in range(5):
        eng.dispatch("wallFront"); eng.dispatch("wallLeft"); eng.dispatch("wallRight")
        eng.dispatch("moveForward")
    eng.dispatch("turnRight")
    for _ in range(3):
        eng.dispatch("wallFront"); eng.dispatch("wallLeft"); eng.dispatch("wallRight")
        eng.dispatch("moveForward")
    eng.dispatch("turnRight")
    eng.dispatch("wallFront"); eng.dispatch("wallLeft"); eng.dispatch("wallRight")
    eng.dispatch("moveForward")  # arrives at (3,4)

    clk2.advance(301.0)
    sess2.check_timers_sync()
    assert sess2.state == CompetitionState.READY_FOR_ATTEMPTS
    assert sess2.calibration_timed_out is True
    assert sess2.frozen_map is not None
    assert sess2.saved_route is not None and sess2.saved_route.valid is True
    assert sess2.saved_route.unexplored_shortcut_possible is True
    assert sess2.saved_route.warning is not None

    # Execute all 5 independent attempts within shared 10-minute competition window
    frozen_snapshot = sess2.frozen_map.model_dump()
    route_snapshot = sess2.saved_route.model_dump()

    for idx in range(1, 6):
        clk2.advance(10.0)  # shared overall competition timer advances
        att = sess2.execute_attempt_sync()
        assert att.attempt_number == idx
        assert att.succeeded is True
        assert sess2.attempts_remaining() == 5 - idx
        # Map & saved route must remain frozen and identical between attempts
        assert sess2.frozen_map.model_dump() == frozen_snapshot
        assert sess2.saved_route.model_dump() == route_snapshot
        if idx < 5:
            sess2.reset_robot_for_attempt()
            assert sess2.active_attempt_engine.cell_x == 0
            assert sess2.active_attempt_engine.cell_y == 0

    assert sess2.state == CompetitionState.FINAL_RESULTS
    assert sess2.attempts_remaining() == 0
    results = sess2.get_final_results()
    assert results.result_status == "COMPLETED"
    assert results.total_attempts == 5
    assert results.successful_attempts == 5
    assert results.best_attempt is not None

    # Attempt 6 must be rejected
    with pytest.raises(InvalidTransitionError):
        sess2.execute_attempt_sync()


def test_competition_overall_timeout_and_failed_run_handling():
    clk = FakeClock(0.0)
    prof = get_profile_by_id("iit_jodhpur_prometeo")
    open8 = create_empty_maze(8, 8, enclosed=True)
    sess = CompetitionSession("comp-exp", prof, open8, clock=clk)
    sess.reveal_maze()
    asyncio.run(sess.start_calibration(run_firmware=False))
    _populate_known_path_open8(sess.calibration_engine)
    clk.advance(60.0)
    sess.end_calibration_sync(timed_out=False)
    assert sess.state == CompetitionState.READY_FOR_ATTEMPTS

    # Attempt 1 succeeds in 2s
    clk.advance(2.0)
    a1 = sess.execute_attempt_sync()
    assert a1.succeeded is True

    # Attempt 2 incurs a manual touch penalty (+15s) so Attempt 1 stays the best run!
    sess.prepare_attempt()
    sess.add_touch_penalty()
    clk.advance(1.5)
    # Manually complete via saved route
    for cmd in sess.saved_route.movement_sequence:
        sess.active_attempt_engine.dispatch(cmd)
    a2 = sess._finalize_attempt(sess.active_attempt_engine, crashed=False, failure_reason=None)
    assert a2.penalties_s == 15.0
    assert sess.get_final_results().best_attempt.attempt_number == 1

    # Advance past overall 10-minute competition window (598s more -> total > 600s)
    clk.advance(605.0)
    sess.check_timers_sync()
    assert sess.competition_timed_out is True
    assert sess.state == CompetitionState.FINAL_RESULTS
    with pytest.raises(InvalidTransitionError):
        sess.execute_attempt_sync()


def test_ground_truth_isolation_and_failed_collision_never_wins():
    # Planner must ONLY see frozen.known_walls, never truth maze!
    open8 = create_empty_maze(8, 8, enclosed=True)
    # Build a frozen map where only (0,0)->(0,1)->(1,1)->(2,1)->(3,1)->(3,2)->(3,3) is known open
    eng = MMSSimulatorEngine(open8)
    _populate_known_path_open8(eng)
    frozen = freeze_discovered_map(open8, eng.known_walls, eng.visited_cells, "p", "b", 10.0)
    route = plan_route_from_discovered_map(frozen, 0, 0, "N", open8.goals, "shortest_distance")
    assert route.valid is True
    # Even though ground-truth open8 has direct path (0,0)->(3,3) of 6 cells,
    # suppose we verify planner did NOT use unknown cells (1,0), (2,0), (3,0)
    assert all(c in frozen.visited_cells for c in route.cells)

    # Failed / crashed attempt must never be marked COMPLETED or selected as winner
    prof = get_profile_by_id("iit_jodhpur_prometeo")
    bd_fail = score_attempt(
        prof,
        AttemptScoreInput(
            succeeded=False,
            execution_time_s=3.2,
            distance_half_steps=10,
            distance_cells=5,
            turns=2,
            effective_distance=10.0,
            collisions=1,
        ),
    )
    assert bd_fail.final_score is None
    assert "NOT COMPLETED" in bd_fail.summary

    # Custom formula scoring
    p_cust = get_profile_by_id("custom_competition")
    p_cust.scoring_method = "custom_formula"
    p_cust.custom_formula = "time_s * 2 + cells + touches * 10"
    bd_cust = score_attempt(
        p_cust,
        AttemptScoreInput(
            succeeded=True,
            execution_time_s=4.5,
            distance_half_steps=20,
            distance_cells=10,
            turns=3,
            effective_distance=20.0,
            touches=1,
        ),
    )
    assert bd_cust.final_score == 29.0


def test_real_cpp_firmware_calibration_and_multi_attempt_workflow():
    """End-to-end integration test executing real USI-27 C++ firmware during calibration, freezing map, and running 5 attempts."""
    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")
    prof = get_profile_by_id("iit_jodhpur_prometeo")
    prof.exploration_strategy = "exhaustive"

    async def run_e2e():
        sess = CompetitionSession("comp-cpp", prof, m8, firmware_project_id="usi-27-default", speed=100)
        sess.reveal_maze()
        await sess.start_calibration(run_firmware=True)
        # Wait for C++ calibration firmware to finish
        for _ in range(200):
            if sess.state != CompetitionState.CALIBRATION:
                break
            await asyncio.sleep(0.05)
        assert sess.state == CompetitionState.READY_FOR_ATTEMPTS, f"Unexpected state: {sess.state}, reason={sess.termination_reason}"
        assert sess.frozen_map is not None
        assert sess.frozen_map.exploration_pct > 50.0
        assert sess.saved_route is not None and sess.saved_route.valid is True

        for _ in range(5):
            att = sess.execute_attempt_sync()
            assert att.succeeded is True
        assert sess.state == CompetitionState.FINAL_RESULTS
        res = sess.get_final_results()
        assert res.result_status == "COMPLETED"
        assert res.total_attempts == 5
        assert res.best_attempt is not None
        return res

    res = asyncio.run(run_e2e())
    assert res.best_attempt.distance_cells == 13  # Classic Competition 8x8 optimal = 13 cells!


def test_competition_rest_api():
    client = TestClient(app)
    profs = client.get("/api/competition/profiles").json()
    assert len(profs) >= 3
    m8 = client.get("/api/mazes/presets").json()[1]  # Classic Competition 8x8

    created = client.post(
        "/api/competition/sessions",
        json={"profile_id": "iit_jodhpur_prometeo", "maze": m8, "firmware_project_id": "usi-27-default", "speed": 100},
    ).json()
    cid = created["id"]
    assert created["state"] == "COMPETITION_SETUP"

    rev = client.post(f"/api/competition/sessions/{cid}/reveal").json()
    assert rev["state"] == "MAZE_REVEALED"

    canc = client.post(f"/api/competition/sessions/{cid}/cancel").json()
    assert canc["state"] == "CANCELLED"
