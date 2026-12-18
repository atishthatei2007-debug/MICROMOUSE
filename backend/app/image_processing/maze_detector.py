from __future__ import annotations

import base64
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.image_processing.pdf_processor import cleanup_old_temp_files, get_work_temp_dir
from app.maze.maze_model import enforce_boundary_and_consistency, get_center_positions
from app.models.schemas import CellWalls, ImageDetectionConfig, MazeData, StartConfig

IMG_DIR = get_work_temp_dir() / "images"
IMG_DIR.mkdir(parents=True, exist_ok=True)


def store_image_bytes(image_bytes: bytes) -> str:
    cleanup_old_temp_files(IMG_DIR)
    token = uuid.uuid4().hex
    (IMG_DIR / f"{token}.bin").write_bytes(image_bytes)
    return token


def load_image_bytes(image_token: str) -> bytes:
    safe_token = "".join(ch for ch in image_token if ch.isalnum())
    p = IMG_DIR / f"{safe_token}.bin"
    if not p.exists():
        raise FileNotFoundError("Image token not found or expired.")
    return p.read_bytes()


def _rotate_image(img: np.ndarray, angle_deg: float) -> np.ndarray:
    if abs(angle_deg) < 0.1:
        return img
    h, w = img.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])
    new_w = int((h * sin) + (w * cos))
    new_h = int((h * cos) + (w * sin))
    mat[0, 2] += (new_w / 2.0) - center[0]
    mat[1, 2] += (new_h / 2.0) - center[1]
    border_val = (255, 255, 255) if img.ndim == 3 else 255
    return cv2.warpAffine(img, mat, (new_w, new_h), borderValue=border_val)


def _binarize_walls(gray: np.ndarray) -> np.ndarray:
    """Return binary mask where maze walls are 255 and background is 0."""
    # Sample border pixels to determine whether background is light or dark
    border = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    median_bg = float(np.median(border))
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)

    if median_bg >= 127:
        # Dark walls on light background
        _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        adap = cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 8
        )
    else:
        # Light walls on dark background
        _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        adap = cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 25, -8
        )
    combined = cv2.bitwise_or(otsu, adap)
    return combined


