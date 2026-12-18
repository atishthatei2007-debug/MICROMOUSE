from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from app.maze.maze_model import enforce_boundary_and_consistency, get_center_positions
from app.models.schemas import CellCoord, CellWalls, MazeData, StartConfig
from app.parser.maze_parser import parse_map_text, parse_num_text


def build_robojunkies_8x8_maze() -> MazeData:
    """
    Exact topological mapping of the RoboJunkies track PDF into an 8x8 Micromouse
    arena (cells x=0..5, y=0..6 active; start=(1,0) facing W, goal=(5,0)).
    """
    w, h = 8, 8
    walls = [[CellWalls(n=True, e=True, s=True, w=True) for _ in range(h)] for _ in range(w)]

    def open_edge(x1: int, y1: int, x2: int, y2: int) -> None:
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

    def open_chain(pts: List[tuple[int, int]]) -> None:
        for i in range(len(pts) - 1):
            open_edge(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])

    # Top bar (y=6) & left loop down to y=4
    open_chain([(5, 3), (5, 4), (5, 5), (5, 6), (4, 6), (3, 6), (2, 6), (1, 6), (0, 6), (0, 5), (1, 5), (1, 4), (0, 4)])
    # Left middle-upper branch & central-left vertical spine (x=2)
    open_chain([(1, 4), (2, 4), (2, 3), (2, 2), (2, 1), (2, 0)])
    # Left L-branch at y=3 -> y=2 -> joins spine at (2,2)
    open_chain([(0, 3), (1, 3), (1, 2), (0, 2)])
    open_edge(1, 2, 2, 2)
    # Left lower corridor at y=1 -> y=0 -> start (1,0)
    open_chain([(2, 1), (1, 1), (0, 1), (0, 0), (1, 0)])
    # Right side under ROBO JUNKIES: (5,4) -> (4,4) -> (4,0), dead-end stub (5,2), goal (5,0)
    open_chain([(5, 4), (4, 4), (4, 3), (4, 2), (4, 1), (4, 0)])
    open_edge(4, 2, 5, 2)
    open_chain([(4, 1), (5, 1), (5, 0)])

    return enforce_boundary_and_consistency(
        MazeData(
            id="preset-robojunkies-8x8",
            name="RoboJunkies Track",
            width=w,
            height=h,
            walls=walls,
            start=StartConfig(x=1, y=0, orientation="W"),
            goals=[CellCoord(x=5, y=0)],
            source_format="preset",
        )
    )

DEFAULT_8X8_MAP = """+---+---+---+---+---+---+---+---+
|               |               |
+   +---+---+   +   +---+---+   +
|   |       |       |       |   |
+   +   +   +---+---+   +   +   +
|       |               |       |
+---+   +---+   +---+   +   +---+
|   |           |       |       |
+   +---+   +   +   +---+---+   +
|       |   |               |   |
+   +   +   +---+---+---+   +   +
|   |   |       |       |   |   |
+   +   +---+   +   +   +   +   +
|   |               |           |
+   +---+---+   +---+---+   +---+
|   |                           |
+---+---+---+---+---+---+---+---+
"""

DEFAULT_8X8_LOOP_MAP = """+---+---+---+---+---+---+---+---+
|                               |
+   +---+---+   +   +---+---+   +
|   |       |   |   |       |   |
+   +   +   +   +   +   +   +   +
|       |               |       |
+---+   +---+       +---+   +   +
|               |               |
+   +---+   +   +   +---+   +   +
|       |   |       |       |   |
+   +   +   +---+   +   +   +   +
|   |                   |   |   |
+   +   +---+---+---+   +   +   +
|   |                           |
+   +---+---+   +---+---+   +   +
|   |                           |
+---+---+---+---+---+---+---+---+
"""


def get_builtin_mazes() -> List[MazeData]:
    presets: List[MazeData] = []

    rj = build_robojunkies_8x8_maze()
    presets.append(rj)

    m8 = parse_map_text(DEFAULT_8X8_MAP, name="Classic Competition 8x8")
    m8.id = "preset-8x8-classic"
    m8.source_format = "preset"
    presets.append(enforce_boundary_and_consistency(m8))

    m8_loop = parse_map_text(DEFAULT_8X8_LOOP_MAP, name="Looped Arena 8x8")
    m8_loop.id = "preset-8x8-loop"
    m8_loop.source_format = "preset"
    presets.append(enforce_boundary_and_consistency(m8_loop))

    # Load MMS 16x16 fixtures from tests/maze-fixtures if present
    fixtures_dir = Path(__file__).resolve().parents[3] / "tests" / "maze-fixtures"
    for fname, label in [
        ("example1.num", "MMS Classic 16x16 (Example 1)"),
        ("example2.num", "MMS Open Spiral 16x16 (Example 2)"),
        ("example3.num", "MMS Dense Maze 16x16 (Example 3)"),
    ]:
        fpath = fixtures_dir / fname
        if fpath.exists():
            m16 = parse_num_text(fpath.read_text(encoding="utf-8"), name=label)
            m16.id = f"preset-{fname.replace('.', '-')}"
            m16.source_format = "preset"
            presets.append(enforce_boundary_and_consistency(m16))

    return presets
