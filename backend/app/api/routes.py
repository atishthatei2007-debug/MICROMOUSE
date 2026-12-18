from __future__ import annotations

from typing import List, Optional
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.compiler.firmware_compiler import firmware_manager
from app.image_processing.maze_detector import (
    detect_maze_from_image,
    load_image_bytes,
    store_image_bytes,
)
from app.image_processing.pdf_processor import (
    render_pdf_page_to_png,
    save_pdf_and_render_previews,
)
from app.maze.default_mazes import get_builtin_mazes
from app.maze.maze_model import create_empty_maze, enforce_boundary_and_consistency, validate_maze
from app.models.schemas import (
    CompileRequest,
    CompileResult,
    FirmwareProject,
    ImageDetectionConfig,
    MazeData,
    MazeValidationResult,
    SimulationStartRequest,
)
from app.parser.maze_parser import export_map_text, export_num_text, parse_maze_text_auto
from app.simulation.runner import SimulationSession

router = APIRouter(prefix="/api")


class ValidateMazeBody(BaseModel):
    maze: MazeData
    firmware_maze_size: Optional[int] = None


class UpdateFirmwareFileBody(BaseModel):
    path: str
    content: str


class GitHubImportBody(BaseModel):
    repo_url: str
    name: Optional[str] = None


class PdfExtractBody(BaseModel):
    pdf_token: str
    page_index: int
    width: Optional[int] = None
    height: Optional[int] = None
    rotation_deg: float = 0.0
    threshold_bias: float = 0.0
    auto_deskew: bool = True


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "Micromouse Lab API"}


# ---------------- MAZE ENDPOINTS ----------------

@router.get("/mazes/presets", response_model=List[MazeData])
def list_preset_mazes() -> List[MazeData]:
    return get_builtin_mazes()


@router.post("/mazes/empty", response_model=MazeData)
def create_blank_maze(width: int = 8, height: int = 8, name: str = "Custom Maze") -> MazeData:
    if not (2 <= width <= 32 and 2 <= height <= 32):
        raise HTTPException(status_code=400, detail="Maze dimensions must be between 2x2 and 32x32.")
    return create_empty_maze(width, height, name=name)


@router.post("/mazes/validate", response_model=MazeValidationResult)
def validate_maze_endpoint(body: ValidateMazeBody) -> MazeValidationResult:
    return validate_maze(body.maze, firmware_maze_size=body.firmware_maze_size)


@router.post("/mazes/normalize", response_model=MazeData)
def normalize_maze_endpoint(maze: MazeData) -> MazeData:
    return enforce_boundary_and_consistency(maze)


@router.post("/mazes/upload-native")
async def upload_native_maze(file: UploadFile = File(...)) -> dict:
    filename = file.filename or "maze.map"
    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Native maze file must be UTF-8 text (.map, .num, .txt, .svg).") from exc

    try:
        maze = parse_maze_text_auto(text, filename=filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    validation = validate_maze(maze)
    return {"maze": maze, "validation": validation}


@router.post("/mazes/export")
def export_maze_endpoint(maze: MazeData, fmt: str = "map") -> dict:
    fmt_l = fmt.lower()
    if fmt_l == "map":
        content = export_map_text(maze)
        ext = "map"
    elif fmt_l == "num":
        content = export_num_text(maze)
        ext = "num"
    else:
        raise HTTPException(status_code=400, detail="Export format must be 'map' or 'num'.")
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in (maze.name or "maze"))
    return {"filename": f"{safe_name}.{ext}", "format": ext, "content": content}


@router.post("/mazes/upload-pdf")
async def upload_pdf_endpoint(file: UploadFile = File(...)) -> dict:
    raw = await file.read()
    if not raw.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF document.")
    try:
        return save_pdf_and_render_previews(raw, filename=file.filename or "maze.pdf")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to read PDF: {exc}") from exc


