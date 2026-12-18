from __future__ import annotations

from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency
from app.simulation.mms_engine import MMSSimulatorEngine, get_effective_distance


def test_mms_multi_step_half_step_and_45_turns():
    m = create_empty_maze(8, 8, enclosed=True)
    m.walls[0][3].n = True  # wall between (0,3) and (0,4)
    m = enforce_boundary_and_consistency(m)
    eng = MMSSimulatorEngine(m)

    assert eng.dispatch("mazeWidth")[0] == "8"
    assert eng.dispatch("mazeHeight")[0] == "8"

    # Half-step forward: (1,1) -> (1,2) on horizontal edge
    assert eng.dispatch("moveForwardHalf 1")[0] == "ack"
    assert (eng.semi_x, eng.semi_y) == (1, 2)

    # 45-degree rotations and diagonal edge wall checks (matching Window.cpp)
    assert eng.dispatch("turnRight45")[0] == "ack"
    assert eng.semi_dir == "NE"
    # On horizontal edge (1,2) facing NE: checks tile(0,1).east -> False
    assert eng.dispatch("wallFront")[0] == "false"

    assert eng.dispatch("turnLeft45")[0] == "ack"
    assert eng.semi_dir == "N"
    assert eng.dispatch("moveForwardHalf 1")[0] == "ack"
    assert (eng.cell_x, eng.cell_y) == (0, 1)

    # Move forward 2 cells -> (0,3) where North wall exists
    assert eng.dispatch("moveForward 2")[0] == "ack"
    assert (eng.cell_x, eng.cell_y) == (0, 3)

    # Immediate collision on wallFront(0): must NOT increment distance
    dist_before = eng.total_distance
    reply, _, _ = eng.dispatch("moveForward 1")
    assert reply == "crash"
    assert eng.total_distance == dist_before

    # Zero / negative moveForward returns crash without adding stats
    assert eng.dispatch("moveForward 0")[0] == "crash"
    assert eng.dispatch("moveForward -2")[0] == "crash"
    assert eng.total_distance == dist_before


def test_mms_effective_distance_reset_text_color_and_getstat():
    m = create_empty_maze(8, 8, enclosed=True)
    eng = MMSSimulatorEngine(m)

    assert get_effective_distance(2) == 2.0
    assert get_effective_distance(4) == 3.0
    assert get_effective_distance(10) == 6.0  # 5 cells -> 10 half-steps -> 10/2 + 1 = 6

    # Text truncation (10 chars) and non-printable ASCII replacement
    eng.dispatch("setText 0 0 Hello\tWorld123")
    assert eng.tile_texts[(0, 0)] == "Hello?Worl"
    eng.dispatch("clearText 0 0")
    assert (0, 0) not in eng.tile_texts
    eng.dispatch("setText 1 1 ABC")
    eng.dispatch("clearAllText")
    assert eng.tile_texts == {}

    # Color & Wall display commands
    eng.dispatch("setColor 2 2 g")
    assert eng.tile_colors[(2, 2)] == "g"
    eng.dispatch("clearColor 2 2")
    assert (2, 2) not in eng.tile_colors
    eng.dispatch("setColor 3 3 c")
    eng.dispatch("clearAllColor")
    assert eng.tile_colors == {}

    eng.dispatch("setWall 1 1 n")
    assert eng.known_walls[1][1]["n"] is True
    assert eng.known_walls[1][2]["s"] is True
    eng.dispatch("clearWall 1 1 n")
    assert eng.known_walls[1][1]["n"] is False
    assert eng.known_walls[1][2]["s"] is False

    # Reset flow & 15-point effective distance penalty on next run
    assert eng.dispatch("wasReset")[0] == "false"
    eng.was_reset_flag = True
    assert eng.dispatch("wasReset")[0] == "true"
    assert eng.dispatch("ackReset")[0] == "ack"
    assert eng.dispatch("wasReset")[0] == "false"
    assert (eng.cell_x, eng.cell_y) == (0, 0)
    assert eng.semi_dir == "N"

    # Next run starts with +15 penalty in effective distance
    eng.dispatch("moveForward 1")
    assert eng.current_run_effective_distance == 17.0  # 15 penalty + 2 half-steps
    assert eng.dispatch("getStat total-distance")[0] == "2"
    assert eng.dispatch("getStat best-run-distance")[0] == "-1"
    assert eng.dispatch("getStat score")[0] == "2000.0"
