"""Structured spreadsheet parser for XLSX (multi-sheet, streaming), XLS, and CSV."""
from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
import pandas as pd


@dataclass
class SheetResult:
    sheet_index: int
    sheet_name: str
    headers: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    raw_text: str
    extraction_source: str = "spreadsheet"  # spreadsheet | csv


@dataclass
class SpreadsheetProcessResult:
    sheet_count: int
    sheets: List[SheetResult] = field(default_factory=list)
    full_text: str = ""


def _clean_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()[:10]
    if isinstance(val, (int, float, bool)):
        return val
    text = str(val).strip()
    return text if text != "" else None


def _df_to_sheet_result(df: pd.DataFrame, sheet_index: int, sheet_name: str, source: str) -> SheetResult:
    # Drop completely empty rows/cols
    df = df.dropna(how="all").dropna(axis=1, how="all")
    headers = [str(c).strip() for c in df.columns.tolist()]
    records: List[Dict[str, Any]] = []
    text_lines: List[str] = []

    if headers:
        text_lines.append(" | ".join(headers))

    for _, row in df.iterrows():
        cleaned = {headers[i]: _clean_cell(row.iloc[i]) for i in range(len(headers))}
        if any(v is not None for v in cleaned.values()):
            records.append(cleaned)
            # Keep text representation bounded for extremely large sheets
            if len(text_lines) <= 2000:
                text_lines.append(" | ".join("" if v is None else str(v) for v in cleaned.values()))

    return SheetResult(
        sheet_index=sheet_index,
        sheet_name=sheet_name,
        headers=headers,
        rows=records,
        row_count=len(records),
        raw_text="\n".join(text_lines),
        extraction_source=source,
    )


def _detect_header_row(rows: List[List[Any]]) -> int:
    """Find the most likely header row among the first 10 non-empty rows."""
    keywords = {
        "invoice", "inv", "date", "supplier", "vendor", "customer", "client",
        "subtotal", "tax", "vat", "total", "amount", "currency", "qty", "quantity",
        "price", "description", "item", "number", "no", "id",
    }
    best_idx = 0
    best_score = -1
    for i, r in enumerate(rows[:10]):
        non_empty = [c for c in r if c is not None and str(c).strip() != ""]
        if len(non_empty) < 2:
            continue
        score = len(non_empty)
        for c in non_empty:
            tokens = str(c).lower().replace("_", " ").split()
            if any(t in keywords for t in tokens):
                score += 5
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


def _parse_xlsx(file_path: Path) -> SpreadsheetProcessResult:
    try:
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable XLSX file: {exc}") from exc

    sheets: List[SheetResult] = []
    try:
        for idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            all_rows: List[List[Any]] = []
            for row in ws.iter_rows(values_only=True):
                cleaned_row = [_clean_cell(c) for c in row]
                if any(v is not None for v in cleaned_row):
                    all_rows.append(cleaned_row)

            if not all_rows:
                sheets.append(
                    SheetResult(
                        sheet_index=idx,
                        sheet_name=sheet_name,
                        headers=[],
                        rows=[],
                        row_count=0,
                        raw_text="",
                        extraction_source="spreadsheet",
                    )
                )
                continue

            header_idx = _detect_header_row(all_rows)
            raw_headers = all_rows[header_idx]
            max_cols = max(len(r) for r in all_rows[header_idx:])
            headers: List[str] = []
            seen: Dict[str, int] = {}
            for c_idx in range(max_cols):
                h = raw_headers[c_idx] if c_idx < len(raw_headers) else None
                h_str = str(h).strip() if h is not None and str(h).strip() else f"Column_{c_idx + 1}"
                if h_str in seen:
                    seen[h_str] += 1
                    h_str = f"{h_str}_{seen[h_str]}"
                else:
                    seen[h_str] = 0
                headers.append(h_str)

            records: List[Dict[str, Any]] = []
            text_lines: List[str] = []
            # Preserve any preamble metadata lines above the header
            for pre in all_rows[:header_idx]:
                pre_txt = " | ".join(str(x) for x in pre if x is not None)
                if pre_txt:
                    text_lines.append(pre_txt)
            text_lines.append(" | ".join(headers))

            for data_row in all_rows[header_idx + 1 :]:
                rec = {
                    headers[c_idx]: (data_row[c_idx] if c_idx < len(data_row) else None)
                    for c_idx in range(max_cols)
                }
                if any(v is not None for v in rec.values()):
                    records.append(rec)
                    if len(text_lines) <= 2000:
                        text_lines.append(" | ".join("" if v is None else str(v) for v in rec.values()))

            sheets.append(
                SheetResult(
                    sheet_index=idx,
                    sheet_name=sheet_name,
                    headers=headers,
                    rows=records,
                    row_count=len(records),
                    raw_text="\n".join(text_lines),
                    extraction_source="spreadsheet",
                )
            )
    finally:
        wb.close()

    full_text = "\n\n--- SHEET BREAK ---\n\n".join(
        f"[Sheet: {s.sheet_name} | {s.row_count} rows]\n{s.raw_text}" for s in sheets
    )
    return SpreadsheetProcessResult(sheet_count=len(sheets), sheets=sheets, full_text=full_text)


