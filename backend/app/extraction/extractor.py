"""Structured invoice extraction: optional LLM providers + robust deterministic fallback."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..config import get_settings
from ..pipeline.spreadsheet_processor import SheetResult
from .prompts import EXTRACTION_SYSTEM_PROMPT, EXTRACTION_USER_TEMPLATE

logger = logging.getLogger(__name__)

CORE_FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
]


@dataclass
class ExtractedLineItemData:
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


@dataclass
class ExtractedInvoiceData:
    page_number: int = 1
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: List[ExtractedLineItemData] = field(default_factory=list)
    field_confidences: Dict[str, float] = field(default_factory=dict)
    uncertain_fields: List[str] = field(default_factory=list)
    extraction_method: str = "heuristic_local"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "invoice_number": self.invoice_number,
            "invoice_date": self.invoice_date,
            "supplier_name": self.supplier_name,
            "customer_name": self.customer_name,
            "subtotal": self.subtotal,
            "tax": self.tax,
            "total": self.total,
            "currency": self.currency,
            "line_items": [
                {
                    "description": li.description,
                    "quantity": li.quantity,
                    "unit_price": li.unit_price,
                    "amount": li.amount,
                }
                for li in self.line_items
            ],
            "field_confidences": self.field_confidences,
            "uncertain_fields": self.uncertain_fields,
        }


# ---------------------------- Normalization helpers ---------------------------- #

_CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "৳": "BDT",
    "¥": "JPY",
    "₹": "INR",
}

_CURRENCY_CODES = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "BDT", "INR", "CHF", "SGD", "NZD", "AED"}

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def parse_number(value: Any) -> Optional[float]:
    """Safely parse localized/currency-formatted numbers without inventing values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v != v or v == float("inf") or v == float("-inf"):
            return None
        return round(v, 4)

    s = str(value).strip()
    if not s or s.lower() in {"n/a", "na", "none", "null", "-", "--", "tbd", "unknown"}:
        return None

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    if s.startswith("-"):
        negative = True
        s = s[1:].strip()

    # Strip currency symbols/codes and spaces
    s = re.sub(r"[A-Za-z$€£¥₹৳\s]", "", s)
    if not s:
        return None

    # Handle European decimal format (e.g., 1.234,56) vs US (1,234.56)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 2 and len(parts) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    try:
        val = float(s)
    except ValueError:
        return None
    if val != val or val == float("inf") or val == float("-inf"):
        return None
    return round(-val if negative else val, 4)


