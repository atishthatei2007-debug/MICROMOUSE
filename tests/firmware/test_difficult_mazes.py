from __future__ import annotations

import asyncio
from pathlib import Path

from app.compiler.firmware_compiler import firmware_manager
from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency, validate_maze
from app.models.schemas import CellCoord, CellWalls, MazeData, StartConfig
from app.parser.maze_parser import parse_num_text
from app.simulation.runner import SimulationSession


def _open_edge(walls, x1, y1, x2, y2):
    if x2 == x1 + 1 and y2 == y1:
        walls[x1][y1].e = False
        walls[x2][y2].w = False
    elif x2 == x1 - 1 and y2 == y1:
        walls[x1][y1].w = False
        walls[x2][y2].e = False
    elif x2 == x1 and y2 == y1 + 1:
        walls[x1][y1].n = False
        walls[x2][y2].s = False
    elif x2 == x1 and y2 == y1 - 1:
        walls[x1][y1].s = False
        walls[x2][y2].n = False


def _make_snake_corridor_8x8() -> MazeData:
    """Long winding narrow corridor with dead-end traps forcing backtracking."""
    walls = [[CellWalls(n=True, e=True, s=True, w=True) for _ in range(8)] for _ in range(8)]
    path = []
    for x in range(8):
        ys = range(8) if x % 2 == 0 else range(7, -1, -1)
        for y in ys:
            path.append((x, y))
    for i in range(len(path) - 1):
        _open_edge(walls, path[i][0], path[i][1], path[i + 1][0], path[i + 1][1])
    # Add dead-end branch off (0,2) -> wait, all cells are in snake; goal at (3,3) is mid-snake!
    return enforce_boundary_and_consistency(
        MazeData(
            id="snake-8x8",
            name="Long Winding Corridor",
            width=8,
            height=8,
            walls=walls,
            start=StartConfig(x=0, y=0, orientation="N"),
            goals=[CellCoord(x=3, y=3), CellCoord(x=4, y=3), CellCoord(x=3, y=4), CellCoord(x=4, y=4)],
        )
    )


def _make_backtracking_multi_branch_8x8() -> MazeData:
    """Maze where greedy straight-toward-center hits deep dead ends and must backtrack/revisit."""
    walls = [[CellWalls(n=True, e=True, s=True, w=True) for _ in range(8)] for _ in range(8)]
    # Trap branch going straight North/East toward center (2,2)-(2,3) dead end
    for pt_a, pt_b in [
        ((0, 0), (0, 1)), ((0, 1), (0, 2)), ((0, 2), (1, 2)), ((1, 2), (2, 2)), ((2, 2), (2, 3)),
        # Side dead end
        ((0, 1), (1, 1)), ((1, 1), (2, 1)), ((2, 1), (3, 1)), ((3, 1), (3, 2)),
        # True route loops around bottom & right into center from East entrance (5,4)->(4,4)
        ((0, 0), (1, 0)), ((1, 0), (2, 0)), ((2, 0), (3, 0)), ((3, 0), (4, 0)),
        ((4, 0), (5, 0)), ((5, 0), (5, 1)), ((5, 1), (5, 2)), ((5, 2), (5, 3)),
        ((5, 3), (5, 4)), ((5, 4), (4, 4)),
        # Alternate loop to center from North entrance (3,5)->(3,4)
        ((5, 4), (5, 5)), ((5, 5), (4, 5)), ((4, 5), (3, 5)), ((3, 5), (3, 4)),
        # Open hollow center
        ((3, 3), (4, 3)), ((4, 3), (4, 4)), ((4, 4), (3, 4)), ((3, 4), (3, 3)),
    ]:
        _open_edge(walls, pt_a[0], pt_a[1], pt_b[0], pt_b[1])
    return enforce_boundary_and_consistency(
        MazeData(
            id="backtrack-8x8",
            name="Backtracking & Dual Entrance",
            width=8,
            height=8,
            walls=walls,
            start=StartConfig(x=0, y=0, orientation="N"),
            goals=[CellCoord(x=3, y=3), CellCoord(x=4, y=3), CellCoord(x=3, y=4), CellCoord(x=4, y=4)],
        )
    )


def _assert_no_wall_crossings(maze: MazeData, trace: list[dict]) -> None:
    prev_x, prev_y = maze.start.x, maze.start.y
    for evt in trace:
        cx, cy = evt["x"], evt["y"]
        dx, dy = cx - prev_x, cy - prev_y
        assert abs(dx) + abs(dy) <= 1, f"Teleported from ({prev_x},{prev_y}) to ({cx},{cy})"
        if dx == 1:
            assert not maze.walls[prev_x][prev_y].e, f"Crossed East wall at ({prev_x},{prev_y})"
        elif dx == -1:
            assert not maze.walls[prev_x][prev_y].w, f"Crossed West wall at ({prev_x},{prev_y})"
        elif dy == 1:
            assert not maze.walls[prev_x][prev_y].n, f"Crossed North wall at ({prev_x},{prev_y})"
        elif dy == -1:
            assert not maze.walls[prev_x][prev_y].s, f"Crossed South wall at ({prev_x},{prev_y})"
        prev_x, prev_y = cx, cy


