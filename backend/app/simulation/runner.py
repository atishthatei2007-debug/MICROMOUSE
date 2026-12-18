from __future__ import annotations

import asyncio
import ctypes
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.compiler.firmware_compiler import firmware_manager
from app.maze.maze_model import validate_maze
from app.models.schemas import MazeData
from app.simulation.mms_engine import MMSSimulatorEngine

MAX_STDOUT_BYTES = 8 * 1024 * 1024   # 8 MB cap
MAX_STDERR_BYTES = 2 * 1024 * 1024   # 2 MB cap
MAX_RUN_WALL_SECONDS = 120.0         # 120s total execution wall limit
MAX_MEMORY_BYTES = 256 * 1024 * 1024 # 256 MB memory limit


class _Win32JobGuard:
    """Best-effort Win32 Job Object applying process memory limit & kill-on-close."""

    def __init__(self, pid: int, memory_bytes: int = MAX_MEMORY_BYTES) -> None:
        self.handle = None
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [("ReadOperationCount", ctypes.c_uint64), ("WriteOperationCount", ctypes.c_uint64),
                            ("OtherOperationCount", ctypes.c_uint64), ("ReadTransferCount", ctypes.c_uint64),
                            ("WriteTransferCount", ctypes.c_uint64), ("OtherTransferCount", ctypes.c_uint64)]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", ctypes.c_uint32),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", ctypes.c_uint32),
                    ("SchedulingClass", ctypes.c_uint32),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
            JobObjectExtendedLimitInformation = 9

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            info.ProcessMemoryLimit = memory_bytes

            kernel32.SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            proc_handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
            if proc_handle:
                kernel32.AssignProcessToJobObject(job, proc_handle)
                kernel32.CloseHandle(proc_handle)
            self.handle = job
        except Exception:
            self.close()

    def terminate(self) -> None:
        if os.name == "nt" and self.handle:
            try:
                ctypes.windll.kernel32.TerminateJobObject(self.handle, 1)
            except Exception:
                pass

    def close(self) -> None:
        if os.name == "nt" and self.handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


def _posix_resource_limits() -> None:
    if os.name != "posix":
        return
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY_BYTES, MAX_MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))


