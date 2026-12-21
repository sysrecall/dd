"""Decision Delta pipeline: snapshot -> triage -> brief -> deterministic gate."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from dd.gate import gate
from dd.ledger import verify
from dd.opencode_client import AgentRun, extract_json_object, find_opencode, run_agent
from dd.snapshot import load_snapshot, save_snapshot

_ROOT = Path(__file__).resolve().parent.parent

SNAPSHOT_FILE = "fixtures/snapshots/okta_cve.txt"
SNAPSHOT_URL = "https://www.cve.org/CVERecord?id=CVE-2026-135413"
EVIDENCE_FILE = "fixtures/evidence_okta.json"
TRIAGE_PROMPT = "prompts/triage.md"
BRIEF_PROMPT = "prompts/brief.md"
STUB_BRIEF = "fixtures/draft_clean.md"
TRIAGE_STUB = {
    "keep": True,
    "decision_frame": "Whether the Okta MCP server prompt-injection flaw warrants an immediate identity-security response.",
    "reason": "The snapshot describes a published vulnerability in an Okta identity component with a concrete upgrade path.",
}


def _resolve(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    rooted = _ROOT / candidate
    if rooted.exists():
        return rooted
    return candidate


def _utc_now_z() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_ledger(claims: Iterable[Any], snap: dict[str, Any]) -> list[Any]:
    """Verify each evidence claim against snap, assigning ids L1..Ln."""
    rows = []
    snapshot_text = snap.get("text", "")
    url = snap.get("url", "")
    sha = snap.get("sha256", "")
    for index, claim in enumerate(claims, start=1):
        if isinstance(claim, dict):
            kind = str(claim.get("kind", ""))
            text = str(claim.get("text", ""))
        else:
            kind, text = claim[0], claim[1]
        rows.append(verify(kind, text, snapshot_text, f"L{index}", url, sha))
    return rows


def _summary_from_run(run: AgentRun) -> dict[str, Any]:
    return {
        "returncode": run.returncode,
        "text_chars": len(run.text),
        "event_count": len(run.events),
        "errors": list(run.errors),
        "permission_rejections": list(run.permission_rejections),
        "stderr_tail": run.stderr[-500:] if run.stderr else "",
    }


def _empty_summary() -> dict[str, Any]:
    return {
        "returncode": None,
        "text_chars": 0,
        "event_count": 0,
        "errors": [],
        "permission_rejections": [],
        "stderr_tail": "",
    }


def _load_evidence_claims() -> list[Any]:
    evidence = json.loads(_resolve(EVIDENCE_FILE).read_text(encoding="utf-8"))
    claims = evidence.get("claims", [])
    return list(claims)


def run_pipeline(
    agent_mode: str = "auto",
    model: str | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run the full pipeline and write snapshot, draft, and manifest files."""
    if agent_mode not in ("auto", "opencode", "stub"):
        raise ValueError(f"unknown agent mode: {agent_mode}")

    output_dir = Path(out_dir) if out_dir is not None else Path("runs")
    output_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = _resolve(SNAPSHOT_FILE)
    snap = load_snapshot(snapshot_path, SNAPSHOT_URL)
    save_snapshot(snap, output_dir / "snapshot.json")

    mode = agent_mode
    if mode == "auto":
        mode = "opencode" if find_opencode() else "stub"

    triage_runs: dict[str, Any]
    brief_runs: dict[str, Any]

    if mode == "opencode":
        snapshot_arg = str(snapshot_path)
        triage_prompt = _resolve(TRIAGE_PROMPT).read_text(encoding="utf-8")
        triage_run = run_agent(
            triage_prompt,
            "triage",
            files=(snapshot_arg,),
            model=model,
        )
        parsed_triage = extract_json_object(triage_run.text)
        triage = parsed_triage if parsed_triage is not None else dict(TRIAGE_STUB)

        brief_prompt_base = _resolve(BRIEF_PROMPT).read_text(encoding="utf-8")
        brief_prompt = (
            brief_prompt_base.rstrip()
            + "\n\nTriage decision:\n"
            + json.dumps(triage, ensure_ascii=False)
            + "\n"
        )
        brief_run = run_agent(
            brief_prompt,
            "brief",
            files=(snapshot_arg,),
            model=model,
        )
        draft = brief_run.text
        triage_runs = _summary_from_run(triage_run)
        brief_runs = _summary_from_run(brief_run)
    else:
        triage = dict(TRIAGE_STUB)
        draft = _resolve(STUB_BRIEF).read_text(encoding="utf-8")
        triage_runs = _empty_summary()
        brief_runs = _empty_summary()

    claims = _load_evidence_claims()
    ledger_rows = build_ledger(claims, snap)
    result = gate(draft, ledger_rows, expected_hash=snap["sha256"])

    (output_dir / "draft.md").write_text(draft, encoding="utf-8")

    manifest: dict[str, Any] = {
        "run_at": _utc_now_z(),
        "generator": mode,
        "model": model,
        "snapshot": {
            "path": str(SNAPSHOT_FILE),
            "url": snap["url"],
            "sha256": snap["sha256"],
        },
        "triage": triage,
        "ledger": [asdict(row) for row in ledger_rows],
        "ledger_verified": sum(1 for row in ledger_rows if row.status == "verified"),
        "ledger_unverified": sum(1 for row in ledger_rows if row.status == "unverified"),
        "gate": {
            "published": result.published,
            "checked": result.checked,
            "violations": result.violations,
        },
        "agent_runs": {
            "triage": triage_runs,
            "brief": brief_runs,
        },
    }

    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest
