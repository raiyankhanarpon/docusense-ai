"""Hybrid search engine: SQLite FTS5 keyword search + vector cosine semantic search (with RRF fusion)."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
from typing import Dict, List, Optional, Tuple

import httpx
import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Document, DocumentEmbedding

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Lightweight domain synonyms to enrich local semantic vectors when no external embedding API is configured
_DOMAIN_CONCEPTS: Dict[str, List[str]] = {
    "cloud": ["aws", "azure", "gcp", "hosting", "server", "compute", "storage", "infrastructure", "saas", "cloud"],
    "software": ["license", "subscription", "saas", "api", "platform", "software", "app", "seat", "support"],
    "hardware": ["laptop", "monitor", "server", "device", "equipment", "workstation", "hardware", "macbook", "rack"],
    "consulting": ["advisory", "consulting", "professional", "engineering", "audit", "implementation", "hours", "retainer"],
    "logistics": ["freight", "shipping", "delivery", "courier", "transport", "cargo", "logistics", "warehouse"],
    "marketing": ["advertising", "campaign", "seo", "media", "design", "branding", "marketing", "ads"],
    "office": ["supplies", "stationery", "furniture", "utilities", "internet", "rent", "office", "catering"],
    "receipt": ["receipt", "coffee", "meal", "restaurant", "hotel", "travel", "uber", "flight", "taxi"],
    "tax": ["tax", "vat", "gst", "sales tax", "duty", "levy"],
    "overdue": ["due", "overdue", "balance", "outstanding", "payable", "late"],
}

_TOKEN_TO_CONCEPT: Dict[str, str] = {}
for concept, terms in _DOMAIN_CONCEPTS.items():
    for t in terms:
        _TOKEN_TO_CONCEPT[t] = concept


def _hash_feature(feature: str, dim: int) -> Tuple[int, float]:
    h = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(h, "little")
    idx = val % dim
    sign = 1.0 if ((val >> 32) & 1) == 0 else -1.0
    return idx, sign


def local_embed_text(content: str, dim: int = 384) -> List[float]:
    """
    Deterministic zero-dependency semantic embedding using signed feature hashing over:
    - word unigrams (weight 1.0)
    - word bigrams (weight 0.8)
    - character 3–4 grams for OCR typo resilience (weight 0.45)
    - expanded financial domain concepts (weight 1.35)
    Produces an L2-normalized vector suitable for cosine similarity search.
    """
    vec = np.zeros(dim, dtype=np.float32)
    tokens = _TOKEN_RE.findall(content.lower())
    if not tokens:
        return vec.tolist()

    # Sublinear TF counts
    word_counts: Dict[str, int] = {}
    for t in tokens:
        if len(t) <= 1:
            continue
        word_counts[t] = word_counts.get(t, 0) + 1

    for tok, cnt in word_counts.items():
        w = 1.0 + math.log(cnt)
        idx, sign = _hash_feature(f"w:{tok}", dim)
        vec[idx] += sign * w

        # Concept expansion for semantic recall ("hosting" <-> "cloud" <-> "aws")
        concept = _TOKEN_TO_CONCEPT.get(tok)
        if concept:
            c_idx, c_sign = _hash_feature(f"c:{concept}", dim)
            vec[c_idx] += c_sign * (w * 1.35)

        # Character n-grams for fuzzy/OCR match
        if len(tok) >= 4:
            for n in (3, 4):
                for i in range(len(tok) - n + 1):
                    gram = tok[i : i + n]
                    g_idx, g_sign = _hash_feature(f"g:{gram}", dim)
                    vec[g_idx] += g_sign * (0.28 * math.sqrt(cnt))

    # Word bigrams
    for i in range(len(tokens) - 1):
        bg = f"b:{tokens[i]}_{tokens[i+1]}"
        idx, sign = _hash_feature(bg, dim)
        vec[idx] += sign * 0.75

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


def _try_api_embedding(content: str) -> Optional[Tuple[List[float], str]]:
    settings = get_settings()
    pref = settings.EMBEDDING_PROVIDER.lower()
    if pref == "local":
        return None
    snippet = content[:8000]
    try:
        if pref in ("auto", "openai") and settings.OPENAI_API_KEY:
            resp = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                json={"model": settings.OPENAI_EMBEDDING_MODEL, "input": snippet},
                timeout=15,
            )
            resp.raise_for_status()
            emb = resp.json()["data"][0]["embedding"]
            return emb, settings.OPENAI_EMBEDDING_MODEL
        if pref in ("auto", "gemini") and settings.GEMINI_API_KEY:
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/text-embedding-004:embedContent?key={settings.GEMINI_API_KEY}",
                json={"content": {"parts": [{"text": snippet}]}},
                timeout=15,
            )
            resp.raise_for_status()
            emb = resp.json()["embedding"]["values"]
            return emb, "gemini-text-embedding-004"
    except Exception as exc:
        logger.warning("API embedding failed, falling back to local embedder: %s", exc)
    return None


def compute_embedding(content: str) -> Tuple[List[float], str]:
    api_res = _try_api_embedding(content)
    if api_res is not None:
        return api_res
    settings = get_settings()
    return local_embed_text(content, dim=settings.EMBEDDING_DIM), "local-tfidf-concept-hash-v1"


def index_document(db: Session, doc: Document) -> None:
    """Update FTS5 keyword index and semantic vector embeddings for a document."""
    inv_numbers = " ".join(inv.invoice_number for inv in doc.invoices if inv.invoice_number)
    suppliers = " ".join(inv.supplier_name for inv in doc.invoices if inv.supplier_name)
    customers = " ".join(inv.customer_name for inv in doc.invoices if inv.customer_name)
    line_descs = " ".join(
        li.description for inv in doc.invoices for li in inv.line_items if li.description
    )
    combined_content = " ".join(
        filter(None, [doc.filename, inv_numbers, suppliers, customers, line_descs, doc.raw_text])
    )[:100000]

    # 1. Update SQLite FTS5
    if db.bind and db.bind.dialect.name == "sqlite":
        db.execute(text("DELETE FROM documents_fts WHERE document_id = :did"), {"did": doc.id})
        db.execute(
            text(
                """
                INSERT INTO documents_fts (document_id, filename, invoice_numbers, suppliers, customers, content)
                VALUES (:did, :filename, :inv_numbers, :suppliers, :customers, :content)
                """
            ),
            {
                "did": doc.id,
                "filename": doc.filename,
                "inv_numbers": inv_numbers,
                "suppliers": suppliers,
                "customers": customers,
                "content": combined_content,
            },
        )

    # 2. Update Semantic Embeddings (chunked for long documents)
    db.query(DocumentEmbedding).filter(DocumentEmbedding.document_id == doc.id).delete()
    chunk_size = 1800
    chunks: List[str] = []
    # Chunk 0 always summarizes structured identity + header for strong recall
    summary_chunk = f"Filename: {doc.filename}\nInvoice Numbers: {inv_numbers}\nSuppliers: {suppliers}\nCustomers: {customers}\nItems: {line_descs}\n{doc.raw_text[:1000]}"
    chunks.append(summary_chunk)

    # Additional chunks for long documents (capped to 12 chunks for speed on 1000-page PDFs)
    if len(doc.raw_text) > 1000:
        for start in range(1000, min(len(doc.raw_text), 1000 + chunk_size * 11), chunk_size):
            chunks.append(doc.raw_text[start : start + chunk_size])

    for idx, ch in enumerate(chunks):
        vec, model_name = compute_embedding(ch)
        db.add(
            DocumentEmbedding(
                document_id=doc.id,
                chunk_index=idx,
                chunk_text=ch[:2000],
                embedding_json=json.dumps(vec),
                model_name=model_name,
            )
        )
    db.flush()


def remove_document_index(db: Session, document_id: str) -> None:
    if db.bind and db.bind.dialect.name == "sqlite":
        db.execute(text("DELETE FROM documents_fts WHERE document_id = :did"), {"did": document_id})
    db.query(DocumentEmbedding).filter(DocumentEmbedding.document_id == document_id).delete()
    db.flush()


def _build_fts_query(raw_query: str) -> str:
    tokens = _TOKEN_RE.findall(raw_query.lower())
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"*' for t in tokens[:12])


def _extract_snippet(text_blob: str, query: str, max_len: int = 180) -> str:
    if not text_blob:
        return ""
    clean = re.sub(r"\s+", " ", text_blob).strip()
    if not query:
        return clean[:max_len]
    tokens = _TOKEN_RE.findall(query.lower())
    lower = clean.lower()
    pos = -1
    for t in tokens:
        p = lower.find(t)
        if p != -1:
            pos = p
            break
    if pos == -1:
        return clean[:max_len]
    start = max(0, pos - 60)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return 0.0
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def search_documents(
    db: Session,
    query: str = "",
    mode: str = "hybrid",
    file_type: Optional[str] = None,
    status: Optional[str] = None,
    supplier: Optional[str] = None,
    currency: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_total: Optional[float] = None,
    max_total: Optional[float] = None,
    needs_review: Optional[bool] = None,
    limit: int = 30,
) -> Tuple[List[Dict], int]:
    """Execute keyword, semantic, or hybrid (RRF) search with structured filters."""
    start_t = time.perf_counter()
    mode = (mode or "hybrid").lower()
    if mode not in ("keyword", "semantic", "hybrid"):
        mode = "hybrid"

    # Base SQL filter
    docs_q = db.query(Document)
    if file_type:
        docs_q = docs_q.filter(Document.file_type == file_type.lower())
    if status:
        docs_q = docs_q.filter(Document.status == status.lower())
    if needs_review is not None:
        docs_q = docs_q.filter(Document.needs_review == needs_review)

    candidates = docs_q.order_by(Document.created_at.desc()).all()

    # Apply invoice-level structured filters
    filtered_docs: Dict[str, Document] = {}
    for d in candidates:
        if any(x is not None and x != "" for x in (supplier, currency, date_from, date_to, min_total, max_total)):
            inv_ok = False
            for inv in d.invoices:
                if supplier and (not inv.supplier_name or supplier.lower() not in inv.supplier_name.lower()):
                    continue
                if currency and (not inv.currency or inv.currency.upper() != currency.upper()):
                    continue
                if date_from and (not inv.invoice_date or inv.invoice_date < date_from):
                    continue
                if date_to and (not inv.invoice_date or inv.invoice_date > date_to):
                    continue
                if min_total is not None and (inv.total is None or inv.total < min_total):
                    continue
                if max_total is not None and (inv.total is None or inv.total > max_total):
                    continue
                inv_ok = True
                break
            if not inv_ok:
                continue
        filtered_docs[d.id] = d

    if not query.strip():
        results = [
            {
                "document": d,
                "score": 1.0,
                "keyword_score": 0.0,
                "semantic_score": 0.0,
                "snippet": _extract_snippet(d.raw_text, ""),
                "match_reason": "filter",
            }
            for d in list(filtered_docs.values())[:limit]
        ]
        took_ms = int((time.perf_counter() - start_t) * 1000)
        return results, took_ms

    # Keyword scoring via SQLite FTS5
    keyword_scores: Dict[str, float] = {}
    if mode in ("keyword", "hybrid") and db.bind and db.bind.dialect.name == "sqlite":
        fts_q = _build_fts_query(query)
        if fts_q:
            try:
                rows = db.execute(
                    text(
                        """
                        SELECT document_id, bm25(documents_fts, 2.0, 5.0, 4.0, 3.0, 1.0) AS rank
                        FROM documents_fts
                        WHERE documents_fts MATCH :q
                        ORDER BY rank
                        LIMIT 200
                        """
                    ),
                    {"q": fts_q},
                ).fetchall()
                for doc_id, bm25_rank in rows:
                    if doc_id in filtered_docs:
                        # bm25 returns negative values (more negative = better)
                        norm_score = 1.0 / (1.0 + math.exp(float(bm25_rank) * 0.25))
                        keyword_scores[doc_id] = round(norm_score, 4)
            except Exception as exc:
                logger.debug("FTS5 query fallback for '%s': %s", query, exc)

        # Substring fallback boost for exact invoice numbers/symbols
        q_low = query.lower().strip()
        for doc_id, d in filtered_docs.items():
            hay = f"{d.filename} {d.raw_text[:4000]}".lower()
            if q_low in hay and doc_id not in keyword_scores:
                keyword_scores[doc_id] = 0.65

    # Semantic scoring via cosine similarity against stored chunk embeddings
    semantic_scores: Dict[str, float] = {}
    best_chunk: Dict[str, str] = {}
    if mode in ("semantic", "hybrid") and filtered_docs:
        q_vec_list, q_model = compute_embedding(query)
        q_vec = np.array(q_vec_list, dtype=np.float32)

        embs = (
            db.query(DocumentEmbedding)
            .filter(DocumentEmbedding.document_id.in_(list(filtered_docs.keys())))
            .all()
        )
        for emb in embs:
            # Avoid comparing vectors from incompatible embedding models
            if emb.model_name != q_model:
                d_vec = np.array(local_embed_text(emb.chunk_text, dim=len(q_vec_list)), dtype=np.float32)
            else:
                d_vec = np.array(json.loads(emb.embedding_json), dtype=np.float32)
            sim = max(0.0, _cosine(q_vec, d_vec))
            if sim > semantic_scores.get(emb.document_id, 0.0):
                semantic_scores[emb.document_id] = round(sim, 4)
                best_chunk[emb.document_id] = emb.chunk_text

    # Combine scores (RRF for hybrid)
    ranked: List[Dict] = []
    if mode == "keyword":
        for doc_id, ks in sorted(keyword_scores.items(), key=lambda kv: kv[1], reverse=True):
            d = filtered_docs[doc_id]
            ranked.append(
                {
                    "document": d,
                    "score": ks,
                    "keyword_score": ks,
                    "semantic_score": 0.0,
                    "snippet": _extract_snippet(d.raw_text, query),
                    "match_reason": "keyword (FTS5)",
                }
            )
    elif mode == "semantic":
        for doc_id, ss in sorted(semantic_scores.items(), key=lambda kv: kv[1], reverse=True):
            if ss < 0.08:
                continue
            d = filtered_docs[doc_id]
            ranked.append(
                {
                    "document": d,
                    "score": ss,
                    "keyword_score": 0.0,
                    "semantic_score": ss,
                    "snippet": _extract_snippet(best_chunk.get(doc_id, d.raw_text), query),
                    "match_reason": "semantic (vector cosine)",
                }
            )
    else:
        kw_order = [k for k, _ in sorted(keyword_scores.items(), key=lambda kv: kv[1], reverse=True)]
        sem_order = [
            k for k, v in sorted(semantic_scores.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.08
        ]
        rrf_k = 20.0
        combined: Dict[str, float] = {}
        for rank_idx, did in enumerate(kw_order):
            combined[did] = combined.get(did, 0.0) + 1.0 / (rrf_k + rank_idx + 1)
        for rank_idx, did in enumerate(sem_order):
            combined[did] = combined.get(did, 0.0) + 0.85 / (rrf_k + rank_idx + 1)

        max_rrf = max(combined.values()) if combined else 1.0
        for did, rrf in sorted(combined.items(), key=lambda kv: kv[1], reverse=True):
            d = filtered_docs[did]
            ks = keyword_scores.get(did, 0.0)
            ss = semantic_scores.get(did, 0.0)
            reason = "hybrid (FTS5 + vector)" if ks > 0 and ss >= 0.08 else ("keyword (FTS5)" if ks > 0 else "semantic (vector cosine)")
            ranked.append(
                {
                    "document": d,
                    "score": round(rrf / max_rrf, 4),
                    "keyword_score": ks,
                    "semantic_score": ss,
                    "snippet": _extract_snippet(best_chunk.get(did, d.raw_text), query),
                    "match_reason": reason,
                }
            )

    took_ms = int((time.perf_counter() - start_t) * 1000)
    return ranked[:limit], took_ms
