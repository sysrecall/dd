"""General, ready-to-run verified CTO brief workflow.

Input: any URL, local text/HTML file, inline text, or stdin.
Output: snapshot, agent-drafted memo, ledger, deterministic gate verdict, brief
markdown, structured JSON, citations, preview HTML, and manifest.

Triage and brief generation are performed by OpenCode agents. The deterministic
gate verifies the resulting draft against the snapshot; there is no
deterministic draft generator.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

from dd.gate import CAVEAT_HEADING, LedgerRow, extract_claims, gate
from dd.ledger import verify
from dd.opencode_client import (
    AgentRun,
    OpencodeUnavailable,
    extract_json_object,
    find_opencode,
    run_agent,
)
from dd.pipeline import TRIAGE_PROMPT
from dd.snapshot import make_snapshot, save_snapshot

_ROOT = Path(__file__).resolve().parent.parent
BRIEF_PROMPT = "prompts/brief.md"
DEFAULT_WORKDIR = "runs/workflow"
USER_AGENT = "decision-delta/1.0"

GENERIC_TRIAGE_DEFAULT = {
    "keep": True,
    "decision_frame": "Whether the attached source changes a near-term technology, vendor, or governance decision for a CTO.",
    "reason": "The triage agent reply could not be parsed as JSON; using a neutral decision frame for the brief agent.",
}


@dataclass
class WorkflowGateResult:
    published: bool
    violations: list[str]
    checked: int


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


class _TextExtractor(HTMLParser):
    """Extract readable text from HTML with the standard library only."""

    _SKIP = {
        "script", "style", "noscript", "template", "svg",
        "nav", "footer", "aside", "form", "button",
    }
    _BREAK = {
        "p", "div", "br", "li", "tr", "td", "th", "section", "article",
        "header", "footer", "nav", "main", "h1", "h2", "h3", "h4", "h5",
        "h6", "blockquote", "pre",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif self._skip_depth == 0 and tag in self._BREAK:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and tag in self._BREAK:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        lines = [line for line in lines if line]
        return "\n".join(lines)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    return parser.text().strip()


def fetch_url(url: str, timeout: float = 25.0) -> tuple[str, str]:
    """Fetch a URL and return (readable_text, final_url). Network is outside the gate."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000)
        final_url = response.geturl() or url
        content_type = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or "utf-8"
        try:
            decoded = raw.decode(charset, errors="replace")
        except LookupError:
            decoded = raw.decode("utf-8", errors="replace")
    lowered = decoded.lstrip()[:200].lower()
    if content_type == "text/html" or lowered.startswith(("<!doctype", "<html", "<head", "<body")):
        decoded = html_to_text(decoded)
    return decoded.strip(), final_url


def _load_source(
    source: str | None,
    text: str | None,
    url: str | None,
    timeout: float,
) -> tuple[str, str, str]:
    """Resolve input to (snapshot_text, source_url, source_label)."""
    if text is not None:
        snapshot_url = url or "inline://text"
        return text, snapshot_url, "inline"

    if source is None or source == "-":
        content = sys.stdin.read()
        if not content.strip():
            raise ValueError("no input: provide a URL, a file path, --text, or pipe text on stdin")
        snapshot_url = url or "inline://stdin"
        return content, snapshot_url, "stdin"

    if re.match(r"^https?://", source, re.IGNORECASE):
        fetched, final_url = fetch_url(source, timeout=timeout)
        if not fetched.strip():
            raise ValueError(f"fetched source is empty: {source}")
        return fetched, url or final_url, source

    path = Path(source).expanduser()
    if path.exists() and path.is_file():
        resolved = path.resolve()
        content = resolved.read_text(encoding="utf-8", errors="replace")
        if resolved.suffix.lower() in {".html", ".htm", ".xhtml"}:
            content = html_to_text(content)
        if not content.strip():
            raise ValueError(f"source file is empty: {source}")
        return content, url or resolved.as_uri(), str(source)

    raise FileNotFoundError(f"source is not a URL, existing file, or '-' stdin marker: {source}")


