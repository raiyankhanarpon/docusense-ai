"""Seed the live application database with the sample dataset so the UI is populated immediately."""
from __future__ import annotations

import json
from pathlib import Path

from .config import BASE_DIR
from .database import SessionLocal, init_db
from .models import Document
from .pipeline.security import build_storage_path, validate_upload_bytes
from .validation.cross_verify import run_cross_verification
from .worker import process_document_sync


def seed_sample_documents() -> int:
    init_db()
    eval_dir = BASE_DIR.parent / "evaluation"
    dataset_dir = eval_dir / "dataset"
    gt_path = eval_dir / "ground_truth.json"

    if not gt_path.exists():
        print("Dataset not found. Run: python evaluation/generate_dataset.py first.")
        return 0

    manifest = json.loads(gt_path.read_text(encoding="utf-8"))
    db = SessionLocal()
    existing_hashes = {d.sha256_hash for d in db.query(Document.sha256_hash).all()}
    db.close()

    added = 0
    for entry in manifest:
        filename = entry["filename"]
        fp = dataset_dir / filename
        if not fp.exists():
            continue
        data = fp.read_bytes()
        meta, _warn = validate_upload_bytes(filename, data)
        if meta.sha256_hash in existing_hashes:
            continue

        dest = build_storage_path(meta.safe_filename)
        dest.write_bytes(data)

        db = SessionLocal()
        doc = Document(
            filename=meta.original_filename,
            stored_path=str(dest),
            sha256_hash=meta.sha256_hash,
            file_type=meta.file_type,
            mime_type=meta.mime_type,
            file_size=meta.file_size,
            status="queued",
            stage="queued",
            progress=0,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        doc_id = doc.id
        db.close()

        process_document_sync(doc_id, run_xverify=False)
        existing_hashes.add(meta.sha256_hash)
        added += 1

    db = SessionLocal()
    run_cross_verification(db)
    db.commit()
    db.close()
    print(f"Seeded {added} sample document(s) into the live database.")
    return added


if __name__ == "__main__":
    seed_sample_documents()
