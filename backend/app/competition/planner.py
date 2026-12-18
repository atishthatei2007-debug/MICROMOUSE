from __future__ import annotations

import hashlib
import heapq
import json
from collections import deque
from typing import Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from app.competition.profiles import RouteOptimizationMethod
from app.maze.maze_model import get_center_positions
from app.models.schemas import CellCoord, MazeData, Orientation

DIR_DELTA: Dict[Orientation, Tuple[int, int, str]] = {
    "N": (0, 1, "n"),
    "E": (1, 0, "e"),
    "S": (0, -1, "s"),
    "W": (-1, 0, "w"),
}
LEFT_OF: Dict[Orientation, Orientation] = {"N": "W", "W": "S", "S": "E", "E": "N"}
RIGHT_OF: Dict[Orientation, Orientation] = {"N": "E", "E": "S", "S": "W", "W": "N"}
BACK_OF: Dict[Orientation, Orientation] = {"N": "S", "S": "N", "E": "W", "W": "E"}


class FrozenDiscoveredMap(BaseModel):
    maze_hash: str
    width: int
    height: int
    start_x: int = 0
    start_y: int = 0
    start_orientation: Orientation = "N"
    goals: List[CellCoord] = Field(default_factory=list)
    known_walls: List[List[Dict[str, Optional[bool]]]]
    visited_cells: List[CellCoord]
    total_cells: int
    exploration_pct: float
    firmware_project_id: str
    firmware_build_id: str
    calibration_duration_s: float
    allow_unknown_passages: bool = False
    serialized_map_text: str = ""


class RouteComparison(BaseModel):
    used_cpp_firmware: bool = True
    matches_reference_distance: bool = False
    matches_reference_cells: bool = False
    cpp_distance_cells: int = 0
    cpp_turns: int = 0
    reference_distance_cells: int = 0
    reference_turns: int = 0
    discrepancy_note: str = ""


class PlannedRoute(BaseModel):
    valid: bool
    method: RouteOptimizationMethod
    cells: List[CellCoord] = Field(default_factory=list)
    movement_sequence: List[str] = Field(default_factory=list)
    distance_cells: int = 0
    distance_half_steps: int = 0
    turns: int = 0
    globally_proven_shortest: bool = False
    unexplored_shortcut_possible: bool = True
    optimistic_lower_bound_cells: Optional[int] = None
    warning: Optional[str] = None
    failure_reason: Optional[str] = None