def build_ledger_for_draft(
    draft: str,
    snap: dict[str, Any],
    extra_claims: Iterable[Any] = (),
) -> list[LedgerRow]:
    """Build ledger rows for general use without hand-written evidence files.

    Body claims are all included so unsupported ones create violations. Caveat
    claims are only added when they actually occur in the snapshot; invented
    caveat claims therefore have no row and are blocked. Optional evidence
    claims are included as supplied.
    """
    snapshot_text = snap.get("text", "")
    url = snap.get("url", "")
    sha = snap.get("sha256", "")
    body, separator, caveat = draft.partition(CAVEAT_HEADING)

    ordered: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, include_unverified: bool) -> None:
        if not value:
            return
        key = (kind, value)
        if key in seen:
            return
        is_present = bool(snapshot_text) and value in snapshot_text
        if not include_unverified and not is_present:
            return
        seen.add(key)
        ordered.append(key)

    for kind, value in extract_claims(body):
        add(kind, value, include_unverified=True)
    if separator:
        for kind, value in extract_claims(caveat):
            add(kind, value, include_unverified=False)
    for claim in extra_claims:
        if isinstance(claim, dict):
            add(str(claim.get("kind", "")), str(claim.get("text", "")), True)
        else:
            add(str(claim[0]), str(claim[1]), True)

    return [
        verify(kind, value, snapshot_text, f"L{index}", url, sha)
        for index, (kind, value) in enumerate(ordered, start=1)
    ]


