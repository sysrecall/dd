"""Static-site export adapter for verified Decision Delta briefs.

Turns one workflow/radar output directory into static files a site can serve:
  <route>/<slug>/index.html          article page
  <route>/index.html                 published briefs index
  content/briefs/<slug>.mdx          content-collection copy (frontmatter + body)
  data/briefs/<slug>.json            structured decisiondelta.brief.v1 payload
  data/briefs/index.json             machine-readable published index

Fail closed: a blocked brief or a hash mismatch is never exported.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from dd.workflow import render_markdown

DEFAULT_BASE_ROUTE = "/briefs"


class SiteExportError(RuntimeError):
    """Raised when a brief cannot be safely exported to the static site."""


def _normalize_route(base_route: str) -> list[str]:
    raw = (base_route or DEFAULT_BASE_ROUTE).strip()
    if raw in ("", "/"):
        return []
    segments: list[str] = []
    for segment in raw.split("/"):
        if not segment:
            continue
        if segment in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", segment):
            raise SiteExportError(f"invalid base route segment: {segment!r}")
        segments.append(segment)
    return segments


def _route_url(segments: list[str], slug: str | None = None) -> str:
    parts = list(segments)
    if slug:
        parts.append(slug)
    return "/" + "/".join(parts) + "/" if parts else "/"


def _validate_publishable(payload: dict[str, Any], manifest: dict[str, Any]) -> None:
    verification = payload.get("verification")
    if not isinstance(verification, dict) or verification.get("published") is not True:
        raise SiteExportError("brief is not published by the deterministic gate")
    if verification.get("violations"):
        raise SiteExportError("brief has gate violations and cannot be exported")
    gate_info = manifest.get("gate")
    if not isinstance(gate_info, dict) or gate_info.get("published") is not True:
        raise SiteExportError("manifest gate verdict is not published")
    if gate_info.get("violations"):
        raise SiteExportError("manifest records gate violations")
    payload_sha = payload.get("source", {}).get("sha256")
    manifest_sha = manifest.get("snapshot", {}).get("sha256")
    if payload_sha != manifest_sha:
        raise SiteExportError("snapshot hash mismatch between brief and manifest")


def _render_article(
    payload: dict[str, Any],
    route_url: str,
) -> str:
    body = render_markdown(payload.get("body_markdown", ""))
    citations = payload.get("citations", [])
    citation_items = "".join(
        f'<li><span>{html.escape(str(c.get("marker", "")))}</span> '
        f'<a href="{html.escape(str(c.get("url", "")), quote=True)}">'
        f'{html.escape(str(c.get("title") or c.get("url", "")))}</a></li>'
        for c in citations
        if isinstance(c, dict)
    )
    citations_html = f'<ul class="citations">{citation_items}</ul>' if citation_items else ""
    canonical = html.escape(route_url, quote=True)
    title = html.escape(str(payload.get("title", "Decision Delta Brief")))
    summary = html.escape(str(payload.get("summary", "")))
    sha = html.escape(str(payload.get("source", {}).get("sha256", "")))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{summary}">
<link rel="canonical" href="{canonical}">
<style>
:root {{ --ink:#161616; --muted:#625d54; --paper:#f7f4ec; --card:#fffdf8; --line:#ddd5c5; --accent:#0e6b57; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,serif; line-height:1.65; }}
header {{ background:#111; color:#f7f4ec; padding:18px 24px; font-family:system-ui,sans-serif; font-size:13px; letter-spacing:.08em; text-transform:uppercase; }}
main {{ max-width:780px; margin:0 auto; padding:36px 24px 64px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:clamp(24px,4vw,44px); box-shadow:0 12px 34px rgba(20,20,20,.06); }}
h1 {{ font-size:clamp(28px,4vw,40px); line-height:1.14; }}
h2 {{ font-size:25px; margin:28px 0 8px; }}
p, li {{ font-size:18px; }}
.kicker {{ font-family:system-ui,sans-serif; font-size:12px; font-weight:800; letter-spacing:.14em; text-transform:uppercase; color:var(--accent); }}
.meta {{ font-family:system-ui,sans-serif; font-size:12px; color:var(--muted); margin:18px 0; word-break:break-all; }}
a {{ color:var(--accent); }}
code {{ font-family:ui-monospace,monospace; background:#eee9dc; padding:2px 5px; border-radius:4px; word-break:break-all; }}
.citations {{ font-family:system-ui,sans-serif; font-size:14px; padding-left:18px; }}
</style>
</head>
<body>
<header>Decision Delta · Verified CTO Brief</header>
<main>
  <article class="card">
    {body}
    <div class="meta">Verified by deterministic gate · Snapshot SHA-256 <code>{sha}</code></div>
    {citations_html}
  </article>
</main>
</body>
</html>
"""


