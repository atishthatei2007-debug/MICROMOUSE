from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional, Tuple
from app.models.schemas import CellCoord, CellWalls, MazeData, MazeValidationResult, StartConfig


def get_center_positions(width: int, height: int) -> List[CellCoord]:
    """Match MMS Maze::getCenterPositions(width, height)."""
    if width <= 0 or height <= 0:
        return []
    a = CellCoord(x=(width - 1) // 2, y=(height - 1) // 2)
    b = CellCoord(x=width // 2, y=(height - 1) // 2)
    c = CellCoord(x=(width - 1) // 2, y=height // 2)
    d = CellCoord(x=width // 2, y=height // 2)

    positions = [a]
    if width % 2 == 0 and height % 2 == 0:
        positions.extend([b, c, d])
    elif width % 2 == 0:
        positions.append(b)
    elif height % 2 == 0:
        positions.append(c)
    return positions


def create_empty_maze(width: int, height: int, name: str = "Empty Maze", enclosed: bool = True) -> MazeData:
    walls: List[List[CellWalls]] = []
    for x in range(width):
        col: List[CellWalls] = []
        for y in range(height):
            col.append(
                CellWalls(
                    n=enclosed and (y == height - 1),
                    e=enclosed and (x == width - 1),
                    s=enclosed and (y == 0),
                    w=enclosed and (x == 0),
                )
            )
        walls.append(col)
    return MazeData(
        id=f"empty-{width}x{height}",
        name=name,
        width=width,
        height=height,
        walls=walls,
        start=StartConfig(x=0, y=0, orientation="N"),
        goals=get_center_positions(width, height),
        source_format="editor",
    )


def enforce_boundary_and_consistency(maze: MazeData) -> MazeData:
    """Ensure perimeter walls exist and shared neighbor walls match (OR-merged)."""
    w, h = maze.width, maze.height
    walls = [[CellWalls(**maze.walls[x][y].model_dump()) for y in range(h)] for x in range(w)]
    for x in range(w):
        for y in range(h):
            if x == 0:
                walls[x][y].w = True
            if x == w - 1:
                walls[x][y].e = True
            if y == 0:
                walls[x][y].s = True
            if y == h - 1:
                walls[x][y].n = True
            if x < w - 1:
                shared = walls[x][y].e or walls[x + 1][y].w
                walls[x][y].e = shared
                walls[x + 1][y].w = shared
            if y < h - 1:
                shared = walls[x][y].n or walls[x][y + 1].s
                walls[x][y].n = shared
                walls[x][y + 1].s = shared

    goals = maze.goals if maze.goals else get_center_positions(w, h)
    return MazeData(
        id=maze.id,
        name=maze.name,
        width=w,
        height=h,
        walls=walls,
        start=maze.start,
        goals=goals,
        source_format=maze.source_format,
    )


def compute_shortest_distances(maze: MazeData) -> List[List[int]]:
    """BFS flood distances from goal cells on ground-truth maze (matches MMS Maze::getDistances)."""
    w, h = maze.width, maze.height
    dist = [[-1 for _ in range(h)] for _ in range(w)]
    goals = maze.goals if maze.goals else get_center_positions(w, h)
    q: deque[Tuple[int, int]] = deque()
    for g in goals:
        if 0 <= g.x < w and 0 <= g.y < h:
            dist[g.x][g.y] = 0
            q.append((g.x, g.y))

    while q:
        cx, cy = q.popleft()
        cell = maze.walls[cx][cy]
        d = dist[cx][cy]
        neighbors = [
            (not cell.n, cx, cy + 1),
            (not cell.e, cx + 1, cy),
            (not cell.s, cx, cy - 1),
            (not cell.w, cx - 1, cy),
        ]
        for open_passage, nx, ny in neighbors:
            if open_passage and 0 <= nx < w and 0 <= ny < h and dist[nx][ny] == -1:
                dist[nx][ny] = d + 1
                q.append((nx, ny))
    return dist


def validate_maze(maze: MazeData, firmware_maze_size: Optional[int] = None) -> MazeValidationResult:
    errors: List[str] = []
    warnings: List[str] = []

    if maze.width <= 0 or maze.height <= 0 or len(maze.walls) == 0:
        errors.append("Maze is empty; width and height must be greater than zero.")
        return MazeValidationResult(valid=False, errors=errors)

    if len(maze.walls) != maze.width or any(len(col) != maze.height for col in maze.walls):
        errors.append("Maze grid is not rectangular or does not match declared width/height.")
        return MazeValidationResult(valid=False, errors=errors)

    w, h = maze.width, maze.height

    # Enclosed check
    enclosure_issues = 0
    for x in range(w):
        if not maze.walls[x][0].s:
            enclosure_issues += 1
        if not maze.walls[x][h - 1].n:
            enclosure_issues += 1
    for y in range(h):
        if not maze.walls[0][y].w:
            enclosure_issues += 1
        if not maze.walls[w - 1][y].e:
            enclosure_issues += 1
    if enclosure_issues > 0:
        errors.append(f"Maze outer boundary is not enclosed ({enclosure_issues} missing perimeter walls).")

    # Shared wall consistency check
    consistency_issues = 0
    for x in range(w):
        for y in range(h):
            c = maze.walls[x][y]
            if x < w - 1 and c.e != maze.walls[x + 1][y].w:
                consistency_issues += 1
            if y < h - 1 and c.n != maze.walls[x][y + 1].s:
                consistency_issues += 1
    if consistency_issues > 0:
        errors.append(f"Adjacent cells have {consistency_issues} inconsistent shared wall(s).")

    # Start validation
    sx, sy = maze.start.x, maze.start.y
    if not (0 <= sx < w and 0 <= sy < h):
        errors.append(f"Start position ({sx}, {sy}) is outside maze bounds ({w}x{h}).")

    # Goal validation
    goals = maze.goals if maze.goals else get_center_positions(w, h)
    if not goals:
        errors.append("At least one goal cell must be defined.")
    else:
        for g in goals:
            if not (0 <= g.x < w and 0 <= g.y < h):
                errors.append(f"Goal position ({g.x}, {g.y}) is outside maze bounds ({w}x{h}).")

    # Reachability check (only meaningful if bounds & consistency are valid)
    reachable_goal = False
    shortest_steps: Optional[int] = None
    if 0 <= sx < w and 0 <= sy < h and not consistency_issues:
        dist = compute_shortest_distances(maze)
        d_start = dist[sx][sy]
        if d_start >= 0:
            reachable_goal = True
            shortest_steps = d_start
        else:
            errors.append(f"Goal is unreachable from start cell ({sx}, {sy}). Check for sealed corridors.")

    # Firmware compatibility check
    firmware_compatible = True
    firmware_err: Optional[str] = None
    if firmware_maze_size is not None:
        if w != h:
            firmware_compatible = False
            firmware_err = f"Firmware expects a square {firmware_maze_size}x{firmware_maze_size} maze, but track is {w}x{h}."
        elif w != firmware_maze_size or h != firmware_maze_size:
            firmware_compatible = False
            firmware_err = (
                f"Track dimensions ({w}x{h}) do not match selected firmware profile "
                f"(MAZE_SIZE={firmware_maze_size}). Switch firmware profile or resize track."
            )
        if not firmware_compatible:
            warnings.append(firmware_err)

    return MazeValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        reachable_goal=reachable_goal,
        shortest_path_steps=shortest_steps,
        firmware_compatible=firmware_compatible,
        firmware_compatibility_error=firmware_err,
    )
