from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple
from app.maze.maze_model import get_center_positions
from app.models.schemas import CellWalls, MazeData, Orientation, SimulationStatsModel

ORIENTATIONS: List[Orientation] = ["N", "E", "S", "W"]

ROTATE_LEFT_90: Dict[Orientation, Orientation] = {"N": "W", "W": "S", "S": "E", "E": "N"}
ROTATE_RIGHT_90: Dict[Orientation, Orientation] = {"N": "E", "E": "S", "S": "W", "W": "N"}
ROTATE_180: Dict[Orientation, Orientation] = {"N": "S", "S": "N", "E": "W", "W": "E"}

# SemiDirection support (8-way for 45-degree MMS API compatibility)
SEMI_DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
SEMI_ROT_LEFT_45 = {SEMI_DIRS[i]: SEMI_DIRS[(i - 1) % 8] for i in range(8)}
SEMI_ROT_RIGHT_45 = {SEMI_DIRS[i]: SEMI_DIRS[(i + 1) % 8] for i in range(8)}
SEMI_ROT_LEFT_90 = {SEMI_DIRS[i]: SEMI_DIRS[(i - 2) % 8] for i in range(8)}
SEMI_ROT_RIGHT_90 = {SEMI_DIRS[i]: SEMI_DIRS[(i + 2) % 8] for i in range(8)}
SEMI_ROT_180 = {SEMI_DIRS[i]: SEMI_DIRS[(i + 4) % 8] for i in range(8)}

VALID_MMS_COLORS = set("kbacgorwyBCAGORVY")


def get_effective_distance(distance: int) -> float:
    """Matches mms/src/Stats.cpp::getEffectiveDistance."""
    return distance / 2.0 + 1.0 if distance > 2 else float(distance)


