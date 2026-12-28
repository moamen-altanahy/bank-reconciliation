"""Reference, name and amount normalisation.

Bank statements and collection exports never agree on formatting, so every
comparison happens on normalised values and the raw values are kept for the
audit trail.
"""
from __future__ import annotations

import re

_NON_ALNUM = re.compile(r"[^A-Z0-9]+")
_INVOICE = re.compile(r"INV[\s\-_/]*0*(\d{2,8})")
_LEGAL_SUFFIXES = {
    "ltd", "llc", "co", "company", "inc", "corp", "corporation",
    "est", "establishment", "holdings", "and", "the", "for",
}


def norm_ref(value: str | None) -> str:
    """Upper-case and collapse everything that is not a letter or digit."""
    if not value:
        return ""
    return _NON_ALNUM.sub(" ", value.upper()).strip()


def invoice_token(value: str | None) -> str | None:
    """Pull an invoice number out of free text: 'PMT/INV-1042 dep' -> 'INV-1042'."""
    if not value:
        return None
    match = _INVOICE.search(value.upper())
    if not match:
        return None
    return f"INV-{int(match.group(1))}"


def canonical_invoice_no(value: str | None) -> str | None:
    """Canonicalise a ledger invoice number so INV1042 == inv-1042 == INV-1042."""
    token = invoice_token(value)
    if token:
        return token
    cleaned = norm_ref(value)
    return cleaned or None


def name_tokens(value: str | None) -> set[str]:
    if not value:
        return set()
    tokens = {t.lower() for t in norm_ref(value).split() if t and t.lower() not in _LEGAL_SUFFIXES}
    return tokens


def name_similarity(left: str | None, right: str | None) -> float:
    """Jaccard overlap of the meaningful words in two party names."""
    a, b = name_tokens(left), name_tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def is_fee_like(description: str | None) -> bool:
    text = norm_ref(description)
    return any(word in text for word in ("FEE", "CHARGE", "COMMISSION", "SERVICE CHARGE"))
