import json
from pathlib import Path

import pytest

from dd.gate import LedgerRow, gate
from dd.opencode_client import OpencodeUnavailable
from dd.workflow import (
    build_ledger_for_draft,
    html_to_text,
    run_workflow,
)
from dd.snapshot import make_snapshot

SAMPLE = (
    "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
    "The release notes say \"every tool call can require approval\" and cite "
    "a 30 percent reduction in unapproved shell commands. Published 2026-12-20."
)

CLEAN_DRAFT = (
    "# Decision Delta: Acme Agent Toolkit 2.4\n\n"
    "## WHAT CHANGED\n\n"
    "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
    'The release notes say "every tool call can require approval" and cite '
    "a 30 percent reduction in unapproved shell commands. [1]\n\n"
    "## THE DECISION THIS TOUCHES\n\n"
    "Whether to require approval controls for coding agents. [1]\n\n"
    "## RECOMMENDED ACTION\n\n"
    "1. Review the release notes against current agent tooling. [1]\n\n"
    "## WHAT WE COULDN'T VERIFY\n\n"
    "Anything not stated in the attached snapshot.\n"
)


def test_html_to_text_extracts_readable_text():
    markup = """
    <html><head><style>body{color:red}</style><script>alert(1)</script></head>
    <body><h1>Release</h1><p>Hello <strong>world</strong>.</p></body></html>
    """
    text = html_to_text(markup)
    assert "Release" in text
    assert "Hello world." in text
    assert "alert" not in text


def test_run_workflow_works_from_inline_text(tmp_path, fake_opencode):
    manifest = run_workflow(
        text=SAMPLE,
        url="https://example.test/acme-2-4",
        out_dir=tmp_path,
    )
    assert manifest["workflow"] == "verified-cto-brief"
    assert manifest["generator"] == "opencode"
    assert manifest["gate"]["published"] is True
    assert manifest["gate"]["checked"] > 0
    assert manifest["ledger_verified"] >= 1

    for name in (
        "snapshot.json",
        "source.txt",
        "draft.md",
        "brief.md",
        "brief.mdx",
        "brief.json",
        "citations.json",
        "preview.html",
        "manifest.json",
    ):
        assert (tmp_path / name).exists()

    payload = json.loads((tmp_path / "brief.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "decisiondelta.brief.v1"
    assert payload["type"] == "cto-brief"
    assert payload["verification"]["published"] is True
    assert payload["source"]["url"] == "https://example.test/acme-2-4"
    assert payload["sections"]
    preview = (tmp_path / "preview.html").read_text(encoding="utf-8")
    assert "Deterministic gate" in preview
    assert "PUBLISHED" in preview
    assert "<h1>Decision Delta:" in preview
    assert preview.index('<footer class="sources">') > preview.index('<article class="card">')


def test_run_workflow_requires_opencode_instead_of_deterministic_draft(tmp_path, monkeypatch):
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))
    with pytest.raises(OpencodeUnavailable):
        run_workflow(text=SAMPLE, out_dir=tmp_path / "out")


def test_run_workflow_works_from_local_file(tmp_path, fake_opencode):
    source = tmp_path / "source.txt"
    source.write_text(SAMPLE, encoding="utf-8")
    out = tmp_path / "out"
    manifest = run_workflow(
        source=str(source),
        out_dir=out,
    )
    assert manifest["gate"]["published"] is True
    assert (out / "brief.md").exists()
    assert manifest["snapshot"]["url"].startswith("file://")


def test_general_ledger_blocks_invented_quote_and_allows_caveat_fact():
    snap = make_snapshot(SAMPLE, "https://example.test/acme-2-4")
    draft = CLEAN_DRAFT
    ledger = build_ledger_for_draft(draft, snap)
    result = gate(draft, ledger, snap["sha256"])
    assert result.published

    poisoned = draft.replace(
        "## RECOMMENDED ACTION",
        'The vendor says "this eliminates all risk" [1].\n\n## RECOMMENDED ACTION',
    )
    poisoned_ledger = build_ledger_for_draft(poisoned, snap)
    poisoned_result = gate(poisoned, poisoned_ledger, snap["sha256"])
    assert not poisoned_result.published
    assert any(
        v == "UNSUPPORTED QUOTE: this eliminates all risk"
        for v in poisoned_result.violations
    )

    caveat_fact = draft.replace(
        "Anything not stated in the attached snapshot.",
        "Whether adoption reaches 30 percent.",
    )
    caveat_ledger = build_ledger_for_draft(caveat_fact, snap)
    assert gate(caveat_fact, caveat_ledger, snap["sha256"]).published

    caveat_invented = draft.replace(
        "Anything not stated in the attached snapshot.",
        "Whether 999 customers use it.",
    )
    caveat_ledger = build_ledger_for_draft(caveat_invented, snap)
    blocked = gate(caveat_invented, caveat_ledger, snap["sha256"])
    assert not blocked.published
    assert any("CAVEAT NAMES UNKNOWN NUMBER: 999" in v for v in blocked.violations)
