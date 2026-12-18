export type Orientation = 'N' | 'E' | 'S' | 'W';

export interface CellCoord {
  x: number;
  y: number;
}

export interface StartConfig {
  x: number;
  y: number;
  orientation: Orientation;
}

export interface CellWalls {
  n: boolean;
  e: boolean;
  s: boolean;
  w: boolean;
}

export interface MazeData {
  id: string;
  name: string;
  width: number;
  height: number;
  walls: CellWalls[][];
  start: StartConfig;
  goals: CellCoord[];
  source_format: string;
}

export interface MazeValidationResult {
  valid: boolean;
  errors: string[];
  warnings: string[];
  reachable_goal: boolean;
  shortest_path_steps: number | null;
  firmware_compatible: boolean;
  firmware_compatibility_error: string | null;
}

export interface FirmwareFileInfo {
  path: string;
  content: string;
  readonly: boolean;
}

export interface FirmwareProject {
  id: string;
  name: string;
  source_type: string;
  repo_url?: string | null;
  maze_size: number;
  supports_configurable_size: boolean;
  exploration_rounds: number;
  project_kind: string;
  files: FirmwareFileInfo[];
  compiled: boolean;
  last_build_status: string;
  last_build_output: string;
}

export interface CompileResult {
  success: boolean;
  project_id: string;
  maze_size: number;
  executable_path?: string | null;
  stdout: string;
  stderr: string;
  errors: string[];
  duration_ms: number;
}

export interface KnownCellWalls {
  n: boolean | null;
  e: boolean | null;
  s: boolean | null;
  w: boolean | null;
}

export interface SimulationStats {
  total_distance: number;
  total_turns: number;
  current_run_distance: number;
  current_run_turns: number;
  best_run_distance: number | null;
  best_run_turns: number | null;
  total_effective_distance: number;
  current_run_effective_distance: number;
  best_run_effective_distance: number | null;
  score: number;
  visited_cells: number;
  total_cells: number;
  exploration_pct: number;
  execution_time_ms: number;
  goal_reached: boolean;
  solved: boolean;
  run_count: number;
  status: string;
}

export interface TrailPoint {
  x: number;
  y: number;
  orientation: string;
  step: number;
}

export interface MoveEvent {
  step: number;
  action: string;
  result: string;
  x: number;
  y: number;
  orientation: string;
  source_trace?: string | null;
}

export interface SimulationSnapshot {
  robot: {
    x: number;
    y: number;
    semi_x: number;
    semi_y: number;
    orientation: string;
    crashed: boolean;
  };
  sensors: {
    front: boolean;
    left: boolean;
    right: boolean;
    back: boolean;
  };
  known_walls: KnownCellWalls[][];
  visited_cells: [number, number][];
  tile_colors: Record<string, string>;
  tile_texts: Record<string, string>;
  trail: TrailPoint[];
  stats: SimulationStats;
}

export interface PdfPagePreview {
  page_index: number;
  width: number;
  height: number;
  preview_base64: string;
}

export interface PdfUploadResponse {
  pdf_token: string;
  filename: string;
  page_count: number;
  pages: PdfPagePreview[];
}

export interface ImageDetectionResponse {
  maze: MazeData;
  confidence: number;
  uncertain?: boolean;
  requires_confirmation?: boolean;
  applied_deskew_deg: number;
  overlay_base64: string;
  source_preview_base64: string;
  detected_width: number;
  detected_height: number;
  image_token: string;
  validation: MazeValidationResult;
}

export interface LogEntry {
  id: number;
  timestamp: string;
  channel: 'build' | 'runtime' | 'error' | 'sim';
  message: string;
}

export interface MotionTimingProfile {
  cell_length_m: number;
  max_linear_speed_mps: number;
  linear_accel_mps2: number;
  turn_90_seconds: number;
  turn_180_seconds: number;
  step_overhead_seconds: number;
  timing_is_estimated: boolean;
}

