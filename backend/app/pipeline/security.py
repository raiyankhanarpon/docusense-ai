"""Security helpers: file validation, magic byte checks, safe paths, and hashing."""
from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..config import get_settings


class SecurityValidationError(ValueError):
    """Raised when an uploaded file fails security or format checks."""


@dataclass
class ValidatedUpload:
    original_filename: str
    safe_filename: str
    extension: str
    file_type: str  # pdf | image | xlsx | xls | csv
    mime_type: str
    sha256_hash: str
    file_size: int


_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal segments and unsafe characters."""
    if not filename:
        return "document"
    # Replace backslashes and take basename
    name = filename.replace("\\", "/").split("/")[-1]
    name = name.strip().replace("\x00", "")
    name = _SAFE_NAME_RE.sub("_", name).strip("._")
    if not name:
        return "document"
    return name[:200]


def classify_file_type(ext: str) -> str:
    ext = ext.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in {".jpg", ".jpeg", ".png", ".tif", ".tiff"}:
        return "image"
    if ext == ".xlsx":
        return "xlsx"
    if ext == ".xls":
        return "xls"
    if ext == ".csv":
        return "csv"
    raise SecurityValidationError(f"Unsupported file extension: {ext}")


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_magic_bytes(data: bytes, ext: str) -> Optional[str]:
    """
    Lightweight content-type sanity check.
    Note: Corrupted PDFs/images that have invalid magic bytes are intentionally allowed
    to enter the pipeline as `queued` if they are clearly named `.pdf`/`.png`? Actually,
    for Task 1 ("Handle corrupted files") and Task 7 failure scenarios, allowing files
    with matching extension through ingestion (and catching corruption inside the pipeline)
    lets the system track failed jobs and allow reprocessing/inspection — while blocking
    dangerous executables (PE/ELF/scripts).
    """
    if len(data) == 0:
        return "Empty file (0 bytes)"
    # Block executable binaries regardless of extension
    if data[:2] == b"MZ" or data[:4] == b"\x7fELF" or data[:4] == b"\xca\xfe\xba\xbe":
        raise SecurityValidationError("Executable binary content is not permitted.")
    ext = ext.lower()
    if ext == ".pdf" and b"%PDF" not in data[:1024]:
        return "Missing PDF header signature (file may be corrupted)"
    if ext == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "Invalid PNG header signature (file may be corrupted)"
    if ext in {".jpg", ".jpeg"} and not data.startswith(b"\xff\xd8\xff"):
        return "Invalid JPEG header signature (file may be corrupted)"
    if ext in {".tif", ".tiff"} and data[:4] not in (b"II*\x00", b"MM\x00*"):
        return "Invalid TIFF header signature (file may be corrupted)"
    if ext == ".xlsx" and not data.startswith(b"PK"):
        return "Invalid XLSX archive signature (file may be corrupted)"
    if ext == ".xls" and not data.startswith(b"\xd0\xcf\x11\xe0"):
        return "Invalid XLS compound file signature (file may be corrupted)"
    return None


def validate_upload_bytes(filename: str, data: bytes, content_type: Optional[str] = None) -> tuple[ValidatedUpload, Optional[str]]:
    """Validate uploaded filename, extension, size, and return metadata + optional corruption warning."""
    settings = get_settings()
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if not ext or ext not in settings.allowed_extensions_set:
        raise SecurityValidationError(
            f"Unsupported file type '{ext or 'none'}'. Allowed: {sorted(settings.allowed_extensions_set)}"
        )

    if len(data) > settings.max_upload_bytes:
        raise SecurityValidationError(
            f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )

    warning = check_magic_bytes(data, ext)
    file_type = classify_file_type(ext)
    guessed_mime = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    sha256_hash = compute_sha256(data)

    return (
        ValidatedUpload(
            original_filename=Path(filename.replace("\\", "/")).name or safe_name,
            safe_filename=safe_name,
            extension=ext,
            file_type=file_type,
            mime_type=guessed_mime,
            sha256_hash=sha256_hash,
            file_size=len(data),
        ),
        warning,
    )


def build_storage_path(safe_filename: str) -> Path:
    """Create a collision-free path guaranteed to remain inside STORAGE_DIR."""
    settings = get_settings()
    storage_root = settings.storage_path.resolve()
    unique_name = f"{uuid.uuid4().hex}_{safe_filename}"
    target = (storage_root / unique_name).resolve()
    if storage_root not in target.parents:
        raise SecurityValidationError("Invalid storage path detected.")
    return target


def neutralize_csv_formula(value: str) -> str:
    """Prevent spreadsheet formula injection when exporting untrusted cell strings."""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