def parse_date(value: Any) -> Optional[str]:
    """Normalize common invoice date strings to YYYY-MM-DD, returning None if ambiguous/invalid."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    # ISO YYYY-MM-DD or YYYY/MM/DD
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    # Text month: "January 15, 2025" or "15 Jan 2025"
    m = re.search(r"\b([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})\b", s)
    if m and m.group(1).lower() in _MONTHS:
        mo, d, y = _MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3,9}),?\s+(\d{4})\b", s)
    if m and m.group(2).lower() in _MONTHS:
        d, mo, y = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    # Numeric MM/DD/YYYY or DD/MM/YYYY
    m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        # Prefer MM/DD/YYYY unless first number > 12
        if a > 12 and 1 <= b <= 12:
            d, mo = a, b
        elif b > 12 and 1 <= a <= 12:
            mo, d = a, b
        else:
            mo, d = a, b
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    return None


def detect_currency(text: str) -> Tuple[Optional[str], float]:
    """Detect ISO currency code from explicit codes or currency symbols."""
    if not text:
        return None, 0.0
    # Explicit currency label
    m = re.search(r"\bCurrency\s*[:#-]?\s*([A-Z]{3})\b", text, re.IGNORECASE)
    if m and m.group(1).upper() in _CURRENCY_CODES:
        return m.group(1).upper(), 0.96

    # Standalone ISO code near amounts
    code_hits = re.findall(r"\b(USD|EUR|GBP|CAD|AUD|JPY|BDT|INR|CHF|SGD|NZD|AED)\b", text)
    if code_hits:
        return code_hits[0], 0.92

    # Specific multi-char codes
    if re.search(r"\bUS\s*\$", text):
        return "USD", 0.90
    if re.search(r"\bCA\s*\$", text):
        return "CAD", 0.90
    if re.search(r"\bAU\s*\$", text):
        return "AUD", 0.90

    for sym, code in _CURRENCY_SYMBOLS.items():
        if sym in text:
            return code, 0.85 if sym != "$" else 0.80

    return None, 0.0


def _clean_text_val(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    val = re.sub(r"\s+", " ", val).strip(" :;,-|\t")
    if not val or val.lower() in {"n/a", "na", "none", "null", "unknown", "tbd"}:
        return None
    return val[:250]


def _normalize_llm_payload(payload: Dict[str, Any], method: str) -> ExtractedInvoiceData:
    """Validate and coerce raw JSON from an LLM without inventing missing fields."""
    inv = ExtractedInvoiceData(extraction_method=method)
    inv.invoice_number = _clean_text_val(str(payload["invoice_number"])) if payload.get("invoice_number") else None
    raw_date = payload.get("invoice_date")
    inv.invoice_date = parse_date(raw_date) if raw_date else None
    inv.supplier_name = _clean_text_val(str(payload["supplier_name"])) if payload.get("supplier_name") else None
    inv.customer_name = _clean_text_val(str(payload["customer_name"])) if payload.get("customer_name") else None
    inv.subtotal = parse_number(payload.get("subtotal"))
    inv.tax = parse_number(payload.get("tax"))
    inv.total = parse_number(payload.get("total"))

    curr = payload.get("currency")
    if curr:
        curr_up = str(curr).strip().upper()
        inv.currency = curr_up if curr_up in _CURRENCY_CODES else _CURRENCY_SYMBOLS.get(str(curr).strip())

    raw_items = payload.get("line_items") or []
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            desc = _clean_text_val(str(item["description"])) if item.get("description") else None
            qty = parse_number(item.get("quantity"))
            up = parse_number(item.get("unit_price"))
            amt = parse_number(item.get("amount"))
            if desc or qty is not None or amt is not None:
                inv.line_items.append(ExtractedLineItemData(desc, qty, up, amt))

    raw_confs = payload.get("field_confidences") or {}
    uncertain = list(payload.get("uncertain_fields") or [])
    for f in CORE_FIELDS:
        val = getattr(inv, f)
        if val is None:
            inv.field_confidences[f] = 0.0
            if f not in uncertain:
                uncertain.append(f)
        else:
            c = parse_number(raw_confs.get(f))
            inv.field_confidences[f] = max(0.0, min(1.0, c if c is not None else 0.85))

    inv.uncertain_fields = uncertain
    return inv


# ---------------------------- Optional LLM Calls ---------------------------- #

def _extract_json_block(raw_text: str) -> Optional[Dict[str, Any]]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


def _call_gemini(prompt: str, settings) -> Optional[Dict[str, Any]]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
    )
    body = {
        "systemInstruction": {"parts": [{"text": EXTRACTION_SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        resp = client.post(url, json=body)
        resp.raise_for_status()
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return _extract_json_block(text)


def _call_openai(prompt: str, settings) -> Optional[Dict[str, Any]]:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}
    body = {
        "model": settings.OPENAI_MODEL,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        resp = client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        return _extract_json_block(text)


def _call_anthropic(prompt: str, settings) -> Optional[Dict[str, Any]]:
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": settings.ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": settings.ANTHROPIC_MODEL,
        "max_tokens": 2048,
        "temperature": 0.0,
        "system": EXTRACTION_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        resp = client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        text = data["content"][0]["text"]
        return _extract_json_block(text)


def get_active_llm_provider() -> str:
    settings = get_settings()
    pref = settings.LLM_PROVIDER.lower()
    if pref == "heuristic":
        return "heuristic_local"
    if pref in ("auto", "gemini") and settings.GEMINI_API_KEY:
        return "llm_gemini"
    if pref in ("auto", "openai") and settings.OPENAI_API_KEY:
        return "llm_openai"
    if pref in ("auto", "anthropic") and settings.ANTHROPIC_API_KEY:
        return "llm_anthropic"
    return "heuristic_local"


def _try_llm_extraction(text: str, filename: str, file_type: str) -> Optional[ExtractedInvoiceData]:
    settings = get_settings()
    provider = get_active_llm_provider()
    if provider == "heuristic_local":
        return None

    # Truncate huge documents sensibly while keeping header + footer (totals)
    trimmed = text
    if len(text) > 18000:
        trimmed = text[:12000] + "\n\n... [middle truncated] ...\n\n" + text[-6000:]

    prompt = EXTRACTION_USER_TEMPLATE.format(filename=filename, file_type=file_type, text=trimmed)
    try:
        if provider == "llm_gemini":
            parsed = _call_gemini(prompt, settings)
        elif provider == "llm_openai":
            parsed = _call_openai(prompt, settings)
        elif provider == "llm_anthropic":
            parsed = _call_anthropic(prompt, settings)
        else:
            return None
        if parsed:
            return _normalize_llm_payload(parsed, method=provider)
    except Exception as exc:
        logger.warning("LLM extraction (%s) failed for %s; falling back to local extractor: %s", provider, filename, exc)
    return None


# ---------------------------- Deterministic Local Extractor ---------------------------- #

_INV_NUM_PATTERNS = [
    r"(?:invoice|inv|bill|receipt)\s*(?:number|num|no\.?|#|id)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-/_]{2,32})",
    r"\b(?:inv|invoice)[\s\-_#]+([A-Z]{2,5}[-/]?\d{3,10}|\d{4,}[-/]?\d*)\b",
    r"(?:ref|reference)\s*(?:no\.?|#|number)\s*[:#\-]?\s*(INV[A-Z0-9\-/_]{2,24})",
]

_DATE_PATTERNS = [
    r"(?:invoice\s*date|inv\.?\s*date|date\s*of\s*issue|issue\s*date|billing\s*date|date)\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})",
]

_SUPPLIER_PATTERNS = [
    r"(?:supplier|vendor|from|seller|issued\s*by|billed\s*by)\s*[:\-]\s*([^\n|]{2,120})",
]

_CUSTOMER_PATTERNS = [
    r"(?:bill\s*to|billed\s*to|customer|client|buyer|sold\s*to|ship\s*to)\s*[:\-]?\s*\n?\s*([^\n|]{2,120})",
]

_NON_NAME_WORDS = re.compile(
    r"^(?:invoice|tax invoice|receipt|bill|date|page|description|qty|quantity|amount|total|subtotal|unit price|bill to|from|vendor|supplier|due date|payment|terms|po number|customer|item|#|\d)",
    re.IGNORECASE,
)

_ADDRESS_HINT = re.compile(
    r"\b(street|st\.|ave|avenue|road|rd\.|blvd|suite|floor|box|city|state|zip|\d{5}|phone|tel|email|@|www\.|http)\b",
    re.IGNORECASE,
)

_NUM_TOKEN = r"[\(\-]?\s*(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*\d{1,3}(?:[,\s]\d{3})*(?:\.\d{1,2})?\)?|[\(\-]?\s*(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*\d+(?:\.\d{1,2})?\)?"


def _clean_ocr_label_noise(line: str) -> str:
    """Fix minor spacing/OCR artifacts inside lines."""
    return re.sub(r"\s+", " ", line).strip()


def _extract_labeled_amount(lines: List[str], label_regex: str, exclude_regex: Optional[str] = None) -> Tuple[Optional[float], float]:
    """Find the last matching labeled monetary line (also checks next line for column-ordered PDFs)."""
    rx = re.compile(label_regex, re.IGNORECASE)
    ex_rx = re.compile(exclude_regex, re.IGNORECASE) if exclude_regex else None
    num_rx = re.compile(r"\(?-?\s*(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*\d+(?:,\d{3})*(?:\.\d{2})?\)?")
    matches: List[Tuple[float, float]] = []

    for idx, line in enumerate(lines):
        if ex_rx and ex_rx.search(line):
            continue
        m = rx.search(line)
        if not m:
            continue
        tail = line[m.end():]
        # Remove percentage expressions like "(10%)" or "8.5%"
        tail_clean = re.sub(r"\(?\s*\d+(?:\.\d+)?\s*%\s*\)?", " ", tail)
        nums = [n.strip() for n in num_rx.findall(tail_clean) if re.search(r"\d", n)]
        if not nums and idx + 1 < len(lines):
            # Look one line ahead when label and value are separated onto adjacent lines
            nxt = lines[idx + 1].strip()
            if re.match(r"^\(?-?\s*(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*\d+(?:,\d{3})*(?:\.\d{1,2})?\)?$", nxt):
                nums = [nxt]
        if nums:
            val = parse_number(nums[-1])
            if val is not None:
                # Higher confidence when there's a decimal or currency symbol
                has_fmt = "." in nums[-1] or any(c in nums[-1] for c in "$€£¥₹৳")
                matches.append((val, 0.93 if has_fmt else 0.80))

    if not matches:
        return None, 0.0
    return matches[-1]


def _extract_line_items_from_text(lines: List[str]) -> List[ExtractedLineItemData]:
    """Extract tabular line items between an items header and subtotal/total summary."""
    items: List[ExtractedLineItemData] = []
    in_table = False
    header_rx = re.compile(r"\b(description|item|service|product)\b.*\b(qty|quantity|hours|units|price|rate|amount|total)\b", re.IGNORECASE)
    stop_rx = re.compile(r"^\s*(sub[\s\-]?total|subtotal|tax|vat|gst|discount|shipping|grand\s*total|total\s*due|amount\s*due|balance\s*due|total\b|notes|terms|thank\s+you|payment\s+info|--- page break)", re.IGNORECASE)

    # Row patterns:
    # 1) desc  qty  unit_price  amount
    row_4_rx = re.compile(
        r"^(?P<desc>.+?)\s{2,}(?P<qty>\d+(?:\.\d+)?)\s+(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*(?P<up>-?\d+(?:,\d{3})*(?:\.\d{1,2})?)\s+(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*(?P<amt>-?\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*$"
    )
    # 2) desc (single/mixed spaces) qty  unit_price  amount (requires decimals on unit_price and amount)
    row_4_tight = re.compile(
        r"^(?P<desc>[A-Za-z].+?)\s+(?P<qty>\d+(?:\.\d+)?)\s+(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*(?P<up>-?\d+(?:,\d{3})*\.\d{2})\s+(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*(?P<amt>-?\d+(?:,\d{3})*\.\d{2})\s*$"
    )
    # 3) Receipt style: desc  amount
    row_2_rx = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-/&().,']{2,80}?)\s{2,}(?:[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*(?P<amt>-?\d+(?:,\d{3})*\.\d{2})\s*$"
    )

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if header_rx.search(line):
            in_table = True
            continue
        if in_table and stop_rx.search(line):
            # Could resume on next page of multi-page invoice
            in_table = False
            continue
        if stop_rx.search(line):
            continue

        # Normalize pipe separators (from PDF tables or OCR) into wide spaces
        normalized = re.sub(r"\s*\|\s*", "    ", line)
        # Skip obvious metadata lines
        if re.match(r"^(invoice|date|due|bill|from|vendor|supplier|customer|client|address|phone|email|tax\s*id|po\b|page\s*\d)", normalized, re.IGNORECASE):
            continue

        m = row_4_rx.match(normalized) or row_4_tight.match(normalized)
        if m:
            desc = _clean_text_val(m.group("desc"))
            qty = parse_number(m.group("qty"))
            up = parse_number(m.group("up"))
            amt = parse_number(m.group("amt"))
            if desc and amt is not None:
                items.append(ExtractedLineItemData(desc, qty, up, amt))
            continue

        if in_table:
            # Handle OCR where columns are separated by single spaces or multi-line gaps
            m2 = row_2_rx.match(normalized)
            if m2:
                desc = _clean_text_val(m2.group("desc"))
                amt = parse_number(m2.group("amt"))
                if desc and amt is not None:
                    items.append(ExtractedLineItemData(desc, 1.0, amt, amt))

    return items


def _extract_supplier_and_customer(raw_lines: List[str]) -> Tuple[Optional[str], float, Optional[str], float]:
    supplier: Optional[str] = None
    sup_conf = 0.0
    customer: Optional[str] = None
    cust_conf = 0.0

    # Strip page/frame/image/sheet markers
    lines = [
        ln.strip()
        for ln in raw_lines
        if ln.strip()
        and not ln.strip().startswith(("[Page ", "[Frame ", "[Image ", "[Sheet:", "[CSV:"))
        and not ln.strip().startswith("---")
    ]

    for i, line in enumerate(lines[:35]):
        if not supplier:
            for pat in _SUPPLIER_PATTERNS:
                m = re.match(pat, line, re.IGNORECASE)
                if m:
                    cand = _clean_text_val(m.group(1))
                    if cand and len(cand) >= 2:
                        supplier = cand
                        sup_conf = 0.90
                        break
        if not customer:
            m = re.match(r"^(?:bill\s*to|billed\s*to|customer|client|buyer|sold\s*to)\s*[:\-]?\s*(.*)$", line, re.IGNORECASE)
            if m:
                inline = _clean_text_val(m.group(1))
                # Handle side-by-side layout like "Bill To: Acme Corp    Invoice Date: ..."
                if inline:
                    inline = re.split(r"\s{3,}|\b(?:invoice|date|due|po\s*#)\b", inline, flags=re.IGNORECASE)[0].strip()
                    inline = _clean_text_val(inline)
                if inline and len(inline) >= 2 and not _ADDRESS_HINT.search(inline):
                    customer = inline
                    cust_conf = 0.89
                elif i + 1 < len(lines):
                    nxt = re.split(r"\s{3,}", lines[i + 1])[0].strip()
                    nxt = _clean_text_val(nxt)
                    if nxt and not _NON_NAME_WORDS.search(nxt) and len(nxt) >= 2:
                        customer = nxt
                        cust_conf = 0.84

    # Fallback for supplier: first clean company-like header line at top of document
    if not supplier:
        for line in lines[:8]:
            first_col = re.split(r"\s{3,}", line)[0].strip()
            if (
                2 <= len(first_col) <= 80
                and not _NON_NAME_WORDS.search(first_col)
                and not _ADDRESS_HINT.search(first_col)
                and not re.match(r"^[\d\W]+$", first_col)
            ):
                # Prefer lines containing company suffixes or title case
                has_suffix = bool(re.search(r"\b(inc|llc|ltd|corp|co\.|company|technologies|solutions|services|group|systems|partners|labs|corp\.|limited)\b", first_col, re.IGNORECASE))
                supplier = _clean_text_val(first_col)
                sup_conf = 0.85 if has_suffix else 0.72
                break

    return supplier, sup_conf, customer, cust_conf


def extract_invoice_from_text(text: str, filename: str = "", file_type: str = "pdf", ocr_confidence: Optional[float] = None) -> ExtractedInvoiceData:
    """Extract structured invoice data from raw text (LLM if configured, else deterministic)."""
    llm_result = _try_llm_extraction(text, filename, file_type)
    if llm_result is not None:
        return llm_result

    inv = ExtractedInvoiceData(extraction_method="heuristic_local")
    raw_lines = text.splitlines()
    clean_lines = [_clean_ocr_label_noise(ln) for ln in raw_lines if ln.strip()]

    # Confidence penalty multiplier when OCR confidence is low
    ocr_factor = 1.0
    if ocr_confidence is not None and ocr_confidence < 0.85:
        ocr_factor = max(0.55, ocr_confidence / 0.90)

    # 1. Invoice Number
    for pat in _INV_NUM_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            cand = m.group(1).strip(" .,:;")
            # Reject false positives like "DATE" or pure short noise words
            if len(cand) >= 3 and re.search(r"\d", cand) and cand.upper() not in {"DATE", "TOTAL", "PAGE", "USD", "EUR"}:
                inv.invoice_number = cand
                inv.field_confidences["invoice_number"] = round(0.93 * ocr_factor, 3)
                break

    # 2. Invoice Date
    for pat in _DATE_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            parsed = parse_date(m.group(1))
            if parsed:
                inv.invoice_date = parsed
                inv.field_confidences["invoice_date"] = round(0.92 * ocr_factor, 3)
                break

    # 3. Supplier & Customer
    supplier, sup_c, customer, cust_c = _extract_supplier_and_customer(raw_lines)
    if supplier:
        inv.supplier_name = supplier
        inv.field_confidences["supplier_name"] = round(sup_c * ocr_factor, 3)
    if customer:
        inv.customer_name = customer
        inv.field_confidences["customer_name"] = round(cust_c * ocr_factor, 3)

    # 4. Currency
    currency, curr_c = detect_currency(text)
    if currency:
        inv.currency = currency
        inv.field_confidences["currency"] = round(curr_c * ocr_factor, 3)

    # 5. Subtotal / Tax / Total (never invent missing values!)
    subtotal, sub_c = _extract_labeled_amount(
        clean_lines,
        r"\b(?:sub[\s\-]?total|subtotal|net\s*amount|amount\s*before\s*tax)\b\s*[:\-]?",
    )
    if subtotal is not None:
        inv.subtotal = subtotal
        inv.field_confidences["subtotal"] = round(sub_c * ocr_factor, 3)

    tax, tax_c = _extract_labeled_amount(
        clean_lines,
        r"\b(?:sales\s*tax|tax|vat|gst)\b(?:\s*\([^)]{0,20}\)|\s*\d+(?:\.\d+)?%?)?\s*[:\-]?",
        exclude_regex=r"\b(?:tax\s*id|tax\s*no|tax\s*number|tax\s*invoice|vat\s*no|vat\s*id|before\s*tax|excl\.?\s*tax|tin)\b",
    )
    if tax is not None:
        inv.tax = tax
        inv.field_confidences["tax"] = round(tax_c * ocr_factor, 3)

    total, tot_c = _extract_labeled_amount(
        clean_lines,
        r"\b(?:grand\s*total|total\s*due|amount\s*due|balance\s*due|invoice\s*total|total\s*amount|total)\b\s*[:\-]?",
        exclude_regex=r"\b(?:sub[\s\-]?total|subtotal|total\s*items|total\s*qty|total\s*quantity|total\s*lines)\b",
    )
    if total is not None:
        inv.total = total
        inv.field_confidences["total"] = round(tot_c * ocr_factor, 3)

    # 6. Line items (pass raw lines preserving column spacing)
    inv.line_items = _extract_line_items_from_text(raw_lines)

    # 7. Populate missing confidences and uncertain_fields explicitly
    for f in CORE_FIELDS:
        if getattr(inv, f) is None:
            inv.field_confidences[f] = 0.0
            inv.uncertain_fields.append(f)
        elif inv.field_confidences.get(f, 0.0) < 0.72:
            inv.uncertain_fields.append(f)

    return inv


# ---------------------------- Structured Spreadsheet Extraction ---------------------------- #

_COL_ALIASES: Dict[str, List[str]] = {
    "invoice_number": ["invoice_number", "invoice number", "invoice_no", "invoice no", "inv_no", "inv no", "inv#", "invoice #", "invoice_id", "invoice id"],
    "invoice_date": ["invoice_date", "invoice date", "inv_date", "date", "issue_date", "issue date", "billing_date"],
    "supplier_name": ["supplier_name", "supplier name", "supplier", "vendor_name", "vendor name", "vendor", "seller", "merchant", "from"],
    "customer_name": ["customer_name", "customer name", "customer", "client_name", "client name", "client", "buyer", "bill_to", "bill to"],
    "subtotal": ["subtotal", "sub_total", "sub total", "net_amount", "net amount", "amount_excl_tax", "base_amount"],
    "tax": ["tax", "tax_amount", "tax amount", "vat", "vat_amount", "gst", "sales_tax"],
    "total": ["total", "total_amount", "total amount", "grand_total", "grand total", "amount_due", "gross_amount", "invoice_total"],
    "currency": ["currency", "curr", "ccy", "currency_code"],
    "description": ["description", "item", "item_description", "service", "product", "line_description", "details"],
    "quantity": ["quantity", "qty", "units", "hours", "count"],
    "unit_price": ["unit_price", "unit price", "price", "rate", "unit_cost"],
    "amount": ["amount", "line_total", "line total", "line_amount", "ext_price", "extended_price"],
}


def _match_column(headers: List[str], field_key: str) -> Optional[str]:
    aliases = _COL_ALIASES.get(field_key, [])
    norm_headers = {re.sub(r"[^a-z0-9]+", " ", h.lower()).strip(): h for h in headers}
    for alias in aliases:
        norm_alias = re.sub(r"[^a-z0-9]+", " ", alias.lower()).strip()
        if norm_alias in norm_headers:
            return norm_headers[norm_alias]
    # Substring fallback for non-ambiguous headers
    for alias in aliases:
        if len(alias) < 4:
            continue
        norm_alias = re.sub(r"[^a-z0-9]+", " ", alias.lower()).strip()
        for nh, orig in norm_headers.items():
            if norm_alias in nh:
                return orig
    return None


def extract_invoices_from_sheets(sheets: List[SheetResult], filename: str = "") -> List[ExtractedInvoiceData]:
    """
    Extract one or more structured invoices from multi-sheet Excel/CSV files.
    Supports:
    - Ledger tables (one row per invoice)
    - Multi-sheet workbooks with an Invoices summary sheet + a Line Items sheet
    - Single-invoice spreadsheet templates (falls back to text extractor)
    """
    by_invoice_num: Dict[str, ExtractedInvoiceData] = {}
    invoices_list: List[ExtractedInvoiceData] = []
    line_item_rows: List[Tuple[str, ExtractedLineItemData]] = []

    for sheet in sheets:
        if not sheet.headers or not sheet.rows:
            continue

        col_map = {k: _match_column(sheet.headers, k) for k in _COL_ALIASES}
        is_line_item_sheet = bool(
            (col_map["description"] or col_map["quantity"] or col_map["unit_price"])
            and not (col_map["subtotal"] or col_map["tax"] or col_map["total"])
        )

        if is_line_item_sheet and col_map["invoice_number"]:
            for row in sheet.rows:
                inv_num = _clean_text_val(str(row.get(col_map["invoice_number"]))) if row.get(col_map["invoice_number"]) is not None else None
                if not inv_num:
                    continue
                li = ExtractedLineItemData(
                    description=_clean_text_val(str(row.get(col_map["description"]))) if col_map["description"] and row.get(col_map["description"]) is not None else None,
                    quantity=parse_number(row.get(col_map["quantity"])) if col_map["quantity"] else None,
                    unit_price=parse_number(row.get(col_map["unit_price"])) if col_map["unit_price"] else None,
                    amount=parse_number(row.get(col_map["amount"])) if col_map["amount"] else None,
                )
                line_item_rows.append((inv_num.upper(), li))
            continue

        # Invoice summary / ledger sheet
        has_invoice_cols = sum(
            1 for k in ("invoice_number", "supplier_name", "subtotal", "tax", "total") if col_map[k]
        ) >= 2
        if not has_invoice_cols:
            continue

        for row in sheet.rows:
            inv = ExtractedInvoiceData(page_number=sheet.sheet_index, extraction_method="spreadsheet_structured")
            if col_map["invoice_number"] and row.get(col_map["invoice_number"]) is not None:
                inv.invoice_number = _clean_text_val(str(row.get(col_map["invoice_number"])))
            if col_map["invoice_date"] and row.get(col_map["invoice_date"]) is not None:
                inv.invoice_date = parse_date(row.get(col_map["invoice_date"]))
            if col_map["supplier_name"] and row.get(col_map["supplier_name"]) is not None:
                inv.supplier_name = _clean_text_val(str(row.get(col_map["supplier_name"])))
            if col_map["customer_name"] and row.get(col_map["customer_name"]) is not None:
                inv.customer_name = _clean_text_val(str(row.get(col_map["customer_name"])))
            if col_map["subtotal"]:
                inv.subtotal = parse_number(row.get(col_map["subtotal"]))
            if col_map["tax"]:
                inv.tax = parse_number(row.get(col_map["tax"]))
            if col_map["total"]:
                inv.total = parse_number(row.get(col_map["total"]))
            if col_map["currency"] and row.get(col_map["currency"]) is not None:
                raw_c = str(row.get(col_map["currency"])).strip().upper()
                inv.currency = raw_c if raw_c in _CURRENCY_CODES else _CURRENCY_SYMBOLS.get(raw_c)

            # Skip totally blank/summary rows with no invoice number and no amounts
            if not inv.invoice_number and inv.total is None and inv.supplier_name is None:
                continue

            # If line item columns exist on the same sheet, attach line item
            if col_map["description"] and row.get(col_map["description"]) is not None:
                inv.line_items.append(
                    ExtractedLineItemData(
                        description=_clean_text_val(str(row.get(col_map["description"]))),
                        quantity=parse_number(row.get(col_map["quantity"])) if col_map["quantity"] else None,
                        unit_price=parse_number(row.get(col_map["unit_price"])) if col_map["unit_price"] else None,
                        amount=parse_number(row.get(col_map["amount"])) if col_map["amount"] else None,
                    )
                )

            # Populate confidences & uncertain fields
            for f in CORE_FIELDS:
                if getattr(inv, f) is not None:
                    inv.field_confidences[f] = 0.98
                else:
                    inv.field_confidences[f] = 0.0
                    inv.uncertain_fields.append(f)

            if inv.invoice_number:
                by_invoice_num[inv.invoice_number.upper()] = inv
            invoices_list.append(inv)

    # Link line items from separate sheet to matching invoices
    for inv_key, li in line_item_rows:
        if inv_key in by_invoice_num:
            by_invoice_num[inv_key].line_items.append(li)

    # Fallback: if no tabular invoices matched, run text extraction on combined sheet text
    if not invoices_list:
        combined = "\n".join(s.raw_text for s in sheets if s.raw_text)
        if combined.strip():
            invoices_list.append(extract_invoice_from_text(combined, filename=filename, file_type="spreadsheet"))

    return invoices_list
