from __future__ import annotations

import ast
import math
import operator
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.competition.profiles import CompetitionProfile, MotionTimingProfile, ScoringMethod

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_ALLOWED_UNARYOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def evaluate_safe_formula(expr: str, variables: Dict[str, float]) -> float:
    """Safely evaluate simple arithmetic scoring formulas without eval()."""
    tree = ast.parse(expr.strip(), mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown scoring variable '{node.id}'.")
            return float(variables[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and abs(right) < 1e-9:
                raise ValueError("Division by zero in scoring formula.")
            return float(_ALLOWED_BINOPS[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
            return float(_ALLOWED_UNARYOPS[type(node.op)](_eval(node.operand)))
        raise ValueError(f"Disallowed expression node in scoring formula: {type(node).__name__}")

    return round(_eval(tree), 3)


class AttemptScoreInput(BaseModel):
    succeeded: bool
    execution_time_s: float
    distance_half_steps: int
    distance_cells: int
    turns: int
    effective_distance: float
    touches: int = 0
    restarts: int = 0
    collisions: int = 0
    mms_score: float = 2000.0


class AttemptScoreBreakdown(BaseModel):
    succeeded: bool
    penalties_s: float
    final_score: Optional[float]  # None when attempt failed (never fabricated!)
    method: ScoringMethod
    summary: str


def score_attempt(profile: CompetitionProfile, inp: AttemptScoreInput) -> AttemptScoreBreakdown:
    penalties_s = round(
        inp.touches * profile.touch_penalty_seconds
        + inp.restarts * profile.restart_penalty_seconds
        + inp.collisions * profile.collision_penalty_seconds,
        3,
    )

    if not inp.succeeded:
        return AttemptScoreBreakdown(
            succeeded=False,
            penalties_s=penalties_s,
            final_score=None,
            method=profile.scoring_method,
            summary="FAILED / NOT COMPLETED",
        )

    method = profile.scoring_method
    if method == "fastest_time":
        val = round(inp.execution_time_s + penalties_s, 3)
        summary = f"{val:.2f}s (run {inp.execution_time_s:.2f}s + {penalties_s:.1f}s penalty)"
    elif method == "penalty_adjusted_time":
        val = round(inp.execution_time_s + penalties_s, 3)
        summary = f"{val:.2f}s penalty-adjusted"
    elif method == "shortest_distance":
        val = round(float(inp.distance_cells) + penalties_s, 3)
        summary = f"{inp.distance_cells} cells (score {val:.2f})"
    elif method == "mms_score":
        val = round(inp.mms_score + penalties_s, 3)
        summary = f"MMS {val:.2f}"
    elif method == "custom_formula":
        vars_map = {
            "time_s": inp.execution_time_s,
            "distance": float(inp.distance_half_steps),
            "cells": float(inp.distance_cells),
            "turns": float(inp.turns),
            "effective_distance": inp.effective_distance,
            "touches": float(inp.touches),
            "restarts": float(inp.restarts),
            "collisions": float(inp.collisions),
            "penalties": penalties_s,
        }
        val = evaluate_safe_formula(profile.custom_formula, vars_map)
        summary = f"Custom {val:.2f}"
    else:
        val = round(inp.execution_time_s + penalties_s, 3)
        summary = f"{val:.2f}s"

    return AttemptScoreBreakdown(
        succeeded=True,
        penalties_s=penalties_s,
        final_score=val,
        method=method,
        summary=summary,
    )


class SimulatedTimingBreakdown(BaseModel):
    total_time_s: float
    straight_time_s: float
    turn_time_s: float
    overhead_time_s: float
    straight_segments: int
    turn_90_count: int
    turn_180_count: int
    is_estimated: bool = True


def _trapezoidal_straight_time_s(distance_m: float, v_max: float, accel: float) -> float:
    if distance_m <= 0.0:
        return 0.0
    v = max(0.05, v_max)
    a = max(0.1, accel)
    ramp_dist = (v * v) / a
    if distance_m >= ramp_dist:
        return 2.0 * (v / a) + (distance_m - ramp_dist) / v
    return 2.0 * math.sqrt(distance_m / a)


def compute_simulated_motion_time(
    move_history: List[Dict[str, Any]],
    timing: Optional[MotionTimingProfile] = None,
) -> SimulatedTimingBreakdown:
    """
    Deterministically compute simulated physical robot execution time from
    the recorded MMS movement actions using a trapezoidal straight-line profile
    plus 90/180-degree turn durations and per-step control overhead.
    Completely independent of UI animation playback speed.
    """
    cfg = timing or MotionTimingProfile()
    actions = [str(ev.get("action", "")) for ev in move_history if ev.get("action")]
    if not actions:
        return SimulatedTimingBreakdown(
            total_time_s=0.0,
            straight_time_s=0.0,
            turn_time_s=0.0,
            overhead_time_s=0.0,
            straight_segments=0,
            turn_90_count=0,
            turn_180_count=0,
            is_estimated=cfg.timing_is_estimated,
        )

    straight_time = 0.0
    turn_time = 0.0
    overhead_time = 0.0
    straight_segments = 0
    turn_90_count = 0
    turn_180_count = 0

    i = 0
    n = len(actions)
    while i < n:
        act = actions[i]
        if act == "moveForward" or act.startswith("moveForward("):
            cells = 0
            while i < n and (actions[i] == "moveForward" or actions[i].startswith("moveForward(")):
                if actions[i].startswith("moveForward(") and actions[i].endswith(")"):
                    try:
                        cells += max(1, int(actions[i][len("moveForward("):-1]))
                    except ValueError:
                        cells += 1
                else:
                    cells += 1
                overhead_time += cfg.step_overhead_seconds
                i += 1
            straight_segments += 1
            straight_time += _trapezoidal_straight_time_s(
                cells * cfg.cell_length_m,
                cfg.max_linear_speed_mps,
                cfg.linear_accel_mps2,
            )
        elif act.startswith("moveForwardHalf"):
            half_steps = 1
            if act.startswith("moveForwardHalf(") and act.endswith(")"):
                try:
                    half_steps = max(1, int(act[len("moveForwardHalf("):-1]))
                except ValueError:
                    half_steps = 1
            straight_segments += 1
            straight_time += _trapezoidal_straight_time_s(
                (half_steps * 0.5) * cfg.cell_length_m,
                cfg.max_linear_speed_mps,
                cfg.linear_accel_mps2,
            )
            overhead_time += cfg.step_overhead_seconds
            i += 1
        elif act in ("turnLeft", "turnLeft90", "turnRight", "turnRight90"):
            is_left = act in ("turnLeft", "turnLeft90")
            if i + 1 < n and actions[i + 1] in (("turnLeft", "turnLeft90") if is_left else ("turnRight", "turnRight90")):
                turn_180_count += 1
                turn_time += cfg.turn_180_seconds
                overhead_time += cfg.step_overhead_seconds
                i += 2
            else:
                turn_90_count += 1
                turn_time += cfg.turn_90_seconds
                overhead_time += cfg.step_overhead_seconds
                i += 1
        elif act in ("turnLeft45", "turnRight45"):
            turn_90_count += 1
            turn_time += cfg.turn_90_seconds * 0.55
            overhead_time += cfg.step_overhead_seconds
            i += 1
        else:
            overhead_time += cfg.step_overhead_seconds
            i += 1

    total = round(straight_time + turn_time + overhead_time, 3)
    return SimulatedTimingBreakdown(
        total_time_s=total,
        straight_time_s=round(straight_time, 3),
        turn_time_s=round(turn_time, 3),
        overhead_time_s=round(overhead_time, 3),
        straight_segments=straight_segments,
        turn_90_count=turn_90_count,
        turn_180_count=turn_180_count,
        is_estimated=cfg.timing_is_estimated,
    )