@router.post("/mazes/extract-pdf-page")
def extract_pdf_page_endpoint(body: PdfExtractBody) -> dict:
    try:
        png_bytes = render_pdf_page_to_png(body.pdf_token, body.page_index, dpi=260)
        image_token = store_image_bytes(png_bytes)
        cfg = ImageDetectionConfig(
            image_token=image_token,
            width=body.width,
            height=body.height,
            rotation_deg=body.rotation_deg,
            threshold_bias=body.threshold_bias,
            auto_deskew=body.auto_deskew,
        )
        res = detect_maze_from_image(png_bytes, config=cfg, name=f"PDF Page {body.page_index + 1}")
        res["image_token"] = image_token
        res["validation"] = validate_maze(res["maze"]).model_dump()
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/mazes/upload-image")
async def upload_image_endpoint(
    file: UploadFile = File(...),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
    rotation_deg: float = Form(0.0),
    threshold_bias: float = Form(0.0),
    auto_deskew: bool = Form(True),
) -> dict:
    raw = await file.read()
    image_token = store_image_bytes(raw)
    cfg = ImageDetectionConfig(
        image_token=image_token,
        width=width,
        height=height,
        rotation_deg=rotation_deg,
        threshold_bias=threshold_bias,
        auto_deskew=auto_deskew,
    )
    try:
        res = detect_maze_from_image(raw, config=cfg, name=file.filename or "Detected Maze")
        res["image_token"] = image_token
        res["validation"] = validate_maze(res["maze"]).model_dump()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/mazes/reprocess-image")
def reprocess_image_endpoint(cfg: ImageDetectionConfig) -> dict:
    try:
        raw = load_image_bytes(cfg.image_token)
        res = detect_maze_from_image(raw, config=cfg, name="Calibrated Maze")
        res["image_token"] = cfg.image_token
        res["validation"] = validate_maze(res["maze"]).model_dump()
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------- FIRMWARE ENDPOINTS ----------------

@router.get("/firmware/projects", response_model=List[FirmwareProject])
def list_firmware_projects() -> List[FirmwareProject]:
    return firmware_manager.list_projects()


@router.get("/firmware/projects/{project_id}", response_model=FirmwareProject)
def get_firmware_project(project_id: str) -> FirmwareProject:
    try:
        return firmware_manager.get_project(project_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/firmware/projects/usi-27-default/reset", response_model=FirmwareProject)
def reset_default_firmware() -> FirmwareProject:
    return firmware_manager.reset_default_project()


@router.put("/firmware/projects/{project_id}/file", response_model=FirmwareProject)
def update_firmware_file(project_id: str, body: UpdateFirmwareFileBody) -> FirmwareProject:
    try:
        return firmware_manager.update_file(project_id, body.path, body.content)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/firmware/upload-files", response_model=FirmwareProject)
async def upload_firmware_files(
    name: str = Form("Custom Firmware"),
    files: List[UploadFile] = File(...),
) -> FirmwareProject:
    loaded = []
    for f in files:
        loaded.append((f.filename or "source.cpp", await f.read()))
    try:
        return firmware_manager.create_from_uploaded_files(name=name, files=loaded)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/firmware/upload-zip", response_model=FirmwareProject)
async def upload_firmware_zip(
    name: str = Form("ZIP Firmware"),
    file: UploadFile = File(...),
) -> FirmwareProject:
    raw = await file.read()
    try:
        return firmware_manager.create_from_zip(name=name, zip_bytes=raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/firmware/import-github", response_model=FirmwareProject)
def import_firmware_github(body: GitHubImportBody) -> FirmwareProject:
    try:
        return firmware_manager.create_from_github(repo_url=body.repo_url, name=body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/firmware/compile", response_model=CompileResult)
def compile_firmware(body: CompileRequest) -> CompileResult:
    try:
        return firmware_manager.compile_project(body.project_id, maze_size=body.maze_size)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/simulation/run-batch")
async def run_simulation_batch(req: SimulationStartRequest) -> dict:
    """Headless synchronous/batch simulation endpoint useful for API automation and tests."""
    events = []

    async def collect(payload: dict) -> None:
        events.append(payload)

    session = SimulationSession(
        session_id="batch",
        maze=req.maze,
        project_id=req.project_id,
        maze_size_profile=req.maze_size_profile,
        exploration_rounds=req.exploration_rounds,
        speed=100,
        step_mode=False,
        emit=collect,
    )
    res = await session.run()
    logs = [e["line"] for e in events if e.get("type") == "log"]
    return {
        "status": res["status"],
        "error": res.get("error"),
        "state": session.engine.snapshot(),
        "move_history": session.engine.move_history,
        "decision_trace": session.engine.decision_trace,
        "logs": logs,
    }
