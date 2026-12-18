from __future__ import annotations

from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency
from app.simulation.mms_engine import MMSSimulatorEngine


def _build_sensor_test_maze():
    # 4x4 maze where cell (1,1) has North wall and East wall, South & West open
    m = create_empty_maze(4, 4, enclosed=True)
    m.walls[1][1].n = True
    m.walls[1][1].e = True
    m.walls[1][1].s = False
    m.walls[1][1].w = False
    return enforce_boundary_and_consistency(m)


def test_sensors_all_four_orientations_and_internal_map():
    maze = _build_sensor_test_maze()
    eng = MMSSimulatorEngine(maze)

    # Unknown walls must initially be None (not treated as known walls)
    assert eng.known_walls[1][1]["n"] is None
    assert eng.known_walls[1][1]["e"] is None
    assert eng.known_walls[1][1]["s"] is None
    assert eng.known_walls[1][1]["w"] is None

    # Move from (0,0) -> (1,1): East, then North
    assert eng.dispatch("turnRight")[0] == "ack"
    assert eng.dispatch("moveForward")[0] == "ack"
    assert eng.dispatch("turnLeft")[0] == "ack"
    assert eng.dispatch("moveForward")[0] == "ack"
    assert (eng.cell_x, eng.cell_y) == (1, 1)

    # Facing North at (1,1): Front=N(True), Right=E(True), Back=S(False), Left=W(False)
    assert eng.semi_dir == "N"
    assert eng.dispatch("wallFront")[0] == "true"
    assert eng.dispatch("wallRight")[0] == "true"
    assert eng.dispatch("wallLeft")[0] == "false"
    assert eng.dispatch("wallBack")[0] == "false"

    # Sensor queries populate robot's internal map
    assert eng.known_walls[1][1]["n"] is True
    assert eng.known_walls[1][1]["e"] is True
    assert eng.known_walls[1][1]["w"] is False
    assert eng.known_walls[1][1]["s"] is False
    assert eng.known_walls[1][2]["s"] is True  # Consistent neighbor update

    # Facing East
    eng.dispatch("turnRight")
    assert eng.semi_dir == "E"
    assert eng.dispatch("wallFront")[0] == "true"
    assert eng.dispatch("wallLeft")[0] == "true"
    assert eng.dispatch("wallRight")[0] == "false"
    assert eng.dispatch("wallBack")[0] == "false"

    # Facing South
    eng.dispatch("turnRight")
    assert eng.semi_dir == "S"
    assert eng.dispatch("wallFront")[0] == "false"
    assert eng.dispatch("wallLeft")[0] == "true"
    assert eng.dispatch("wallRight")[0] == "false"
    assert eng.dispatch("wallBack")[0] == "true"

    # Facing West
    eng.dispatch("turnRight")
    assert eng.semi_dir == "W"
    assert eng.dispatch("wallFront")[0] == "false"
    assert eng.dispatch("wallLeft")[0] == "false"
    assert eng.dispatch("wallRight")[0] == "true"
    assert eng.dispatch("wallBack")[0] == "true"


def test_collision_and_mms_scoring():
    m = create_empty_maze(4, 4, enclosed=True)
    # Place North wall on (0,0) -> moving forward North immediately crashes
    m.walls[0][0].n = True
    m = enforce_boundary_and_consistency(m)
    eng = MMSSimulatorEngine(m)

    reply, is_motion, evt = eng.dispatch("moveForward")
    assert reply == "crash"
    assert is_motion is True
    assert eng.crashed is True
    assert eng.solved is False
    assert eng.compute_score() == 2000.0  # Unsolved default MMS score

    # Solve a 4x4 open maze and verify MMS scoring formula
    open4 = create_empty_maze(4, 4, enclosed=True)
    eng2 = MMSSimulatorEngine(open4)
    # From (0,0) facing N, go (0,1) -> turnRight -> (1,1) which is a center goal of 4x4!
    eng2.dispatch("moveForward")  # 2 half-steps -> eff=2
    eng2.dispatch("turnRight")    # 1 turn
    eng2.dispatch("moveForward")  # 2 half-steps -> eff=2
    assert eng2.goal_reached is True
    assert eng2.solved is True
    st = eng2.get_stats()
    expected = st.best_run_turns + st.best_run_effective_distance + 0.1 * (
        st.total_turns + st.total_effective_distance
    )
    assert abs(st.score - round(expected, 2)) < 1e-6