export interface CompetitionProfile {
  id: string;
  version: string;
  name: string;
  organizer: string;
  reference_url?: string | null;
  category: 'micromouse' | 'line_maze';
  description: string;
  allows_wall_micromouse_firmware: boolean;
  calibration_seconds: number;
  competition_seconds: number;
  max_attempts: number;
  exploration_strategy: 'goal_directed' | 'exhaustive';
  route_optimization: 'shortest_distance' | 'fewest_turns' | 'balanced';
  scoring_method: 'fastest_time' | 'shortest_distance' | 'mms_score' | 'penalty_adjusted_time' | 'custom_formula';
  allow_unknown_in_final_run: boolean;
  touch_penalty_seconds: number;
  restart_penalty_seconds: number;
  collision_penalty_seconds: number;
  custom_formula: string;
  enforce_competition_locks: boolean;
  editable: boolean;
  motion_timing?: MotionTimingProfile;
}

export interface FrozenDiscoveredMap {
  maze_hash: string;
  width: number;
  height: number;
  start_x?: number;
  start_y?: number;
  start_orientation?: Orientation;
  known_walls: KnownCellWalls[][];
  visited_cells: CellCoord[];
  total_cells: number;
  exploration_pct: number;
  firmware_project_id: string;
  firmware_build_id: string;
  calibration_duration_s: number;
  allow_unknown_passages?: boolean;
  serialized_map_text?: string;
}

export interface RouteComparison {
  used_cpp_firmware: boolean;
  matches_reference_distance: boolean;
  matches_reference_cells: boolean;
  cpp_distance_cells: number;
  cpp_turns: number;
  reference_distance_cells: number;
  reference_turns: number;
  discrepancy_note: string;
}

export interface SimulatedTimingBreakdown {
  total_time_s: number;
  straight_time_s: number;
  turn_time_s: number;
  overhead_time_s: number;
  straight_segments: number;
  turn_90_count: number;
  turn_180_count: number;
  is_estimated: boolean;
}

export interface PlannedRoute {
  valid: boolean;
  method: string;
  cells: CellCoord[];
  movement_sequence: string[];
  distance_cells: number;
  distance_half_steps: number;
  turns: number;
  globally_proven_shortest: boolean;
  unexplored_shortcut_possible: boolean;
  optimistic_lower_bound_cells: number | null;
  warning?: string | null;
  failure_reason?: string | null;
}

export interface AttemptRecord {
  attempt_number: number;
  status: string;
  succeeded: boolean;
  used_cpp_firmware?: boolean;
  execution_time_s: number;
  distance_half_steps: number;
  distance_cells: number;
  turns: number;
  effective_distance: number;
  touches: number;
  restarts: number;
  collisions: number;
  penalties_s: number;
  final_score: number | null;
  mms_score: number;
  failure_reason?: string | null;
  timing_breakdown?: SimulatedTimingBreakdown | null;
  route_comparison?: RouteComparison | null;
  decision_trace?: MoveEvent[];
  trail: TrailPoint[];
}

export interface CompetitionFinalResults {
  result_status: 'COMPLETED' | 'NOT COMPLETED';
  best_attempt: AttemptRecord | null;
  total_attempts: number;
  successful_attempts: number;
  failed_attempts: number;
  total_penalties_s: number;
  competition_elapsed_s: number;
  calibration_elapsed_s: number;
  termination_reason?: string | null;
}

export interface CompetitionSnapshot {
  id: string;
  state: string;
  state_history: string[];
  profile: CompetitionProfile;
  maze_hash: string;
  firmware_project_id: string;
  locks_active: boolean;
  calibration_elapsed_s: number;
  calibration_remaining_s: number;
  calibration_timed_out: boolean;
  competition_elapsed_s: number;
  competition_remaining_s: number;
  competition_timed_out: boolean;
  attempts_used: number;
  attempts_remaining: number;
  frozen_map: FrozenDiscoveredMap | null;
  saved_route: PlannedRoute | null;
  attempts: AttemptRecord[];
  results: CompetitionFinalResults;
  sim_state: SimulationSnapshot | null;
  events_log: string[];
}
