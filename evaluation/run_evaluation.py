"""End-to-end evaluation harness: measures real accuracy, latency, success/failure rates, and scalability."""
from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
EVAL_DIR = Path(__file__).resolve().parent
DATASET_DIR = EVAL_DIR / "dataset"

# Use an isolated temporary database for repeatable evaluation runs
_tmp_dir = tempfile.mkdtemp(prefix="docusense_eval_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'eval.db').as_posix()}"
os.environ["STORAGE_DIR"] = str(Path(_tmp_dir, "uploads"))

sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal, init_db  # noqa: E402
from app.models import CrossVerificationResult, Document  # noqa: E402
from app.pipeline.pdf_processor import process_pdf_file  # noqa: E402
from app.pipeline.security import build_storage_path, validate_upload_bytes  # noqa: E402
from app.validation.cross_verify import run_cross_verification  # noqa: E402
from app.worker import process_document_sync  # noqa: E402

FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
]


def _field_match(field: str, expected, actual) -> bool:
    if expected is None and actual is None:
        return True
    if expected is None or actual is None:
        return False
    if field in ("subtotal", "tax", "total"):
        try:
            return abs(float(expected) - float(actual)) <= 0.02
        except (ValueError, TypeError):
            return False
    e_norm = " ".join(str(expected).lower().replace(".", "").replace(",", "").split())
    a_norm = " ".join(str(actual).lower().replace(".", "").replace(",", "").split())
    if field == "supplier_name" or field == "customer_name":
        return e_norm == a_norm or e_norm in a_norm or a_norm in e_norm
    return e_norm == a_norm


