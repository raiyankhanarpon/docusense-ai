"""Streaming PDF processor with automatic digital-text vs OCR routing per page."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

import fitz  # PyMuPDF
from PIL import Image

from ..config import get_settings
from .ocr_processor import run_ocr_on_pil_image

logger = logging.getLogger(__name__)


@dataclass
class PdfPageResult:
    page_number: int
    label: str
    text: str
    extraction_source: str  # digital_pdf | ocr
    confidence: float
    width: int
    height: int


@dataclass
class PdfProcessResult:
    page_count: int
    pages: List[PdfPageResult] = field(default_factory=list)
    ocr_used: bool = False
    ocr_confidence: Optional[float] = None
    full_text: str = ""


def _extract_page_text_with_layout(page: fitz.Page) -> str:
    """
    Reconstruct visual horizontal rows from PyMuPDF word bounding boxes so tabular
    line items and right-aligned totals ('Subtotal:   $1200.00') stay on the same line.
    Falls back to plain text if word coordinates are unavailable.
    """
    words = page.get_text("words") or []
    if not words:
        return (page.get_text("text") or "").strip()

    # Sort top-to-bottom then left-to-right
    words.sort(key=lambda w: (round(w[1], 1), w[0]))
    rows: List[List[tuple]] = []
    for w in words:
        x0, y0, x1, y1, txt = w[0], w[1], w[2], w[3], str(w[4])
        if not txt.strip():
            continue
        yc = (y0 + y1) / 2.0
        yh = max(4.0, y1 - y0)
        placed = False
        for row in rows:
            avg_yc = sum((rw[1] + rw[3]) / 2.0 for rw in row) / len(row)
            if abs(yc - avg_yc) <= max(3.5, yh * 0.55):
                row.append(w)
                placed = True
                break
        if not placed:
            rows.append([w])

    lines: List[str] = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        parts: List[str] = []
        prev_x1: Optional[float] = None
        for w in row:
            x0, _y0, x1, _y1, txt = w[0], w[1], w[2], w[3], str(w[4])
            if prev_x1 is not None:
                gap = x0 - prev_x1
                # Insert wide gap between table columns so parsers distinguish columns cleanly
                parts.append("    " if gap > 14.0 else " ")
            parts.append(txt)
            prev_x1 = x1
        lines.append("".join(parts).strip())
    return "\n".join(lines).strip()


def process_pdf_file(
    file_path: Path,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> PdfProcessResult:
    """
    Process digital and scanned PDFs page-by-page (streaming to keep memory bounded
    even on 1000-page PDFs).
    Automatically triggers OCR on pages whose digital text length is below threshold.
    """
    settings = get_settings()
    if not file_path.exists():
        raise FileNotFoundError(f"PDF file not found: {file_path.name}")

    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable PDF file: {file_path.name}") from exc

    if doc.is_encrypted:
        doc.close()
        raise ValueError("PDF is password-protected / encrypted and cannot be processed.")

    page_count = doc.page_count
    if page_count == 0:
        doc.close()
        raise ValueError("PDF contains zero pages.")

    pages: List[PdfPageResult] = []
    ocr_confidences: List[float] = []
    ocr_used = False

    try:
        for i in range(page_count):
            page = doc.load_page(i)
            rect = page.rect
            width, height = int(rect.width), int(rect.height)
            digital_text = _extract_page_text_with_layout(page)

            source = "digital_pdf"
            confidence = 0.99 if len(digital_text) >= settings.OCR_LOW_TEXT_THRESHOLD else 0.0
            final_text = digital_text

            # Route scanned/low-text pages to OCR
            needs_ocr = len(digital_text) < settings.OCR_LOW_TEXT_THRESHOLD
            if needs_ocr and settings.OCR_ENABLED:
                try:
                    pix = page.get_pixmap(dpi=settings.OCR_DPI, colorspace=fitz.csRGB)
                    pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    ocr_res = run_ocr_on_pil_image(pil_img, page_number=i + 1, label=f"Page {i + 1}")
                    if ocr_res.text.strip() or not final_text:
                        final_text = ocr_res.text
                        source = "ocr"
                        confidence = ocr_res.confidence
                        ocr_used = True
                        ocr_confidences.append(ocr_res.confidence)
                except Exception as ocr_exc:
                    logger.warning("OCR failed on page %d of %s: %s", i + 1, file_path.name, ocr_exc)
                    if not final_text:
                        source = "ocr"
                        confidence = 0.0

            pages.append(
                PdfPageResult(
                    page_number=i + 1,
                    label=f"Page {i + 1}",
                    text=final_text,
                    extraction_source=source,
                    confidence=round(confidence, 4),
                    width=width,
                    height=height,
                )
            )

            if progress_callback and (i == 0 or (i + 1) % max(1, page_count // 10) == 0 or i + 1 == page_count):
                progress_callback(i + 1, page_count, source)
    finally:
        doc.close()

    full_text = "\n\n--- PAGE BREAK ---\n\n".join(
        f"[Page {p.page_number} | {p.extraction_source}]\n{p.text}" for p in pages
    )
    avg_ocr_conf = (
        round(sum(ocr_confidences) / len(ocr_confidences), 4) if ocr_confidences else None
    )

    return PdfProcessResult(
        page_count=page_count,
        pages=pages,
        ocr_used=ocr_used,
        ocr_confidence=avg_ocr_conf,
        full_text=full_text,
    )
