"""Image preprocessing and OCR engine (RapidOCR ONNX runtime + optional Tesseract fallback)."""
from __future__ import annotations

import gc
import importlib.util
import json
import logging
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageOps, ImageSequence

logger = logging.getLogger(__name__)

_cv2_module = None
_cv2_checked = False


def _get_cv2():
    global _cv2_module, _cv2_checked
    if not _cv2_checked:
        _cv2_checked = True
        try:
            import cv2 as _cv2

            _cv2_module = _cv2
        except ImportError:
            _cv2_module = None
    return _cv2_module


_rapid_ocr_instance = None
_ocr_lock = threading.Lock()
MAX_OCR_IMAGE_SIDE = 2000


@dataclass
class OcrPageResult:
    page_number: int
    label: str
    text: str
    confidence: float
    width: int
    height: int
    lines: List[dict] = field(default_factory=list)
    engine: str = "rapidocr"
    preprocessing_applied: List[str] = field(default_factory=list)


def _is_low_memory_mode() -> bool:
    try:
        from ..config import get_settings

        return bool(get_settings().OCR_LOW_MEMORY_MODE)
    except Exception:
        return False


def get_ocr_engine_info() -> dict:
    # Use find_spec so /api/health never loads ONNX/OpenCV/NumPy into the API parent process!
    rapid_ok = importlib.util.find_spec("rapidocr_onnxruntime") is not None
    cv2_ok = importlib.util.find_spec("cv2") is not None
    tess_ok = bool(shutil.which("tesseract"))
    active = "rapidocr-onnxruntime" if rapid_ok else ("tesseract" if tess_ok else "none")
    low_mem = _is_low_memory_mode()
    return {
        "rapidocr_available": rapid_ok,
        "tesseract_available": tess_ok,
        "opencv_available": cv2_ok,
        "active_engine": active,
        "low_memory_mode": low_mem,
        "execution_mode": "subprocess" if low_mem else "in-process",
    }


def _get_max_image_side() -> int:
    return 1024 if _is_low_memory_mode() else MAX_OCR_IMAGE_SIDE


def _get_rapid_ocr():
    global _rapid_ocr_instance
    if _rapid_ocr_instance is None:
        with _ocr_lock:
            if _rapid_ocr_instance is None:
                from rapidocr_onnxruntime import RapidOCR

                low_mem = _is_low_memory_mode()

                # Cap ONNX threads to avoid thread-thrashing on low-vCPU hosts (e.g. Render free tier).
                # Low-memory mode drops peak RAM from ~526 MB to ~236 MB (safely under 512 MB).
                kwargs = {
                    "intra_op_num_threads": 1,
                    "inter_op_num_threads": 1,
                    "max_side_len": 1024 if low_mem else MAX_OCR_IMAGE_SIDE,
                }
                if low_mem:
                    kwargs.update(
                        {
                            "use_cls": False,
                            "det_limit_side_len": 640,
                            "det_limit_type": "max",
                        }
                    )
                _rapid_ocr_instance = RapidOCR(**kwargs)
    return _rapid_ocr_instance


def _run_ocr_subprocess(
    image_path: Path,
    page_number_override: Optional[int] = None,
    label_override: Optional[str] = None,
    timeout_seconds: int = 120,
) -> List[OcrPageResult]:
    """Run OCR in an isolated child process so ONNX memory is reclaimed and OOM cannot kill FastAPI."""
    backend_dir = Path(__file__).resolve().parents[2]
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        out_path = Path(tf.name)

    resolved_image = image_path.resolve()
    cmd = [sys.executable, "-m", "app.pipeline.ocr_subprocess", str(resolved_image), str(out_path)]
    if page_number_override is not None:
        cmd.append(str(page_number_override))
    if label_override is not None:
        if page_number_override is None:
            cmd.append("1")
        cmd.append(label_override)

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(backend_dir),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(
                f"OCR subprocess failed (exit code {proc.returncode})"
                + (f": {detail}" if detail else " — likely out of memory on a constrained host.")
            )
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        return [OcrPageResult(**item) for item in payload]
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"OCR timed out after {timeout_seconds}s on '{image_path.name}'.") from exc
    finally:
        out_path.unlink(missing_ok=True)


