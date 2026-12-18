from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

Orientation = Literal["N", "E", "S", "W"]


class CellCoord(BaseModel):
    x: int
    y: int


class StartConfig(BaseModel):
    x: int = 0
    y: int = 0
    orientation: Orientation = "N"


class CellWalls(BaseModel):
    n: bool = False
    e: bool = False
    s: bool = False
    w: bool = False


class MazeData(BaseModel):
    id: str = "custom"
    name: str = "Custom Maze"
    width: int = 8
    height: int = 8
    # Indexed as walls[x][y], where (0,0) is bottom-left, x=East, y=North (MMS standard)
    walls: List[List[CellWalls]]
    start: StartConfig = Field(default_factory=StartConfig)
    goals: List[CellCoord] = Field(default_factory=list)
    source_format: str = "editor"


class MazeValidationResult(BaseModel):
    valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    reachable_goal: bool = False
    shortest_path_steps: Optional[int] = None
    firmware_compatible: bool = True
    firmware_compatibility_error: Optional[str] = None


class FirmwareFileInfo(BaseModel):
    path: str
    content: str
    readonly: bool = False


class FirmwareProject(BaseModel):
    id: str
    name: str
    source_type: str  # "default", "zip", "github", "upload"
    repo_url: Optional[str] = None
    maze_size: int = 8
    supports_configurable_size: bool = True
    exploration_rounds: int = 2
    project_kind: str = "usi_firmware"  # "usi_firmware" or "mms_standalone"
    files: List[FirmwareFileInfo] = Field(default_factory=list)
    compiled: bool = False
    last_build_status: str = "not_built"
    last_build_output: str = ""


class CompileRequest(BaseModel):
    project_id: str
    maze_size: Optional[int] = None
    exploration_rounds: Optional[int] = None


class CompileResult(BaseModel):
    success: bool
    project_id: str
    maze_size: int
    executable_path: Optional[str] = None
    stdout: str = ""
    stderr: str = ""
    errors: List[str] = Field(default_factory=list)
    duration_ms: int = 0


class SimulationStartRequest(BaseModel):
    maze: MazeData
    project_id: str = "usi-27-default"
    maze_size_profile: int = 8
    exploration_rounds: int = 2
    speed: int = 50  # 1..100
    step_mode: bool = False
    strict_usi_parity: bool = False


class SimulationStatsModel(BaseModel):
    total_distance: int = 0
    total_turns: int = 0
    current_run_distance: int = 0
    current_run_turns: int = 0
    best_run_distance: Optional[int] = None
    best_run_turns: Optional[int] = None
    total_effective_distance: float = 0.0
    current_run_effective_distance: float = 0.0
    best_run_effective_distance: Optional[float] = None
    score: float = 2000.0
    visited_cells: int = 0
    total_cells: int = 64
    exploration_pct: float = 0.0
    execution_time_ms: int = 0
    goal_reached: bool = False
    solved: bool = False
    run_count: int = 0
    status: str = "IDLE"


class ImageDetectionConfig(BaseModel):
    image_token: str
    width: Optional[int] = None
    height: Optional[int] = None
    crop_x: Optional[float] = None  # 0..1 normalized
    crop_y: Optional[float] = None
    crop_w: Optional[float] = None
    crop_h: Optional[float] = None
    rotation_deg: float = 0.0
    threshold_bias: float = 0.0  # -0.3 .. +0.3
    auto_deskew: bool = True
