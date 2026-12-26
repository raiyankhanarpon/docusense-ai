"""Isolated low-memory OCR worker subprocess (no FastAPI/pandas/PyMuPDF loaded)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MALLOC_ARENA_MAX", "2")

MAX_SIDE = 1024


def _reconstruct_lines(ocr_boxes: list):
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

    items.sort(key=lambda i: (i["y"], i["x"]))
    rows = []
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

    lines_out = []
    structured_lines = []
    for row in rows:
        row.sort(key=lambda r: r["x"])
        line_text = "    ".join(r["text"] for r in row)
        avg_conf = sum(r["score"] for r in row) / len(row)
        lines_out.append(line_text)
        structured_lines.append({"text": line_text, "confidence": round(avg_conf, 4)})

    mean_conf = sum(confs) / len(confs) if confs else 0.0
    return "\n".join(lines_out), round(mean_conf, 4), structured_lines


def main() -> int:
    if len(sys.argv) < 3:
        sys.stderr.write("Usage: python -m app.pipeline.ocr_subprocess <input_image> <output_json>\n")
        return 2

    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])
    page_number_override = int(sys.argv[3]) if len(sys.argv) >= 4 else None
    label_override = sys.argv[4] if len(sys.argv) >= 5 else None

    import numpy as np
    from PIL import Image, ImageOps, ImageSequence
    from rapidocr_onnxruntime import RapidOCR

    ocr = RapidOCR(
        intra_op_num_threads=1,
        inter_op_num_threads=1,
        use_cls=False,
        max_side_len=MAX_SIDE,
        det_limit_side_len=640,
        det_limit_type="max",
    )

    pages = []
    with Image.open(input_path) as img:
        n_frames = getattr(img, "n_frames", 1)
        for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
            frame.load()
            frame_copy = frame.copy()
            orig_w, orig_h = frame_copy.size
            steps = []

            work = ImageOps.exif_transpose(frame_copy)
            if work.mode not in ("RGB", "L"):
                work = work.convert("RGB")
                steps.append("convert_rgb")

            w, h = work.size
            if max(w, h) > MAX_SIDE:
                scale = MAX_SIDE / float(max(w, h))
                work = work.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
                steps.append(f"downscale_{scale:.2f}x")

            gray_pil = ImageOps.grayscale(work)
            enhanced = ImageOps.autocontrast(gray_pil, cutoff=1).convert("RGB")
            steps.append("pillow_autocontrast")

            result, _ = ocr(np.array(enhanced))
            text, conf, lines = _reconstruct_lines(result or [])

            pages.append(
                {
                    "page_number": page_number_override if page_number_override is not None else idx,
                    "label": label_override if label_override is not None else (f"Frame {idx}" if n_frames > 1 else "Image 1"),
                    "text": text,
                    "confidence": conf,
                    "width": orig_w,
                    "height": orig_h,
                    "lines": lines,
                    "engine": "rapidocr-onnxruntime",
                    "preprocessing_applied": steps,
                }
            )

    output_path.write_text(json.dumps(pages), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
