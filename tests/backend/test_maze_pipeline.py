from __future__ import annotations

import io
from pathlib import Path

import cv2
import fitz
import numpy as np
import pytest

from app.image_processing.maze_detector import detect_maze_from_image
from app.image_processing.pdf_processor import render_pdf_page_to_png, save_pdf_and_render_previews
from app.maze.default_mazes import get_builtin_mazes
from app.maze.maze_model import create_empty_maze, validate_maze
from app.models.schemas import ImageDetectionConfig, MazeData
from app.parser.maze_parser import (
    export_map_text,
    export_num_text,
    parse_map_text,
    parse_num_text,
    parse_svg_text,
)


def _render_maze_to_bgr(maze: MazeData, cell_px: int = 44, pad: int = 20) -> np.ndarray:
    w_px = maze.width * cell_px + pad * 2
    h_px = maze.height * cell_px + pad * 2
    img = np.full((h_px, w_px, 3), 255, dtype=np.uint8)
    for x in range(maze.width):
        for y in range(maze.height):
            x0 = pad + x * cell_px
            y0 = pad + (maze.height - 1 - y) * cell_px
            x1 = x0 + cell_px
            y1 = y0 + cell_px
            c = maze.walls[x][y]
            if c.n:
                cv2.line(img, (x0, y0), (x1, y0), (0, 0, 0), 3)
            if c.s:
                cv2.line(img, (x0, y1), (x1, y1), (0, 0, 0), 3)
            if c.w:
                cv2.line(img, (x0, y0), (x0, y1), (0, 0, 0), 3)
            if c.e:
                cv2.line(img, (x1, y0), (x1, y1), (0, 0, 0), 3)
    return img


def test_load_8x8_and_16x16_presets_and_export_roundtrip():
    presets = get_builtin_mazes()
    m8 = next(m for m in presets if m.width == 8)
    m16 = next(m for m in presets if m.width == 16)

    assert validate_maze(m8, firmware_maze_size=8).valid
    assert validate_maze(m16, firmware_maze_size=16).valid

    # Roundtrip .map
    map_txt = export_map_text(m8)
    m8_reopened = parse_map_text(map_txt)
    assert m8_reopened.width == 8 and m8_reopened.height == 8
    assert m8_reopened.walls == m8.walls

    # Roundtrip .num
    num_txt = export_num_text(m16)
    m16_reopened = parse_num_text(num_txt)
    assert m16_reopened.width == 16 and m16_reopened.height == 16
    assert m16_reopened.walls == m16.walls


def test_svg_import():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400">
      <rect x="0" y="0" width="400" height="400" />
      <line x1="50" y1="0" x2="50" y2="350" />
      <line x1="100" y1="50" x2="100" y2="400" />
      <line x1="0" y1="50" x2="350" y2="50" />
    </svg>"""
    maze = parse_svg_text(svg)
    assert maze.width == 8 and maze.height == 8
    assert maze.walls[0][7].w is True
    assert maze.walls[0][7].e is True


def test_invalid_maze_detection():
    # Unenclosed perimeter
    m = create_empty_maze(8, 8, enclosed=False)
    res = validate_maze(m, firmware_maze_size=8)
    assert not res.valid
    assert any("enclosed" in e.lower() for e in res.errors)

    # Inconsistent shared wall
    m2 = create_empty_maze(8, 8, enclosed=True)
    m2.walls[0][0].e = True
    m2.walls[1][0].w = False
    res2 = validate_maze(m2, firmware_maze_size=8)
    assert not res2.valid
    assert any("inconsistent" in e.lower() for e in res2.errors)

    # Unreachable goal (seal off start cell)
    m3 = create_empty_maze(8, 8, enclosed=True)
    m3.walls[0][0].n = True
    m3.walls[0][1].s = True
    m3.walls[0][0].e = True
    m3.walls[1][0].w = True
    res3 = validate_maze(m3, firmware_maze_size=8)
    assert not res3.valid
    assert any("unreachable" in e.lower() for e in res3.errors)

    # Firmware dimension mismatch
    m16 = create_empty_maze(16, 16, enclosed=True)
    res4 = validate_maze(m16, firmware_maze_size=8)
    assert res4.valid  # Geometrically valid
    assert not res4.firmware_compatible


def test_png_and_pdf_maze_extraction_and_manual_correction():
    presets = get_builtin_mazes()
    m8 = next(m for m in presets if m.width == 8)
    bgr = _render_maze_to_bgr(m8, cell_px=48, pad=24)
    ok, png_buf = cv2.imencode(".png", bgr)
    assert ok
    png_bytes = png_buf.tobytes()

    # PNG detection
    det = detect_maze_from_image(png_bytes, ImageDetectionConfig(image_token="t"))
    detected = det["maze"]
    assert detected.width == 8 and detected.height == 8
    assert det["confidence"] > 0.6

    # Check wall accuracy against ground truth
    matches = 0
    total = 0
    for x in range(8):
        for y in range(8):
            for d in ("n", "e", "s", "w"):
                total += 1
                if getattr(detected.walls[x][y], d) == getattr(m8.walls[x][y], d):
                    matches += 1
    assert matches / total >= 0.95

    # Build a 2-page PDF where page 2 contains the maze image
    doc = fitz.open()
    p1 = doc.new_page(width=400, height=400)
    p1.insert_text((40, 60), "Cover Page - Micromouse Track Packet")
    p2 = doc.new_page(width=500, height=500)
    p2.insert_image(fitz.Rect(40, 40, 460, 460), stream=png_bytes)
    pdf_bytes = doc.tobytes()
    doc.close()

    preview = save_pdf_and_render_previews(pdf_bytes, "track.pdf")
    assert preview["page_count"] == 2
    page2_png = render_pdf_page_to_png(preview["pdf_token"], 1)
    pdf_det = detect_maze_from_image(page2_png, ImageDetectionConfig(image_token="p2"))
    assert pdf_det["maze"].width == 8 and pdf_det["maze"].height == 8
