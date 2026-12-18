from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

CompetitionCategory = Literal["micromouse", "line_maze"]
ExplorationStrategy = Literal["goal_directed", "exhaustive"]
RouteOptimizationMethod = Literal["shortest_distance", "fewest_turns", "balanced"]
ScoringMethod = Literal[
    "fastest_time",
    "shortest_distance",
    "mms_score",
    "penalty_adjusted_time",
    "custom_formula",
]


class MotionTimingProfile(BaseModel):
    """
    Deterministic simulated physical motion model (estimated parameters).
    Completely decoupled from frontend animation speed and wall-clock sleep delays.
    """
    cell_length_m: float = 0.15            # Matches USI-27 Profile.cpp cellSize = 15 cm (estimated)
    max_linear_speed_mps: float = 1.2      # Estimated straight top speed (m/s)
    linear_accel_mps2: float = 3.0         # Estimated trapezoidal acceleration/deceleration (m/s^2)
    turn_90_seconds: float = 0.24          # Estimated 90-degree gyro turn duration (s)
    turn_180_seconds: float = 0.42         # Estimated 180-degree turn-around duration (s)
    step_overhead_seconds: float = 0.02    # Estimated per-command sensor/control overhead (s)
    timing_is_estimated: bool = True


class CompetitionProfile(BaseModel):
    id: str
    version: str = "1.0.0"
    name: str
    organizer: str
    reference_url: Optional[str] = None
    category: CompetitionCategory = "micromouse"
    description: str
    allows_wall_micromouse_firmware: bool = True
    calibration_seconds: float = 300.0        # 5 minutes default
    competition_seconds: float = 600.0        # 10 minutes overall competition window
    max_attempts: int = 5
    exploration_strategy: ExplorationStrategy = "goal_directed"
    route_optimization: RouteOptimizationMethod = "shortest_distance"
    scoring_method: ScoringMethod = "fastest_time"
    allow_unknown_in_final_run: bool = False  # Reject unknown passages unless rules allow it
    touch_penalty_seconds: float = 15.0
    restart_penalty_seconds: float = 10.0
    collision_penalty_seconds: float = 30.0
    custom_formula: str = "time_s + touches * 15 + restarts * 10"
    enforce_competition_locks: bool = True    # Lock maze/firmware edits after reveal/calibration
    editable: bool = True
    motion_timing: MotionTimingProfile = Field(default_factory=MotionTimingProfile)


DEFAULT_COMPETITION_PROFILES: List[CompetitionProfile] = [
    CompetitionProfile(
        id="iit_jodhpur_prometeo",
        version="2025.1",
        name="IIT Jodhpur Micromouse (Prometeo)",
        organizer="IIT Jodhpur — Prometeo",
        reference_url="https://prometeo.in/",
        category="micromouse",
        description=(
            "Published-format IIT Jodhpur Prometeo Micromouse rules: 5-minute calibration period "
            "after maze revelation, followed by a 10-minute overall competition window with up to "
            "5 attempts to reach the centre. Ranked by best valid successful run."
        ),
        allows_wall_micromouse_firmware=True,
        calibration_seconds=300.0,
        competition_seconds=600.0,
        max_attempts=5,
        exploration_strategy="goal_directed",
        route_optimization="shortest_distance",
        scoring_method="fastest_time",
        touch_penalty_seconds=15.0,
        restart_penalty_seconds=10.0,
        collision_penalty_seconds=30.0,
        enforce_competition_locks=True,
    ),
    CompetitionProfile(
        id="iit_bombay_meshmerize",
        version="2025.1",
        name="IIT Bombay Meshmerize (Line Maze)",
        organizer="Techfest, IIT Bombay",
        reference_url="https://techfest.org/",
        category="line_maze",
        description=(
            "Line-following maze category (separate from wall-sensing Micromouse): 3-minute Dry Run, "
            "2-minute 30-second Actual Run, maximum 3 restarts. USI-27 IR wall-sensing Micromouse "
            "flood-fill firmware is disabled under this profile."
        ),
        allows_wall_micromouse_firmware=False,
        calibration_seconds=180.0,
        competition_seconds=150.0,
        max_attempts=3,
        exploration_strategy="goal_directed",
        route_optimization="shortest_distance",
        scoring_method="penalty_adjusted_time",
        touch_penalty_seconds=15.0,
        restart_penalty_seconds=10.0,
        collision_penalty_seconds=30.0,
        enforce_competition_locks=True,
    ),
    CompetitionProfile(
        id="custom_competition",
        version="1.0.0",
        name="Custom Competition",
        organizer="Event Organiser / Practice",
        category="micromouse",
        description=(
            "Fully customizable competition profile: configure calibration duration, total competition "
            "window, max attempts, scoring method, penalties, route optimization, and practice locks."
        ),
        allows_wall_micromouse_firmware=True,
        calibration_seconds=300.0,
        competition_seconds=600.0,
        max_attempts=5,
        exploration_strategy="goal_directed",
        route_optimization="balanced",
        scoring_method="fastest_time",
        touch_penalty_seconds=15.0,
        restart_penalty_seconds=10.0,
        collision_penalty_seconds=30.0,
        enforce_competition_locks=False,
    ),
]


def get_competition_profiles() -> List[CompetitionProfile]:
    return [p.model_copy(deep=True) for p in DEFAULT_COMPETITION_PROFILES]


def get_profile_by_id(profile_id: str) -> CompetitionProfile:
    for p in DEFAULT_COMPETITION_PROFILES:
        if p.id == profile_id:
            return p.model_copy(deep=True)
    raise KeyError(f"Competition profile '{profile_id}' not found.")
