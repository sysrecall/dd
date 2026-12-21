"""Ledger verification against a snapshot using verbatim substring matching."""

from __future__ import annotations

from dd.gate import LedgerRow


def verify(
    kind: str,
    text: str,
    snapshot_text: str,
    claim_id: str,
    url: str,
    sha: str,
) -> LedgerRow:
    """Verify that *text* appears verbatim in *snapshot_text*.

    Empty claims and empty snapshots are always unverified. No normalization,
    case folding, or fuzzy matching is performed.
    """
    if not text:
        return LedgerRow(
            claim_id=claim_id,
            kind=kind,
            text=text,
            source_url=url,
            snapshot_hash=sha,
            status="unverified",
            reason="empty claim",
        )
    if not snapshot_text:
        return LedgerRow(
            claim_id=claim_id,
            kind=kind,
            text=text,
            source_url=url,
            snapshot_hash=sha,
            status="unverified",
            reason="empty snapshot",
        )
    if text in snapshot_text:
        return LedgerRow(
            claim_id=claim_id,
            kind=kind,
            text=text,
            source_url=url,
            snapshot_hash=sha,
            status="verified",
        )
    return LedgerRow(
        claim_id=claim_id,
        kind=kind,
        text=text,
        source_url=url,
        snapshot_hash=sha,
        status="unverified",
        reason="not found in snapshot",
    )