def compute_maze_hash(maze: MazeData) -> str:
    payload = {
        "w": maze.width,
        "h": maze.height,
        "start": maze.start.model_dump(),
        "goals": [g.model_dump() for g in maze.goals],
        "walls": [[c.model_dump() for c in col] for col in maze.walls],
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def serialize_frozen_map_for_cpp(
    frozen: FrozenDiscoveredMap,
    allow_unknown: Optional[bool] = None,
) -> str:
    """
    Serialize the frozen discovered map with explicit tri-state wall encoding:
      W = known wall (True)
      O = known open passage (False)
      U = unknown passage (None)
    Never includes ground-truth walls.
    """
    allow_flag = frozen.allow_unknown_passages if allow_unknown is None else allow_unknown
    visited_set = {(c.x, c.y) for c in frozen.visited_cells}

    def _tok(val: Optional[bool]) -> str:
        if val is True:
            return "W"
        if val is False:
            return "O"
        return "U"

    lines = [
        f"MAZE_HASH {frozen.maze_hash}",
        f"SIZE {frozen.width} {frozen.height}",
        f"START {frozen.start_x} {frozen.start_y} {frozen.start_orientation}",
        f"ALLOW_UNKNOWN {1 if allow_flag else 0}",
    ]
    for cx in range(frozen.width):
        for cy in range(frozen.height):
            cw = frozen.known_walls[cx][cy]
            vis = 1 if (cx, cy) in visited_set else 0
            lines.append(
                f"CELL {cx} {cy} {vis} {_tok(cw.get('n'))} {_tok(cw.get('e'))} "
                f"{_tok(cw.get('s'))} {_tok(cw.get('w'))}"
            )
    return "\n".join(lines) + "\n"


def freeze_discovered_map(
    maze: MazeData,
    known_walls: List[List[Dict[str, Optional[bool]]]],
    visited_cells: Set[Tuple[int, int]],
    firmware_project_id: str,
    firmware_build_id: str,
    calibration_duration_s: float,
    allow_unknown_passages: bool = False,
) -> FrozenDiscoveredMap:
    frozen_walls = [
        [dict(known_walls[x][y]) for y in range(maze.height)]
        for x in range(maze.width)
    ]
    total = max(1, maze.width * maze.height)
    sorted_visited = [CellCoord(x=x, y=y) for (x, y) in sorted(visited_cells)]
    goals = list(maze.goals) if maze.goals else get_center_positions(maze.width, maze.height)
    frozen = FrozenDiscoveredMap(
        maze_hash=compute_maze_hash(maze),
        width=maze.width,
        height=maze.height,
        start_x=maze.start.x,
        start_y=maze.start.y,
        start_orientation=maze.start.orientation,
        goals=goals,
        known_walls=frozen_walls,
        visited_cells=sorted_visited,
        total_cells=total,
        exploration_pct=round(100.0 * len(sorted_visited) / total, 1),
        firmware_project_id=firmware_project_id,
        firmware_build_id=firmware_build_id,
        calibration_duration_s=round(calibration_duration_s, 3),
        allow_unknown_passages=allow_unknown_passages,
    )
    frozen.serialized_map_text = serialize_frozen_map_for_cpp(frozen, allow_unknown=allow_unknown_passages)
    return frozen


def compare_cpp_path_with_reference(
    trail: List[Dict],
    total_distance_cells: int,
    total_turns: int,
    reference: PlannedRoute,
) -> RouteComparison:
    cpp_coords = [(int(pt["x"]), int(pt["y"])) for pt in trail]
    ref_coords = [(c.x, c.y) for c in reference.cells]
    same_cells = cpp_coords == ref_coords
    same_dist = total_distance_cells == reference.distance_cells

    if same_cells and total_turns == reference.turns:
        note = f"Exact match with Python Dijkstra reference ({total_distance_cells} cells, {total_turns} turns)."
    elif same_dist:
        note = (
            f"Matches optimal cell distance ({total_distance_cells} cells); "
            f"C++ tie-break took {total_turns} turns vs reference {reference.turns} turns."
        )
    else:
        note = (
            f"C++ path ({total_distance_cells} cells, {total_turns} turns) differs from "
            f"Python reference ({reference.distance_cells} cells, {reference.turns} turns)."
        )

    return RouteComparison(
        used_cpp_firmware=True,
        matches_reference_distance=same_dist,
        matches_reference_cells=same_cells,
        cpp_distance_cells=total_distance_cells,
        cpp_turns=total_turns,
        reference_distance_cells=reference.distance_cells,
        reference_turns=reference.turns,
        discrepancy_note=note,
    )


def _heading_between(a: Tuple[int, int], b: Tuple[int, int]) -> Orientation:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 1 and dy == 0:
        return "E"
    if dx == -1 and dy == 0:
        return "W"
    if dx == 0 and dy == 1:
        return "N"
    return "S"


def _cells_to_commands(cells: List[Tuple[int, int]], start_dir: Orientation) -> Tuple[List[str], int]:
    cmds: List[str] = []
    turns = 0
    cur_dir = start_dir
    for i in range(len(cells) - 1):
        target_dir = _heading_between(cells[i], cells[i + 1])
        if target_dir == cur_dir:
            pass
        elif target_dir == LEFT_OF[cur_dir]:
            cmds.append("turnLeft")
            turns += 1
        elif target_dir == RIGHT_OF[cur_dir]:
            cmds.append("turnRight")
            turns += 1
        elif target_dir == BACK_OF[cur_dir]:
            cmds.extend(["turnRight", "turnRight"])
            turns += 2
        cur_dir = target_dir
        cmds.append("moveForward")
    return cmds, turns


def plan_route_from_discovered_map(
    frozen: FrozenDiscoveredMap,
    start_x: int,
    start_y: int,
    start_dir: Orientation,
    goals: List[CellCoord],
    method: RouteOptimizationMethod = "shortest_distance",
) -> PlannedRoute:
    """
    Plans the shortest known route strictly using `frozen.known_walls`
    (never accesses any ground-truth maze!).
    - Known route: traverses ONLY verified open passages (`wall is False`).
    - Optimistic lower bound: traverses `wall is not True` (`False` or `None`) to
      detect whether unexplored regions could contain a shorter route.
    """
    w, h = frozen.width, frozen.height
    goal_set: Set[Tuple[int, int]] = (
        {(g.x, g.y) for g in goals}
        if goals
        else {(g.x, g.y) for g in get_center_positions(w, h)}
    )

    def find_best_path(allow_unknown: bool) -> Optional[List[Tuple[int, int]]]:
        # Dijkstra over (x, y, heading) so fewest_turns / balanced work cleanly too
        start_state = (start_x, start_y, start_dir)
        # Cost tuple: (primary_cost, secondary_cost)
        dist: Dict[Tuple[int, int, Orientation], Tuple[float, int]] = {start_state: (0.0, 0)}
        parent: Dict[Tuple[int, int, Orientation], Optional[Tuple[int, int, Orientation]]] = {start_state: None}
        pq: List[Tuple[float, int, int, int, Orientation]] = [(0.0, 0, start_x, start_y, start_dir)]
        best_goal_state: Optional[Tuple[int, int, Orientation]] = None

        while pq:
            c1, c2, cx, cy, cdir = heapq.heappop(pq)
            if (c1, c2) > dist[(cx, cy, cdir)]:
                continue
            if (cx, cy) in goal_set:
                best_goal_state = (cx, cy, cdir)
                break

            cell_w = frozen.known_walls[cx][cy]
            for ndir, (dx, dy, wkey) in DIR_DELTA.items():
                nx, ny = cx + dx, cy + dy
                if not (0 <= nx < w and 0 <= ny < h):
                    continue
                edge_val = cell_w.get(wkey)
                if allow_unknown:
                    if edge_val is True:
                        continue
                else:
                    if edge_val is not False:
                        continue

                if ndir == cdir:
                    turn_inc = 0
                elif ndir == BACK_OF[cdir]:
                    turn_inc = 2
                else:
                    turn_inc = 1

                if method == "fewest_turns":
                    step_c1 = c1 + turn_inc * 100.0 + 1.0
                    step_c2 = c2 + 1
                elif method == "balanced":
                    step_c1 = c1 + 1.0 + turn_inc * 0.4
                    step_c2 = c2 + 1
                else:  # shortest_distance (strict minimum cell steps, tie-break by fewer turns)
                    step_c1 = c1 + 1.0
                    step_c2 = c2 + turn_inc

                nxt = (nx, ny, ndir)
                if nxt not in dist or (step_c1, step_c2) < dist[nxt]:
                    dist[nxt] = (step_c1, step_c2)
                    parent[nxt] = (cx, cy, cdir)
                    heapq.heappush(pq, (step_c1, step_c2, nx, ny, ndir))

        if best_goal_state is None:
            return None

        path_cells: List[Tuple[int, int]] = []
        cur: Optional[Tuple[int, int, Orientation]] = best_goal_state
        while cur is not None:
            path_cells.append((cur[0], cur[1]))
            cur = parent[cur]
        path_cells.reverse()
        return path_cells

    known_cells = find_best_path(allow_unknown=False)
    # Optimistic shortest step count (always minimize cells to establish true lower bound)
    opt_q: deque[Tuple[int, int, int]] = deque([(start_x, start_y, 0)])
    opt_seen: Set[Tuple[int, int]] = {(start_x, start_y)}
    opt_bound: Optional[int] = None
    while opt_q:
        cx, cy, d = opt_q.popleft()
        if (cx, cy) in goal_set:
            opt_bound = d
            break
        cell_w = frozen.known_walls[cx][cy]
        for _, (dx, dy, wkey) in DIR_DELTA.items():
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in opt_seen:
                if cell_w.get(wkey) is not True:
                    opt_seen.add((nx, ny))
                    opt_q.append((nx, ny, d + 1))

    if known_cells is None:
        return PlannedRoute(
            valid=False,
            method=method,
            globally_proven_shortest=False,
            unexplored_shortcut_possible=opt_bound is not None,
            optimistic_lower_bound_cells=opt_bound,
            warning=(
                f"No complete verified path discovered during calibration (optimistic lower bound: {opt_bound} cells)."
                if opt_bound is not None
                else "No path to goal exists in discovered walls."
            ),
            failure_reason="Goal unreachable through currently discovered open passages.",
        )

    cmds, turns = _cells_to_commands(known_cells, start_dir)
    dist_cells = len(known_cells) - 1
    shortcut_possible = opt_bound is not None and opt_bound < dist_cells
    proven = (opt_bound is not None and opt_bound >= dist_cells)

    warning = None
    if shortcut_possible:
        warning = (
            f"Unexplored areas could contain a shorter route: discovered route is {dist_cells} cells, "
            f"while unexplored optimistic lower bound is {opt_bound} cells."
        )
    elif frozen.exploration_pct < 100.0 and not proven:
        warning = "Map not fully explored; shorter alternative paths may remain unverified."

    return PlannedRoute(
        valid=True,
        method=method,
        cells=[CellCoord(x=cx, y=cy) for (cx, cy) in known_cells],
        movement_sequence=cmds,
        distance_cells=dist_cells,
        distance_half_steps=dist_cells * 2,
        turns=turns,
        globally_proven_shortest=proven,
        unexplored_shortcut_possible=shortcut_possible,
        optimistic_lower_bound_cells=opt_bound,
        warning=warning,
    )
