from __future__ import annotations

import asyncio
import threading
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from pydantic import BaseModel, Field

from app.competition.planner import (
    FrozenDiscoveredMap,
    PlannedRoute,
    RouteComparison,
    compare_cpp_path_with_reference,
    compute_maze_hash,
    freeze_discovered_map,
    plan_route_from_discovered_map,
    serialize_frozen_map_for_cpp,
)
from app.competition.profiles import CompetitionProfile, get_profile_by_id
from app.competition.scoring import (
    AttemptScoreInput,
    SimulatedTimingBreakdown,
    compute_simulated_motion_time,
    score_attempt,
)
from app.compiler.firmware_compiler import firmware_manager
from app.image_processing.pdf_processor import get_work_temp_dir
from app.maze.maze_model import validate_maze
from app.models.schemas import MazeData
from app.simulation.mms_engine import MMSSimulatorEngine
from app.simulation.runner import SimulationSession


class CompetitionState(str, Enum):
    COMPETITION_SETUP = "COMPETITION_SETUP"
    MAZE_REVEALED = "MAZE_REVEALED"
    CALIBRATION = "CALIBRATION"
    CALIBRATION_COMPLETED = "CALIBRATION_COMPLETED"
    MAP_FROZEN = "MAP_FROZEN"
    PATH_PLANNING = "PATH_PLANNING"
    READY_FOR_ATTEMPTS = "READY_FOR_ATTEMPTS"
    ATTEMPT_RUNNING = "ATTEMPT_RUNNING"
    ATTEMPT_COMPLETED = "ATTEMPT_COMPLETED"
    READY_FOR_NEXT_ATTEMPT = "READY_FOR_NEXT_ATTEMPT"
    COMPETITION_COMPLETED = "COMPETITION_COMPLETED"
    FINAL_RESULTS = "FINAL_RESULTS"
    TIME_EXPIRED = "TIME_EXPIRED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    MAX_ATTEMPTS_REACHED = "MAX_ATTEMPTS_REACHED"