def run_eval() -> dict:
    gt_path = EVAL_DIR / "ground_truth.json"
    if not gt_path.exists():
        from generate_dataset import generate_all

        generate_all()

    manifest = json.loads(gt_path.read_text(encoding="utf-8"))
    init_db()

    field_stats = {f: {"correct": 0, "total": 0, "null_correct": 0} for f in FIELDS}
    type_stats: dict = {}
    per_doc_results = []
    valid_times = []
    valid_succeeded = 0
    valid_total = 0
    corrupted_total = 0
    corrupted_caught = 0
    expected_issue_hits = 0
    expected_issue_total = 0

    for entry in manifest:
        filename = entry["filename"]
        category = entry["category"]
        expect_corrupted = entry["expect_corrupted"]
        gt = entry["ground_truth"]
        file_path = DATASET_DIR / filename
        data = file_path.read_bytes()

        meta, _warn = validate_upload_bytes(filename, data)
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

        t0 = time.perf_counter()
        result = process_document_sync(doc_id, run_xverify=False)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        db = SessionLocal()
        doc = db.query(Document).filter(Document.id == doc_id).first()
        issues_found = sorted({i.rule_code for i in doc.validation_issues})
        inv = doc.invoices[0] if doc.invoices else None

        if expect_corrupted:
            corrupted_total += 1
            if doc.status == "failed":
                corrupted_caught += 1
            per_doc_results.append(
                {
                    "filename": filename,
                    "category": category,
                    "status": doc.status,
                    "processing_time_ms": elapsed_ms,
                    "field_accuracy": None,
                    "issues_found": issues_found,
                    "error": doc.error_message,
                }
            )
            db.close()
            continue

        valid_total += 1
        valid_times.append(elapsed_ms)
        if doc.status in ("completed", "needs_review"):
            valid_succeeded += 1

        # Compare fields against ground truth
        doc_correct = 0
        for f in FIELDS:
            exp_val = gt.get(f)
            act_val = getattr(inv, f) if inv else None
            field_stats[f]["total"] += 1
            if _field_match(f, exp_val, act_val):
                field_stats[f]["correct"] += 1
                doc_correct += 1
                if exp_val is None:
                    field_stats[f]["null_correct"] += 1

        doc_acc = round((doc_correct / len(FIELDS)) * 100, 1)

        # Validation rule check
        for exp_iss in entry.get("expected_issues", []):
            expected_issue_total += 1
            if exp_iss in issues_found:
                expected_issue_hits += 1

        ft = doc.file_type
        ts = type_stats.setdefault(ft, {"count": 0, "times": [], "accs": [], "succeeded": 0})
        ts["count"] += 1
        ts["times"].append(elapsed_ms)
        ts["accs"].append(doc_acc)
        if doc.status in ("completed", "needs_review"):
            ts["succeeded"] += 1

        per_doc_results.append(
            {
                "filename": filename,
                "category": category,
                "status": doc.status,
                "processing_time_ms": elapsed_ms,
                "field_accuracy": doc_acc,
                "issues_found": issues_found,
                "error": doc.error_message,
            }
        )
        db.close()

    # Cross-verification check across all ingested documents
    db = SessionLocal()
    cv_results = run_cross_verification(db)
    db.commit()
    cv_summary = {
        "total_pairs": len(cv_results),
        "matched": sum(1 for r in cv_results if r.status == "matched"),
        "discrepancy": sum(1 for r in cv_results if r.status == "discrepancy"),
        "missing_in_target": sum(1 for r in cv_results if r.status == "missing_in_target"),
        "pdf_pdf_pairs": sum(1 for r in cv_results if r.match_type == "pdf_pdf"),
        "pdf_spreadsheet_pairs": sum(1 for r in cv_results if r.match_type == "pdf_spreadsheet"),
    }
    db.close()

    # Scalability benchmark: 100-page digital PDF
    bench_pdf = DATASET_DIR / "benchmark_100pages.pdf"
    bench_result = {}
    if bench_pdf.exists():
        tb0 = time.perf_counter()
        pdf_res = process_pdf_file(bench_pdf)
        tb_ms = int((time.perf_counter() - tb0) * 1000)
        pps = round(pdf_res.page_count / max(0.001, tb_ms / 1000.0), 1)
        est_1000_sec = round(1000.0 / max(0.1, pps), 1)
        bench_result = {
            "pages_processed": pdf_res.page_count,
            "processing_time_ms": tb_ms,
            "pages_per_second": pps,
            "estimated_time_for_1000_pages_sec": est_1000_sec,
            "total_chars_extracted": len(pdf_res.full_text),
        }

    total_correct = sum(v["correct"] for v in field_stats.values())
    total_fields = sum(v["total"] for v in field_stats.values())
    overall_acc = round((total_correct / max(1, total_fields)) * 100, 1)

    sorted_times = sorted(valid_times) if valid_times else [0]
    p95_idx = min(len(sorted_times) - 1, int(len(sorted_times) * 0.95))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_summary": {
            "total_files": len(manifest),
            "valid_files": valid_total,
            "corrupted_files": corrupted_total,
        },
        "overall_metrics": {
            "total_documents": len(manifest),
            "valid_documents": valid_total,
            "corrupted_documents": corrupted_total,
            "document_success_rate": round((valid_succeeded / max(1, valid_total)) * 100, 1),
            "document_failure_rate": round(((valid_total - valid_succeeded) / max(1, valid_total)) * 100, 1),
            "corrupted_detection_rate": round((corrupted_caught / max(1, corrupted_total)) * 100, 1),
            "overall_field_accuracy": overall_acc,
            "avg_processing_time_ms": round(statistics.mean(sorted_times), 1),
            "p50_processing_time_ms": round(statistics.median(sorted_times), 1),
            "p95_processing_time_ms": sorted_times[p95_idx],
        },
        "field_accuracy": {
            f: {
                "correct": v["correct"],
                "total": v["total"],
                "accuracy": round((v["correct"] / max(1, v["total"])) * 100, 1),
                "null_correct": v["null_correct"],
            }
            for f, v in field_stats.items()
        },
        "by_file_type": {
            ft: {
                "count": v["count"],
                "avg_ms": round(statistics.mean(v["times"]), 1),
                "success_rate": round((v["succeeded"] / max(1, v["count"])) * 100, 1),
                "field_accuracy": round(statistics.mean(v["accs"]), 1),
            }
            for ft, v in type_stats.items()
        },
        "validation_detection": {
            "expected_issues_caught": expected_issue_hits,
            "expected_issues_total": expected_issue_total,
            "recall_percent": round((expected_issue_hits / max(1, expected_issue_total)) * 100, 1),
        },
        "cross_verification_metrics": cv_summary,
        "scalability_benchmark": bench_result,
        "per_document_results": per_doc_results,
    }

    (EVAL_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Also write human-readable Markdown report
    md_lines = [
        "# Evaluation Report — DocuSense AI",
        "",
        f"Generated: `{report['generated_at']}`",
        "",
        "## Overall Measured Metrics",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total Labeled Documents | {report['overall_metrics']['total_documents']} ({valid_total} valid, {corrupted_total} corrupted) |",
        f"| Document Success Rate (valid docs) | **{report['overall_metrics']['document_success_rate']}%** |",
        f"| Document Failure Rate (valid docs) | **{report['overall_metrics']['document_failure_rate']}%** |",
        f"| Corrupted File Catch Rate | **{report['overall_metrics']['corrupted_detection_rate']}%** ({corrupted_caught}/{corrupted_total}) |",
        f"| Overall Field Extraction Accuracy | **{overall_acc}%** ({total_correct}/{total_fields}) |",
        f"| Validation Rule Recall (injected defects) | **{report['validation_detection']['recall_percent']}%** ({expected_issue_hits}/{expected_issue_total}) |",
        f"| Mean Processing Time | {report['overall_metrics']['avg_processing_time_ms']} ms |",
        f"| P50 Processing Time | {report['overall_metrics']['p50_processing_time_ms']} ms |",
        f"| P95 Processing Time | {report['overall_metrics']['p95_processing_time_ms']} ms |",
        "",
        "## Per-Field Extraction Accuracy",
        "",
        "| Field | Correct | Total | Accuracy |",
        "| --- | ---: | ---: | ---: |",
    ]
    for f, v in report["field_accuracy"].items():
        md_lines.append(f"| `{f}` | {v['correct']} | {v['total']} | {v['accuracy']}% |")

    md_lines += [
        "",
        "## By File Type",
        "",
        "| File Type | Count | Avg Time (ms) | Success Rate | Field Accuracy |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for ft, v in report["by_file_type"].items():
        md_lines.append(f"| `{ft}` | {v['count']} | {v['avg_ms']} | {v['success_rate']}% | {v['field_accuracy']}% |")

    md_lines += [
        "",
        "## Cross-Verification Summary",
        "",
        f"- Total pairs evaluated: **{cv_summary['total_pairs']}**",
        f"- PDF ↔ PDF pairs: **{cv_summary['pdf_pdf_pairs']}**",
        f"- PDF ↔ Spreadsheet pairs: **{cv_summary['pdf_spreadsheet_pairs']}**",
        f"- Matched: **{cv_summary['matched']}** | Discrepancies: **{cv_summary['discrepancy']}** | Missing in ledger: **{cv_summary['missing_in_target']}**",
    ]

    if bench_result:
        md_lines += [
            "",
            "## High-Volume Scalability Benchmark (100-page Digital PDF)",
            "",
            f"- Pages processed: **{bench_result['pages_processed']}**",
            f"- Elapsed time: **{bench_result['processing_time_ms']} ms**",
            f"- Throughput: **{bench_result['pages_per_second']} pages/sec**",
            f"- Projected 1,000-page digital batch time: **~{bench_result['estimated_time_for_1000_pages_sec']} s** (single thread)",
        ]

    md_lines += [
        "",
        "## Per-Document Results",
        "",
        "| Filename | Category | Status | Time (ms) | Field Acc | Issues / Error |",
        "| --- | --- | --- | ---: | ---: | --- |",
    ]
    for r in per_doc_results:
        acc_str = f"{r['field_accuracy']}%" if r["field_accuracy"] is not None else "—"
        note = r["error"] if r["error"] else (", ".join(r["issues_found"]) or "clean")
        md_lines.append(f"| `{r['filename']}` | {r['category']} | {r['status']} | {r['processing_time_ms']} | {acc_str} | {note} |")

    (EVAL_DIR / "EVALUATION_REPORT.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Evaluation complete! Overall accuracy={overall_acc}%, valid_success={report['overall_metrics']['document_success_rate']}%, corrupted_caught={report['overall_metrics']['corrupted_detection_rate']}%")
    print(f"Reports written to {EVAL_DIR / 'report.json'} and {EVAL_DIR / 'EVALUATION_REPORT.md'}")
    return report


if __name__ == "__main__":
    run_eval()
