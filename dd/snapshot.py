"""Snapshot helpers: hash, timestamp, load, and save source text."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_z() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_snapshot(text: str, url: str) -> dict[str, Any]:
    """Return a snapshot record for text fetched from url."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {
        "url": url,
        "sha256": digest,
        "retrieved": _utc_now_z(),
        "text": text,
    }


def load_snapshot(path: str | Path, url: str) -> dict[str, Any]:
    """Read UTF-8 text from path and build a snapshot record."""
    text = Path(path).read_text(encoding="utf-8")
    return make_snapshot(text, url)


def save_snapshot(snap: dict[str, Any], path: str | Path) -> None:
    """Write a snapshot record as JSON, creating parent directories."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(snap, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
