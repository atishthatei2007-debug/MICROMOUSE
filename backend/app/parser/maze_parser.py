from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

from app.maze.maze_model import enforce_boundary_and_consistency, get_center_positions
from app.models.schemas import CellWalls, MazeData, StartConfig


def parse_map_text(text: str, name: str = "Imported Map") -> MazeData:
    """
    Parse MMS ASCII .map format:
      +---+---+
      |   |   |
      +   +---+
    Top line corresponds to y = height - 1 (North edge of top row).
    Matches mms/src/Maze.cpp::fromMapFile.
    """
    raw_lines = [line.rstrip("\r\n") for line in text.splitlines()]
    # Strip trailing/leading blank lines
    while raw_lines and not raw_lines[0].strip():
        raw_lines.pop(0)
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()

    if len(raw_lines) < 3 or len(raw_lines) % 2 == 0:
        raise ValueError("Invalid .map format: expected odd number of lines >= 3.")

    # Reverse lines so index 0 is bottom (y=0 south edge)
    lines = list(reversed(raw_lines))
    height = len(lines) // 2
    first_row_len = len(lines[0])
    if first_row_len < 5:
        raise ValueError("Invalid .map format: line too short.")
    width = (first_row_len - 1) // 4
    if width <= 0:
        raise ValueError("Invalid .map format: could not determine maze width.")

    walls: List[List[CellWalls]] = [[CellWalls() for _ in range(height)] for _ in range(width)]

    for y in range(height):
        south_line = lines[2 * y]
        mid_line = lines[2 * y + 1]
        north_line = lines[2 * (y + 1)]
        for x in range(width):
            west_col = 4 * x
            east_col = 4 * (x + 1)
            if len(north_line) <= west_col + 2 or len(south_line) <= west_col + 2 or len(mid_line) <= east_col:
                raise ValueError(f"Invalid .map line length at cell ({x}, {y}).")
            walls[x][y] = CellWalls(
                n=north_line[west_col + 2] != " ",
                e=mid_line[east_col] != " ",
                s=south_line[west_col + 2] != " ",
                w=mid_line[west_col] != " ",
            )

    return MazeData(
        id="imported-map",
        name=name,
        width=width,
        height=height,
        walls=walls,
        start=StartConfig(x=0, y=0, orientation="N"),
        goals=get_center_positions(width, height),
        source_format="map",
    )


def parse_num_text(text: str, name: str = "Imported Num") -> MazeData:
    """
    Parse MMS .num format: each line is `X Y N E S W` (0 or 1).
    Matches mms/src/Maze.cpp::fromNumFile.
    """
    entries: Dict[Tuple[int, int], CellWalls] = {}
    max_x = -1
    max_y = -1
    for idx, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 6:
            raise ValueError(f"Invalid .num syntax at line {idx}: expected 6 integers 'X Y N E S W'.")
        try:
            x, y, n, e, s, w = [int(p) for p in parts]
        except ValueError as exc:
            raise ValueError(f"Non-integer value in .num at line {idx}.") from exc
        if x < 0 or y < 0:
            raise ValueError(f"Negative coordinates at line {idx}.")
        entries[(x, y)] = CellWalls(n=bool(n), e=bool(e), s=bool(s), w=bool(w))
        max_x = max(max_x, x)
        max_y = max(max_y, y)

    if max_x < 0 or max_y < 0:
        raise ValueError("Empty .num file.")

    width = max_x + 1
    height = max_y + 1
    walls: List[List[CellWalls]] = [[CellWalls() for _ in range(height)] for _ in range(width)]
    for x in range(width):
        for y in range(height):
            if (x, y) not in entries:
                raise ValueError(f"Incomplete .num maze: missing cell ({x}, {y}).")
            walls[x][y] = entries[(x, y)]

    return MazeData(
        id="imported-num",
        name=name,
        width=width,
        height=height,
        walls=walls,
        start=StartConfig(x=0, y=0, orientation="N"),
        goals=get_center_positions(width, height),
        source_format="num",
    )


