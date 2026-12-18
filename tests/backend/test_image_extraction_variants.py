from __future__ import annotations

import cv2
import numpy as np

from app.image_processing.maze_detector import detect_maze_from_image
from app.maze.default_mazes import get_builtin_mazes
from app.models.schemas import ImageDetectionConfig, MazeData


def _render_maze(maze: MazeData, cell_px: int = 48, pad: int = 24, thickness: int = 3) -> np.ndarray:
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
                cv2.line(img, (x0, y0), (x1, y0), (0, 0, 0), thickness)
            if c.s:
                cv2.line(img, (x0, y1), (x1, y1), (0, 0, 0), thickness)
            if c.w:
                cv2.line(img, (x0, y0), (x0, y1), (0, 0, 0), thickness)
            if c.e:
                cv2.line(img, (x1, y0), (x1, y1), (0, 0, 0), thickness)
    return img


def _wall_accuracy(detected: MazeData, truth: MazeData) -> float:
    matches = 0
    total = 0
    for x in range(truth.width):
        for y in range(truth.height):
            for d in ("n", "e", "s", "w"):
                total += 1
                if getattr(detected.walls[x][y], d) == getattr(truth.walls[x][y], d):
                    matches += 1
    return matches / max(1, total)


def test_image_variants_always_require_confirmation():
    m8 = next(m for m in get_builtin_mazes() if m.id == "preset-8x8-classic")

    # 1. Clean digital, thick walls, thin walls
    for thickness in (1, 3, 6):
        img = _render_maze(m8, cell_px=48, pad=24, thickness=thickness)
        ok, buf = cv2.imencode(".png", img)
        assert ok
        det = detect_maze_from_image(buf.tobytes(), ImageDetectionConfig(image_token="t", width=8, height=8))
        assert det["requires_confirmation"] is True
        assert _wall_accuracy(det["maze"], m8) >= 0.94

    # 2. Rotated image (+4.5 degrees) -> auto-deskew
    base = _render_maze(m8, cell_px=48, pad=40, thickness=3)
    h, w = base.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), 4.5, 1.0)
    rotated = cv2.warpAffine(base, mat, (w, h), borderValue=(255, 255, 255))
    ok, rot_buf = cv2.imencode(".png", rotated)
    assert ok
    det_rot = detect_maze_from_image(rot_buf.tobytes(), ImageDetectionConfig(image_token="rot", width=8, height=8))
    assert det_rot["requires_confirmation"] is True
    assert abs(det_rot["applied_deskew_deg"]) > 1.0
    assert _wall_accuracy(det_rot["maze"], m8) >= 0.90

    # 3. Uneven lighting + JPEG compression
    grad_img = _render_maze(m8, cell_px=44, pad=20, thickness=3).astype(np.float32)
    yy, xx = np.mgrid[0:grad_img.shape[0], 0:grad_img.shape[1]]
    illum = 0.55 + 0.45 * (xx / max(1, grad_img.shape[1]))
    lit = np.clip(grad_img * illum[:, :, None], 0, 255).astype(np.uint8)
    ok, jpg_buf = cv2.imencode(".jpg", lit, [cv2.IMWRITE_JPEG_QUALITY, 80])
    assert ok
    det_jpg = detect_maze_from_image(jpg_buf.tobytes(), ImageDetectionConfig(image_token="jpg", width=8, height=8))
    assert det_jpg["requires_confirmation"] is True
    assert _wall_accuracy(det_jpg["maze"], m8) >= 0.88

    # 4. Low resolution image
    small = cv2.resize(_render_maze(m8, cell_px=44, pad=12, thickness=3), (180, 180), interpolation=cv2.INTER_AREA)
    ok, low_buf = cv2.imencode(".png", small)
    assert ok
    det_low = detect_maze_from_image(low_buf.tobytes(), ImageDetectionConfig(image_token="low", width=8, height=8))
    assert det_low["requires_confirmation"] is True
    assert det_low["maze"].width == 8

    # 5. Hand-drawn style jittered/noisy lines -> always requires confirmation and exposes uncertain flag
    noisy = _render_maze(m8, cell_px=40, pad=16, thickness=2)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 35, noisy.shape)
    hand = np.clip(noisy.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    ok, hand_buf = cv2.imencode(".png", hand)
    assert ok
    det_hand = detect_maze_from_image(hand_buf.tobytes(), ImageDetectionConfig(image_token="hand", width=8, height=8))
    assert det_hand["requires_confirmation"] is True
    assert "uncertain" in det_hand
