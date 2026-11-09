"""Google AI extraction for tender clauses, with a Gemma-first, Gemini-fallback model order.

The model extracts clauses only. Every returned quote is verified against the source PDF, and eligibility
is decided by the deterministic rules engine.
"""

import hashlib
import json
import time
from pathlib import Path

from . import google_ai

CACHE = Path(__file__).resolve().parent / "corpus" / "ai"
MAX_CHARS = 180_000

SYSTEM = """You extract eligibility clauses from Indian government tender documents for a pre-screening tool.
Rules:
- Copy every quote VERBATIM from the page text, 8 to 60 words, exactly as written (same words, same order). A quote that is not in the text will be rejected.
- Only report clauses about these four criteria: bidder turnover, prior experience / past performance, OEM (manufacturer) authorisation, EMD (earnest money deposit) and its exemptions. Include clauses that grant, limit or deny MSE / startup relaxations for these.
- Use the page number shown in the [Page N] marker before the text.
- Numbers: turnover in rupees lakh, EMD in rupees, experience in years. Leave a number null when the clause does not state one.
- Do not infer or guess. If the document says nothing about a criterion, report nothing for it.
- Ignore technical specifications, delivery, warranty, payment and penalty clauses."""

SCHEMA = {
    "type": "object",
    "properties": {
        "clauses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "criterion": {"type": "string", "enum": ["turnover", "experience", "oem", "emd"]},
                    "kind": {"type": "string", "enum": ["requirement", "relaxation_granted", "relaxation_denied",
                                                        "relaxation_condition", "document_required"]},
                    "heading": {"type": "string", "description": "clause number or heading as printed, or empty"},
                    "quote": {"type": "string"},
                    "page": {"type": "integer"},
                    "turnover_lakh": {"type": ["number", "null"]},
                    "experience_years": {"type": ["number", "null"]},
                    "emd_rupees": {"type": ["number", "null"]},
                    "summary": {"type": "string", "description": "one plain-English sentence"},
                },
                "required": ["criterion", "kind", "heading", "quote", "page", "turnover_lakh", "experience_years",
                             "emd_rupees", "summary"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["clauses"],
    "additionalProperties": False,
}


def available():
    return google_ai.available()


def model():
    return google_ai.primary_model()


def fallback_model():
    return google_ai.fallback_model()


def _doc_text(pages, first_page=1):
    return "\n\n".join(f"[Page {i}]\n{t}" for i, t in enumerate(pages, start=1) if i >= first_page and t)


def _key(text):
    model_order = ",".join(google_ai.models())
    return hashlib.sha256((model_order + "\n" + text).encode("utf-8")).hexdigest()[:24]


def extract(pages, first_page=1, use_cache=True, live=True):
    """-> {"clauses": [...], "model", "ms", "cached"} or {"error": "..."}.

    live=False reads the cache only (no paid call). Errors keep the parser-only path usable.
    """
    text = _doc_text(pages, first_page)
    if not text.strip():
        return {"error": "no readable text after the bid-details pages", "clauses": []}
    if len(text) > MAX_CHARS:
        return {"error": f"document text is {len(text):,} characters, above the {MAX_CHARS:,} limit", "clauses": []}
    path = CACHE / f"{_key(text)}.json"
    if use_cache and path.exists():
        try:
            out = json.loads(path.read_text(encoding="utf-8"))
            out["cached"] = True
            return out
        except (OSError, ValueError):
            pass
    if not live:
        return {"error": "not read by Google AI yet (cache only)", "clauses": []}
    if not available():
        return {"error": "GOOGLE_API_KEY is not set", "clauses": []}

    from google.genai import types

    def parse_response(response):
        try:
            payload = json.loads(response.text or "")
        except (AttributeError, TypeError, ValueError) as exc:
            raise google_ai.GoogleAIError("invalid JSON response") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("clauses"), list):
            raise google_ai.GoogleAIError("invalid extraction response")
        return payload

    t0 = time.perf_counter()
    try:
        payload, used_model = google_ai.generate(
            contents=f"Tender document text:\n\n{text}\n\nReturn the eligibility clauses.",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM,
                max_output_tokens=16000,
                response_mime_type="application/json",
                response_json_schema=SCHEMA,
                temperature=0,
            ),
            validate=parse_response,
        )
    except google_ai.GoogleAIError as exc:
        return {"error": str(exc), "clauses": []}
    ms = int((time.perf_counter() - t0) * 1000)
    clauses = payload["clauses"]
    out = {"clauses": clauses, "model": used_model, "ms": ms, "cached": False}
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    except OSError:
        pass
    return out
