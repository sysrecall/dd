"""Deterministic, fail-closed gate for Decision Delta drafts.

This module is intentionally pure: no network, model, clock, randomness, or
filesystem access. Verification is a verbatim substring check against ledger
rows whose snapshot hash matches the expected hash.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CAVEAT_HEADING = "## WHAT WE COULDN'T VERIFY"

_CITATION_RE = re.compile(r"\[\d+\]")
_QUOTE_RE = re.compile(r'"([^"]*)"|“([^”]*)”')
# Decimal tokens may end a sentence ("7.4."), while bare integers still stop
# before a period (so numbered list markers like "1." are not numbers).
_NUMBER_RE = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)+(?![\w])(?!\.\d)|\d+(?![\w.]))"
)


@dataclass(frozen=True)
class LedgerRow:
    claim_id: str
    kind: str
    text: str
    source_url: str
    snapshot_hash: str
    status: str
    reason: str = ""


@dataclass
class GateResult:
    published: bool
    violations: list[str]
    checked: int


def extract_claims(text: str) -> list[tuple[str, str]]:
    """Extract quoted spans and numeric tokens from text, deduped in order."""
    cleaned = _CITATION_RE.sub("", text)
    found: list[tuple[int, str, str]] = []

    for match in _QUOTE_RE.finditer(cleaned):
        quote = match.group(1) if match.group(1) is not None else match.group(2)
        if quote is not None and len(quote) >= 3:
            found.append((match.start(), "quote", quote))

    for match in _NUMBER_RE.finditer(cleaned):
        found.append((match.start(), "number", match.group(0)))

    found.sort(key=lambda item: item[0])

    claims: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for _pos, kind, value in found:
        key = (kind, value)
        if key not in seen:
            seen.add(key)
            claims.append(key)
    return claims


def _supports_verified_claim(text: str, ledger: list[LedgerRow], expected_hash: str) -> bool:
    for row in ledger:
        if row.status != "verified":
            continue
        if row.snapshot_hash != expected_hash:
            continue
        if not row.source_url:
            continue
        if text in row.text:
            return True
    return False


def _exists_in_row(text: str, ledger: list[LedgerRow], expected_hash: str) -> bool:
    for row in ledger:
        if row.snapshot_hash != expected_hash:
            continue
        if text in row.text:
            return True
    return False


def gate(draft: str, ledger: list[LedgerRow], expected_hash: str = "") -> GateResult:
    """Gate a draft against a ledger. Fail closed on any unsupported claim."""
    body, separator, caveat = draft.partition(CAVEAT_HEADING)
    violations: list[str] = []
    checked = 0

    for kind, text in extract_claims(body):
        checked += 1
        if not _supports_verified_claim(text, ledger, expected_hash):
            label = "QUOTE" if kind == "quote" else "NUMBER"
            violations.append(f"UNSUPPORTED {label}: {text}")

    if separator:
        for kind, text in extract_claims(caveat):
            checked += 1
            if not _exists_in_row(text, ledger, expected_hash):
                label = "QUOTE" if kind == "quote" else "NUMBER"
                violations.append(f"CAVEAT NAMES UNKNOWN {label}: {text}")

    return GateResult(
        published=not violations,
        violations=violations,
        checked=checked,
    )
