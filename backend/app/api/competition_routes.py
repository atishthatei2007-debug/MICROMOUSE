from __future__ import annotations

from typing import List, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.competition.manager import (
    CompetitionLockError,
    InvalidTransitionError,
    competition_registry,
)
from app.competition.profiles import CompetitionProfile, get_competition_profiles, get_profile_by_id
from app.models.schemas import MazeData

comp_router = APIRouter(prefix="/api/competition")


class CreateCompetitionBody(BaseModel):
    profile_id: str = "iit_jodhpur_prometeo"
    profile_overrides: Optional[CompetitionProfile] = None
    maze: MazeData
    firmware_project_id: str = "usi-27-default"
    speed: int = 80


class SpeedBody(BaseModel):
    speed: int


@comp_router.get("/profiles", response_model=List[CompetitionProfile])
def list_profiles() -> List[CompetitionProfile]:
    return get_competition_profiles()


@comp_router.post("/sessions")
def create_competition_session(body: CreateCompetitionBody) -> dict:
    try:
        profile = body.profile_overrides if body.profile_overrides else get_profile_by_id(body.profile_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    sess = competition_registry.create_session(
        profile=profile,
        maze=body.maze,
        firmware_project_id=body.firmware_project_id,
        speed=body.speed,
    )
    return sess.snapshot()


@comp_router.get("/sessions/{comp_id}")
def get_competition_session(comp_id: str) -> dict:
    try:
        sess = competition_registry.get(comp_id)
        sess.check_timers_sync()
        return sess.snapshot()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/reveal")
def reveal_competition_maze(comp_id: str) -> dict:
    try:
        return competition_registry.get(comp_id).reveal_maze()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidTransitionError, CompetitionLockError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/start-calibration")
async def start_calibration(comp_id: str) -> dict:
    try:
        return await competition_registry.get(comp_id).start_calibration(run_firmware=True)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidTransitionError, CompetitionLockError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/end-calibration")
async def end_calibration(comp_id: str) -> dict:
    try:
        return await competition_registry.get(comp_id).end_calibration_async(timed_out=False)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidTransitionError, CompetitionLockError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/start-attempt")
async def start_attempt(comp_id: str) -> dict:
    try:
        return await competition_registry.get(comp_id).start_attempt_async()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidTransitionError, CompetitionLockError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/stop-attempt")
async def stop_attempt(comp_id: str) -> dict:
    try:
        return await competition_registry.get(comp_id).stop_attempt_async()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/reset-robot")
def reset_robot(comp_id: str) -> dict:
    try:
        return competition_registry.get(comp_id).reset_robot_for_attempt()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/touch-penalty")
def add_touch_penalty(comp_id: str) -> dict:
    try:
        return competition_registry.get(comp_id).add_touch_penalty()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/finish")
def finish_competition(comp_id: str) -> dict:
    try:
        return competition_registry.get(comp_id).finish_competition_early()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/cancel")
async def cancel_competition(comp_id: str) -> dict:
    try:
        return await competition_registry.get(comp_id).cancel_competition()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@comp_router.post("/sessions/{comp_id}/speed")
def set_competition_speed(comp_id: str, body: SpeedBody) -> dict:
    try:
        sess = competition_registry.get(comp_id)
        sess.speed = max(1, min(100, body.speed))
        if sess.calibration_sim is not None:
            sess.calibration_sim.set_speed(sess.speed)
        if sess.attempt_sim is not None:
            sess.attempt_sim.set_speed(sess.speed)
        return {"speed": sess.speed}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
