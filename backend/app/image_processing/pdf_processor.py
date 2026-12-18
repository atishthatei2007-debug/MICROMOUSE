from __future__ import annotations

import base64
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, List, Tuple

import fitz  # PyMuPDF


def cleanup_old_temp_files(directory: Path, max_age_seconds: int = 3600) -> None:
    now = time.time()
    for p in directory.iterdir():
        if p.is_file():
            try:
                if now - p.stat().st_mtime > max_age_seconds:
                    p.unlink(missing_ok=True)
            except OSError:
                pass


def get_work_temp_dir() -> Path:
    if os.name == "nt" and Path("D:/").exists():
        base = Path("D:/micromouse_lab_tmp")
    else:
        base = Path(tempfile.gettempdir()) / "micromouse_lab_tmp"
    base.mkdir(parents=True, exist_ok=True)
    return base


PDF_DIR = get_work_temp_dir() / "pdfs"
PDF_DIR.mkdir(parents=True, exist_ok=True)


def save_pdf_and_render_previews(pdf_bytes: bytes, filename: str = "upload.pdf") -> Dict:
    cleanup_old_temp_files(PDF_DIR)
    token = uuid.uuid4().hex
    pdf_path = PDF_DIR / f"{token}.pdf"
    pdf_path.write_bytes(pdf_bytes)

    doc = fitz.open(str(pdf_path))
    pages = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            pix = page.get_pixmap(dpi=120, alpha=False)
            png_bytes = pix.tobytes("png")
            b64 = base64.b64encode(png_bytes).decode("ascii")
            pages.append(
                {
                    "page_index": i,
                    "width": pix.width,
                    "height": pix.height,
                    "preview_base64": f"data:image/png;base64,{b64}",
                }
            )
    finally:
        doc.close()

    return {
        "pdf_token": token,
        "filename": filename,
        "page_count": len(pages),
        "pages": pages,
    }


def render_pdf_page_to_png(pdf_token: str, page_index: int, dpi: int = 260) -> bytes:
    # Sanitize token to prevent path traversal
    safe_token = "".join(ch for ch in pdf_token if ch.isalnum())
    pdf_path = PDF_DIR / f"{safe_token}.pdf"
    if not pdf_path.exists():
        raise FileNotFoundError("PDF session expired or not found.")

    doc = fitz.open(str(pdf_path))
    try:
        if page_index < 0 or page_index >= len(doc):
            raise ValueError(f"Page index {page_index} out of range (0..{len(doc)-1}).")
        page = doc[page_index]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()