def _auto_deskew_angle(binary: np.ndarray) -> float:
    edges = cv2.Canny(binary, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=80, minLineLength=min(binary.shape) // 6, maxLineGap=15)
    if lines is None:
        return 0.0
    angles: List[float] = []
    for line in lines[:, 0]:
        x1, y1, x2, y2 = line
        ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        # Normalize to nearest 90-degree axis (-45..45)
        mod = ((ang + 45.0) % 90.0) - 45.0
        if abs(mod) <= 15.0:
            angles.append(float(mod))
    if not angles:
        return 0.0
    med = float(np.median(angles))
    return med if abs(med) >= 0.4 else 0.0


def _find_maze_bbox(binary: np.ndarray) -> Tuple[int, int, int, int]:
    """Find tight bounding box (x, y, w, h) around the outer maze wall frame."""
    h, w = binary.shape
    # Close tiny gaps along outer frame
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    best_box = None
    best_area = 0.0
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        area = float(bw * bh)
        if area > best_area and bw > w * 0.2 and bh > h * 0.2:
            best_area = area
            best_box = (x, y, bw, bh)

    if best_box is not None:
        return best_box

    # Fallback: non-zero pixel bounds
    ys, xs = np.where(binary > 0)
    if len(xs) == 0:
        return (0, 0, w, h)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return (x0, y0, max(1, x1 - x0 + 1), max(1, y1 - y0 + 1))


def _score_grid_dimension(profile: np.ndarray, n: int) -> float:
    length = len(profile)
    if length < 32:
        return -1.0
    norm = profile.astype(np.float64)
    mx = float(norm.max())
    if mx <= 0:
        return -1.0
    norm /= mx

    step = (length - 1) / float(n)
    if step < 6.0:
        return -1.0

    line_vals = []
    mid_vals = []
    line_band = max(2, int(round(step * 0.08)))
    mid_band = max(2, int(round(step * 0.10)))
    for i in range(n + 1):
        idx = int(round(i * step))
        lo = max(0, idx - line_band)
        hi = min(length, idx + line_band + 1)
        line_vals.append(float(norm[lo:hi].max()))
    for i in range(n):
        mid = int(round((i + 0.5) * step))
        lo = max(0, mid - mid_band)
        hi = min(length, mid + mid_band + 1)
        mid_vals.append(float(norm[lo:hi].max()))

    # Strong gridlines, few wall peaks running through cell centers
    active_lines = sum(1 for v in line_vals if v > 0.12) / float(n + 1)
    mid_peaks = sum(1 for v in mid_vals if v > 0.18) / float(n)
    score = 0.6 * float(np.mean(line_vals)) + 0.5 * active_lines - 0.7 * mid_peaks - 0.25 * float(np.mean(mid_vals))
    if n in (8, 16):
        score += 0.05
    return score


def _infer_grid_dimension(profile: np.ndarray, candidates: Tuple[int, ...] = (8, 16, 6, 10, 12, 5, 4)) -> int:
    """Score candidate grid sizes by alignment of grid lines with projection peaks."""
    best_n = 8
    best_score = -999.0
    for n in candidates:
        s = _score_grid_dimension(profile, n)
        if s > best_score:
            best_score = s
            best_n = n
    return best_n


def detect_maze_from_image(
    image_bytes: bytes,
    config: Optional[ImageDetectionConfig] = None,
    name: str = "Detected Maze",
) -> Dict:
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("Unable to decode image file. Supported formats: PNG, JPG, JPEG.")

    cfg = config or ImageDetectionConfig(image_token="")

    # 1. Manual rotation if provided
    if abs(cfg.rotation_deg) >= 0.1:
        bgr = _rotate_image(bgr, cfg.rotation_deg)

    # 2. Manual crop if provided
    has_manual_crop = (
        cfg.crop_x is not None
        and cfg.crop_y is not None
        and cfg.crop_w is not None
        and cfg.crop_h is not None
        and cfg.crop_w > 0.05
        and cfg.crop_h > 0.05
    )
    if has_manual_crop:
        ih, iw = bgr.shape[:2]
        x0 = max(0, min(iw - 1, int(cfg.crop_x * iw)))
        y0 = max(0, min(ih - 1, int(cfg.crop_y * ih)))
        x1 = max(x0 + 10, min(iw, int((cfg.crop_x + cfg.crop_w) * iw)))
        y1 = max(y0 + 10, min(ih, int((cfg.crop_y + cfg.crop_h) * ih)))
        bgr = bgr[y0:y1, x0:x1]

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    binary = _binarize_walls(gray)

    # 3. Auto deskew if enabled and no manual rotation overridden
    applied_deskew = 0.0
    if cfg.auto_deskew and abs(cfg.rotation_deg) < 0.1:
        applied_deskew = _auto_deskew_angle(binary)
        if abs(applied_deskew) >= 0.4:
            # OpenCV getRotationMatrix2D rotates CCW for +angle, while arctan2(dy, dx)
            # is CW-positive in image coordinates (y downward), so rotating by +applied_deskew
            # aligns tilted lines back to horizontal/vertical.
            bgr = _rotate_image(bgr, applied_deskew)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            binary = _binarize_walls(gray)

    # 4. Crop tightly to outer maze frame (unless user already manually cropped closely)
    bx, by, bw, bh = _find_maze_bbox(binary)
    if not has_manual_crop:
        pad = 2
        x0 = max(0, bx - pad)
        y0 = max(0, by - pad)
        x1 = min(bgr.shape[1], bx + bw + pad)
        y1 = min(bgr.shape[0], by + bh + pad)
        roi_bgr = bgr[y0:y1, x0:x1].copy()
        roi_bin = binary[y0:y1, x0:x1].copy()
    else:
        roi_bgr = bgr.copy()
        roi_bin = binary.copy()

    rh, rw = roi_bin.shape
    if rw < 32 or rh < 32:
        raise ValueError("Detected maze region is too small for reliable grid extraction.")

    # 5. Infer or use requested grid dimensions
    # Note: vertical projection (axis=0) sums columns -> detects vertical grid lines (X)
    # horizontal projection (axis=1) sums rows -> detects horizontal grid lines (Y)
    if cfg.width is not None and cfg.height is not None:
        grid_w = max(2, min(32, cfg.width))
        grid_h = max(2, min(32, cfg.height))
    else:
        v_proj = roi_bin.sum(axis=0)
        h_proj = roi_bin.sum(axis=1)
        if cfg.width is None and cfg.height is None and abs(rw - rh) / max(rw, rh) < 0.12:
            # Square aspect ratio: jointly score square dimensions first
            best_sq = 8
            best_sq_score = -999.0
            for n in (8, 16, 6, 10, 12, 5, 4):
                joint = _score_grid_dimension(v_proj, n) + _score_grid_dimension(h_proj, n)
                if joint > best_sq_score:
                    best_sq_score = joint
                    best_sq = n
            grid_w = grid_h = best_sq
        else:
            grid_w = cfg.width if cfg.width else _infer_grid_dimension(v_proj)
            grid_h = cfg.height if cfg.height else _infer_grid_dimension(h_proj)

    cell_w = rw / float(grid_w)
    cell_h = rh / float(grid_h)
    band_x = max(2, int(round(cell_w * 0.14)))
    band_y = max(2, int(round(cell_h * 0.14)))
    wall_thresh = max(0.10, min(0.85, 0.34 + cfg.threshold_bias))

    walls: List[List[CellWalls]] = [[CellWalls() for _ in range(grid_h)] for _ in range(grid_w)]
    confidences: List[float] = []

    def sample_horizontal_edge(gx: int, line_idx_from_top: int) -> Tuple[bool, float]:
        cy = int(round(line_idx_from_top * (rh - 1) / float(grid_h)))
        y_lo = max(0, cy - band_y)
        y_hi = min(rh, cy + band_y + 1)
        x_start = int(round((gx + 0.22) * cell_w))
        x_end = int(round((gx + 0.78) * cell_w))
        if x_end <= x_start:
            x_end = min(rw, x_start + 1)
        patch = roi_bin[y_lo:y_hi, x_start:x_end]
        if patch.size == 0:
            return False, 0.5
        # Use max along the perpendicular band at each x position, then average along the edge
        # so thin 1-2px lines still register strongly inside the sampling band!
        col_hits = (patch.max(axis=0) > 127).astype(np.float64)
        ratio = float(col_hits.mean())
        present = ratio >= wall_thresh
        conf = abs(ratio - wall_thresh) / max(wall_thresh, 1.0 - wall_thresh)
        return present, min(1.0, max(0.0, conf))

    def sample_vertical_edge(line_idx_x: int, gy_from_top: int) -> Tuple[bool, float]:
        cx = int(round(line_idx_x * (rw - 1) / float(grid_w)))
        x_lo = max(0, cx - band_x)
        x_hi = min(rw, cx + band_x + 1)
        y_start = int(round((gy_from_top + 0.22) * cell_h))
        y_end = int(round((gy_from_top + 0.78) * cell_h))
        if y_end <= y_start:
            y_end = min(rh, y_start + 1)
        patch = roi_bin[y_start:y_end, x_lo:x_hi]
        if patch.size == 0:
            return False, 0.5
        row_hits = (patch.max(axis=1) > 127).astype(np.float64)
        ratio = float(row_hits.mean())
        present = ratio >= wall_thresh
        conf = abs(ratio - wall_thresh) / max(wall_thresh, 1.0 - wall_thresh)
        return present, min(1.0, max(0.0, conf))

    # Populate walls (remember image y=0 is top = MMS y=grid_h-1)
    for gx in range(grid_w):
        for gy_top in range(grid_h):
            cy = grid_h - 1 - gy_top
            n_wall, n_conf = sample_horizontal_edge(gx, gy_top)
            s_wall, s_conf = sample_horizontal_edge(gx, gy_top + 1)
            w_wall, w_conf = sample_vertical_edge(gx, gy_top)
            e_wall, e_conf = sample_vertical_edge(gx + 1, gy_top)
            walls[gx][cy] = CellWalls(n=n_wall, e=e_wall, s=s_wall, w=w_wall)
            confidences.extend([n_conf, s_conf, w_conf, e_conf])

    detected_maze = enforce_boundary_and_consistency(
        MazeData(
            id="detected-image",
            name=name,
            width=grid_w,
            height=grid_h,
            walls=walls,
            start=StartConfig(x=0, y=0, orientation="N"),
            goals=get_center_positions(grid_w, grid_h),
            source_format="image",
        )
    )

    # Render calibration overlay image
    overlay = roi_bgr.copy()
    for i in range(grid_w + 1):
        px = int(round(i * (rw - 1) / float(grid_w)))
        cv2.line(overlay, (px, 0), (px, rh - 1), (80, 80, 80), 1)
    for j in range(grid_h + 1):
        py = int(round(j * (rh - 1) / float(grid_h)))
        cv2.line(overlay, (0, py), (rw - 1, py), (80, 80, 80), 1)

    for gx in range(grid_w):
        for cy in range(grid_h):
            gy_top = grid_h - 1 - cy
            x_a = int(round(gx * cell_w))
            x_b = int(round((gx + 1) * cell_w))
            y_a = int(round(gy_top * cell_h))
            y_b = int(round((gy_top + 1) * cell_h))
            cw = detected_maze.walls[gx][cy]
            if cw.n:
                cv2.line(overlay, (x_a, y_a), (x_b, y_a), (255, 220, 0), 3)
            if cw.s:
                cv2.line(overlay, (x_a, y_b), (x_b, y_b), (255, 220, 0), 3)
            if cw.w:
                cv2.line(overlay, (x_a, y_a), (x_a, y_b), (255, 220, 0), 3)
            if cw.e:
                cv2.line(overlay, (x_b, y_a), (x_b, y_b), (255, 220, 0), 3)

    ok, png_buf = cv2.imencode(".png", overlay)
    overlay_b64 = base64.b64encode(png_buf.tobytes()).decode("ascii") if ok else ""

    ok_orig, orig_buf = cv2.imencode(".png", bgr)
    orig_b64 = base64.b64encode(orig_buf.tobytes()).decode("ascii") if ok_orig else ""

    avg_conf = round(float(np.mean(confidences)) if confidences else 0.5, 3)
    uncertain = avg_conf < 0.65

    return {
        "maze": detected_maze,
        "confidence": avg_conf,
        "uncertain": uncertain,
        "requires_confirmation": True,
        "applied_deskew_deg": round(applied_deskew, 2),
        "overlay_base64": f"data:image/png;base64,{overlay_b64}",
        "source_preview_base64": f"data:image/png;base64,{orig_b64}",
        "detected_width": grid_w,
        "detected_height": grid_h,
    }
