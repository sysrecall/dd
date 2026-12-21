import json

import pytest

from dd.site import SiteExportError, export_brief
from dd.workflow import run_workflow

SAMPLE = (
    "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
    "The release notes say \"every tool call can require approval\" and cite "
    "a 30 percent reduction in unapproved shell commands. Published 2026-12-20."
)


def test_workflow_exports_published_brief_to_static_site(tmp_path, fake_opencode):
    run_dir = tmp_path / "run"
    site_dir = tmp_path / "site"
    manifest = run_workflow(
        text=SAMPLE,
        url="https://example.test/acme-2-4",
        out_dir=run_dir,
        site_dir=site_dir,
        base_route="/briefs",
    )
    assert manifest["site"]["exported"] is True
    slug = manifest["brief"]["slug"]
    page = site_dir / "briefs" / slug / "index.html"
    content = site_dir / "content" / "briefs" / f"{slug}.mdx"
    data = site_dir / "data" / "briefs" / f"{slug}.json"
    index_data = site_dir / "data" / "briefs" / "index.json"
    route_index = site_dir / "briefs" / "index.html"
    for path in (page, content, data, index_data, route_index):
        assert path.exists(), path

    page_html = page.read_text(encoding="utf-8")
    assert manifest["brief"]["title"] in page_html
    assert "Verified by deterministic gate" in page_html
    assert str(data.relative_to(site_dir)) in manifest["site"]["data"]

    entries = json.loads(index_data.read_text(encoding="utf-8"))
    assert entries[0]["slug"] == slug
    assert entries[0]["route"] == f"/briefs/{slug}/"
    assert entries[0]["content_path"] == f"content/briefs/{slug}.mdx"
    assert (run_dir / "brief.mdx").read_text(encoding="utf-8") == content.read_text(
        encoding="utf-8"
    )
    payload = json.loads(data.read_text(encoding="utf-8"))
    assert payload["verification"]["published"] is True


def test_site_export_refuses_blocked_or_tampered_brief(tmp_path, fake_opencode):
    run_dir = tmp_path / "run"
    manifest = run_workflow(
        text=SAMPLE,
        url="https://example.test/acme-2-4",
        out_dir=run_dir,
    )
    payload_path = run_dir / "brief.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    payload["verification"]["published"] = False
    payload_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SiteExportError):
        export_brief(run_dir, tmp_path / "site")

    payload["verification"]["published"] = True
    payload["source"]["sha256"] = "0" * 64
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SiteExportError):
        export_brief(run_dir, tmp_path / "site")

    # The workflow itself never exports a blocked run.
    tampered_manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert tampered_manifest["gate"]["published"] is True