def _estimate_skew_angle(gray) -> float:
    """Estimate document skew angle in degrees using minAreaRect on dark text pixels."""
    cv2 = _get_cv2()
    if cv2 is None:
        return 0.0
    import numpy as np

    try:
        inv = cv2.bitwise_not(gray)
        _, thresh = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        # Dilate horizontally to group text lines
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
        dilated = cv2.dilate(thresh, kernel, iterations=1)
        coords = np.column_stack(np.where(dilated > 0))
        if len(coords) < 200:
            return 0.0
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        # Only deskew plausible scan skews between 0.8 and 15 degrees
        if 0.8 < abs(angle) < 15.0:
            return float(angle)
        return 0.0
    except Exception:
        return 0.0


def preprocess_image_for_ocr(pil_image: Image.Image) -> Tuple[object, List[str]]:
    """
    Improve poor-quality scans/photos before OCR:
    1. Apply EXIF orientation
    2. Convert to RGB / grayscale
    3. Upscale small images (< 1000px wide) or cap huge photos
    4. Denoise & enhance contrast (CLAHE)
    5. Deskew slightly rotated scans
    6. Gentle unsharp masking for blurry text
    """
    import numpy as np

    steps: List[str] = []
    img = ImageOps.exif_transpose(pil_image)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
        steps.append("convert_rgb")

    w, h = img.size
    low_mem = _is_low_memory_mode()
    max_side = _get_max_image_side()
    max_dim = max(w, h)
    if max_dim > max_side:
        scale = max_side / float(max_dim)
        new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
        img = img.resize(new_size, Image.Resampling.LANCZOS)
        steps.append(f"downscale_{scale:.2f}x")
    elif not low_mem and w < 1000 and w > 0:
        scale = min(2.5, 1400.0 / float(w))
        new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
        img = img.resize(new_size, Image.Resampling.LANCZOS)
        steps.append(f"upscale_{scale:.1f}x")

    cv2 = None if low_mem else _get_cv2()
    if low_mem or cv2 is None:
        # Lightweight Pillow path keeps peak RAM well under Render's 512 MB limit.
        gray_pil = ImageOps.grayscale(img)
        enhanced = ImageOps.autocontrast(gray_pil, cutoff=1)
        steps.append("pillow_autocontrast")
        return np.array(enhanced.convert("RGB")), steps

    arr = np.array(img)

    if arr.ndim == 3:
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    else:
        gray = arr
    steps.append("grayscale")

    # Estimate blur via Laplacian variance
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_std = float(np.std(gray))

    # Fast edge-preserving denoise (fastNlMeansDenoising is far too slow on low-vCPU hosts)
    if blur_var < 150 or contrast_std < 45:
        gray = cv2.bilateralFilter(gray, d=5, sigmaColor=40, sigmaSpace=40)
        steps.append("denoise")

    # Contrast boost using CLAHE when contrast is low/uneven
    if contrast_std < 62:
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        steps.append("clahe_contrast")

    # Gentle deskew if skewed
    angle = _estimate_skew_angle(gray)
    if abs(angle) > 0.8:
        gh, gw = gray.shape[:2]
        center = (gw // 2, gh // 2)
        matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
        gray = cv2.warpAffine(
            gray,
            matrix,
            (gw, gh),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )
        steps.append(f"deskew_{angle:.1f}deg")

    # Sharpen slightly when blurry
    if blur_var < 120:
        gaussian = cv2.GaussianBlur(gray, (0, 0), 1.5)
        gray = cv2.addWeighted(gray, 1.6, gaussian, -0.6, 0)
        steps.append("unsharp_mask")

    rgb_out = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    return rgb_out, steps


def _reconstruct_lines(ocr_boxes: list) -> Tuple[str, float, List[dict]]:
    """
    Reconstruct reading-order lines from OCR bounding boxes by grouping elements
    with similar Y-coordinates, preserving tabular horizontal alignment.
    """
    if not ocr_boxes:
        return "", 0.0, []

    items = []
    confs = []
    for entry in ocr_boxes:
        box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        y_center = sum(ys) / len(ys)
        y_height = max(1.0, max(ys) - min(ys))
        x_left = min(xs)
        items.append({"x": x_left, "y": y_center, "h": y_height, "text": text, "score": score})
        confs.append(score)

    if not items:
        return "", 0.0, []

    # Sort by Y then X
    items.sort(key=lambda i: (i["y"], i["x"]))

    rows: List[List[dict]] = []
    for item in items:
        placed = False
        for row in rows:
            avg_y = sum(r["y"] for r in row) / len(row)
            tol = max(8.0, min(item["h"], row[0]["h"]) * 0.65)
            if abs(item["y"] - avg_y) <= tol:
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    lines_out: List[str] = []
    structured_lines: List[dict] = []
    for row in rows:
        row.sort(key=lambda r: r["x"])
        line_text = "    ".join(r["text"] for r in row)
        avg_conf = sum(r["score"] for r in row) / len(row)
        lines_out.append(line_text)
        structured_lines.append({"text": line_text, "confidence": round(avg_conf, 4)})

    mean_conf = sum(confs) / len(confs) if confs else 0.0
    return "\n".join(lines_out), round(mean_conf, 4), structured_lines


def run_ocr_on_pil_image(pil_image: Image.Image, page_number: int = 1, label: str = "Page 1") -> OcrPageResult:
    """Run preprocessing + OCR on a single PIL image."""
    if _is_low_memory_mode():
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_img = Path(tf.name)
        try:
            pil_image.save(tmp_img, format="PNG")
            pages = _run_ocr_subprocess(
                tmp_img,
                page_number_override=page_number,
                label_override=label,
            )
            if pages:
                return pages[0]
            return OcrPageResult(
                page_number=page_number,
                label=label,
                text="",
                confidence=0.0,
                width=pil_image.size[0],
                height=pil_image.size[1],
                lines=[],
                engine="rapidocr-onnxruntime",
                preprocessing_applied=[],
            )
        finally:
            tmp_img.unlink(missing_ok=True)

    import numpy as np

    orig_w, orig_h = pil_image.size
    preprocessed, steps = preprocess_image_for_ocr(pil_image)

    try:
        ocr = _get_rapid_ocr()
        result, _elapse = ocr(preprocessed)
        text, conf, lines = _reconstruct_lines(result or [])

        # If deskew/denoise produced empty text on an unusual image, retry on resized original image
        if not text.strip():
            orig_pil = ImageOps.exif_transpose(pil_image).convert("RGB")
            max_side = _get_max_image_side()
            ow, oh = orig_pil.size
            if max(ow, oh) > max_side:
                oscale = max_side / float(max(ow, oh))
                orig_pil = orig_pil.resize(
                    (max(1, int(ow * oscale)), max(1, int(oh * oscale))),
                    Image.Resampling.LANCZOS,
                )
            orig_rgb = np.array(orig_pil)
            result2, _ = ocr(orig_rgb)
            text2, conf2, lines2 = _reconstruct_lines(result2 or [])
            if len(text2) > len(text):
                text, conf, lines = text2, conf2, lines2
                steps.append("fallback_raw_image")
            del orig_rgb, orig_pil

        logger.info(
            "OCR done for %s (page %d): %d chars, conf=%.2f, steps=%s",
            label,
            page_number,
            len(text),
            conf,
            steps,
        )
        del preprocessed
        gc.collect()

        return OcrPageResult(
            page_number=page_number,
            label=label,
            text=text,
            confidence=conf,
            width=orig_w,
            height=orig_h,
            lines=lines,
            engine="rapidocr-onnxruntime",
            preprocessing_applied=steps,
        )
    except ImportError as exc:
        raise RuntimeError(
            "OCR engine (rapidocr-onnxruntime) is not installed. Run pip install -r backend/requirements.txt."
        ) from exc


def process_image_file(file_path: Path) -> List[OcrPageResult]:
    """Process JPG, PNG, and single/multi-frame TIFF image files."""
    if not file_path.exists():
        raise FileNotFoundError(f"Image file not found: {file_path}")

    # Validate file integrity cheaply with Pillow before launching OCR
    try:
        with Image.open(file_path) as img:
            n_frames = getattr(img, "n_frames", 1)
            img.load()
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable image file: {exc}") from exc

    if _is_low_memory_mode():
        return _run_ocr_subprocess(file_path)

    results: List[OcrPageResult] = []
    try:
        with Image.open(file_path) as img:
            n_frames = getattr(img, "n_frames", 1)
            for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
                # Copy immediately — ImageSequence reuses the underlying buffer across frames!
                frame.load()
                frame_copy = frame.copy()
                label = f"Frame {idx}" if n_frames > 1 else "Image 1"
                results.append(run_ocr_on_pil_image(frame_copy, page_number=idx, label=label))
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable image file: {exc}") from exc

    return results