class SimulationSession:
    """
    Runs a compiled firmware executable in an isolated subprocess, streaming
    MMS stdout commands into MMSSimulatorEngine with pause/resume/single-step/speed
    and timeout/resource/output safety limits.
    """

    def __init__(
        self,
        session_id: str,
        maze: MazeData,
        project_id: str,
        maze_size_profile: int,
        exploration_rounds: int = 2,
        speed: int = 50,
        step_mode: bool = False,
        emit: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
        strict_usi_parity: bool = False,
        extra_cli_args: Optional[List[str]] = None,
        freeze_known_walls: bool = False,
        initial_known_walls: Optional[List[List[Dict[str, Optional[bool]]]]] = None,
        started_mode: str = "EXPLORE",
    ) -> None:
        self.session_id = session_id
        self.maze = maze
        self.project_id = project_id
        self.maze_size_profile = maze_size_profile
        self.exploration_rounds = exploration_rounds
        self.speed = max(1, min(100, speed))
        self.step_mode = step_mode
        self.emit = emit
        self.strict_usi_parity = strict_usi_parity
        self.extra_cli_args = list(extra_cli_args) if extra_cli_args else []
        self.started_mode = started_mode

        self.engine = MMSSimulatorEngine(maze, freeze_known_walls=freeze_known_walls)
        if initial_known_walls is not None:
            for cx in range(maze.width):
                for cy in range(maze.height):
                    self.engine.known_walls[cx][cy] = dict(initial_known_walls[cx][cy])
        self.process: Optional[asyncio.subprocess.Process] = None
        self._job_guard: Optional[_Win32JobGuard] = None
        self.paused = step_mode
        self.stopped = False
        self._step_allowance = 0
        self._control_event = asyncio.Event()
        if not step_mode:
            self._control_event.set()
        self._task: Optional[asyncio.Task] = None
        self.mode_label = started_mode if started_mode != "EXPLORE" else "IDLE"

    def set_speed(self, speed: int) -> None:
        self.speed = max(1, min(100, speed))

    def pause(self) -> None:
        self.paused = True
        self.step_mode = False
        self._control_event.clear()
        self.engine.status = "PAUSED"

    def resume(self) -> None:
        self.paused = False
        self.step_mode = False
        self._control_event.set()
        self.engine.status = "RUNNING"

    def step_forward(self) -> None:
        self.paused = True
        self.step_mode = True
        self._step_allowance += 1
        self._control_event.set()

    def trigger_reset_signal(self) -> None:
        self.engine.was_reset_flag = True

    async def stop(self) -> None:
        self.stopped = True
        self._control_event.set()
        if self._job_guard:
            self._job_guard.terminate()
        if self.process and self.process.returncode is None:
            try:
                self.process.kill()
                await asyncio.wait_for(self.process.wait(), timeout=2.0)
            except Exception:
                pass
        if self._job_guard:
            self._job_guard.close()
            self._job_guard = None
        if self._task and not self._task.done():
            self._task.cancel()
        if self.engine.status in ("RUNNING", "PAUSED"):
            self.engine.status = "STOPPED"

    async def _send(self, payload: Dict[str, Any]) -> None:
        if self.emit:
            await self.emit(payload)

    def _step_delay_seconds(self) -> float:
        if self.speed >= 98:
            return 0.004
        norm = (self.speed - 1) / 99.0
        return max(0.006, 0.55 * ((1.0 - norm) ** 2.2))

    async def run(self) -> Dict[str, Any]:
        val = validate_maze(self.maze, firmware_maze_size=self.maze_size_profile)
        if not val.valid:
            msg = "; ".join(val.errors)
            self.engine.status = "FAILED"
            await self._send({"type": "error", "message": msg, "state": self.engine.snapshot()})
            return {"status": "FAILED", "error": msg}

        if not val.firmware_compatible:
            msg = val.firmware_compatibility_error or "Maze dimensions incompatible with firmware profile."
            self.engine.status = "FAILED"
            await self._send({"type": "error", "message": msg, "state": self.engine.snapshot()})
            return {"status": "FAILED", "error": msg}

        exe_path = firmware_manager.get_executable(self.project_id, self.maze_size_profile)
        if exe_path is None or not Path(exe_path).exists():
            compile_res = firmware_manager.compile_project(self.project_id, self.maze_size_profile)
            await self._send({
                "type": "build_log",
                "success": compile_res.success,
                "stdout": compile_res.stdout,
                "stderr": compile_res.stderr,
                "errors": compile_res.errors,
            })
            if not compile_res.success or not compile_res.executable_path:
                self.engine.status = "FAILED"
                err = "; ".join(compile_res.errors) or "Firmware compilation failed."
                await self._send({"type": "error", "message": err, "state": self.engine.snapshot()})
                return {"status": "FAILED", "error": err}
            exe_path = Path(compile_res.executable_path)

        args = [
            "--start-x", str(self.maze.start.x),
            "--start-y", str(self.maze.start.y),
            "--start-dir", self.maze.start.orientation,
            "--rounds", str(self.exploration_rounds),
        ]
        if self.strict_usi_parity:
            args.append("--strict-usi-parity")
        if self.maze.goals:
            goal_str = ";".join(f"{g.x},{g.y}" for g in self.maze.goals)
            args.extend(["--goals", goal_str])
        if self.extra_cli_args:
            args.extend(self.extra_cli_args)

        t_start = time.perf_counter()
        self.engine.status = "PAUSED" if self.paused else "RUNNING"
        await self._send({"type": "started", "state": self.engine.snapshot(), "mode": self.started_mode})

        exec_kwargs: Dict[str, Any] = {
            "stdin": asyncio.subprocess.PIPE,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "cwd": str(exe_path.parent),
        }
        if os.name == "posix":
            exec_kwargs["preexec_fn"] = _posix_resource_limits

        self.process = await asyncio.create_subprocess_exec(
            str(exe_path),
            *args,
            **exec_kwargs,
        )
        if os.name == "nt" and self.process.pid:
            self._job_guard = _Win32JobGuard(self.process.pid, MAX_MEMORY_BYTES)

        stderr_bytes = 0

        async def pump_stderr() -> None:
            nonlocal stderr_bytes
            assert self.process and self.process.stderr
            while True:
                line_b = await self.process.stderr.readline()
                if not line_b:
                    break
                stderr_bytes += len(line_b)
                if stderr_bytes > MAX_STDERR_BYTES:
                    await self._send({"type": "log", "stream": "sim", "line": "[SIM] stderr byte cap reached; suppressing further log lines."})
                    break
                line = line_b.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                if line.startswith("[TRACE]"):
                    self.engine._last_firmware_trace = line
                if "FIND_CENTRE" in line:
                    self.mode_label = "FINAL_RUN" if "Final" in line else "EXPLORE_CENTRE"
                elif "FIND_START" in line:
                    self.mode_label = "RETURN_START"
                elif "Found Goal" in line:
                    self.mode_label = "GOAL_REACHED"
                await self._send({"type": "log", "stream": "stderr", "line": line, "mode": self.mode_label})

        stderr_task = asyncio.create_task(pump_stderr())
        max_motion_steps = max(2000, self.maze.width * self.maze.height * 24)
        max_total_commands = max(50000, self.maze.width * self.maze.height * 2500)
        motion_count = 0
        cmd_count = 0
        stdout_bytes = 0

        try:
            assert self.process.stdout and self.process.stdin
            while not self.stopped:
                if (time.perf_counter() - t_start) > MAX_RUN_WALL_SECONDS and not self.paused:
                    await self._send({"type": "log", "stream": "sim", "line": f"[SIM] Wall-clock execution limit ({MAX_RUN_WALL_SECONDS}s) exceeded."})
                    self.engine.status = "TIMEOUT"
                    break

                try:
                    line_b = await asyncio.wait_for(self.process.stdout.readline(), timeout=20.0)
                except asyncio.TimeoutError:
                    await self._send({"type": "log", "stream": "sim", "line": "[SIM] Firmware execution timed out waiting for output."})
                    self.engine.status = "TIMEOUT"
                    break

                if not line_b:
                    break

                stdout_bytes += len(line_b)
                if stdout_bytes > MAX_STDOUT_BYTES:
                    await self._send({"type": "log", "stream": "sim", "line": "[SIM] Safety cutoff: exceeded maximum stdout output bytes."})
                    self.engine.status = "TERMINATED"
                    break

                cmd_line = line_b.decode("utf-8", errors="replace").rstrip("\r\n")
                cmd_count += 1
                if cmd_count > max_total_commands:
                    await self._send({"type": "log", "stream": "sim", "line": f"[SIM] Safety cutoff: exceeded {max_total_commands} protocol commands (infinite loop protection)."})
                    self.engine.status = "TERMINATED"
                    break

                is_motion_cmd = cmd_line.split()[0] in {
                    "moveForward",
                    "moveForwardHalf",
                    "turnLeft",
                    "turnLeft90",
                    "turnRight",
                    "turnRight90",
                    "turnLeft45",
                    "turnRight45",
                    "ackReset",
                }
                if is_motion_cmd:
                    motion_count += 1
                    if motion_count > max_motion_steps:
                        await self._send({"type": "log", "stream": "sim", "line": f"[SIM] Safety cutoff: exceeded {max_motion_steps} motion steps (infinite loop protection)."})
                        self.engine.status = "TERMINATED"
                        break
                    while not self.stopped:
                        if not self.paused:
                            break
                        if self._step_allowance > 0:
                            self._step_allowance -= 1
                            break
                        self.engine.status = "PAUSED"
                        await self._send({"type": "status", "status": "PAUSED", "state": self.engine.snapshot()})
                        self._control_event.clear()
                        await self._control_event.wait()

                    if self.stopped:
                        break
                    self.engine.status = "PAUSED" if self.step_mode else "RUNNING"
                    if self.engine._last_firmware_trace is None:
                        await asyncio.sleep(0.008)
                    else:
                        await asyncio.sleep(0)

                reply, is_motion, event = self.engine.dispatch(cmd_line)
                self.engine.execution_time_ms = int((time.perf_counter() - t_start) * 1000)

                if reply == "invalid":
                    await self._send({"type": "log", "stream": "sim", "line": f"[SIM] Invalid protocol command: {cmd_line}"})
                elif reply is not None:
                    self.process.stdin.write((reply + "\n").encode("utf-8"))
                    await self.process.stdin.drain()

                if is_motion:
                    await self._send({
                        "type": "step",
                        "event": event,
                        "mode": self.mode_label,
                        "state": self.engine.snapshot(),
                    })
                    if not self.step_mode and not self.paused:
                        await asyncio.sleep(self._step_delay_seconds())

            if self.process.returncode is None:
                if self.stopped or self.engine.status in ("TIMEOUT", "TERMINATED"):
                    self.process.kill()
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    self.process.kill()
                    await self.process.wait()

            await asyncio.wait_for(stderr_task, timeout=2.0)
        except asyncio.CancelledError:
            self.engine.status = "STOPPED"
            if self.process and self.process.returncode is None:
                self.process.kill()
            raise
        finally:
            if not stderr_task.done():
                stderr_task.cancel()
            if self._job_guard:
                self._job_guard.close()
                self._job_guard = None

        self.engine.execution_time_ms = int((time.perf_counter() - t_start) * 1000)
        if self.engine.status in ("RUNNING", "PAUSED"):
            rc = self.process.returncode if self.process else -1
            if self.engine.crashed:
                self.engine.status = "CRASHED"
            elif rc == 0 and self.engine.solved:
                self.engine.status = "COMPLETED"
            elif not self.engine.solved:
                self.engine.status = "INCOMPLETE" if rc == 0 else "FAILED"
            else:
                self.engine.status = "COMPLETED"

        final_snapshot = self.engine.snapshot()
        await self._send({
            "type": "finished",
            "status": self.engine.status,
            "mode": self.mode_label,
            "return_code": self.process.returncode if self.process else -1,
            "state": final_snapshot,
            "decision_trace": self.engine.decision_trace,
        })
        return {"status": self.engine.status, "state": final_snapshot, "decision_trace": self.engine.decision_trace}