def _strip_frontmatter(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "".join(lines[index + 1 :]).lstrip("\n")
    return text


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "cto-brief"


def _inline_html(text: str) -> str:
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\[(\d+)\]", r'<span class="citation">[\1]</span>', escaped)
    return escaped


def render_markdown(markdown: str) -> str:
    """Small deterministic Markdown renderer for preview output."""
    lines = markdown.splitlines()
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            out.append("<p>" + _inline_html(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            flush()
            index += 1
            continue
        if stripped.startswith("### "):
            flush()
            out.append(f"<h3>{_inline_html(stripped[4:])}</h3>")
            index += 1
            continue
        if stripped.startswith("## "):
            flush()
            out.append(f"<h2>{_inline_html(stripped[3:])}</h2>")
            index += 1
            continue
        if stripped.startswith("# "):
            flush()
            out.append(f"<h1>{_inline_html(stripped[2:])}</h1>")
            index += 1
            continue
        if re.match(r"^\d+\.\s+", stripped):
            flush()
            items: list[str] = []
            while index < len(lines) and re.match(r"^\d+\.\s+", lines[index].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[index].strip()))
                index += 1
            out.append("<ol>" + "".join(f"<li>{_inline_html(i)}</li>" for i in items) + "</ol>")
            continue
        if re.match(r"^[-*]\s+", stripped):
            flush()
            items = []
            while index < len(lines) and re.match(r"^[-*]\s+", lines[index].strip()):
                items.append(re.sub(r"^[-*]\s+", "", lines[index].strip()))
                index += 1
            out.append("<ul>" + "".join(f"<li>{_inline_html(i)}</li>" for i in items) + "</ul>")
            continue
        paragraph.append(stripped)
        index += 1
    flush()
    return "\n".join(out)


def _parse_sections(markdown: str) -> tuple[str, list[dict[str, str]]]:
    lines = _strip_frontmatter(markdown).splitlines()
    title = "Decision Delta Brief"
    sections: list[dict[str, str]] = []
    heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if heading is not None:
            sections.append({"heading": heading, "markdown": "\n".join(buffer).strip()})
        buffer = []

    for line in lines:
        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            heading = line[3:].strip()
        elif heading is not None:
            buffer.append(line)
    flush()
    return title, sections


def _render_preview(
    draft: str,
    payload: dict[str, Any],
    result: WorkflowGateResult,
    verified_count: int,
    unverified_count: int,
) -> str:
    title, sections = _parse_sections(draft)
    sections_html = "\n".join(
        f'<section><div class="kicker">{html.escape(s["heading"])}</div>'
        f'{render_markdown(s["markdown"])}</section>'
        for s in sections
    )
    verdict = "PUBLISHED" if result.published else "BLOCKED"
    verdict_class = "published" if result.published else "blocked"
    violations = ""
    if result.violations:
        violations = "<ul>" + "".join(
            f"<li>{html.escape(v)}</li>" for v in result.violations
        ) + "</ul>"
    source_url = payload["source"]["url"]
    citations = payload.get("citations", [])
    if citations:
        citation_items = "".join(
            f'<li><span>{html.escape(str(c.get("marker", "")))}</span> '
            f'<a href="{html.escape(str(c.get("url", "")), quote=True)}">'
            f'{html.escape(str(c.get("title") or c.get("url", "")))}</a></li>'
            for c in citations
        )
    else:
        citation_items = (
            f'<li><a href="{html.escape(source_url, quote=True)}">'
            f"{html.escape(source_url)}</a></li>"
        )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — verified brief preview</title>
<style>
:root {{ --ink:#161616; --muted:#625d54; --paper:#f7f4ec; --card:#fffdf8; --line:#ddd5c5; --accent:#0e6b57; --warn:#9b2c2c; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,serif; line-height:1.65; }}
header {{ background:#111; color:#f7f4ec; padding:18px 24px; font-family:system-ui,sans-serif; font-size:13px; letter-spacing:.08em; text-transform:uppercase; }}
main {{ max-width:780px; margin:0 auto; padding:36px 24px 64px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:clamp(24px,4vw,44px); box-shadow:0 12px 34px rgba(20,20,20,.06); }}
h1 {{ font-size:clamp(30px,5vw,44px); line-height:1.12; margin:0 0 18px; }}
h2 {{ font-size:26px; margin:0 0 8px; }}
.kicker {{ font-family:system-ui,sans-serif; font-size:12px; font-weight:800; letter-spacing:.14em; text-transform:uppercase; color:var(--accent); margin-bottom:8px; }}
section {{ margin-top:30px; }}
p, li {{ font-size:18px; }}
.gate {{ margin-top:28px; background:#fff; border:1px solid var(--line); border-radius:12px; padding:20px; font-family:system-ui,sans-serif; font-size:14px; }}
.badge {{ display:inline-block; padding:4px 10px; border-radius:999px; font-weight:800; font-size:12px; letter-spacing:.08em; }}
.badge.published {{ background:#e2f1eb; color:var(--accent); }}
.badge.blocked {{ background:#f7e4e4; color:var(--warn); }}
.citation {{ font-family:system-ui,sans-serif; font-size:.72em; vertical-align:super; color:var(--accent); font-weight:700; }}
.sources {{ margin-top:28px; font-family:system-ui,sans-serif; font-size:13px; color:var(--muted); }}
.sources h2 {{ font-size:12px; letter-spacing:.12em; text-transform:uppercase; color:var(--muted); margin:0 0 10px; }}
.sources ul {{ padding-left:20px; margin:0 0 14px; }}
.sources li {{ font-size:13px; margin:6px 0; word-break:break-word; }}
.meta {{ font-size:12px; color:var(--muted); word-break:break-all; }}
code {{ font-family:ui-monospace,monospace; background:#eee9dc; padding:2px 5px; border-radius:4px; word-break:break-all; }}
a {{ color:var(--accent); }}
</style>
</head>
<body>
<header>Decision Delta · Verified CTO Brief · Preview</header>
<main>
  <article class="card"><h1>{html.escape(title)}</h1>{sections_html}</article>
  <aside class="gate">
    <strong>Deterministic gate <span class="badge {verdict_class}">{verdict}</span></strong>
    <div>Checked {result.checked} claims · {verified_count} verified rows · {unverified_count} unverified rows · No LLM in the verdict path.</div>
    {violations}
  </aside>
  <footer class="sources">
    <h2>Sources</h2>
    <ul>{citation_items}</ul>
    <div class="meta">Snapshot SHA-256 <code>{html.escape(payload['source']['sha256'])}</code></div>
  </footer>
</main>
</body>
</html>
"""


def _render_mdx(payload: dict[str, Any]) -> str:
    def y(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    frontmatter = "\n".join(
        [
            "---",
            f"title: {y(payload['title'])}",
            f"slug: {y(payload['slug'])}",
            'type: "cto-brief"',
            f"summary: {y(payload['summary'])}",
            f"source_url: {y(payload['source']['url'])}",
            f"source_sha256: {y(payload['source']['sha256'])}",
            f"verification: {y('published' if payload['verification']['published'] else 'blocked')}",
            'generator: "decision-delta"',
            "---",
        ]
    )
    return frontmatter + "\n\n" + payload["body_markdown"].rstrip() + "\n"


def _summary_from_run(run: AgentRun) -> dict[str, Any]:
    return {
        "returncode": run.returncode,
        "text_chars": len(run.text),
        "event_count": len(run.events),
        "errors": list(run.errors),
        "permission_rejections": list(run.permission_rejections),
        "stderr_tail": run.stderr[-500:] if run.stderr else "",
    }


def _load_extra_claims(evidence_file: str | Path | None) -> list[Any]:
    if evidence_file is None:
        return []
    evidence = json.loads(_resolve(evidence_file).read_text(encoding="utf-8"))
    if isinstance(evidence, dict):
        return list(evidence.get("claims", []))
    if isinstance(evidence, list):
        return evidence
    return []


def _write_payload(
    draft: str,
    snap: dict[str, Any],
    result: WorkflowGateResult,
    ledger_rows: list[LedgerRow],
    source_label: str,
    citations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    title, sections = _parse_sections(draft)
    short_title = title
    if short_title.startswith("Decision Delta:"):
        short_title = short_title[len("Decision Delta:") :].strip() or short_title
    slug = _slugify(short_title)[:80].rstrip("-") or "cto-brief"
    body_markdown = _strip_frontmatter(draft).strip() + "\n"
    summary = ""
    for section in sections:
        if section["heading"] == "WHAT CHANGED":
            summary = section["markdown"].split("\n\n")[0].strip()
            break
    if not summary and sections:
        summary = sections[0]["markdown"].split("\n\n")[0].strip()
    return {
        "schema": "decisiondelta.brief.v1",
        "type": "cto-brief",
        "title": title,
        "short_title": short_title,
        "slug": slug,
        "summary": summary,
        "body_markdown": body_markdown,
        "sections": [
            {
                "heading": section["heading"],
                "markdown": section["markdown"],
                "html": render_markdown(section["markdown"]),
            }
            for section in sections
        ],
        "citations": citations
        if citations is not None
        else [
            {
                "marker": "[1]",
                "url": snap["url"],
                "snapshot_sha256": snap["sha256"],
                "ledger_ids": [row.claim_id for row in ledger_rows],
            }
        ],
        "verification": {
            "published": result.published,
            "checked": result.checked,
            "violations": result.violations,
        },
        "source": {
            "label": source_label,
            "url": snap["url"],
            "sha256": snap["sha256"],
        },
    }


def run_workflow(
    source: str | None = None,
    *,
    text: str | None = None,
    url: str | None = None,
    agent_mode: str = "auto",
    model: str | None = None,
    out_dir: str | Path | None = None,
    evidence_file: str | Path | None = None,
    repair_attempts: int = 1,
    timeout: float = 25.0,
    site_dir: str | Path | None = None,
    base_route: str = "/briefs",
) -> dict[str, Any]:
    """Run the agentic verified brief workflow and write artifacts."""
    if agent_mode not in ("auto", "opencode"):
        raise ValueError(f"unknown agent mode: {agent_mode}")
    if find_opencode() is None:
        raise OpencodeUnavailable(
            "opencode binary not found on PATH; this workflow requires the OpenCode agents"
        )

    content, snapshot_url, source_label = _load_source(source, text, url, timeout)
    output_dir = Path(out_dir) if out_dir is not None else Path(DEFAULT_WORKDIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    snap = make_snapshot(content, snapshot_url)
    save_snapshot(snap, output_dir / "snapshot.json")
    source_file = output_dir / "source.txt"
    source_file.write_text(content, encoding="utf-8")

    extra_claims = _load_extra_claims(evidence_file)
    mode = "opencode"

    repair_summaries: list[dict[str, Any]] = []
    repair_used = 0
    triage_summary: dict[str, Any]
    brief_summary: dict[str, Any]

    triage_prompt = _resolve(TRIAGE_PROMPT).read_text(encoding="utf-8")
    triage_run = run_agent(
        triage_prompt,
        "triage",
        files=(str(source_file),),
        model=model,
    )
    parsed_triage = extract_json_object(triage_run.text)
    triage = parsed_triage if parsed_triage is not None else dict(GENERIC_TRIAGE_DEFAULT)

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
        files=(str(source_file),),
        model=model,
    )
    draft = brief_run.text
    if not draft.strip():
        raise RuntimeError(
            "brief agent produced no text; refusing to generate a deterministic draft"
        )
    brief_summary = _summary_from_run(brief_run)

    ledger_rows = build_ledger_for_draft(draft, snap, extra_claims)
    gate_result = gate(draft, ledger_rows, snap["sha256"])
    result = WorkflowGateResult(
        published=gate_result.published,
        violations=gate_result.violations,
        checked=gate_result.checked,
    )

    for _attempt in range(max(0, repair_attempts)):
        if result.published:
            break
        repair_used += 1
        repair_prompt = (
            brief_prompt_base.rstrip()
            + "\n\nTriage decision:\n"
            + json.dumps(triage, ensure_ascii=False)
            + "\n\nPrevious draft:\n"
            + draft
            + "\n\nThe deterministic gate blocked the previous draft with these violations:\n"
            + "\n".join(f"- {v}" for v in result.violations)
            + "\n\nRewrite the brief using ONLY the attached snapshot. "
            "Fix every violation. Do not invent quotations or numbers.\n"
        )
        repaired_run = run_agent(
            repair_prompt,
            "brief",
            files=(str(source_file),),
            model=model,
        )
        repair_summaries.append(_summary_from_run(repaired_run))
        if repaired_run.text.strip():
            draft = repaired_run.text
            brief_summary = _summary_from_run(repaired_run)
            ledger_rows = build_ledger_for_draft(draft, snap, extra_claims)
            gate_result = gate(draft, ledger_rows, snap["sha256"])
            result = WorkflowGateResult(
                published=gate_result.published,
                violations=gate_result.violations,
                checked=gate_result.checked,
            )

    triage_summary = _summary_from_run(triage_run)

    payload = _write_payload(draft, snap, result, ledger_rows, source_label)
    verified_count = sum(1 for row in ledger_rows if row.status == "verified")
    unverified_count = sum(1 for row in ledger_rows if row.status == "unverified")
    preview_html = _render_preview(
        draft,
        payload,
        result,
        verified_count,
        unverified_count,
    )

    artifacts = {
        "snapshot": output_dir / "snapshot.json",
        "source": output_dir / "source.txt",
        "draft": output_dir / "draft.md",
        "brief_md": output_dir / "brief.md",
        "brief_mdx": output_dir / "brief.mdx",
        "brief_json": output_dir / "brief.json",
        "citations": output_dir / "citations.json",
        "preview_html": output_dir / "preview.html",
        "manifest": output_dir / "manifest.json",
    }

    artifacts["draft"].write_text(draft, encoding="utf-8")
    artifacts["brief_md"].write_text(payload["body_markdown"], encoding="utf-8")
    artifacts["brief_mdx"].write_text(_render_mdx(payload), encoding="utf-8")
    artifacts["brief_json"].write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    artifacts["citations"].write_text(
        json.dumps(payload["citations"], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    artifacts["preview_html"].write_text(preview_html, encoding="utf-8")

    manifest: dict[str, Any] = {
        "run_at": _utc_now_z(),
        "workflow": "verified-cto-brief",
        "generator": mode,
        "model": model,
        "input": {
            "source": source_label,
            "url": snapshot_url,
        },
        "snapshot": {
            "path": source_label,
            "url": snap["url"],
            "sha256": snap["sha256"],
        },
        "triage": triage,
        "ledger": [asdict(row) for row in ledger_rows],
        "ledger_verified": verified_count,
        "ledger_unverified": unverified_count,
        "gate": {
            "published": result.published,
            "checked": result.checked,
            "violations": result.violations,
        },
        "brief": {
            "title": payload["title"],
            "short_title": payload["short_title"],
            "slug": payload["slug"],
            "summary": payload["summary"],
            "sections": [section["heading"] for section in payload["sections"]],
        },
        "repair_attempts": repair_used,
        "agent_runs": {
            "triage": triage_summary,
            "brief": brief_summary,
            "repair": repair_summaries,
        },
        "artifacts": {key: str(path) for key, path in artifacts.items()},
    }
    artifacts["manifest"].write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    if site_dir is not None:
        from dd.site import export_brief

        site_info: dict[str, Any] = {
            "exported": False,
            "site_dir": str(site_dir),
            "base_route": base_route,
        }
        if result.published:
            site_info.update(export_brief(output_dir, site_dir, base_route))
        else:
            site_info["reason"] = "blocked by deterministic gate"
        manifest["site"] = site_info
        artifacts["manifest"].write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return manifest
