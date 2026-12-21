import json
from pathlib import Path

import pytest

from dd.opencode_client import OpencodeUnavailable
from dd.radar import (
    Signal,
    build_radar_snapshot_text,
    collect_github,
    collect_hackernews,
    parse_producthunt_feed,
    radar_selftest,
    run_radar,
    select_signals,
)

NOW = 1797900000  # fixed timestamp

PH_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Acme Policy Layer for Coding Agents</title>
    <link rel="alternate" href="https://www.producthunt.com/products/acme-policy" />
    <updated>2026-12-20T10:00:00Z</updated>
    <content type="html">&lt;p&gt;Approval prompts and audit logs for agent tool calls, with a security policy baseline.&lt;/p&gt;</content>
  </entry>
</feed>
"""

GH_RELEASE_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>v2.4.0</title>
    <link rel="alternate" href="https://github.com/acme/agent-kit/releases/tag/v2.4.0" />
    <updated>2026-12-20T09:00:00Z</updated>
    <content type="html">&lt;p&gt;Adds signed policy bundles and audit logs.&lt;/p&gt;</content>
  </entry>
</feed>
"""


def _fake_json(url):
    if "hn.algolia" in url:
        return {
            "hits": [
                {
                    "objectID": "1",
                    "title": "Show HN: Acme Toolkit 2.4 adds coding-agent policy controls",
                    "url": "https://news.ycombinator.com/item?id=1",
                    "points": 240,
                    "num_comments": 88,
                    "created_at": "2026-12-20T08:00:00Z",
                    "story_text": "We added <b>approval prompts</b> for shell commands.",
                }
            ]
        }
    if "api.github.com" in url:
        return {
            "items": [
                {
                    "full_name": "acme/agent-kit",
                    "stargazers_count": 4200,
                    "description": "Policy layer for coding agents",
                }
            ]
        }
    raise AssertionError(url)


def _fake_text(url):
    if "producthunt" in url:
        return PH_FEED
    if "releases.atom" in url:
        return GH_RELEASE_FEED
    raise AssertionError(url)


def test_collectors_parse_all_three_sources():
    hn = collect_hackernews(now=NOW, fetch_json=_fake_json)
    assert len(hn) == 1
    assert hn[0].source == "hackernews"
    assert hn[0].score == 240

    ph = parse_producthunt_feed(PH_FEED)
    assert len(ph) == 1
    assert ph[0].source == "producthunt"
    assert "Approval prompts" in ph[0].raw_text

    gh = collect_github(now=NOW, fetch_json=_fake_json, fetch_text=_fake_text)
    assert len(gh) == 1
    assert gh[0].source == "github"
    assert gh[0].title == "acme/agent-kit: v2.4.0"


def test_select_signals_keeps_source_diversity_and_dedupes():
    hn = collect_hackernews(now=NOW, fetch_json=_fake_json)
    ph = parse_producthunt_feed(PH_FEED)
    gh = collect_github(now=NOW, fetch_json=_fake_json, fetch_text=_fake_text)
    selected = select_signals(hn + ph + gh, limit=3)
    assert len(selected) == 3
    assert {signal.source for signal in selected} == {
        "hackernews",
        "producthunt",
        "github",
    }
    assert [signal.marker for signal in selected] == ["[1]", "[2]", "[3]"]
    snapshot = build_radar_snapshot_text(selected)
    assert "=== SIGNAL [1]" in snapshot
    assert "TITLE: acme/agent-kit: v2.4.0" in snapshot
    assert "SCORE:" not in snapshot
    assert "COMMENTS:" not in snapshot
    assert "points" not in snapshot
    assert "GitHub stars" not in snapshot
    assert "Policy layer for coding agents" in snapshot


