from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import time
import uuid
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.image_processing.pdf_processor import get_work_temp_dir
from app.models.schemas import CompileResult, FirmwareFileInfo, FirmwareProject

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_ROBOT_DIR = REPO_ROOT / "robot" / "shared"
SIM_ROBOT_DIR = REPO_ROOT / "robot" / "simulation"

PROJECTS_DIR = get_work_temp_dir() / "firmware_projects"
BUILDS_DIR = get_work_temp_dir() / "firmware_builds"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
BUILDS_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".cpp", ".c", ".cc", ".cxx", ".h", ".hpp", ".ino", ".md", ".txt"}
HARDWARE_REPLACED_FILES = {"IR_Sensors.cpp", "Motion_Planner.cpp"}
GITHUB_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*)?$")

MAX_SINGLE_FILE_BYTES = 512 * 1024  # 512 KB per source file
MAX_PROJECT_FILES = 64
MAX_ZIP_FILES = 128
MAX_ZIP_TOTAL_BYTES = 8 * 1024 * 1024  # 8 MB uncompressed limit
MAX_BUILD_OUTPUT_CHARS = 64 * 1024
BUILD_TTL_SECONDS = 3600


class FirmwareManager:
    def __init__(self) -> None:
        self.projects: Dict[str, FirmwareProject] = {}
        self.executables: Dict[str, Dict[int, Path]] = {}  # project_id -> {maze_size: exe_path}
        self._init_default_project()

    def _init_default_project(self) -> None:
        pid = "usi-27-default"
        proj_dir = PROJECTS_DIR / pid
        if proj_dir.exists():
            shutil.rmtree(proj_dir, ignore_errors=True)
        shutil.copytree(SHARED_ROBOT_DIR, proj_dir)

        # Also include a readonly reference copy of original .ino for inspection
        orig_ino = REPO_ROOT / "robot" / "firmware" / "Simple_Run_Micromouse_V1.ino"
        if orig_ino.exists():
            shutil.copy2(orig_ino, proj_dir / "Simple_Run_Micromouse_V1.ino")

        files = self._read_project_files(proj_dir)
        self.projects[pid] = FirmwareProject(
            id=pid,
            name="USI-27 MicroMouse (Default Flood-Fill)",
            source_type="default",
            repo_url="https://github.com/USI-27/microMouse",
            maze_size=8,
            supports_configurable_size=True,
            exploration_rounds=2,
            project_kind="usi_firmware",
            files=files,
        )

    def _read_project_files(self, proj_dir: Path) -> List[FirmwareFileInfo]:
        files: List[FirmwareFileInfo] = []
        for p in sorted(proj_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in ALLOWED_EXTENSIONS:
                rel = p.relative_to(proj_dir).as_posix()
                try:
                    content = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                readonly = rel == "Simple_Run_Micromouse_V1.ino"
                files.append(FirmwareFileInfo(path=rel, content=content, readonly=readonly))
        return files

    def _inspect_project(self, proj_dir: Path) -> Tuple[str, int, bool, int]:
        """Return (project_kind, maze_size, supports_configurable_size, exploration_rounds)."""
        profile_candidates = list(proj_dir.rglob("Profile.h"))
        profile_cpp_candidates = list(proj_dir.rglob("Profile.cpp"))
        has_maze_algo = any(p.name == "Maze_Algorithm.cpp" for p in proj_dir.rglob("*.cpp"))

        maze_size = 8
        supports_configurable = False
        rounds = 2

        if profile_candidates:
            txt = profile_candidates[0].read_text(encoding="utf-8", errors="replace")
            m = re.search(r"#define\s+MAZE_SIZE\s+(\d+)", txt)
            if m:
                maze_size = int(m.group(1))
            if re.search(r"#ifndef\s+MAZE_SIZE", txt):
                supports_configurable = True

        if profile_cpp_candidates:
            txt = profile_cpp_candidates[0].read_text(encoding="utf-8", errors="replace")
            m_r = re.search(r"Exploration_Rounds\s*=\s*(\d+)", txt)
            if m_r:
                rounds = int(m_r.group(1))

        if has_maze_algo:
            return "usi_firmware", maze_size, supports_configurable, rounds

        # Check if standalone MMS C++ code (has main())
        for cpp in proj_dir.rglob("*.cpp"):
            txt = cpp.read_text(encoding="utf-8", errors="replace")
            if re.search(r"\bint\s+main\s*\(", txt):
                return "mms_standalone", maze_size, True, rounds

        return "usi_firmware", maze_size, supports_configurable, rounds

    def list_projects(self) -> List[FirmwareProject]:
        return list(self.projects.values())

    def get_project(self, project_id: str) -> FirmwareProject:
        if project_id not in self.projects:
            raise KeyError(f"Firmware project '{project_id}' not found.")
        return self.projects[project_id]

    def reset_default_project(self) -> FirmwareProject:
        self._init_default_project()
        self.executables.pop("usi-27-default", None)
        return self.projects["usi-27-default"]

    def update_file(self, project_id: str, rel_path: str, content: str) -> FirmwareProject:
        proj = self.get_project(project_id)
        proj_dir = PROJECTS_DIR / project_id
        # Sanitize relative path
        clean_rel = Path(rel_path).as_posix().lstrip("/")
        if ".." in Path(clean_rel).parts:
            raise ValueError("Invalid relative file path.")
        target = (proj_dir / clean_rel).resolve()
        if not str(target).startswith(str(proj_dir.resolve())):
            raise ValueError("Path escapes project directory.")
        if target.suffix.lower() not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file extension: {target.suffix}")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

        kind, msize, configurable, rounds = self._inspect_project(proj_dir)
        proj.project_kind = kind
        proj.maze_size = msize
        proj.supports_configurable_size = configurable
        proj.exploration_rounds = rounds
        proj.files = self._read_project_files(proj_dir)
        proj.compiled = False
        proj.last_build_status = "modified"
        # Invalidate cached executables on edit
        self.executables.pop(project_id, None)
        return proj

    def create_from_uploaded_files(self, name: str, files: List[Tuple[str, bytes]]) -> FirmwareProject:
        if len(files) > MAX_PROJECT_FILES:
            raise ValueError(f"Too many uploaded files (max {MAX_PROJECT_FILES}).")
        pid = f"upload-{uuid.uuid4().hex[:8]}"
        proj_dir = PROJECTS_DIR / pid
        proj_dir.mkdir(parents=True, exist_ok=True)

        extracted = 0
        for fname, raw in files:
            safe_name = Path(fname).name
            if not safe_name or safe_name.startswith(".") or "/" in safe_name or "\\" in safe_name:
                continue
            ext = Path(safe_name).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                continue
            if len(raw) > MAX_SINGLE_FILE_BYTES:
                shutil.rmtree(proj_dir, ignore_errors=True)
                raise ValueError(f"Source file '{safe_name}' exceeds {MAX_SINGLE_FILE_BYTES // 1024} KB limit.")
            dest = proj_dir / ("Headers" if ext in {".h", ".hpp"} and safe_name != "API.h" else "") / safe_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            extracted += 1

        if extracted == 0:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise ValueError("No supported C++/Arduino source or header files (.cpp, .h, .ino) found.")

        kind, msize, configurable, rounds = self._inspect_project(proj_dir)
        proj = FirmwareProject(
            id=pid,
            name=name or f"Uploaded Firmware ({pid})",
            source_type="upload",
            maze_size=msize,
            supports_configurable_size=configurable,
            exploration_rounds=rounds,
            project_kind=kind,
            files=self._read_project_files(proj_dir),
        )
        self.projects[pid] = proj
        return proj

    def create_from_zip(self, name: str, zip_bytes: bytes) -> FirmwareProject:
        if len(zip_bytes) > MAX_ZIP_TOTAL_BYTES:
            raise ValueError(f"ZIP archive exceeds {MAX_ZIP_TOTAL_BYTES // (1024 * 1024)} MB size limit.")
        pid = f"zip-{uuid.uuid4().hex[:8]}"
        proj_dir = PROJECTS_DIR / pid
        proj_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                members = zf.infolist()
                if len(members) > MAX_ZIP_FILES:
                    raise ValueError(f"ZIP archive contains too many entries (max {MAX_ZIP_FILES}).")
                extracted = 0
                total_uncompressed = 0
                for info in members:
                    if info.is_dir():
                        continue
                    # Reject symlinks (POSIX external_attr S_IFLNK = 0120000)
                    if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                        raise ValueError("ZIP archive contains forbidden symbolic links.")
                    rel = Path(info.filename)
                    if rel.is_absolute() or ".." in rel.parts or ":" in info.filename:
                        raise ValueError(f"Unsafe path in ZIP archive: {info.filename}")
                    if rel.suffix.lower() not in ALLOWED_EXTENSIONS:
                        continue
                    if info.file_size > MAX_SINGLE_FILE_BYTES:
                        raise ValueError(f"File '{info.filename}' exceeds {MAX_SINGLE_FILE_BYTES // 1024} KB limit.")
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_ZIP_TOTAL_BYTES:
                        raise ValueError("ZIP uncompressed contents exceed safety limit.")
                    target = (proj_dir / rel).resolve()
                    if not str(target).startswith(str(proj_dir.resolve())):
                        raise ValueError(f"Path traversal detected in ZIP: {info.filename}")
                    if extracted >= MAX_PROJECT_FILES:
                        raise ValueError(f"Too many source files in ZIP (max {MAX_PROJECT_FILES}).")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src:
                        data = src.read(MAX_SINGLE_FILE_BYTES + 1)
                        if len(data) > MAX_SINGLE_FILE_BYTES:
                            raise ValueError(f"Decompressed file '{info.filename}' exceeds declared size limit.")
                        target.write_bytes(data)
                    extracted += 1
        except zipfile.BadZipFile as exc:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise ValueError("Invalid ZIP archive.") from exc
        except ValueError:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise

        if extracted == 0:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise ValueError("ZIP archive contained no supported C++/header/.ino files.")

        # Flatten if nested under a single MicroMouse Software or repo root folder
        self._normalize_project_root(proj_dir)
        kind, msize, configurable, rounds = self._inspect_project(proj_dir)
        proj = FirmwareProject(
            id=pid,
            name=name or f"ZIP Firmware ({pid})",
            source_type="zip",
            maze_size=msize,
            supports_configurable_size=configurable,
            exploration_rounds=rounds,
            project_kind=kind,
            files=self._read_project_files(proj_dir),
        )
        self.projects[pid] = proj
        return proj

    def create_from_github(self, repo_url: str, name: Optional[str] = None) -> FirmwareProject:
        m = GITHUB_URL_RE.match(repo_url.strip())
        if not m:
            raise ValueError("Invalid GitHub repository URL. Expected https://github.com/<owner>/<repo>.")
        owner, repo = m.group(1), m.group(2)
        clean_url = f"https://github.com/{owner}/{repo}.git"

        pid = f"gh-{repo[:16]}-{uuid.uuid4().hex[:6]}"
        clone_dir = get_work_temp_dir() / "clones" / pid
        proj_dir = PROJECTS_DIR / pid
        if clone_dir.exists():
            shutil.rmtree(clone_dir, ignore_errors=True)
        clone_dir.parent.mkdir(parents=True, exist_ok=True)

        try:
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", clean_url, str(clone_dir)],
                capture_output=True,
                text=True,
                timeout=45,
                shell=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or "git clone failed.")

            proj_dir.mkdir(parents=True, exist_ok=True)
            # Prefer "MicroMouse Software" subfolder if present (matches USI-27/microMouse)
            source_root = clone_dir
            mm_sw = clone_dir / "MicroMouse Software"
            if mm_sw.is_dir():
                source_root = mm_sw

            copied = 0
            for p in source_root.rglob("*"):
                if ".git" in p.parts:
                    continue
                if p.is_file() and p.suffix.lower() in ALLOWED_EXTENSIONS:
                    rel = p.relative_to(source_root)
                    dest = proj_dir / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dest)
                    copied += 1

            if copied == 0:
                shutil.rmtree(proj_dir, ignore_errors=True)
                raise ValueError("No C++, header, or .ino files found in the GitHub repository.")
        finally:
            shutil.rmtree(clone_dir, ignore_errors=True)

        self._normalize_project_root(proj_dir)
        kind, msize, configurable, rounds = self._inspect_project(proj_dir)
        proj = FirmwareProject(
            id=pid,
            name=name or f"{owner}/{repo}",
            source_type="github",
            repo_url=f"https://github.com/{owner}/{repo}",
            maze_size=msize,
            supports_configurable_size=configurable,
            exploration_rounds=rounds,
            project_kind=kind,
            files=self._read_project_files(proj_dir),
        )
        self.projects[pid] = proj
        return proj

    def _normalize_project_root(self, proj_dir: Path) -> None:
        # If there's a subdirectory containing Maze_Algorithm.cpp, hoist that directory to root
        algo_files = list(proj_dir.rglob("Maze_Algorithm.cpp"))
        if algo_files:
            algo_parent = algo_files[0].parent
            if algo_parent != proj_dir:
                tmp = proj_dir.parent / f"{proj_dir.name}_norm"
                shutil.move(str(algo_parent), str(tmp))
                shutil.rmtree(proj_dir, ignore_errors=True)
                shutil.move(str(tmp), str(proj_dir))
                return

        # Otherwise unwrap single top-level directory
        entries = list(proj_dir.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            sub = entries[0]
            for item in sub.iterdir():
                shutil.move(str(item), str(proj_dir / item.name))
            sub.rmdir()

    def cleanup_stale_builds(self, active_keep: Optional[set] = None) -> int:
        """Remove old temporary build directories not referenced by active executables."""
        keep = active_keep or {p.parent.resolve() for m in self.executables.values() for p in m.values()}
        removed = 0
        now = time.time()
        for entry in BUILDS_DIR.iterdir():
            if not entry.is_dir():
                continue
            if entry.resolve() in keep:
                continue
            try:
                if now - entry.stat().st_mtime > 5:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
            except OSError:
                pass
        return removed

    def compile_project(self, project_id: str, maze_size: Optional[int] = None) -> CompileResult:
        proj = self.get_project(project_id)
        proj_dir = PROJECTS_DIR / project_id
        target_size = maze_size if maze_size is not None else proj.maze_size

        # Enforce MAZE_SIZE compatibility if Profile.h hardcodes a fixed MAZE_SIZE without #ifndef
        if proj.project_kind == "usi_firmware" and not proj.supports_configurable_size and target_size != proj.maze_size:
            msg = (
                f"Firmware Profile.h hardcodes #define MAZE_SIZE {proj.maze_size} without #ifndef MAZE_SIZE. "
                f"Update Profile.h in the code editor or select {proj.maze_size}x{proj.maze_size}."
            )
            proj.compiled = False
            proj.last_build_status = "failed"
            proj.last_build_output = msg
            return CompileResult(
                success=False,
                project_id=project_id,
                maze_size=target_size,
                stderr=msg,
                errors=[msg],
            )

        # Unique per-compile isolated directory prevents concurrent build races
        build_dir = BUILDS_DIR / f"{project_id}_{target_size}_{uuid.uuid4().hex[:8]}"
        build_dir.mkdir(parents=True, exist_ok=True)

        exe_name = "micromouse_sim.exe" if os.name == "nt" else "micromouse_sim"
        exe_path = build_dir / exe_name

        # Copy project sources into isolated build directory
        src_copy = build_dir / "src"
        shutil.copytree(proj_dir, src_copy)

        cmd: List[str] = ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra"]

        if proj.project_kind == "usi_firmware":
            # Stage simulation HAL/Motion/Sensors/Main alongside user's shared navigation sources
            sim_copy = build_dir / "sim"
            shutil.copytree(SIM_ROBOT_DIR, sim_copy)

            # Collect user cpp files excluding hardware-specific IR_Sensors.cpp / Motion_Planner.cpp
            user_cpps = []
            for p in sorted(src_copy.rglob("*.cpp")):
                if p.name in HARDWARE_REPLACED_FILES:
                    continue
                user_cpps.append(str(p))

            # Include directory list: sim_copy first (so Simulation Arduino.h / MPU6050_light.h resolve),
            # then src_copy and src_copy/Headers, and fallback shared Headers if user omitted some
            include_dirs = [str(sim_copy), str(src_copy)]
            if (src_copy / "Headers").is_dir():
                include_dirs.append(str(src_copy / "Headers"))
            # Ensure SimulationHAL.cpp uses the compiled project's Profile.h by copying/pointing or using -include
            # Adjust SimulationHAL/Sensors/Motion include paths by placing project headers in a shared include root
            # Note: SimulationHAL.cpp includes "../shared/Headers/Profile.h"; let's patch or compile in structured staging!
            staged_root = build_dir / "staged"
            staged_shared = staged_root / "shared"
            staged_sim = staged_root / "simulation"
            shutil.copytree(SHARED_ROBOT_DIR, staged_shared)
            # Overwrite staged_shared with user's project files (keeping fallback Headers if missing)
            for item in src_copy.rglob("*"):
                if item.is_file():
                    rel = item.relative_to(src_copy)
                    dest = staged_shared / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)
            shutil.copytree(SIM_ROBOT_DIR, staged_sim)

            compile_cpps = []
            for p in sorted(staged_shared.rglob("*.cpp")):
                if p.name in HARDWARE_REPLACED_FILES:
                    continue
                compile_cpps.append(str(p))
            for p in sorted(staged_sim.glob("*.cpp")):
                compile_cpps.append(str(p))

            cmd.extend([
                "-DSIMULATION_MODE",
                f"-DMAZE_SIZE={int(target_size)}",
                f"-I{staged_sim}",
                f"-I{staged_shared}",
                f"-I{staged_shared / 'Headers'}",
                *compile_cpps,
                "-o",
                str(exe_path),
            ])
        else:
            # Standalone MMS C++ project
            compile_cpps = [str(p) for p in sorted(src_copy.rglob("*.cpp"))]
            if not compile_cpps:
                compile_cpps = [str(p) for p in sorted(src_copy.rglob("*.c"))]
            if not compile_cpps:
                msg = "No .cpp or .c source files found in standalone project."
                return CompileResult(success=False, project_id=project_id, maze_size=target_size, stderr=msg, errors=[msg])
            cmd.extend([
                f"-I{src_copy}",
                *compile_cpps,
                "-o",
                str(exe_path),
            ])

        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(build_dir),
                capture_output=True,
                text=True,
                timeout=35,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            msg = "Compilation timed out after 35 seconds."
            proj.compiled = False
            proj.last_build_status = "failed"
            proj.last_build_output = msg
            return CompileResult(
                success=False,
                project_id=project_id,
                maze_size=target_size,
                stderr=msg,
                errors=[msg],
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )

        dur_ms = int((time.perf_counter() - t0) * 1000)
        stderr_clean = proc.stderr.strip()[:MAX_BUILD_OUTPUT_CHARS]
        stdout_clean = proc.stdout.strip()[:MAX_BUILD_OUTPUT_CHARS]
        combined_output = "\n".join(part for part in [stdout_clean, stderr_clean] if part)

        if proc.returncode == 0 and exe_path.exists():
            self.executables.setdefault(project_id, {})[target_size] = exe_path
            self.cleanup_stale_builds()
            proj.compiled = True
            proj.last_build_status = "success"
            proj.last_build_output = combined_output or f"Compiled successfully for {target_size}x{target_size} in {dur_ms} ms."
            return CompileResult(
                success=True,
                project_id=project_id,
                maze_size=target_size,
                executable_path=str(exe_path),
                stdout=stdout_clean,
                stderr=stderr_clean,
                duration_ms=dur_ms,
            )

        shutil.rmtree(build_dir, ignore_errors=True)
        error_lines = [line for line in stderr_clean.splitlines() if "error:" in line.lower() or "fatal" in line.lower()]
        if not error_lines and stderr_clean:
            error_lines = stderr_clean.splitlines()[:10]
        proj.compiled = False
        proj.last_build_status = "failed"
        proj.last_build_output = combined_output or "Compilation failed."
        return CompileResult(
            success=False,
            project_id=project_id,
            maze_size=target_size,
            stdout=stdout_clean,
            stderr=stderr_clean,
            errors=error_lines,
            duration_ms=dur_ms,
        )

    def get_executable(self, project_id: str, maze_size: int) -> Optional[Path]:
        return self.executables.get(project_id, {}).get(maze_size)


firmware_manager = FirmwareManager()