def _render_index(entries: list[dict[str, Any]], segments: list[str]) -> str:
    root = html.escape(_route_url(segments), quote=True)
    linked = "".join(
        f'<li><a href="{html.escape(entry["route"], quote=True)}">'
        f'{html.escape(str(entry["title"]))}</a>'
        f'<p>{html.escape(str(entry.get("summary", "")))}</p>'
        f'<div class="meta">{html.escape(str(entry.get("published_at") or ""))}'
        f' · {html.escape(str(entry.get("source_label") or ""))}</div></li>'
        for entry in entries
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Decision Delta · Verified CTO Briefs</title>
<style>
body {{ margin:0; background:#f7f4ec; color:#161616; font-family:Georgia,serif; line-height:1.6; }}
header {{ background:#111; color:#f7f4ec; padding:18px 24px; font-family:system-ui,sans-serif; font-size:13px; letter-spacing:.08em; text-transform:uppercase; }}
main {{ max-width:780px; margin:0 auto; padding:36px 24px 64px; }}
ul {{ list-style:none; padding:0; }}
li {{ background:#fffdf8; border:1px solid #ddd5c5; border-radius:12px; padding:20px; margin:16px 0; }}
a {{ color:#0e6b57; font-size:22px; font-weight:700; text-decoration:none; }}
p {{ margin:8px 0; }}
.meta {{ font-family:system-ui,sans-serif; font-size:12px; color:#625d54; }}
.home {{ font-family:system-ui,sans-serif; font-size:12px; }}
</style>
</head>
<body>
<header>Decision Delta · Verified CTO Briefs</header>
<main>
  <h1>Verified CTO briefs</h1>
  <p class="home"><a href="{root}">Index</a></p>
  <ul>{linked or '<li>No published briefs yet.</li>'}</ul>
</main>
</body>
</html>
"""


def export_brief(
    out_dir: str | Path,
    site_dir: str | Path,
    base_route: str = DEFAULT_BASE_ROUTE,
) -> dict[str, Any]:
    """Export one published run directory into static site files."""
    run_dir = Path(out_dir)
    brief_path = run_dir / "brief.json"
    manifest_path = run_dir / "manifest.json"
    if not brief_path.exists() or not manifest_path.exists():
        raise SiteExportError(f"missing brief.json or manifest.json in {run_dir}")

    payload = json.loads(brief_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _validate_publishable(payload, manifest)

    slug = str(payload.get("slug") or "").strip()
    if not slug or not re.fullmatch(r"[A-Za-z0-9._-]+", slug) or slug in (".", ".."):
        raise SiteExportError(f"unsafe or empty slug: {slug!r}")

    segments = _normalize_route(base_route)
    site_root = Path(site_dir)
    route_url = _route_url(segments, slug)
    route_parts = [part for part in segments] + [slug]

    page_path = site_root.joinpath(*route_parts, "index.html")
    page_path.parent.mkdir(parents=True, exist_ok=True)
    page_path.write_text(_render_article(payload, route_url), encoding="utf-8")

    content_path = site_root / "content" / "briefs" / f"{slug}.mdx"
    content_path.parent.mkdir(parents=True, exist_ok=True)
    mdx_source = run_dir / "brief.mdx"
    if mdx_source.exists():
        content_path.write_text(mdx_source.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        content_path.write_text(payload.get("body_markdown", ""), encoding="utf-8")

    data_dir = site_root / "data" / "briefs"
    data_dir.mkdir(parents=True, exist_ok=True)
    data_path = data_dir / f"{slug}.json"
    data_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    index_path = data_dir / "index.json"
    entries: list[dict[str, Any]] = []
    if index_path.exists():
        try:
            existing = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            existing = []
        if isinstance(existing, list):
            entries = [item for item in existing if isinstance(item, dict)]

    entry = {
        "slug": slug,
        "title": payload.get("title", ""),
        "short_title": payload.get("short_title", ""),
        "summary": payload.get("summary", ""),
        "route": route_url,
        "page_path": page_path.relative_to(site_root).as_posix(),
        "content_path": content_path.relative_to(site_root).as_posix(),
        "data_path": data_path.relative_to(site_root).as_posix(),
        "published_at": manifest.get("run_at"),
        "source_label": payload.get("source", {}).get("label", ""),
        "source_url": payload.get("source", {}).get("url", ""),
        "source_sha256": payload.get("source", {}).get("sha256", ""),
        "citations": len(payload.get("citations", [])),
    }
    entries = [item for item in entries if item.get("slug") != slug]
    entries.insert(0, entry)
    index_path.write_text(
        json.dumps(entries, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    route_index = site_root.joinpath(*segments, "index.html") if segments else site_root / "index.html"
    route_index.parent.mkdir(parents=True, exist_ok=True)
    route_index.write_text(_render_index(entries, segments), encoding="utf-8")

    return {
        "exported": True,
        "site_dir": str(site_root),
        "base_route": _route_url(segments),
        "slug": slug,
        "page": str(page_path),
        "content": str(content_path),
        "data": str(data_path),
        "index_data": str(index_path),
        "route_index": str(route_index),
        "entry_count": len(entries),
    }