def test_select_signals_drops_launch_noise_even_with_huge_popularity():
    signals = [
        Signal(
            source="hackernews",
            title="Show HN: Tiny AI notes app",
            url="https://example.test/notes",
            score=5000,
            comments=900,
            published="2026-12-20T08:00:00Z",
            summary="",
            raw_text="A small notes app built with AI.",
        ),
        Signal(
            source="producthunt",
            title="SEO MCP by Screpy",
            url="https://www.producthunt.com/products/screpy",
            score=None,
            comments=None,
            published="2026-12-20T10:00:00Z",
            summary="Talk to your SEO data in ChatGPT, Claude, Cursor, and Codex",
            raw_text="Talk to your SEO data in ChatGPT, Claude, Cursor, and Codex",
        ),
        Signal(
            source="github",
            title="acme/ui-kit: v1.2.3",
            url="https://github.com/acme/ui-kit/releases/tag/v1.2.3",
            score=500000,
            comments=None,
            published="2026-12-20T09:00:00Z",
            summary="A design system",
            raw_text="Fixes button spacing and theme colors.",
        ),
        Signal(
            source="hackernews",
            title="Researcher releases iOS zero-day after no response from Apple",
            url="https://example.test/ios-zero-day",
            score=120,
            comments=40,
            published="2026-12-20T07:00:00Z",
            summary="",
            raw_text=(
                "The researcher published an iOS zero-day after Apple did not "
                "respond; a security advisory says devices should be updated."
            ),
        ),
    ]
    selected = select_signals(signals, limit=3)
    assert [signal.title for signal in selected] == [
        "Researcher releases iOS zero-day after no response from Apple"
    ]


def test_select_signals_skips_routine_prerelease_notes():
    canary = Signal(
        source="github",
        title="acme/agent-runtime: canary.20261221-v1.0.8",
        url="https://github.com/acme/agent-runtime/releases/tag/canary",
        score=275000,
        comments=None,
        published="2026-12-21T07:33:01Z",
        summary="Policy approval cards and sandbox permissions for agents",
        raw_text=(
            "Approval cards show what the sandbox can reach; policy rules enforce "
            "strictest-wins precedence and preapproved-only mode."
        ),
    )
    advisory = Signal(
        source="github",
        title="acme/crypto-lib: v3.0.1-rc.1",
        url="https://github.com/acme/crypto-lib/releases/tag/v3.0.1-rc.1",
        score=500,
        comments=None,
        published="2026-12-21T07:33:01Z",
        summary="Security fix for certificate validation",
        raw_text=(
            "Security advisory: this prerelease fixes a critical vulnerability "
            "that bypasses certificate validation; upgrade immediately."
        ),
    )
    selected = select_signals([canary, advisory], limit=2)
    assert [signal.title for signal in selected] == [
        "acme/crypto-lib: v3.0.1-rc.1"
    ]


def test_select_signals_does_not_treat_credential_ui_bugfix_as_security():
    maintenance = Signal(
        source="github",
        title="acme/workflow: v2.50.17",
        url="https://github.com/acme/workflow/releases/tag/v2.50.17",
        score=214000,
        comments=None,
        published="2026-12-21T08:22:51Z",
        summary="Workflow automation release",
        raw_text=(
            "Bug Fixes API: stream executions with run data. Editor: keep the "
            "credential Save button disabled until the credential name loads."
        ),
    )
    assert select_signals([maintenance], limit=3) == []


def test_select_signals_does_not_treat_generic_permission_as_governance():
    signal = Signal(
        source="hackernews",
        title="Permission received from Arm to keep running this site",
        url="https://example.test/arm-site",
        score=953,
        comments=200,
        published="2026-12-20T08:00:00Z",
        summary="953 points, 200 comments on Hacker News",
        raw_text="The site received permission to keep running after a review.",
    )
    assert select_signals([signal], limit=3) == []


def test_select_signals_rejects_high_popularity_link_only_chatter():
    chatter = Signal(
        source="hackernews",
        title="Anthropic is becoming one of the greatest threats to scientific freedom",
        url="https://example.test/chatter",
        score=9000,
        comments=2000,
        published="2026-12-20T08:00:00Z",
        summary="9000 points, 2000 comments on Hacker News",
        raw_text="See also https://example.test/other",
    )
    advisory = Signal(
        source="hackernews",
        title="Expanding safeguards on AI research",
        url="https://example.test/safeguards",
        score=120,
        comments=30,
        published="2026-12-20T09:00:00Z",
        summary="120 points, 30 comments on Hacker News",
        raw_text="",
    )
    selected = select_signals([chatter, advisory], limit=2)
    assert [signal.title for signal in selected] == ["Expanding safeguards on AI research"]