def parse_svg_text(text: str, name: str = "Imported SVG") -> MazeData:
    """
    Parse structured SVG maze files containing <line> or <rect> wall segments.
    Infers uniform square/rectangular grid from bounding box and snaps wall segments.
    """
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError("Invalid SVG XML.") from exc

    segments: List[Tuple[float, float, float, float]] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag == "line":
            try:
                x1 = float(elem.attrib["x1"])
                y1 = float(elem.attrib["y1"])
                x2 = float(elem.attrib["x2"])
                y2 = float(elem.attrib["y2"])
                segments.append((x1, y1, x2, y2))
            except (KeyError, ValueError):
                continue
        elif tag == "rect":
            try:
                rx = float(elem.attrib.get("x", 0))
                ry = float(elem.attrib.get("y", 0))
                rw = float(elem.attrib["width"])
                rh = float(elem.attrib["height"])
                if rw <= 0 or rh <= 0:
                    continue
                # Thin rect = wall segment; square-ish outer rect = frame
                if rw < rh * 0.25:  # vertical wall
                    cx = rx + rw / 2.0
                    segments.append((cx, ry, cx, ry + rh))
                elif rh < rw * 0.25:  # horizontal wall
                    cy = ry + rh / 2.0
                    segments.append((rx, cy, rx + rw, cy))
                else:
                    segments.append((rx, ry, rx + rw, ry))
                    segments.append((rx, ry + rh, rx + rw, ry + rh))
                    segments.append((rx, ry, rx, ry + rh))
                    segments.append((rx + rw, ry, rx + rw, ry + rh))
            except (KeyError, ValueError):
                continue

    if not segments:
        raise ValueError("No wall <line> or <rect> geometry found in SVG.")

    xs = [s[0] for s in segments] + [s[2] for s in segments]
    ys = [s[1] for s in segments] + [s[3] for s in segments]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max_x - min_x
    span_y = max_y - min_y
    if span_x <= 0 or span_y <= 0:
        raise ValueError("Degenerate SVG bounding box.")

    # Estimate cell size from unique sorted coordinate spacings along X and Y
    uniq_x = sorted({round(v, 3) for s in segments for v in (s[0], s[2])})
    uniq_y = sorted({round(v, 3) for s in segments for v in (s[1], s[3])})
    diffs_x = [uniq_x[i + 1] - uniq_x[i] for i in range(len(uniq_x) - 1) if uniq_x[i + 1] - uniq_x[i] > span_x * 0.02]
    diffs_y = [uniq_y[i + 1] - uniq_y[i] for i in range(len(uniq_y) - 1) if uniq_y[i + 1] - uniq_y[i] > span_y * 0.02]
    step_x = min(diffs_x) if diffs_x else span_x / 8.0
    step_y = min(diffs_y) if diffs_y else span_y / 8.0

    est_w = max(2, min(32, round(span_x / step_x)))
    est_h = max(2, min(32, round(span_y / step_y)))
    # Snap to 8 or 16 if close
    for target in (8, 16):
        if abs(est_w - target) <= 1 and abs(est_h - target) <= 1:
            est_w = est_h = target
            break

    cell_w = span_x / est_w
    cell_h = span_y / est_h
    walls: List[List[CellWalls]] = [[CellWalls() for _ in range(est_h)] for _ in range(est_w)]

    for x1, y1, x2, y2 in segments:
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dy <= dx * 0.2:  # horizontal segment in SVG (y increases downward!)
            gy_top = round((max(y1, y2) - min_y) / cell_h)
            # In SVG y=min_y is top (y=est_h), y=max_y is bottom (y=0)
            mid_y = (y1 + y2) / 2.0
            grid_y_from_top = round((mid_y - min_y) / cell_h)
            gx_start = max(0, round((min(x1, x2) - min_x) / cell_w))
            gx_end = min(est_w, round((max(x1, x2) - min_x) / cell_w))
            for gx in range(gx_start, gx_end):
                # grid_y_from_top == 0 -> North wall of row (est_h - 1)
                # grid_y_from_top == est_h -> South wall of row 0
                if grid_y_from_top == 0:
                    walls[gx][est_h - 1].n = True
                elif grid_y_from_top == est_h:
                    walls[gx][0].s = True
                elif 0 < grid_y_from_top < est_h:
                    upper_row = est_h - grid_y_from_top
                    lower_row = upper_row - 1
                    walls[gx][upper_row].s = True
                    walls[gx][lower_row].n = True
        elif dx <= dy * 0.2:  # vertical segment
            mid_x = (x1 + x2) / 2.0
            grid_x = round((mid_x - min_x) / cell_w)
            gy_top = max(0, round((min(y1, y2) - min_y) / cell_h))
            gy_bot = min(est_h, round((max(y1, y2) - min_y) / cell_h))
            for gy_t in range(gy_top, gy_bot):
                cy = est_h - 1 - gy_t
                if 0 <= cy < est_h:
                    if grid_x == 0:
                        walls[0][cy].w = True
                    elif grid_x == est_w:
                        walls[est_w - 1][cy].e = True
                    elif 0 < grid_x < est_w:
                        walls[grid_x - 1][cy].e = True
                        walls[grid_x][cy].w = True

    maze = MazeData(
        id="imported-svg",
        name=name,
        width=est_w,
        height=est_h,
        walls=walls,
        start=StartConfig(x=0, y=0, orientation="N"),
        goals=get_center_positions(est_w, est_h),
        source_format="svg",
    )
    return enforce_boundary_and_consistency(maze)


def parse_maze_text_auto(text: str, filename: str = "maze.txt") -> MazeData:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    base_name = filename.rsplit(".", 1)[0] if "." in filename else filename
    if ext == "svg" or "<svg" in text[:400].lower():
        return parse_svg_text(text, name=base_name)
    if ext == "map" or "+" in text[:200]:
        try:
            return parse_map_text(text, name=base_name)
        except ValueError:
            if ext == "map":
                raise
    return parse_num_text(text, name=base_name)


def export_map_text(maze: MazeData) -> str:
    """Export to exact MMS ASCII .map format."""
    w, h = maze.width, maze.height
    lines: List[str] = []
    # Top down: y from h-1 down to 0
    for y in range(h - 1, -1, -1):
        # North boundary line of row y
        north_row = ["+"]
        for x in range(w):
            north_row.append("---+" if maze.walls[x][y].n else "   +")
        lines.append("".join(north_row))

        # Cell interior & East/West walls
        mid_row = ["|" if maze.walls[0][y].w else " "]
        for x in range(w):
            mid_row.append("   ")
            mid_row.append("|" if maze.walls[x][y].e else " ")
        lines.append("".join(mid_row))

    # Bottom-most south boundary (y = 0)
    south_row = ["+"]
    for x in range(w):
        south_row.append("---+" if maze.walls[x][0].s else "   +")
    lines.append("".join(south_row))
    return "\n".join(lines) + "\n"


def export_num_text(maze: MazeData) -> str:
    """Export to exact MMS .num format: X Y N E S W."""
    lines: List[str] = []
    for x in range(maze.width):
        for y in range(maze.height):
            c = maze.walls[x][y]
            lines.append(f"{x} {y} {int(c.n)} {int(c.e)} {int(c.s)} {int(c.w)}")
    return "\n".join(lines) + "\n"