def _parse_xls(file_path: Path) -> SpreadsheetProcessResult:
    try:
        excel = pd.read_excel(str(file_path), sheet_name=None, engine="xlrd")
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable XLS file: {exc}") from exc

    sheets: List[SheetResult] = []
    for idx, (sheet_name, df) in enumerate(excel.items(), start=1):
        sheets.append(_df_to_sheet_result(df, idx, str(sheet_name), "spreadsheet"))

    full_text = "\n\n--- SHEET BREAK ---\n\n".join(
        f"[Sheet: {s.sheet_name} | {s.row_count} rows]\n{s.raw_text}" for s in sheets
    )
    return SpreadsheetProcessResult(sheet_count=len(sheets), sheets=sheets, full_text=full_text)


def _parse_csv(file_path: Path) -> SpreadsheetProcessResult:
    raw_bytes = file_path.read_bytes()
    if len(raw_bytes) == 0:
        raise ValueError("CSV file is empty (0 bytes).")

    decoded: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue

    if decoded is None:
        raise ValueError("Unable to decode CSV text encoding.")

    if not decoded.strip():
        raise ValueError("CSV file contains no readable data.")

    # Auto-detect delimiter
    sample = decoded[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","

    try:
        df = pd.read_csv(io.StringIO(decoded), sep=sep)
    except Exception as exc:
        raise ValueError(f"Corrupted or malformed CSV file: {exc}") from exc

    if df.empty and len(df.columns) == 0:
        raise ValueError("CSV contains no columns or rows.")

    sheet = _df_to_sheet_result(df, 1, file_path.stem or "CSV", "csv")
    return SpreadsheetProcessResult(
        sheet_count=1,
        sheets=[sheet],
        full_text=f"[CSV: {file_path.name} | {sheet.row_count} rows]\n{sheet.raw_text}",
    )


def process_spreadsheet_file(file_path: Path, file_type: str) -> SpreadsheetProcessResult:
    """Dispatch XLSX, XLS, or CSV parsing."""
    if not file_path.exists():
        raise FileNotFoundError(f"Spreadsheet file not found: {file_path}")

    ft = file_type.lower()
    if ft == "xlsx":
        return _parse_xlsx(file_path)
    if ft == "xls":
        return _parse_xls(file_path)
    if ft == "csv":
        return _parse_csv(file_path)
    raise ValueError(f"Unsupported spreadsheet type: {file_type}")


def serialize_sheet_data(sheet: SheetResult, max_rows: int = 500) -> str:
    """Serialize structured sheet preview safely for DB storage."""
    payload = {
        "sheet_name": sheet.sheet_name,
        "headers": sheet.headers,
        "row_count": sheet.row_count,
        "truncated": sheet.row_count > max_rows,
        "rows": sheet.rows[:max_rows],
    }
    return json.dumps(payload, default=str)