def test_radar_selftest_blocks_fabricated_quote_and_number():
    report = radar_selftest()
    assert report["ok"] is True
    cases = report["cases"]
    assert cases["clean"]["published"] is True
    assert cases["poisoned_quote"]["published"] is False
    assert any(
        v.startswith("UNSUPPORTED QUOTE:") for v in cases["poisoned_quote"]["violations"]
    )
    assert cases["poisoned_number"]["published"] is False
    assert any(
        v.startswith("UNSUPPORTED NUMBER:") for v in cases["poisoned_number"]["violations"]
    )


def test_run_radar_selftest_cli(capsys):
    from dd.cli import main

    assert main(["radar-selftest"]) == 0
    output = capsys.readouterr().out
    assert "clean: PUBLISHED" in output
    assert "poisoned_quote: BLOCKED" in output
    assert "poisoned_number: BLOCKED" in output


def test_radar_can_export_to_static_site(tmp_path, fake_opencode):
    manifest = run_radar(
        out_dir=tmp_path / "run",
        site_dir=tmp_path / "site",
        limit=3,
        now=NOW,
        enrich_articles=False,
        fetch_json=_fake_json,
        fetch_text=_fake_text,
    )
    assert manifest["site"]["exported"] is True
    slug = manifest["brief"]["slug"]
    assert (tmp_path / "site" / "briefs" / slug / "index.html").exists()
    assert (tmp_path / "site" / "data" / "briefs" / "index.json").exists()


def test_run_radar_requires_opencode_before_fetching(tmp_path, monkeypatch):
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("sources must not be fetched without an agent")

    with pytest.raises(OpencodeUnavailable):
        run_radar(
            out_dir=tmp_path / "out",
            fetch_json=fail_if_called,
            fetch_text=fail_if_called,
        )


def test_run_radar_end_to_end_offline_and_seen_tracking(tmp_path, fake_opencode):
    manifest = run_radar(
        out_dir=tmp_path,
        limit=6,
        now=NOW,
        enrich_articles=False,
        fetch_json=_fake_json,
        fetch_text=_fake_text,
    )
    assert manifest["workflow"] == "cto-signal-radar"
    assert manifest["generator"] == "opencode"
    assert manifest["gate"]["published"] is True
    assert len(manifest["signals"]) == 3
    assert manifest["source_stats"]["hackernews"]["collected"] == 1
    assert manifest["source_stats"]["producthunt"]["collected"] == 1
    assert manifest["source_stats"]["github"]["collected"] == 1

    for name in (
        "snapshot.json",
        "source.txt",
        "signals.json",
        "seen.json",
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
    assert len(payload["signals"]) == 3
    assert len(payload["citations"]) == 3
    assert payload["verification"]["published"] is True
    brief = (tmp_path / "brief.md").read_text(encoding="utf-8")
    assert "Acme Toolkit 2.4" in brief
    assert "acme/agent-kit: v2.4.0" in brief
    assert "[1]" in brief and "[2]" in brief and "[3]" in brief

    # Next run without --include-seen has nothing new.
    try:
        run_radar(
            out_dir=tmp_path,
            now=NOW,
            enrich_articles=False,
            fetch_json=_fake_json,
            fetch_text=_fake_text,
        )
    except RuntimeError as exc:
        assert "no new signals" in str(exc)
    else:
        raise AssertionError("expected seen filtering to leave no new signals")

    # include_seen brings them back.
    again = run_radar(
        out_dir=tmp_path,
        include_seen=True,
        now=NOW,
        enrich_articles=False,
        fetch_json=_fake_json,
        fetch_text=_fake_text,
    )
    assert again["gate"]["published"] is True
