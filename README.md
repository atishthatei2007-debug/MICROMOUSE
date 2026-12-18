# Micromouse Lab

Web-based Micromouse robotics simulation, maze extraction, and C++ firmware testing platform compatible with the **MMS** (`mackorone/mms`) protocol and **USI-27/microMouse** flood-fill firmware.

## Architecture

- **`robot/firmware/`**: Unmodified reference hardware firmware from `USI-27/microMouse`.
- **`robot/shared/`**: Hardware-independent shared navigation core (`Maze_Algorithm.cpp`, `Cell.cpp`, `Queue.cpp`, `Int_Vector.cpp`, `Profile.cpp`, `Headers/`), generalized cleanly via `#ifndef MAZE_SIZE` and bounds-checked neighbor access while preserving the original flood-fill exploration sequence.
- **`robot/simulation/`**: Simulation build target (`SimulationMain.cpp`, `SimulationHAL.cpp`, `SimulationSensors.cpp`, `SimulationMotion.cpp`, plus `Arduino.h` / `MPU6050_light.h` shims) bridging the firmware to the MMS stdin/stdout protocol.
- **`backend/`**: Python FastAPI service with:
  - Native `.map`, `.num`, `.txt`, `.svg` maze parser & exporter (`app/parser/maze_parser.py`)
  - PyMuPDF multi-page PDF renderer (`app/image_processing/pdf_processor.py`)
  - OpenCV wall/grid detector with auto-deskew, crop, rotation, and threshold calibration (`app/image_processing/maze_detector.py`)
  - Isolated `g++` simulation target compiler supporting GitHub clone, ZIP, and multi-file `.cpp`/`.h`/`.ino` imports (`app/compiler/firmware_compiler.py`)
  - MMS-compatible simulator engine & subprocess runner over WebSockets (`app/simulation/mms_engine.py`, `app/simulation/runner.py`, `app/websocket/sim_ws.py`)
- **`frontend/`**: React + TypeScript + Vite + Tailwind CSS + Monaco Editor engineering dashboard (`src/dashboard/MicromouseDashboard.tsx`, `src/simulator/MazeCanvas.tsx`, `src/maze-editor/TrackUploadModal.tsx`, `src/code-editor/FirmwareEditorPanel.tsx`).

## Build & Run Instructions

### Prerequisites
- Python 3.12+ with `fastapi`, `uvicorn[standard]`, `websockets`, `python-multipart`, `pymupdf`, `opencv-python-headless`, `numpy`, `pillow`, `pytest`, `httpx`
- `g++` (C++17) on `PATH`
- `git` on `PATH` (for GitHub repository import)
- Node.js & npm (for the frontend)

### 1. Start the Backend API & WebSocket Server
```powershell
$env:PYTHONPATH = "backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the Frontend Dev Server
```powershell
cd frontend
npm.cmd install
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```
Open `http://127.0.0.1:5173` in your browser.

### 3. Run Tests
```powershell
$env:PYTHONPATH = "backend"
python -m pytest tests -v
```