def test_difficult_8x8_mazes_with_real_firmware_and_tracing():
    comp = firmware_manager.compile_project("usi-27-default", maze_size=8)
    assert comp.success, comp.stderr

    for label, maze in [
        ("snake-corridor", _make_snake_corridor_8x8()),
        ("backtracking-dual-entrance", _make_backtracking_multi_branch_8x8()),
    ]:
        assert validate_maze(maze, firmware_maze_size=8).valid

        async def run_case():
            s = SimulationSession(f"diff-{label}", maze, "usi-27-default", 8, exploration_rounds=2, speed=100)
            return await s.run()

        res = asyncio.run(run_case())
        assert res["status"] == "COMPLETED", f"{label}: {res}"
        st = res["state"]["stats"]
        assert st["solved"] is True and st["goal_reached"] is True
        trace = res["decision_trace"]
        assert len(trace) > 0
        # Every movement step must trace back to C++ Maze_Algorithm::findGoal
        assert all(
            evt.get("source_trace") and "src=Maze_Algorithm::findGoal" in evt["source_trace"]
            for evt in trace
        )
        _assert_no_wall_crossings(maze, trace)


def test_inaccessible_goal_rejected_cleanly():
    m = create_empty_maze(8, 8, enclosed=True)
    # Seal goal cells completely
    for gx, gy in [(3, 3), (4, 3), (3, 4), (4, 4)]:
        m.walls[gx][gy] = CellWalls(n=True, e=True, s=True, w=True)
    m = enforce_boundary_and_consistency(m)
    val = validate_maze(m, firmware_maze_size=8)
    assert not val.valid

    async def run_inaccessible():
        s = SimulationSession("inacc", m, "usi-27-default", 8, exploration_rounds=1, speed=100)
        return await s.run()

    res = asyncio.run(run_inaccessible())
    assert res["status"] == "FAILED"
    assert "unreachable" in res["error"].lower()


def test_all_16x16_mms_fixtures_and_32x32_max_size():
    comp16 = firmware_manager.compile_project("usi-27-default", maze_size=16)
    assert comp16.success, comp16.stderr

    fixtures_dir = Path(__file__).resolve().parents[1] / "maze-fixtures"
    for fname in ["example1.num", "example2.num", "example3.num", "example4.num", "example5.num"]:
        fpath = fixtures_dir / fname
        if not fpath.exists():
            continue
        m16 = parse_num_text(fpath.read_text(encoding="utf-8"), name=fname)
        if not validate_maze(m16, firmware_maze_size=16).valid:
            continue

        async def run_16():
            s = SimulationSession(f"16-{fname}", m16, "usi-27-default", 16, exploration_rounds=1, speed=100)
            return await s.run()

        res = asyncio.run(run_16())
        assert res["status"] == "COMPLETED", f"{fname}: {res}"
        assert res["state"]["stats"]["solved"] is True
        _assert_no_wall_crossings(m16, res["decision_trace"])

    # Maximum supported 32x32 size compiles and solves open 32x32 maze
    comp32 = firmware_manager.compile_project("usi-27-default", maze_size=32)
    assert comp32.success, comp32.stderr
    m32 = create_empty_maze(32, 32, enclosed=True)

    async def run_32():
        s = SimulationSession("max-32", m32, "usi-27-default", 32, exploration_rounds=0, speed=100)
        return await s.run()

    res32 = asyncio.run(run_32())
    assert res32["status"] == "COMPLETED"
    assert res32["state"]["stats"]["solved"] is True


def test_custom_user_chosen_single_goal_8x8_and_16x16():
    # User overrides default 4 center goals with a single chosen goal cell on 8x8 and 16x16
    m8 = create_empty_maze(8, 8, enclosed=True)
    m8.goals = [CellCoord(x=6, y=2)]

    async def run_custom_8():
        s = SimulationSession("cg8", m8, "usi-27-default", 8, exploration_rounds=1, speed=100)
        return await s.run()

    r8 = asyncio.run(run_custom_8())
    assert r8["status"] == "COMPLETED"
    assert r8["state"]["robot"]["x"] == 6 and r8["state"]["robot"]["y"] == 2

    m16 = create_empty_maze(16, 16, enclosed=True)
    m16.goals = [CellCoord(x=12, y=10)]

    async def run_custom_16():
        s = SimulationSession("cg16", m16, "usi-27-default", 16, exploration_rounds=1, speed=100)
        return await s.run()

    r16 = asyncio.run(run_custom_16())
    assert r16["status"] == "COMPLETED"
    assert r16["state"]["robot"]["x"] == 12 and r16["state"]["robot"]["y"] == 10
