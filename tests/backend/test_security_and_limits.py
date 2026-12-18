from __future__ import annotations

import asyncio
import io
import zipfile

import pytest

from app.compiler.firmware_compiler import firmware_manager
from app.maze.maze_model import create_empty_maze
from app.simulation.runner import SimulationSession


def test_zip_security_validation():
    # Path traversal inside ZIP must be rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.cpp", "int main() { return 0; }")
    with pytest.raises(ValueError, match="Unsafe path|traversal"):
        firmware_manager.create_from_zip("evil", buf.getvalue())

    # Invalid GitHub URL rejected
    with pytest.raises(ValueError, match="Invalid GitHub"):
        firmware_manager.create_from_github("http://evil.example.com/repo")

    # Non-zip bytes rejected
    with pytest.raises(ValueError, match="Invalid ZIP"):
        firmware_manager.create_from_zip("bad", b"not a zip file")


def test_compile_error_and_infinite_loop_protection():
    # Create standalone C++ project with syntax error -> must fail gracefully
    bad_proj = firmware_manager.create_from_uploaded_files(
        "Syntax Error Test",
        [("main.cpp", b"int main() { THIS_IS_NOT_VALID_CPP }")],
    )
    bad_res = firmware_manager.compile_project(bad_proj.id, maze_size=8)
    assert bad_res.success is False
    assert len(bad_res.errors) > 0

    # Create standalone C++ project with infinite turn loop -> must be cut off cleanly
    loop_proj = firmware_manager.create_from_uploaded_files(
        "Infinite Loop Test",
        [(
            "main.cpp",
            b'#include <iostream>\n#include <string>\nint main(){\nstd::string s;\nwhile(true){\nstd::cout << "turnLeft\\n" << std::flush;\nif(!std::getline(std::cin, s)) break;\n}\nreturn 0;\n}\n',
        )],
    )
    comp = firmware_manager.compile_project(loop_proj.id, maze_size=8)
    assert comp.success is True, comp.stderr

    m8 = create_empty_maze(8, 8, enclosed=True)

    async def run_loop():
        s = SimulationSession("inf-loop", m8, loop_proj.id, 8, exploration_rounds=1, speed=100)
        return await s.run()

    res = asyncio.run(run_loop())
    assert res["status"] == "TERMINATED"
    assert res["state"]["stats"]["solved"] is False