VALID_TRANSITIONS: Dict[CompetitionState, set[CompetitionState]] = {
    CompetitionState.COMPETITION_SETUP: {
        CompetitionState.MAZE_REVEALED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.MAZE_REVEALED: {
        CompetitionState.CALIBRATION,
        CompetitionState.CANCELLED,
    },
    CompetitionState.CALIBRATION: {
        CompetitionState.CALIBRATION_COMPLETED,
        CompetitionState.TIME_EXPIRED,
        CompetitionState.FAILED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.CALIBRATION_COMPLETED: {
        CompetitionState.MAP_FROZEN,
        CompetitionState.FAILED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.MAP_FROZEN: {
        CompetitionState.PATH_PLANNING,
        CompetitionState.FAILED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.PATH_PLANNING: {
        CompetitionState.READY_FOR_ATTEMPTS,
        CompetitionState.FAILED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.READY_FOR_ATTEMPTS: {
        CompetitionState.ATTEMPT_RUNNING,
        CompetitionState.COMPETITION_COMPLETED,
        CompetitionState.TIME_EXPIRED,
        CompetitionState.MAX_ATTEMPTS_REACHED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.ATTEMPT_RUNNING: {
        CompetitionState.ATTEMPT_COMPLETED,
        CompetitionState.TIME_EXPIRED,
        CompetitionState.FAILED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.ATTEMPT_COMPLETED: {
        CompetitionState.READY_FOR_NEXT_ATTEMPT,
        CompetitionState.MAX_ATTEMPTS_REACHED,
        CompetitionState.TIME_EXPIRED,
        CompetitionState.COMPETITION_COMPLETED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.READY_FOR_NEXT_ATTEMPT: {
        CompetitionState.ATTEMPT_RUNNING,
        CompetitionState.COMPETITION_COMPLETED,
        CompetitionState.TIME_EXPIRED,
        CompetitionState.MAX_ATTEMPTS_REACHED,
        CompetitionState.CANCELLED,
    },
    CompetitionState.MAX_ATTEMPTS_REACHED: {
        CompetitionState.COMPETITION_COMPLETED,
        CompetitionState.FINAL_RESULTS,
    },
    CompetitionState.TIME_EXPIRED: {
        CompetitionState.COMPETITION_COMPLETED,
        CompetitionState.FINAL_RESULTS,
    },
    CompetitionState.COMPETITION_COMPLETED: {
        CompetitionState.FINAL_RESULTS,
    },
    CompetitionState.FINAL_RESULTS: {
        CompetitionState.COMPETITION_SETUP,
    },
    CompetitionState.FAILED: {
        CompetitionState.FINAL_RESULTS,
        CompetitionState.COMPETITION_SETUP,
    },
    CompetitionState.CANCELLED: {
        CompetitionState.FINAL_RESULTS,
        CompetitionState.COMPETITION_SETUP,
    },
}


class InvalidTransitionError(ValueError):
    pass


class CompetitionLockError(PermissionError):
    pass


class AttemptRecord(BaseModel):
    attempt_number: int
    status: str  # "SUCCEEDED", "FAILED", "CRASHED", "STOPPED", "TIME_EXPIRED"
    succeeded: bool
    used_cpp_firmware: bool = True
    execution_time_s: float
    distance_half_steps: int
    distance_cells: int
    turns: int
    effective_distance: float
    touches: int = 0
    restarts: int = 0
    collisions: int = 0
    penalties_s: float = 0.0
    final_score: Optional[float] = None
    mms_score: float = 2000.0
    failure_reason: Optional[str] = None
    timing_breakdown: Optional[SimulatedTimingBreakdown] = None
    route_comparison: Optional[RouteComparison] = None
    decision_trace: List[Dict[str, Any]] = Field(default_factory=list)
    trail: List[Dict[str, Any]] = Field(default_factory=list)


class CompetitionFinalResults(BaseModel):
    result_status: str  # "COMPLETED" or "NOT COMPLETED"
    best_attempt: Optional[AttemptRecord] = None
    total_attempts: int = 0
    successful_attempts: int = 0
    failed_attempts: int = 0
    total_penalties_s: float = 0.0
    competition_elapsed_s: float = 0.0
    calibration_elapsed_s: float = 0.0
    termination_reason: Optional[str] = None


class CompetitionSession:
    """
    Full IIT-style competition state machine orchestrating:
      Stage 1: Maze revelation + Calibration (C++ firmware exploration with separate timer)
      Stage 2: Map freezing + Shortest-known-route planning (BFS/Dijkstra on discovered map only)
      Stage 3: Up to N independent attempts within a shared competition window timer
      Final Results & Event-Configurable Scoring.
    """

    def __init__(
        self,
        competition_id: str,
        profile: CompetitionProfile,
        maze: MazeData,
        firmware_project_id: str = "usi-27-default",
        speed: int = 80,
        clock: Callable[[], float] = time.monotonic,
        emit: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
    ) -> None:
        self.id = competition_id
        self.profile = profile
        self.maze = maze
        self.maze_hash = compute_maze_hash(maze)
        self.firmware_project_id = firmware_project_id
        self.speed = max(1, min(100, speed))
        self.clock = clock
        self.emit = emit

        self.state: CompetitionState = CompetitionState.COMPETITION_SETUP
        self.state_history: List[str] = [self.state.value]

        # Separate timers
        self._calibration_started_at: Optional[float] = None
        self._calibration_elapsed_recorded_s: float = 0.0
        self.calibration_timed_out: bool = False

        self._competition_started_at: Optional[float] = None
        self._competition_elapsed_recorded_s: float = 0.0
        self.competition_timed_out: bool = False

        # Calibration artifacts & simulator engine
        self.calibration_sim: Optional[SimulationSession] = None
        self.calibration_engine: Optional[MMSSimulatorEngine] = None
        self.frozen_map: Optional[FrozenDiscoveredMap] = None
        self.saved_route: Optional[PlannedRoute] = None

        # Attempt management
        self.attempts: List[AttemptRecord] = []
        self.attempt_sim: Optional[SimulationSession] = None
        self.active_attempt_engine: Optional[MMSSimulatorEngine] = None
        self.active_attempt_number: Optional[int] = None
        self._active_attempt_started_at: Optional[float] = None
        self._active_attempt_touches: int = 0
        self._active_attempt_restarts: int = 0
        self._attempt_stop_requested: bool = False

        self._calibration_task: Optional[asyncio.Task] = None
        self._attempt_task: Optional[asyncio.Task] = None
        self._timer_task: Optional[asyncio.Task] = None

        self.events_log: List[str] = []
        self.termination_reason: Optional[str] = None

    # ---------------- LOCKS & VALIDATION ----------------

    @property
    def locks_active(self) -> bool:
        if not self.profile.enforce_competition_locks:
            return False
        return self.state not in (
            CompetitionState.COMPETITION_SETUP,
            CompetitionState.FINAL_RESULTS,
            CompetitionState.FAILED,
            CompetitionState.CANCELLED,
        )

    def ensure_unlocked_for_edit(self, action_desc: str) -> None:
        if self.locks_active:
            raise CompetitionLockError(
                f"Action '{action_desc}' is locked during active competition state '{self.state.value}'. "
                "Enable practice mode (unlock) in Custom Competition to override."
            )

    def update_maze(self, maze: MazeData) -> None:
        self.ensure_unlocked_for_edit("change maze")
        self.maze = maze
        self.maze_hash = compute_maze_hash(maze)

    def update_firmware(self, firmware_project_id: str) -> None:
        self.ensure_unlocked_for_edit("change firmware")
        self.firmware_project_id = firmware_project_id

    def update_profile(self, profile: CompetitionProfile) -> None:
        if self.state != CompetitionState.COMPETITION_SETUP:
            raise CompetitionLockError("Competition profile can only be modified in COMPETITION_SETUP.")
        self.profile = profile

    # ---------------- TIMERS ----------------

    def calibration_elapsed_s(self) -> float:
        if self.state == CompetitionState.CALIBRATION and self._calibration_started_at is not None:
            return max(0.0, self.clock() - self._calibration_started_at)
        return self._calibration_elapsed_recorded_s

    def calibration_remaining_s(self) -> float:
        return max(0.0, self.profile.calibration_seconds - self.calibration_elapsed_s())

    def competition_elapsed_s(self) -> float:
        if self._competition_started_at is None:
            return 0.0
        if self.state in (
            CompetitionState.READY_FOR_ATTEMPTS,
            CompetitionState.ATTEMPT_RUNNING,
            CompetitionState.ATTEMPT_COMPLETED,
            CompetitionState.READY_FOR_NEXT_ATTEMPT,
        ):
            return max(0.0, self.clock() - self._competition_started_at)
        return self._competition_elapsed_recorded_s

    def competition_remaining_s(self) -> float:
        if self._competition_started_at is None:
            return self.profile.competition_seconds
        return max(0.0, self.profile.competition_seconds - self.competition_elapsed_s())

    def attempts_remaining(self) -> int:
        return max(0, self.profile.max_attempts - len(self.attempts))

    # ---------------- STATE MACHINE ----------------

    def _transition(self, target: CompetitionState) -> None:
        allowed = VALID_TRANSITIONS.get(self.state, set())
        if target not in allowed:
            raise InvalidTransitionError(
                f"Invalid competition transition: {self.state.value} -> {target.value}"
            )
        self.state = target
        self.state_history.append(target.value)

    async def _emit(self, payload: Dict[str, Any]) -> None:
        if self.emit:
            await self.emit(payload)

    def _log(self, msg: str) -> None:
        self.events_log.append(msg)
        if len(self.events_log) > 300:
            self.events_log = self.events_log[-300:]

    # ---------------- WORKFLOW ACTIONS ----------------

    def reveal_maze(self) -> Dict[str, Any]:
        if not self.profile.allows_wall_micromouse_firmware:
            raise ValueError(
                f"Profile '{self.profile.name}' is a {self.profile.category} category and does not run "
                "wall-sensing USI-27 Micromouse firmware. Switch to IIT Jodhpur Prometeo or Custom Competition."
            )
        val = validate_maze(self.maze, firmware_maze_size=self.maze.width)
        if not val.valid:
            raise ValueError("Invalid competition maze: " + "; ".join(val.errors))
        if self.maze.width != self.maze.height:
            raise ValueError("Competition firmware requires a square maze (e.g. 8x8 or 16x16).")
        self._transition(CompetitionState.MAZE_REVEALED)
        self._log(f"Maze revealed ({self.maze.width}x{self.maze.height}, hash={self.maze_hash}).")
        return self.snapshot()

    def _ensure_timer_loop(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._timer_task is None or self._timer_task.done():
            self._timer_task = loop.create_task(self._timer_loop())

    async def _timer_loop(self) -> None:
        while self.state in (
            CompetitionState.CALIBRATION,
            CompetitionState.READY_FOR_ATTEMPTS,
            CompetitionState.ATTEMPT_RUNNING,
            CompetitionState.ATTEMPT_COMPLETED,
            CompetitionState.READY_FOR_NEXT_ATTEMPT,
        ):
            await asyncio.sleep(0.25)
            await self.check_timers_async()
            await self._emit({"type": "comp_tick", "competition": self.snapshot()})

    async def start_calibration(self, run_firmware: bool = True) -> Dict[str, Any]:
        if not self.profile.allows_wall_micromouse_firmware:
            raise ValueError(
                f"Profile '{self.profile.name}' prohibits running wall-sensing Micromouse firmware."
            )
        self._transition(CompetitionState.CALIBRATION)
        self._calibration_started_at = self.clock()
        self.calibration_timed_out = False
        self._log(
            f"Calibration started ({int(self.profile.calibration_seconds)}s, "
            f"strategy={self.profile.exploration_strategy})."
        )

        self.calibration_engine = MMSSimulatorEngine(self.maze)

        if run_firmware:
            self._ensure_timer_loop()
            self._calibration_task = asyncio.create_task(self._run_calibration_firmware())

        return self.snapshot()

    async def _run_calibration_firmware(self) -> None:
        async def forward_emit(payload: Dict[str, Any]) -> None:
            if self.calibration_sim is not None:
                self.calibration_engine = self.calibration_sim.engine
            ptype = payload.get("type")
            if ptype == "step":
                await self._emit({
                    "type": "comp_step",
                    "phase": "CALIBRATION",
                    "event": payload.get("event"),
                    "state": payload.get("state"),
                    "competition": self.snapshot(),
                })
            elif ptype == "log":
                self._log(payload.get("line", ""))
                await self._emit({"type": "comp_log", "line": payload.get("line", "")})

        # Compile if needed
        exe_path = firmware_manager.get_executable(self.firmware_project_id, self.maze.width)
        if exe_path is None or not Path(exe_path).exists():
            comp = firmware_manager.compile_project(self.firmware_project_id, self.maze.width)
            if not comp.success or not comp.executable_path:
                self.termination_reason = "; ".join(comp.errors) or "Firmware build failed."
                self._log(f"[CALIBRATION ERROR] {self.termination_reason}")
                if self.state == CompetitionState.CALIBRATION:
                    self._transition(CompetitionState.FAILED)
                await self._emit({"type": "comp_error", "message": self.termination_reason, "competition": self.snapshot()})
                return
            exe_path = Path(comp.executable_path)

        # Launch SimulationSession using custom calibration args by invoking subprocess directly
        # via SimulationSession's run? Let's reuse SimulationSession cleanly with extra CLI flags!
        sim = _CalibrationFirmwareSession(
            session_id=f"comp-cal-{self.id}",
            maze=self.maze,
            project_id=self.firmware_project_id,
            maze_size_profile=self.maze.width,
            explore_strategy=self.profile.exploration_strategy,
            maze_hash=self.maze_hash,
            speed=self.speed,
            emit=forward_emit,
        )
        self.calibration_sim = sim
        res = await sim.run()
        self.calibration_engine = sim.engine

        if self.state == CompetitionState.CALIBRATION:
            if res.get("status") == "FAILED":
                self.termination_reason = res.get("error") or "Calibration firmware failed."
                self._transition(CompetitionState.FAILED)
                await self._emit({"type": "comp_update", "competition": self.snapshot()})
            else:
                await self.end_calibration_async(timed_out=False)

    def end_calibration_sync(self, timed_out: bool = False) -> Dict[str, Any]:
        """Deterministic synchronous calibration completion + freeze + route planning (for unit tests)."""
        if self.state != CompetitionState.CALIBRATION:
            raise InvalidTransitionError(f"Cannot end calibration from state '{self.state.value}'.")

        self._calibration_elapsed_recorded_s = self.calibration_elapsed_s()
        self.calibration_timed_out = timed_out
        if timed_out:
            self._transition(CompetitionState.TIME_EXPIRED)
            # Note: under Stage 1 rules, calibration timeout still freezes discovered map and starts competition!
            self._log("Calibration timer expired; freezing discovered map.")
        else:
            self._transition(CompetitionState.CALIBRATION_COMPLETED)
            self._log(f"Calibration completed in {self._calibration_elapsed_recorded_s:.1f}s.")

        return self._freeze_and_plan()

    async def end_calibration_async(self, timed_out: bool = False) -> Dict[str, Any]:
        if self.calibration_sim is not None:
            await self.calibration_sim.stop()
            self.calibration_engine = self.calibration_sim.engine
        if self._calibration_task and not self._calibration_task.done():
            self._calibration_task.cancel()
            try:
                await self._calibration_task
            except asyncio.CancelledError:
                pass
        res = self.end_calibration_sync(timed_out=timed_out)
        await self._emit({"type": "comp_update", "competition": res})
        return res

    def _freeze_and_plan(self) -> Dict[str, Any]:
        if self.state == CompetitionState.TIME_EXPIRED:
            # Transition from calibration timeout directly into MAP_FROZEN via explicit internal recovery
            self.state = CompetitionState.CALIBRATION_COMPLETED
            self.state_history.append(CompetitionState.CALIBRATION_COMPLETED.value)

        self._transition(CompetitionState.MAP_FROZEN)
        eng = self.calibration_engine or MMSSimulatorEngine(self.maze)
        self.frozen_map = freeze_discovered_map(
            maze=self.maze,
            known_walls=eng.known_walls,
            visited_cells=eng.visited_cells,
            firmware_project_id=self.firmware_project_id,
            firmware_build_id=f"{self.firmware_project_id}:{self.maze.width}x{self.maze.height}",
            calibration_duration_s=self._calibration_elapsed_recorded_s,
            allow_unknown_passages=self.profile.allow_unknown_in_final_run,
        )
        self._log(
            f"Map frozen: {len(self.frozen_map.visited_cells)}/{self.frozen_map.total_cells} cells "
            f"({self.frozen_map.exploration_pct}%)."
        )

        self._transition(CompetitionState.PATH_PLANNING)
        self.saved_route = plan_route_from_discovered_map(
            frozen=self.frozen_map,
            start_x=self.maze.start.x,
            start_y=self.maze.start.y,
            start_dir=self.maze.start.orientation,
            goals=self.maze.goals,
            method=self.profile.route_optimization,
        )
        if not self.saved_route.valid:
            self.termination_reason = self.saved_route.failure_reason or "No verified route discovered during calibration."
            self._log(f"[PATH PLANNING FAILED] {self.termination_reason}")
            self._transition(CompetitionState.FAILED)
            return self.snapshot()

        if self.saved_route.warning:
            self._log(f"[ROUTE WARNING] {self.saved_route.warning}")
        else:
            self._log(
                f"Saved route planned ({self.saved_route.distance_cells} cells, "
                f"{self.saved_route.turns} turns, proven_shortest={self.saved_route.globally_proven_shortest})."
            )

        self._transition(CompetitionState.READY_FOR_ATTEMPTS)
        # Competition overall window clock starts now!
        self._competition_started_at = self.clock()
        self._ensure_timer_loop()
        return self.snapshot()

    def add_touch_penalty(self) -> Dict[str, Any]:
        if self.state == CompetitionState.ATTEMPT_RUNNING:
            self._active_attempt_touches += 1
            self._log(f"Manual touch penalty recorded on Attempt #{self.active_attempt_number} (+{self.profile.touch_penalty_seconds}s).")
        elif self.attempts:
            last = self.attempts[-1]
            last.touches += 1
            bd = score_attempt(
                self.profile,
                AttemptScoreInput(
                    succeeded=last.succeeded,
                    execution_time_s=last.execution_time_s,
                    distance_half_steps=last.distance_half_steps,
                    distance_cells=last.distance_cells,
                    turns=last.turns,
                    effective_distance=last.effective_distance,
                    touches=last.touches,
                    restarts=last.restarts,
                    collisions=last.collisions,
                    mms_score=last.mms_score,
                ),
            )
            last.penalties_s = bd.penalties_s
            last.final_score = bd.final_score
        return self.snapshot()

    def reset_robot_for_attempt(self) -> Dict[str, Any]:
        """Reset robot to official start state between attempts (preserving frozen map & saved route)."""
        if self.state == CompetitionState.ATTEMPT_RUNNING:
            self._active_attempt_restarts += 1
            self._attempt_stop_requested = True
        if self.frozen_map is None:
            raise InvalidTransitionError("Cannot reset attempt robot before map is frozen.")
        eng = MMSSimulatorEngine(
            self.maze,
            freeze_known_walls=not self.profile.allow_unknown_in_final_run,
        )
        for x in range(self.maze.width):
            for y in range(self.maze.height):
                eng.known_walls[x][y] = dict(self.frozen_map.known_walls[x][y])
        eng.status = "READY"
        self.active_attempt_engine = eng
        return self.snapshot()

    def prepare_attempt(self) -> MMSSimulatorEngine:
        """Validate attempt limits and competition clock, then initialize fresh attempt engine."""
        self.check_timers_sync()
        if self.state not in (CompetitionState.READY_FOR_ATTEMPTS, CompetitionState.READY_FOR_NEXT_ATTEMPT):
            raise InvalidTransitionError(f"Cannot start attempt from state '{self.state.value}'.")
        if self.attempts_remaining() <= 0:
            self._transition(CompetitionState.MAX_ATTEMPTS_REACHED)
            self._finish_competition("Maximum attempts reached.")
            raise InvalidTransitionError("Maximum attempts reached.")
        if self.competition_remaining_s() <= 0:
            self.competition_timed_out = True
            self._transition(CompetitionState.TIME_EXPIRED)
            self._finish_competition("Competition window expired.")
            raise InvalidTransitionError("Competition window expired.")
        if not self.saved_route or not self.saved_route.valid or not self.frozen_map:
            raise InvalidTransitionError("No valid saved route available.")

        self._transition(CompetitionState.ATTEMPT_RUNNING)
        self.active_attempt_number = len(self.attempts) + 1
        self._active_attempt_started_at = self.clock()
        self._active_attempt_touches = 0
        self._active_attempt_restarts = 0
        self._attempt_stop_requested = False

        eng = MMSSimulatorEngine(
            self.maze,
            freeze_known_walls=not self.profile.allow_unknown_in_final_run,
        )
        for x in range(self.maze.width):
            for y in range(self.maze.height):
                eng.known_walls[x][y] = dict(self.frozen_map.known_walls[x][y])
        eng.status = "RUNNING"
        self.active_attempt_engine = eng
        self._log(
            f"Attempt #{self.active_attempt_number} started: launching C++ firmware "
            f"(route_opt={self.profile.route_optimization}, reference={self.saved_route.distance_cells}c)."
        )
        return eng

    def _write_frozen_map_file(self, attempt_number: int) -> Path:
        assert self.frozen_map is not None
        maps_dir = get_work_temp_dir() / "competition_maps"
        maps_dir.mkdir(parents=True, exist_ok=True)
        map_path = maps_dir / f"{self.id}_attempt_{attempt_number}_{uuid.uuid4().hex[:6]}.mapdata"
        payload = serialize_frozen_map_for_cpp(
            self.frozen_map,
            allow_unknown=self.profile.allow_unknown_in_final_run,
        )
        map_path.write_text(payload, encoding="utf-8")
        return map_path

    async def _run_final_attempt_cpp(
        self,
        speed: int,
        emit_live: bool,
    ) -> AttemptRecord:
        assert self.frozen_map is not None
        attempt_num = self.active_attempt_number or (len(self.attempts) + 1)
        map_path = self._write_frozen_map_file(attempt_num)

        async def forward_emit(payload: Dict[str, Any]) -> None:
            if self.attempt_sim is not None:
                self.active_attempt_engine = self.attempt_sim.engine
            if not emit_live:
                return
            ptype = payload.get("type")
            if ptype == "step":
                await self._emit({
                    "type": "comp_step",
                    "phase": "ATTEMPT",
                    "event": payload.get("event"),
                    "state": payload.get("state"),
                    "competition": self.snapshot(),
                })
            elif ptype == "log":
                line = payload.get("line", "")
                if line.startswith("[SIM]") or "Error" in line or "Collision" in line:
                    self._log(line)
                await self._emit({"type": "comp_log", "line": line})

        sim = _FinalRunFirmwareSession(
            session_id=f"comp-att-{self.id}-{attempt_num}",
            maze=self.maze,
            project_id=self.firmware_project_id,
            maze_size_profile=self.maze.width,
            map_file_path=map_path,
            route_optimization=self.profile.route_optimization,
            allow_unknown=self.profile.allow_unknown_in_final_run,
            initial_known_walls=self.frozen_map.known_walls,
            speed=speed,
            emit=forward_emit if emit_live else None,
        )
        self.attempt_sim = sim
        self.active_attempt_engine = sim.engine

        async def watchdog() -> None:
            while sim.process is None or sim.process.returncode is None:
                if self._attempt_stop_requested or self.competition_remaining_s() <= 0:
                    if self.competition_remaining_s() <= 0:
                        self.competition_timed_out = True
                    await sim.stop()
                    break
                await asyncio.sleep(0.05)

        watch_task = asyncio.create_task(watchdog())
        try:
            res = await sim.run()
        finally:
            if not watch_task.done():
                watch_task.cancel()
                try:
                    await watch_task
                except asyncio.CancelledError:
                    pass
            try:
                map_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.attempt_sim = None

        eng = sim.engine
        self.active_attempt_engine = eng
        crashed = eng.crashed
        failure_reason: Optional[str] = None
        if self._attempt_stop_requested:
            failure_reason = "Attempt stopped manually."
        elif self.competition_timed_out or self.competition_remaining_s() <= 0:
            self.competition_timed_out = True
            failure_reason = "Competition time expired during attempt."
        elif crashed:
            failure_reason = f"Collision during C++ final run at ({eng.cell_x},{eng.cell_y})."
        elif res.get("status") == "FAILED":
            failure_reason = res.get("error") or "C++ final-run firmware failed."
        elif not (eng.goal_reached and eng.solved):
            failure_reason = "C++ firmware terminated before reaching goal."

        return self._finalize_attempt(eng, crashed=crashed, failure_reason=failure_reason)

    def execute_attempt_sync(self) -> AttemptRecord:
        """Execute a fresh C++ final-run firmware process deterministically against real ground-truth maze."""
        self.prepare_attempt()
        try:
            asyncio.get_running_loop()
            in_running_loop = True
        except RuntimeError:
            in_running_loop = False

        if not in_running_loop:
            return asyncio.run(self._run_final_attempt_cpp(speed=100, emit_live=False))

        result_holder: List[AttemptRecord] = []
        exc_holder: List[BaseException] = []

        def _worker() -> None:
            try:
                result_holder.append(asyncio.run(self._run_final_attempt_cpp(speed=100, emit_live=False)))
            except BaseException as exc:
                exc_holder.append(exc)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join()
        if exc_holder:
            raise exc_holder[0]
        return result_holder[0]

    async def start_attempt_async(self) -> Dict[str, Any]:
        self.prepare_attempt()
        await self._emit({"type": "comp_update", "competition": self.snapshot()})
        self._attempt_task = asyncio.create_task(self._run_attempt_loop())
        return self.snapshot()

    async def _run_attempt_loop(self) -> None:
        await self._run_final_attempt_cpp(speed=self.speed, emit_live=True)
        await self._emit({"type": "comp_update", "competition": self.snapshot()})

    def _finalize_attempt(
        self,
        eng: MMSSimulatorEngine,
        crashed: bool,
        failure_reason: Optional[str],
    ) -> AttemptRecord:
        timing_bd = compute_simulated_motion_time(eng.move_history, self.profile.motion_timing)
        elapsed_s = timing_bd.total_time_s if timing_bd.total_time_s > 0 else max(
            0.001, self.clock() - (self._active_attempt_started_at or self.clock())
        )
        eng.execution_time_ms = int(round(elapsed_s * 1000))

        succeeded = (not crashed) and (failure_reason is None) and eng.goal_reached and eng.solved
        if not succeeded and failure_reason is None:
            failure_reason = "Robot did not reach the goal cell."

        status = "SUCCEEDED" if succeeded else ("CRASHED" if crashed else ("TIME_EXPIRED" if self.competition_timed_out else "FAILED"))
        collisions = 1 if crashed else 0
        dist_cells = eng.total_distance // 2

        route_cmp: Optional[RouteComparison] = None
        if self.saved_route and self.saved_route.valid:
            route_cmp = compare_cpp_path_with_reference(
                trail=eng.trail,
                total_distance_cells=dist_cells,
                total_turns=eng.total_turns,
                reference=self.saved_route,
            )

        bd = score_attempt(
            self.profile,
            AttemptScoreInput(
                succeeded=succeeded,
                execution_time_s=elapsed_s,
                distance_half_steps=eng.total_distance,
                distance_cells=dist_cells,
                turns=eng.total_turns,
                effective_distance=eng.total_effective_distance,
                touches=self._active_attempt_touches,
                restarts=self._active_attempt_restarts,
                collisions=collisions,
                mms_score=eng.compute_score(),
            ),
        )

        rec = AttemptRecord(
            attempt_number=self.active_attempt_number or (len(self.attempts) + 1),
            status=status,
            succeeded=succeeded,
            used_cpp_firmware=True,
            execution_time_s=round(elapsed_s, 3),
            distance_half_steps=eng.total_distance,
            distance_cells=dist_cells,
            turns=eng.total_turns,
            effective_distance=round(eng.total_effective_distance, 2),
            touches=self._active_attempt_touches,
            restarts=self._active_attempt_restarts,
            collisions=collisions,
            penalties_s=bd.penalties_s,
            final_score=bd.final_score,
            mms_score=eng.compute_score(),
            failure_reason=failure_reason,
            timing_breakdown=timing_bd,
            route_comparison=route_cmp,
            decision_trace=list(eng.decision_trace),
            trail=list(eng.trail),
        )
        self.attempts.append(rec)
        cmp_log = f" [{route_cmp.discrepancy_note}]" if route_cmp else ""
        self._log(
            f"Attempt #{rec.attempt_number} {rec.status} (C++ findGoal): "
            f"{'score=' + str(rec.final_score) + ' sim_time=' + str(rec.execution_time_s) + 's' if rec.succeeded else rec.failure_reason}"
            f"{cmp_log}"
        )

        if self.state == CompetitionState.ATTEMPT_RUNNING:
            self._transition(CompetitionState.ATTEMPT_COMPLETED)

        if self.competition_remaining_s() <= 0 or self.competition_timed_out:
            self.competition_timed_out = True
            self._transition(CompetitionState.TIME_EXPIRED)
            self._finish_competition("Overall competition window expired.")
        elif self.attempts_remaining() <= 0:
            self._transition(CompetitionState.MAX_ATTEMPTS_REACHED)
            self._finish_competition(f"Maximum attempts ({self.profile.max_attempts}) reached.")
        else:
            self._transition(CompetitionState.READY_FOR_NEXT_ATTEMPT)

        return rec

    async def stop_attempt_async(self) -> Dict[str, Any]:
        if self.state == CompetitionState.ATTEMPT_RUNNING:
            self._attempt_stop_requested = True
            if self.attempt_sim is not None:
                await self.attempt_sim.stop()
            if self._attempt_task:
                try:
                    await asyncio.wait_for(self._attempt_task, timeout=2.0)
                except asyncio.TimeoutError:
                    self._attempt_task.cancel()
        return self.snapshot()

    def finish_competition_early(self) -> Dict[str, Any]:
        if self.state not in (CompetitionState.READY_FOR_ATTEMPTS, CompetitionState.READY_FOR_NEXT_ATTEMPT):
            raise InvalidTransitionError(f"Cannot finish competition from state '{self.state.value}'.")
        self._finish_competition("Completed by operator.")
        return self.snapshot()

    def _finish_competition(self, reason: str) -> None:
        self._competition_elapsed_recorded_s = self.competition_elapsed_s()
        self.termination_reason = reason
        if self.state in (
            CompetitionState.READY_FOR_ATTEMPTS,
            CompetitionState.READY_FOR_NEXT_ATTEMPT,
            CompetitionState.MAX_ATTEMPTS_REACHED,
            CompetitionState.TIME_EXPIRED,
        ):
            self._transition(CompetitionState.COMPETITION_COMPLETED)
        if self.state == CompetitionState.COMPETITION_COMPLETED:
            self._transition(CompetitionState.FINAL_RESULTS)
        self._log(f"Competition concluded: {reason}")

    async def cancel_competition(self) -> Dict[str, Any]:
        if self.calibration_sim is not None:
            await self.calibration_sim.stop()
        if self.attempt_sim is not None:
            await self.attempt_sim.stop()
        if self._calibration_task and not self._calibration_task.done():
            self._calibration_task.cancel()
        if self._attempt_task and not self._attempt_task.done():
            self._attempt_stop_requested = True
            self._attempt_task.cancel()
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
        self._calibration_elapsed_recorded_s = self.calibration_elapsed_s()
        self._competition_elapsed_recorded_s = self.competition_elapsed_s()
        self.termination_reason = "Competition cancelled by operator."
        if self.state not in (CompetitionState.FINAL_RESULTS, CompetitionState.CANCELLED):
            if CompetitionState.CANCELLED in VALID_TRANSITIONS.get(self.state, set()):
                self._transition(CompetitionState.CANCELLED)
            else:
                self.state = CompetitionState.CANCELLED
                self.state_history.append(CompetitionState.CANCELLED.value)
        await self._emit({"type": "comp_update", "competition": self.snapshot()})
        return self.snapshot()

    def check_timers_sync(self) -> None:
        if self.state == CompetitionState.CALIBRATION and self.calibration_remaining_s() <= 0:
            self.end_calibration_sync(timed_out=True)
        elif (
            self.state in (CompetitionState.READY_FOR_ATTEMPTS, CompetitionState.READY_FOR_NEXT_ATTEMPT)
            and self.competition_remaining_s() <= 0
        ):
            self.competition_timed_out = True
            self._transition(CompetitionState.TIME_EXPIRED)
            self._finish_competition("Overall competition window expired.")

    async def check_timers_async(self) -> None:
        if self.state == CompetitionState.CALIBRATION and self.calibration_remaining_s() <= 0:
            await self.end_calibration_async(timed_out=True)
        elif (
            self.state in (CompetitionState.READY_FOR_ATTEMPTS, CompetitionState.READY_FOR_NEXT_ATTEMPT)
            and self.competition_remaining_s() <= 0
        ):
            self.competition_timed_out = True
            self._transition(CompetitionState.TIME_EXPIRED)
            self._finish_competition("Overall competition window expired.")
            await self._emit({"type": "comp_update", "competition": self.snapshot()})

    # ---------------- RESULTS & SNAPSHOT ----------------

    def get_final_results(self) -> CompetitionFinalResults:
        successful = [a for a in self.attempts if a.succeeded and a.final_score is not None]
        best: Optional[AttemptRecord] = None
        if successful:
            best = min(successful, key=lambda a: (a.final_score if a.final_score is not None else 1e9, a.execution_time_s))

        return CompetitionFinalResults(
            result_status="COMPLETED" if best is not None else "NOT COMPLETED",
            best_attempt=best,
            total_attempts=len(self.attempts),
            successful_attempts=len(successful),
            failed_attempts=len(self.attempts) - len(successful),
            total_penalties_s=round(sum(a.penalties_s for a in self.attempts), 2),
            competition_elapsed_s=round(self.competition_elapsed_s(), 2),
            calibration_elapsed_s=round(self.calibration_elapsed_s(), 2),
            termination_reason=self.termination_reason,
        )

    def snapshot(self) -> Dict[str, Any]:
        active_sim_state = None
        if self.state == CompetitionState.CALIBRATION and self.calibration_engine is not None:
            active_sim_state = self.calibration_engine.snapshot()
        elif self.active_attempt_engine is not None:
            active_sim_state = self.active_attempt_engine.snapshot()
        elif self.calibration_engine is not None:
            active_sim_state = self.calibration_engine.snapshot()

        return {
            "id": self.id,
            "state": self.state.value,
            "state_history": self.state_history,
            "profile": self.profile.model_dump(),
            "maze_hash": self.maze_hash,
            "firmware_project_id": self.firmware_project_id,
            "locks_active": self.locks_active,
            "calibration_elapsed_s": round(self.calibration_elapsed_s(), 2),
            "calibration_remaining_s": round(self.calibration_remaining_s(), 2),
            "calibration_timed_out": self.calibration_timed_out,
            "competition_elapsed_s": round(self.competition_elapsed_s(), 2),
            "competition_remaining_s": round(self.competition_remaining_s(), 2),
            "competition_timed_out": self.competition_timed_out,
            "attempts_used": len(self.attempts),
            "attempts_remaining": self.attempts_remaining(),
            "frozen_map": self.frozen_map.model_dump() if self.frozen_map else None,
            "saved_route": self.saved_route.model_dump() if self.saved_route else None,
            "attempts": [a.model_dump() for a in self.attempts],
            "results": self.get_final_results().model_dump(),
            "sim_state": active_sim_state,
            "events_log": self.events_log[-80:],
        }


class _CalibrationFirmwareSession(SimulationSession):
    """Runs the compiled C++ firmware in --calibration-only mode with selected strategy."""

    def __init__(self, explore_strategy: str, maze_hash: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            exploration_rounds=1,
            extra_cli_args=[
                "--calibration-only",
                "--explore-strategy", explore_strategy,
                "--maze-hash", maze_hash,
            ],
            started_mode="CALIBRATION",
            **kwargs,
        )


class _FinalRunFirmwareSession(SimulationSession):
    """
    Runs a fresh compiled C++ firmware process in --final-run mode.
    Reconstructs the C++ Cell maze from the frozen discovered map file
    (never ground truth) and executes C++ findGoal() toward the centre.
    """

    def __init__(
        self,
        map_file_path: Path,
        route_optimization: str,
        allow_unknown: bool,
        initial_known_walls: List[List[Dict[str, Optional[bool]]]],
        **kwargs: Any,
    ) -> None:
        cli = [
            "--final-run",
            "--load-map", str(map_file_path),
            "--route-opt", route_optimization,
        ]
        if allow_unknown:
            cli.append("--allow-unknown")
        super().__init__(
            exploration_rounds=0,
            extra_cli_args=cli,
            freeze_known_walls=not allow_unknown,
            initial_known_walls=initial_known_walls,
            started_mode="FINAL_RUN",
            **kwargs,
        )


class CompetitionRegistry:
    def __init__(self) -> None:
        self.sessions: Dict[str, CompetitionSession] = {}

    def create_session(
        self,
        profile: CompetitionProfile,
        maze: MazeData,
        firmware_project_id: str = "usi-27-default",
        speed: int = 80,
        clock: Callable[[], float] = time.monotonic,
    ) -> CompetitionSession:
        cid = f"comp-{uuid.uuid4().hex[:8]}"
        sess = CompetitionSession(
            competition_id=cid,
            profile=profile,
            maze=maze,
            firmware_project_id=firmware_project_id,
            speed=speed,
            clock=clock,
        )
        self.sessions[cid] = sess
        return sess

    def get(self, competition_id: str) -> CompetitionSession:
        if competition_id not in self.sessions:
            raise KeyError(f"Competition session '{competition_id}' not found.")
        return self.sessions[competition_id]


competition_registry = CompetitionRegistry()