class MMSSimulatorEngine:
    """
    Faithful MMS-compatible simulator engine maintaining separate ground-truth
    maze state and robot's internal discovered maze view, plus MMS scoring.
    """

    def __init__(self, maze: MazeData, freeze_known_walls: bool = False) -> None:
        self.truth: MazeData = maze
        self.width = maze.width
        self.height = maze.height
        self.freeze_known_walls = freeze_known_walls

        # Semi-position grid (matches mms/src/Mouse.h): cell (x, y) center is (2*x + 1, 2*y + 1)
        self.start_x = maze.start.x
        self.start_y = maze.start.y
        self.start_dir = maze.start.orientation
        self.semi_x = self.start_x * 2 + 1
        self.semi_y = self.start_y * 2 + 1
        self.semi_dir: str = self.start_dir

        self.goals: Set[Tuple[int, int]] = (
            {(g.x, g.y) for g in maze.goals}
            if maze.goals
            else {(g.x, g.y) for g in get_center_positions(self.width, self.height)}
        )

        # Robot's discovered walls (None = unknown, True = wall, False = known open)
        self.known_walls: List[List[Dict[str, Optional[bool]]]] = [
            [{"n": None, "e": None, "s": None, "w": None} for _ in range(self.height)]
            for _ in range(self.width)
        ]
        # Tile overlays set via MMS commands (setColor / setText)
        self.tile_colors: Dict[Tuple[int, int], str] = {}
        self.tile_texts: Dict[Tuple[int, int], str] = {}

        # Exploration tracking
        self.visited_cells: Set[Tuple[int, int]] = {(self.start_x, self.start_y)}
        self.trail: List[Dict] = [
            {"x": self.start_x, "y": self.start_y, "orientation": self.semi_dir, "step": 0}
        ]
        self.move_history: List[Dict] = []
        self.decision_trace: List[Dict] = []
        self._last_firmware_trace: Optional[str] = None

        # MMS Stats state (mirrors mms/src/Stats.cpp)
        self.total_distance = 0
        self.total_turns = 0
        self.current_run_distance = 0
        self.current_run_turns = 0
        self.best_run_distance: Optional[int] = None
        self.best_run_turns: Optional[int] = None
        self.total_effective_distance = 0.0
        self.current_run_effective_distance = 0.0
        self.best_run_effective_distance: Optional[float] = None
        self.started_run = False
        self.solved = False
        self.goal_reached = False
        self.penalty = 0.0
        self.was_reset_flag = False
        self.run_count = 0
        self.crashed = False
        self.status = "RUNNING"
        self.step_index = 0
        self.execution_time_ms = 0

        # Sense initial cell walls on start? No — only when firmware explicitly queries
        # sensors or calls setWall, preserving strict ground-truth vs robot-knowledge separation.

    @property
    def cell_x(self) -> int:
        return self.semi_x // 2

    @property
    def cell_y(self) -> int:
        return self.semi_y // 2

    def _is_within_maze(self, cx: int, cy: int) -> bool:
        return 0 <= cx < self.width and 0 <= cy < self.height

    def _has_truth_wall_at_cell(self, cx: int, cy: int, d: str) -> bool:
        if not self._is_within_maze(cx, cy):
            return True
        c = self.truth.walls[cx][cy]
        if d == "N":
            return c.n
        if d == "E":
            return c.e
        if d == "S":
            return c.s
        if d == "W":
            return c.w
        return True

    def _is_wall_at_semi(self, sx: int, sy: int, sdir: str) -> bool:
        """Exact port of mms/src/Window.cpp::isWall(SemiPosition, SemiDirection)."""
        if sx < 0 or sx > self.width * 2 or sy < 0 or sy > self.height * 2:
            return True
        cx = sx // 2
        cy = sy // 2
        if sx % 2 == 0 and sy % 2 == 0:
            return True
        if sx % 2 == 1 and sy % 2 == 1:
            if sdir in ("NE", "NW", "SE", "SW"):
                return True
            return self._has_truth_wall_at_cell(cx, cy, sdir)
        # On vertical edge between (cx-1, cy) and (cx, cy)
        if sx % 2 == 0 and sy % 2 == 1:
            if sdir in ("N", "S"):
                return True
            if sdir in ("E", "W"):
                return False
            if sdir == "NE":
                return False if sx == self.width * 2 else self._has_truth_wall_at_cell(cx, cy, "N")
            if sdir == "SE":
                return False if sx == self.width * 2 else self._has_truth_wall_at_cell(cx, cy, "S")
            if sdir == "NW":
                return False if sx == 0 else self._has_truth_wall_at_cell(cx - 1, cy, "N")
            if sdir == "SW":
                return False if sx == 0 else self._has_truth_wall_at_cell(cx - 1, cy, "S")
            return True
        # On horizontal edge between (cx, cy-1) and (cx, cy)
        if sdir in ("E", "W"):
            return True
        if sdir in ("N", "S"):
            return False
        if sdir == "NE":
            return False if sy == self.height * 2 else self._has_truth_wall_at_cell(cx, cy, "E")
        if sdir == "NW":
            return False if sy == self.height * 2 else self._has_truth_wall_at_cell(cx, cy, "W")
        if sdir == "SE":
            return False if sy == 0 else self._has_truth_wall_at_cell(cx, cy - 1, "E")
        if sdir == "SW":
            return False if sy == 0 else self._has_truth_wall_at_cell(cx, cy - 1, "W")
        return True

    def _step_semi(self, sx: int, sy: int, sdir: str) -> Tuple[int, int]:
        if sdir == "N":
            return sx, sy + 1
        if sdir == "E":
            return sx + 1, sy
        if sdir == "S":
            return sx, sy - 1
        if sdir == "W":
            return sx - 1, sy
        if sdir == "NE":
            return sx + 1, sy + 1
        if sdir == "NW":
            return sx - 1, sy + 1
        if sdir == "SE":
            return sx + 1, sy - 1
        if sdir == "SW":
            return sx - 1, sy - 1
        return sx, sy

    def _is_wall_ahead(self, sdir: str, half_steps_ahead: int = 0) -> bool:
        sx, sy = self.semi_x, self.semi_y
        for _ in range(max(0, half_steps_ahead)):
            if self._is_wall_at_semi(sx, sy, sdir):
                return True
            sx, sy = self._step_semi(sx, sy, sdir)
        return self._is_wall_at_semi(sx, sy, sdir)

    def _record_known_passage_or_wall(self, cx: int, cy: int, card_dir: str, is_wall: bool) -> None:
        """Record discovered wall/open passage in robot's internal map (and opposing cell)."""
        if self.freeze_known_walls or not self._is_within_maze(cx, cy):
            return
        key = card_dir.lower()
        self.known_walls[cx][cy][key] = is_wall
        opp = {"n": (0, 1, "s"), "s": (0, -1, "n"), "e": (1, 0, "w"), "w": (-1, 0, "e")}
        dx, dy, opp_key = opp[key]
        nx, ny = cx + dx, cy + dy
        if self._is_within_maze(nx, ny):
            self.known_walls[nx][ny][opp_key] = is_wall

    def _set_wall_known(self, cx: int, cy: int, d_char: str, val: Optional[bool]) -> None:
        if self.freeze_known_walls or not self._is_within_maze(cx, cy):
            return
        key = d_char.lower()
        if key not in ("n", "e", "s", "w"):
            return
        self.known_walls[cx][cy][key] = val
        opp = {"n": (0, 1, "s"), "s": (0, -1, "n"), "e": (1, 0, "w"), "w": (-1, 0, "e")}
        dx, dy, opp_key = opp[key]
        nx, ny = cx + dx, cy + dy
        if self._is_within_maze(nx, ny):
            self.known_walls[nx][ny][opp_key] = val

    def _start_run(self) -> None:
        self.current_run_turns = 0
        self.current_run_distance = 0
        self.current_run_effective_distance = self.penalty
        self.total_effective_distance += self.penalty
        self.penalty = 0.0
        self.started_run = True

    def _finish_run(self) -> None:
        self.started_run = False
        self.solved = True
        self.goal_reached = True
        self.run_count += 1
        curr_score = self.current_run_turns + self.current_run_effective_distance
        best_score = (
            (self.best_run_turns + self.best_run_effective_distance)
            if (self.best_run_turns is not None and self.best_run_effective_distance is not None)
            else float("inf")
        )
        if curr_score < best_score:
            self.best_run_turns = self.current_run_turns
            self.best_run_distance = self.current_run_distance
            self.best_run_effective_distance = self.current_run_effective_distance

    def _end_unfinished_run(self) -> None:
        self.started_run = False

    def _add_distance(self, distance_units: int) -> None:
        eff = get_effective_distance(distance_units)
        self.total_distance += distance_units
        self.total_effective_distance += eff
        if self.started_run:
            self.current_run_distance += distance_units
            self.current_run_effective_distance += eff

    def _add_turn(self) -> None:
        self.total_turns += 1
        if self.started_run:
            self.current_run_turns += 1

    def compute_score(self) -> float:
        if self.solved and self.best_run_turns is not None and self.best_run_effective_distance is not None:
            return round(
                self.best_run_turns
                + self.best_run_effective_distance
                + 0.1 * (self.total_turns + self.total_effective_distance),
                2,
            )
        return 2000.0

    def get_stats(self) -> SimulationStatsModel:
        total_cells = max(1, self.width * self.height)
        visited = len(self.visited_cells)
        return SimulationStatsModel(
            total_distance=self.total_distance,
            total_turns=self.total_turns,
            current_run_distance=self.current_run_distance,
            current_run_turns=self.current_run_turns,
            best_run_distance=self.best_run_distance,
            best_run_turns=self.best_run_turns,
            total_effective_distance=round(self.total_effective_distance, 2),
            current_run_effective_distance=round(self.current_run_effective_distance, 2),
            best_run_effective_distance=(
                round(self.best_run_effective_distance, 2)
                if self.best_run_effective_distance is not None
                else None
            ),
            score=self.compute_score(),
            visited_cells=visited,
            total_cells=total_cells,
            exploration_pct=round(100.0 * visited / total_cells, 1),
            execution_time_ms=self.execution_time_ms,
            goal_reached=self.goal_reached,
            solved=self.solved,
            run_count=self.run_count,
            status=self.status,
        )

    def get_sensor_readings(self) -> Dict[str, bool]:
        """Current ground-truth wall readings relative to robot's current cell and orientation."""
        return {
            "front": self._is_wall_ahead(self.semi_dir, 0),
            "left": self._is_wall_ahead(SEMI_ROT_LEFT_90[self.semi_dir], 0),
            "right": self._is_wall_ahead(SEMI_ROT_RIGHT_90[self.semi_dir], 0),
            "back": self._is_wall_ahead(SEMI_ROT_180[self.semi_dir], 0),
        }

    def snapshot(self) -> Dict:
        return {
            "robot": {
                "x": self.cell_x,
                "y": self.cell_y,
                "semi_x": self.semi_x,
                "semi_y": self.semi_y,
                "orientation": self.semi_dir,
                "crashed": self.crashed,
            },
            "sensors": self.get_sensor_readings(),
            "known_walls": self.known_walls,
            "visited_cells": [[x, y] for (x, y) in sorted(self.visited_cells)],
            "tile_colors": {f"{x},{y}": c for (x, y), c in self.tile_colors.items()},
            "tile_texts": {f"{x},{y}": t for (x, y), t in self.tile_texts.items()},
            "trail": self.trail[-400:],
            "stats": self.get_stats().model_dump(),
        }

    def dispatch(self, raw_command: str) -> Tuple[Optional[str], bool, Optional[Dict]]:
        """
        Execute one MMS protocol command.
        Returns (reply_or_none, is_logical_motion_step, event_dict_or_none).
        """
        cmd = raw_command.strip()
        if not cmd:
            return None, False, None

        parts = cmd.split()
        fn = parts[0]

        # Non-blocking display / wall-map commands (no stdout reply)
        if fn == "setWall" and len(parts) == 4:
            try:
                cx, cy, d = int(parts[1]), int(parts[2]), parts[3]
                self._set_wall_known(cx, cy, d, True)
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "clearWall" and len(parts) == 4:
            try:
                cx, cy, d = int(parts[1]), int(parts[2]), parts[3]
                self._set_wall_known(cx, cy, d, False)
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "setColor" and len(parts) == 4:
            try:
                cx, cy, col = int(parts[1]), int(parts[2]), parts[3]
                if self._is_within_maze(cx, cy) and col in VALID_MMS_COLORS:
                    self.tile_colors[(cx, cy)] = col
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "clearColor" and len(parts) == 3:
            try:
                cx, cy = int(parts[1]), int(parts[2])
                self.tile_colors.pop((cx, cy), None)
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "clearAllColor" and len(parts) == 1:
            self.tile_colors.clear()
            return None, False, None

        if fn == "setText" and len(parts) >= 4:
            try:
                s1 = cmd.find(" ")
                s2 = cmd.find(" ", s1 + 1)
                s3 = cmd.find(" ", s2 + 1)
                cx = int(cmd[s1 + 1 : s2])
                cy = int(cmd[s2 + 1 : s3])
                raw_txt = cmd[s3 + 1 :]
                # Official MMS: printable ASCII (32..126), invalid replaced with '?', max 10 chars
                sanitized = "".join(ch if 32 <= ord(ch) <= 126 else "?" for ch in raw_txt)[:10]
                if self._is_within_maze(cx, cy):
                    self.tile_texts[(cx, cy)] = sanitized
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "clearText" and len(parts) == 3:
            try:
                cx, cy = int(parts[1]), int(parts[2])
                self.tile_texts.pop((cx, cy), None)
                return None, False, None
            except ValueError:
                return "invalid", False, None

        if fn == "clearAllText" and len(parts) == 1:
            self.tile_texts.clear()
            return None, False, None

        # Dimension queries
        if fn == "mazeWidth" and len(parts) == 1:
            return str(self.width), False, None
        if fn == "mazeHeight" and len(parts) == 1:
            return str(self.height), False, None

        # Sensor queries (when on cell center and halfStepsAway==1, also marks known wall/open!)
        sensor_rot_map = {
            "wallFront": lambda d: d,
            "wallRight": lambda d: SEMI_ROT_RIGHT_90[d],
            "wallLeft": lambda d: SEMI_ROT_LEFT_90[d],
            "wallBack": lambda d: SEMI_ROT_180[d],
            "wallFrontRight": lambda d: SEMI_ROT_RIGHT_45[d],
            "wallFrontLeft": lambda d: SEMI_ROT_LEFT_45[d],
            "wallBackRight": lambda d: SEMI_ROT_RIGHT_90[SEMI_ROT_RIGHT_45[d]],
            "wallBackLeft": lambda d: SEMI_ROT_LEFT_90[SEMI_ROT_LEFT_45[d]],
        }
        if fn in sensor_rot_map and len(parts) in (1, 2):
            try:
                half_steps_away = int(parts[1]) if len(parts) == 2 else 1
            except ValueError:
                return "invalid", False, None
            half_steps_ahead = half_steps_away - 1
            check_dir = sensor_rot_map[fn](self.semi_dir)
            has_wall = self._is_wall_ahead(check_dir, half_steps_ahead)
            if (
                half_steps_ahead == 0
                and self.semi_x % 2 == 1
                and self.semi_y % 2 == 1
                and check_dir in ("N", "E", "S", "W")
            ):
                self._record_known_passage_or_wall(self.cell_x, self.cell_y, check_dir, has_wall)
            return ("true" if has_wall else "false"), False, None

        # Movement commands
        if fn in ("moveForward", "moveForwardHalf") and len(parts) in (1, 2):
            try:
                arg = int(parts[1]) if len(parts) == 2 else 1
            except ValueError:
                return "invalid", False, None
            num_half_steps = arg * 2 if fn == "moveForward" else arg
            if num_half_steps < 1 or self._is_wall_at_semi(self.semi_x, self.semi_y, self.semi_dir):
                self.crashed = True
                self.status = "CRASHED"
                self.step_index += 1
                evt = {
                    "step": self.step_index,
                    "action": fn if arg == 1 else f"{fn}({arg})",
                    "result": "crash",
                    "x": self.cell_x,
                    "y": self.cell_y,
                    "orientation": self.semi_dir,
                    "source_trace": self._last_firmware_trace,
                }
                self.move_history.append(evt)
                self.decision_trace.append(evt)
                return "crash", True, evt

            if (self.cell_x, self.cell_y) == (self.start_x, self.start_y):
                self._start_run()
            self._add_distance(num_half_steps)

            # Check each half-step
            for _ in range(num_half_steps):
                if self._is_wall_at_semi(self.semi_x, self.semi_y, self.semi_dir):
                    self.crashed = True
                    self.status = "CRASHED"
                    self.step_index += 1
                    evt = {
                        "step": self.step_index,
                        "action": fn if arg == 1 else f"{fn}({arg})",
                        "result": "crash",
                        "x": self.cell_x,
                        "y": self.cell_y,
                        "orientation": self.semi_dir,
                        "source_trace": self._last_firmware_trace,
                    }
                    self.move_history.append(evt)
                    self.decision_trace.append(evt)
                    return "crash", True, evt
                self.semi_x, self.semi_y = self._step_semi(self.semi_x, self.semi_y, self.semi_dir)

            cx, cy = self.cell_x, self.cell_y
            self.visited_cells.add((cx, cy))
            self.step_index += 1
            self.trail.append({"x": cx, "y": cy, "orientation": self.semi_dir, "step": self.step_index})

            if (cx, cy) in self.goals:
                self._finish_run()
            elif (cx, cy) == (self.start_x, self.start_y):
                self._end_unfinished_run()

            evt = {
                "step": self.step_index,
                "action": fn if arg == 1 else f"{fn}({arg})",
                "result": "ack",
                "x": cx,
                "y": cy,
                "orientation": self.semi_dir,
                "source_trace": self._last_firmware_trace,
            }
            self.move_history.append(evt)
            self.decision_trace.append(evt)
            return "ack", True, evt

        turn_map = {
            "turnLeft": SEMI_ROT_LEFT_90,
            "turnLeft90": SEMI_ROT_LEFT_90,
            "turnRight": SEMI_ROT_RIGHT_90,
            "turnRight90": SEMI_ROT_RIGHT_90,
            "turnLeft45": SEMI_ROT_LEFT_45,
            "turnRight45": SEMI_ROT_RIGHT_45,
        }
        if fn in turn_map and len(parts) == 1:
            self.semi_dir = turn_map[fn][self.semi_dir]
            self._add_turn()
            self.step_index += 1
            evt = {
                "step": self.step_index,
                "action": fn,
                "result": "ack",
                "x": self.cell_x,
                "y": self.cell_y,
                "orientation": self.semi_dir,
                "source_trace": self._last_firmware_trace,
            }
            self.move_history.append(evt)
            self.decision_trace.append(evt)
            return "ack", True, evt

        if fn == "wasReset" and len(parts) == 1:
            return ("true" if self.was_reset_flag else "false"), False, None

        if fn == "ackReset" and len(parts) == 1:
            self.semi_x = self.start_x * 2 + 1
            self.semi_y = self.start_y * 2 + 1
            self.semi_dir = self.start_dir
            self.was_reset_flag = False
            self.penalty = 15.0
            self._end_unfinished_run()
            self.step_index += 1
            evt = {
                "step": self.step_index,
                "action": "ackReset",
                "result": "ack",
                "x": self.cell_x,
                "y": self.cell_y,
                "orientation": self.semi_dir,
            }
            self.move_history.append(evt)
            return "ack", True, evt

        if fn == "getStat" and len(parts) == 2:
            st = self.get_stats()
            stat_key = parts[1]
            mapping = {
                "total-distance": str(st.total_distance),
                "total-turns": str(st.total_turns),
                "best-run-distance": str(st.best_run_distance) if st.best_run_distance is not None else "-1",
                "best-run-turns": str(st.best_run_turns) if st.best_run_turns is not None else "-1",
                "current-run-distance": str(st.current_run_distance),
                "current-run-turns": str(st.current_run_turns),
                "total-effective-distance": str(st.total_effective_distance),
                "best-run-effective-distance": (
                    str(st.best_run_effective_distance)
                    if st.best_run_effective_distance is not None
                    else "-1"
                ),
                "current-run-effective-distance": str(st.current_run_effective_distance),
                "score": str(st.score),
            }
            if stat_key in mapping:
                return mapping[stat_key], False, None
            return "invalid", False, None

        return "invalid", False, None
