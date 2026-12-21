"""Automated CTO signal radar: HN + Product Hunt + GitHub releases -> verified brief.

Collects trending/popular signals, ranks and dedupes them, bundles them into one
snapshot, synthesizes a CTO brief with OpenCode agents, and applies the same
deterministic fail-closed gate.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from dd.gate import LedgerRow, gate
from dd.opencode_client import (
    OpencodeUnavailable,
    extract_json_object,
    find_opencode,
    run_agent,
)
from dd.pipeline import TRIAGE_PROMPT
from dd.snapshot import make_snapshot, save_snapshot
from dd.workflow import (
    GENERIC_TRIAGE_DEFAULT,
    WorkflowGateResult,
    _render_mdx,
    _render_preview,
    _resolve,
    _summary_from_run,
    _write_payload,
    build_ledger_for_draft,
    fetch_url,
    html_to_text,
)

DEFAULT_SOURCES = ("hackernews", "producthunt", "github")
RADAR_PROMPT = "prompts/radar_brief.md"
DEFAULT_RADAR_DIR = "runs/radar"
RADAR_SNAPSHOT_URL = "urn:decision-delta:cto-signal-radar"
USER_AGENT = "decision-delta/1.0"

# CTO relevance is judged by decision impact, not popularity. A signal should
# answer: "What would a CTO lose by missing this?" These groups are deliberately
# about exposure, policy, governance, vendor/cost, or platform change.
_SECURITY_TERMS = (
    "security", "cve", "vulnerability", "vulnerabilities", "vulnerable",
    "exploit", "exploited", "exploitation", "breach", "ransomware", "malware",
    "supply chain attack", "supply chain", "prompt injection", "auth bypass",
    "privilege escalation", "credential leak", "credential theft",
    "stolen credential", "secret key", "leaked key", "password leak",
    "encryption", "security advisory", "backdoor", "compromised", "data leak",
    "data breach", "zero day", "security flaw", "critical flaw", "phishing",
    "fingerprint",
)
_CRITICAL_SECURITY_TERMS = (
    "cve", "zero day", "actively exploited", "exploited in the wild",
    "privilege escalation", "auth bypass", "supply chain attack", "ransomware",
    "data breach", "data leak", "backdoor", "compromised",
    "critical vulnerability", "security advisory",
)
_PLATFORM_CHANGE_TERMS = (
    "deprecation", "deprecated", "end of life", "eol", "sunset", "shutdown",
    "discontinued", "breaking change", "api change", "pricing change",
    "price increase", "price hike", "api rates", "api pricing", "rate limit",
    "quota", "fallback", "failover", "usage policy", "data policy",
    "terms of service", "license", "licensing", "relicense", "relicensed",
    "refuses", "refusal", "refuse", "safeguard", "safeguards",
    "data processing", "model policy", "retirement", "retire", "retired",
)
_GOVERNANCE_TERMS = (
    "governance", "compliance", "soc 2", "iso 27001", "gdpr", "hipaa",
    "eu ai act", "regulation", "regulatory", "audit log", "audit", "approval",
    "policy", "policies", "policy control", "policy rules", "guardrail",
    "permissions", "rbac", "identity", "sso", "scim", "privacy",
    "data residency", "provenance", "attestation", "sbom", "zero trust",
    "sandbox", "sandboxed", "access control", "consent", "ftc", "antitrust",
)
_AI_PLATFORM_TERMS = (
    "ai", "llm", "openai", "anthropic", "claude", "chatgpt", "gemini",
    "deepseek", "mistral", "llama", "gpt", "opus", "sonnet", "haiku", "codex",
    "cursor", "copilot", "open weight", "open weights", "model", "agent",
    "agentic", "mcp", "inference", "tool calling", "coding agent",
    "context window", "fine tuning", "rag",
)
_INFRASTRUCTURE_TERMS = (
    "kubernetes", "docker", "database", "postgres", "postgresql", "linux",
    "kernel", "runtime", "compiler", "sdk", "api", "cloud", "infrastructure",
    "platform", "observability", "monitoring", "deployment", "devops",
    "gateway", "proxy", "dns", "tls", "storage", "network", "open source",
    "rust", "python", "typescript", "javascript", "golang", "java",
    "framework", "serverless", "microservice", "plugin",
)
_BUSINESS_TERMS = (
    "enterprise", "procurement", "vendor", "contract", "sla", "cost",
    "pricing", "budget", "subscription", "invoice", "billing", "renewal",
    "discount", "acquisition", "merger", "layoff", "hiring", "spend",
    "revenue", "customer", "refund", "refunded", "account locked", "ownership",
)
_MODERATE_TERMS = (
    "developer", "devtool", "cli", "automation", "workflow", "engineering",
    "productivity", "browser", "tool", "editor", "ide", "software", "coding",
    "release", "startup", "saas", "product", "desktop", "extension",
)
_NOISE_TERMS = (
    "seo", "marketing", "social media", "newsletter", "lead generation",
    "sales", "shopper", "shopping", "landing page", "website builder", "logo",
    "wallpaper", "theme", "template", "design system", "avatar",
    "voice changer", "song", "mixtape", "celebrity", "sports", "movie",
    "film", "music", "gaming", "chess", "recipe", "fashion", "dating",
    "travel", "politics", "election", "game", "diary", "satellites",
    "classroom",
)
_NOISY_RELEASE_RE = re.compile(
    r"release-attempt|chore\(release|dependabot|automated release|nightly|"
    r"\[skip ci\]|seed fixture|synthetic preview",
    re.IGNORECASE,
)
_PRERELEASE_RE = re.compile(
    r"(?<![a-z0-9])(alpha|beta|canary|rc|preview|nightly|dev)(?![a-z0-9])",
    re.IGNORECASE,
)
_URGENT_CHANGE_TERMS = (
    "deprecation", "deprecated", "end of life", "eol", "sunset", "shutdown",
    "discontinued", "breaking change", "pricing change", "price increase",
    "price hike", "api rates", "usage policy", "data policy",
    "terms of service", "license", "licensing", "safeguard", "safeguards",
    "retirement", "retire", "retired",
)


def _normalize_text(text: str) -> str:
    lowered = text.lower()
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    lowered = re.sub(r"(?<=[a-z])(?=[0-9])", " ", lowered)
    lowered = re.sub(r"(?<=[0-9])(?=[a-z])", " ", lowered)
    return " ".join(lowered.split())


def _term_pattern(term: str) -> re.Pattern[str]:
    normalized = _normalize_text(term)
    suffix = r"s?" if normalized and not normalized.endswith("s") else ""
    return re.compile(
        r"(?<![a-z0-9])" + re.escape(normalized) + suffix + r"(?![a-z0-9])"
    )


def _term_patterns(terms: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    seen: set[str] = set()
    patterns: list[re.Pattern[str]] = []
    for term in terms:
        normalized = _normalize_text(term)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        patterns.append(_term_pattern(normalized))
    return tuple(patterns)


_SCORING_GROUPS: tuple[tuple[int, tuple[re.Pattern[str], ...], bool], ...] = (
    (5, _term_patterns(_SECURITY_TERMS), True),
    (5, _term_patterns(_CRITICAL_SECURITY_TERMS), True),
    (5, _term_patterns(_PLATFORM_CHANGE_TERMS), True),
    (5, _term_patterns(_GOVERNANCE_TERMS), True),
    (3, _term_patterns(_BUSINESS_TERMS), True),
    (4, _term_patterns(_AI_PLATFORM_TERMS), False),
    (3, _term_patterns(_INFRASTRUCTURE_TERMS), False),
)
_MODERATE_PATTERNS = _term_patterns(_MODERATE_TERMS)
_NOISE_PATTERNS = _term_patterns(_NOISE_TERMS)
_URGENT_PATTERNS = _term_patterns(_CRITICAL_SECURITY_TERMS + _URGENT_CHANGE_TERMS)
_MIN_RELEVANCE_BY_SOURCE = {
    "hackernews": 5,
    "github": 11,
    "producthunt": 12,
}
_DEFAULT_MIN_RELEVANCE = 6


@dataclass
class Signal:
    source: str
    title: str
    url: str
    score: int | None
    comments: int | None
    published: str
    summary: str
    raw_text: str
    marker: str = ""


def _get_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> str:
    merged = {"User-Agent": USER_AGENT}
    if headers:
        merged.update(headers)
    request = urllib.request.Request(url, headers=merged)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000)
        charset = response.headers.get_content_charset() or "utf-8"
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")


def http_get_text(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0) -> str:
    return _get_text(url, headers=headers, timeout=timeout)


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0) -> Any:
    merged = {"Accept": "application/json"}
    if headers:
        merged.update(headers)
    return json.loads(_get_text(url, headers=merged, timeout=timeout))


def collect_hackernews(
    days: int = 7,
    min_points: int = 80,
    limit: int = 20,
    now: float | None = None,
    fetch_json: Callable[[str], Any] = http_get_json,
) -> list[Signal]:
    """Collect popular recent HN stories via the public Algolia API."""
    now_ts = int(now if now is not None else time.time())
    since = now_ts - days * 86400
    params = urllib.parse.urlencode(
        {
            "tags": "story",
            "numericFilters": f"created_at_i>{since},points>{min_points}",
            "hitsPerPage": limit,
        }
    )
    data = fetch_json(f"https://hn.algolia.com/api/v1/search?{params}")
    hits = data.get("hits", []) if isinstance(data, dict) else []
    signals: list[Signal] = []
    for hit in hits[:limit]:
        title = str(hit.get("title") or "").strip()
        if not title:
            continue
        object_id = hit.get("objectID") or ""
        url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}")
        points = hit.get("points")
        comments = hit.get("num_comments")
        story_text = str(hit.get("story_text") or "")
        raw_text = html_to_text(story_text) if story_text else ""
        score_int = int(points) if isinstance(points, (int, float)) else None
        comments_int = int(comments) if isinstance(comments, (int, float)) else None
        parts = []
        if score_int is not None:
            parts.append(f"{score_int} points")
        if comments_int is not None:
            parts.append(f"{comments_int} comments")
        signals.append(
            Signal(
                source="hackernews",
                title=title,
                url=url,
                score=score_int,
                comments=comments_int,
                published=str(hit.get("created_at") or ""),
                summary=", ".join(parts) + (" on Hacker News" if parts else "Hacker News story"),
                raw_text=raw_text,
            )
        )
    return signals


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_atom_entries(xml_text: str) -> list[dict[str, str]]:
    """Parse an Atom feed into simple entry dictionaries."""
    root = ET.fromstring(xml_text)
    entries: list[dict[str, str]] = []
    for element in root.iter():
        if _local_name(element.tag) != "entry":
            continue
        entry: dict[str, str] = {}
        for child in element:
            name = _local_name(child.tag)
            if name == "link":
                href = child.attrib.get("href")
                rel = child.attrib.get("rel", "alternate")
                if href and (rel == "alternate" or "link" not in entry):
                    entry["link"] = href
            elif name in {"title", "updated", "published", "content", "summary", "id"}:
                text = "".join(child.itertext()).strip()
                if name not in entry or text:
                    entry[name] = text
        if entry.get("title"):
            entries.append(entry)
    return entries


def parse_producthunt_feed(xml_text: str, limit: int = 20) -> list[Signal]:
    signals: list[Signal] = []
    for entry in parse_atom_entries(xml_text)[:limit]:
        title = entry.get("title", "").strip()
        if not title:
            continue
        content = entry.get("content") or entry.get("summary") or ""
        text = html_to_text(content) if "<" in content else content
        text = " ".join(text.split())
        signals.append(
            Signal(
                source="producthunt",
                title=title,
                url=entry.get("link") or "https://www.producthunt.com/",
                score=None,
                comments=None,
                published=entry.get("published") or entry.get("updated") or "",
                summary=text[:280],
                raw_text=text[:1800],
            )
        )
    return signals


def collect_producthunt(
    limit: int = 20,
    fetch_text: Callable[[str], str] = http_get_text,
) -> list[Signal]:
    feed = fetch_text("https://www.producthunt.com/feed")
    return parse_producthunt_feed(feed, limit=limit)


def collect_github(
    days: int = 7,
    min_stars: int = 100,
    limit: int = 10,
    now: float | None = None,
    fetch_json: Callable[[str], Any] = http_get_json,
    fetch_text: Callable[[str], str] = http_get_text,
) -> list[Signal]:
    """Find popular recently active repos and collect recent release entries."""
    now_ts = now if now is not None else time.time()
    since_dt = datetime.fromtimestamp(now_ts - days * 86400, tz=timezone.utc)
    since_date = since_dt.strftime("%Y-%m-%d")
    params = urllib.parse.urlencode(
        {
            "q": f"pushed:>{since_date} stars:>{min_stars} fork:false archived:false",
            "sort": "stars",
            "order": "desc",
            "per_page": max(limit * 4, 20),
        }
    )
    data = fetch_json(f"https://api.github.com/search/repositories?{params}")
    repos = data.get("items", []) if isinstance(data, dict) else []
    signals: list[Signal] = []

    for repo in repos:
        if len(signals) >= limit:
            break
        full_name = str(repo.get("full_name") or "").strip()
        if not full_name:
            continue
        stars = repo.get("stargazers_count")
        star_int = int(stars) if isinstance(stars, (int, float)) else None
        description = str(repo.get("description") or "").strip()
        release_url = f"https://github.com/{full_name}/releases.atom"
        try:
            feed = fetch_text(release_url)
            entries = parse_atom_entries(feed)
        except Exception:
            continue
        if not entries:
            continue
        entry = entries[0]
        updated = entry.get("updated") or entry.get("published") or ""
        # Keep releases published/updated inside the radar window when a date exists.
        if updated and updated[:10] < since_date:
            continue
        release_title = entry.get("title", "").strip() or "latest release"
        if _NOISY_RELEASE_RE.search(release_title):
            continue
        body = entry.get("content") or entry.get("summary") or ""
        body_text = html_to_text(body) if "<" in body else body
        body_text = " ".join(body_text.split())[:2200]
        summary_bits = []
        if star_int is not None:
            summary_bits.append(f"{star_int} GitHub stars")
        if description:
            summary_bits.append(description)
        signals.append(
            Signal(
                source="github",
                title=f"{full_name}: {release_title}",
                url=entry.get("link") or f"https://github.com/{full_name}/releases",
                score=star_int,
                comments=None,
                published=updated,
                summary=" · ".join(summary_bits)[:300],
                raw_text=body_text,
            )
        )
    return signals


def _relevance_profile(signal: Signal) -> tuple[int, bool]:
    """Return (CTO relevance score, whether a decision-impact theme matched)."""
    text = _normalize_text(
        f"{signal.title} {_snapshot_summary(signal)} {signal.raw_text[:900]}"
    )
    score = 0
    has_impact = False
    for weight, patterns, is_impact in _SCORING_GROUPS:
        matches = sum(1 for pattern in patterns if pattern.search(text))
        if matches:
            score += weight + min(2, matches - 1)
            if is_impact:
                has_impact = True
    score += min(3, sum(1 for pattern in _MODERATE_PATTERNS if pattern.search(text)))
    noise = sum(1 for pattern in _NOISE_PATTERNS if pattern.search(text))
    if noise:
        score -= min(2, noise) * 5
    if signal.source == "producthunt":
        # Product Hunt is mostly launch marketing; require a much stronger bar.
        score -= 3
    if signal.source == "hackernews" and len(signal.raw_text.strip()) < 80:
        # A bare title/link with no attached substance is weak evidence.
        score -= 2
    return score, has_impact


def _relevance(signal: Signal) -> int:
    return _relevance_profile(signal)[0]


def _priority(signal: Signal) -> float:
    score = _relevance(signal)
    popularity = 0.0
    if signal.score is not None:
        popularity += max(0, signal.score)
    if signal.comments is not None:
        popularity += max(0, signal.comments) * 0.5
    # Relevance dominates; popularity only breaks ties between relevant signals.
    return score * 20.0 + math.log1p(popularity)


def _qualifies(signal: Signal) -> bool:
    if signal.source == "github":
        if _NOISY_RELEASE_RE.search(signal.title):
            return False
        if _PRERELEASE_RE.search(signal.title):
            text = _normalize_text(
                f"{signal.title} {_snapshot_summary(signal)} {signal.raw_text[:900]}"
            )
            if not any(pattern.search(text) for pattern in _URGENT_PATTERNS):
                return False
    score, has_impact = _relevance_profile(signal)
    if not has_impact:
        return False
    minimum = _MIN_RELEVANCE_BY_SOURCE.get(signal.source, _DEFAULT_MIN_RELEVANCE)
    return score >= minimum


def _dedupe_key(signal: Signal) -> str:
    parsed = urllib.parse.urlparse(signal.url)
    if parsed.netloc and parsed.path:
        return f"{parsed.netloc.lower()}{parsed.path.rstrip('/')}"
    return signal.url.lower().strip()


def select_signals(signals: Iterable[Signal], limit: int = 9) -> list[Signal]:
    """Dedupe and keep only signals that clear the CTO decision-impact bar."""
    if limit <= 0:
        return []
    best: dict[str, Signal] = {}
    for signal in signals:
        key = _dedupe_key(signal)
        if not key:
            continue
        existing = best.get(key)
        if existing is None or _priority(signal) > _priority(existing):
            best[key] = signal

    qualified = [signal for signal in best.values() if _qualifies(signal)]
    qualified.sort(key=_priority, reverse=True)

    has_other_than_ph = any(signal.source != "producthunt" for signal in qualified)
    has_other_than_gh = any(signal.source != "github" for signal in qualified)
    max_producthunt = 2 if has_other_than_ph else limit
    max_github = 2 if has_other_than_gh else limit
    producthunt_count = 0
    github_count = 0
    selected: list[Signal] = []
    for signal in qualified:
        if signal.source == "producthunt":
            if producthunt_count >= max_producthunt:
                continue
            producthunt_count += 1
        elif signal.source == "github":
            if github_count >= max_github:
                continue
            github_count += 1
        selected.append(signal)
        if len(selected) >= limit:
            break
    for index, signal in enumerate(selected, start=1):
        signal.marker = f"[{index}]"
    return selected


def _enrich_signal(
    signal: Signal,
    fetch_page: Callable[[str], tuple[str, str]],
    max_chars: int = 1800,
) -> Signal:
    if signal.source == "producthunt":
        return signal
    if signal.raw_text and len(signal.raw_text) >= 400:
        return signal
    if not signal.url.startswith(("http://", "https://")):
        return signal
    try:
        page_text, _final_url = fetch_page(signal.url)
    except Exception:
        return signal
    if page_text:
        extra = " ".join(page_text.split())[:max_chars]
        signal.raw_text = (signal.raw_text + "\n" + extra).strip()[: max_chars + len(signal.raw_text)]
    return signal


def _candidate_shortlist(signals: list[Signal], limit: int) -> list[Signal]:
    """Dedupe and take the top prelim candidates for enrichment before ranking."""
    best: dict[str, Signal] = {}
    for signal in signals:
        key = _dedupe_key(signal)
        if key and (key not in best or _priority(signal) > _priority(best[key])):
            best[key] = signal
    ranked = sorted(best.values(), key=_priority, reverse=True)
    return ranked[: max(0, limit)]


def _enrich_signals(
    signals: list[Signal],
    fetch_page: Callable[[str], tuple[str, str]],
) -> list[Signal]:
    if not signals:
        return signals
    with ThreadPoolExecutor(max_workers=min(6, len(signals))) as executor:
        futures = [executor.submit(_enrich_signal, signal, fetch_page) for signal in signals]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception:
                pass
    return signals


def _snapshot_summary(signal: Signal) -> str:
    """Editorial summary only; drop popularity metadata the reader does not need."""
    summary = signal.summary.strip()
    if signal.source == "hackernews":
        return ""
    if signal.source == "github":
        match = re.match(r"^\d+\s+GitHub stars(?:\s*·\s*)?(.*)$", summary)
        if match:
            return match.group(1).strip()
    return summary


def build_radar_snapshot_text(signals: list[Signal]) -> str:
    lines = [
        "DECISION DELTA MULTI-SOURCE CTO RADAR SNAPSHOT",
        "Selected trending signals from Hacker News, Product Hunt, and GitHub releases.",
        "",
    ]
    source_names = {
        "hackernews": "Hacker News",
        "producthunt": "Product Hunt",
        "github": "GitHub release",
    }
    for signal in signals:
        marker = signal.marker or f"[{len(lines)}]"
        display = source_names.get(signal.source, signal.source)
        lines.append(f"=== SIGNAL {marker} — SOURCE: {display} ===")
        lines.append(f"TITLE: {signal.title}")
        lines.append(f"URL: {signal.url}")
        if signal.published:
            lines.append(f"PUBLISHED: {signal.published}")
        summary = _snapshot_summary(signal)
        if summary:
            lines.append(f"SUMMARY: {summary}")
        if signal.raw_text:
            lines.append("TEXT:")
            lines.append(signal.raw_text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def radar_selftest() -> dict[str, Any]:
    """Offline multi-source demo: clean radar draft passes, poisoned drafts block."""
    raw_signals = [
        Signal(
            source="hackernews",
            title="Show HN: Rattle compiler ships proof-based Rust tooling",
            url="https://news.ycombinator.com/item?id=101",
            score=210,
            comments=90,
            published="2026-12-20T08:00:00Z",
            summary="210 points, 90 comments on Hacker News",
            raw_text=(
                'A security advisory accompanies the release; the notes state '
                '"proof checks run on every build" and claim 30 percent fewer defects.'
            ),
        ),
        Signal(
            source="producthunt",
            title="Policy Gate for Coding Agents",
            url="https://www.producthunt.com/products/policy-gate",
            score=None,
            comments=None,
            published="2026-12-20T10:00:00Z",
            summary="Approval prompts and audit logging for agent tool calls.",
            raw_text="Approval prompts and audit logging for agent tool calls in engineering teams.",
        ),
        Signal(
            source="github",
            title="acme/agent-kit: v2.4.0",
            url="https://github.com/acme/agent-kit/releases/tag/v2.4.0",
            score=4200,
            comments=None,
            published="2026-12-20T09:00:00Z",
            summary="4200 GitHub stars · Policy layer for coding agents",
            raw_text="Adds signed policy bundles and audit logs for coding agents.",
        ),
    ]
    selected = select_signals(raw_signals, limit=3)
    snapshot_text = build_radar_snapshot_text(selected)
    snap = make_snapshot(snapshot_text, RADAR_SNAPSHOT_URL)
    # Fixed test draft for the deterministic gate; not a production generator.
    clean = (
        "# Decision Delta: Proof-based Rust tooling meets agent policy controls\n\n"
        "## WHAT CHANGED\n\n"
        'The release notes state "proof checks run on every build" and claim '
        "30 percent fewer defects. [1] Policy Gate for Coding Agents covers "
        "approval prompts and audit logging for agent tool calls. [2] "
        "acme/agent-kit adds signed policy bundles and audit logs for coding "
        "agents. [3]\n\n"
        "## THE DECISION THIS TOUCHES\n\n"
        "Whether to pair proof-based build checks with agent approval controls "
        "before expanding coding-agent adoption.\n\n"
        "## RECOMMENDED ACTION\n\n"
        "1. Verify the cited release notes and policy controls against current "
        "agent tooling. [1] [2] [3]\n\n"
        "## WHAT WE COULDN'T VERIFY\n\n"
        "Whether adoption is sustained beyond the attached snapshot.\n"
    )

    def check(draft: str) -> dict[str, Any]:
        rows = build_ledger_for_draft(draft, snap)
        result = gate(draft, rows, snap["sha256"])
        return {
            "published": result.published,
            "checked": result.checked,
            "violations": list(result.violations),
        }

    clean_case = check(clean)
    quote_draft = clean.replace(
        "## THE DECISION THIS TOUCHES",
        'An analyst says "this removes all supply-chain risk" [1].\n\n'
        "## THE DECISION THIS TOUCHES",
    )
    number_draft = clean.replace(
        "## THE DECISION THIS TOUCHES",
        "This cuts exposure by 987 percent [1].\n\n"
        "## THE DECISION THIS TOUCHES",
    )
    quote_case = check(quote_draft)
    number_case = check(number_draft)
    ok = (
        clean_case["published"]
        and not quote_case["published"]
        and any(v.startswith("UNSUPPORTED QUOTE:") for v in quote_case["violations"])
        and not number_case["published"]
        and any(v.startswith("UNSUPPORTED NUMBER:") for v in number_case["violations"])
    )
    return {
        "ok": ok,
        "signals": [signal.marker for signal in selected],
        "cases": {
            "clean": clean_case,
            "poisoned_quote": quote_case,
            "poisoned_number": number_case,
        },
    }


def _load_seen(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    urls = data.get("urls", []) if isinstance(data, dict) else data
    return {str(url) for url in urls} if isinstance(urls, list) else set()


def _save_seen(path: Path, seen: set[str]) -> None:
    path.write_text(
        json.dumps(
            {"updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "urls": sorted(seen)},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def run_radar(
    sources: Iterable[str] = DEFAULT_SOURCES,
    *,
    days: int = 7,
    limit: int = 9,
    min_points: int = 80,
    min_stars: int = 100,
    agent_mode: str = "auto",
    model: str | None = None,
    out_dir: str | Path | None = None,
    repair_attempts: int = 1,
    include_seen: bool = False,
    enrich_articles: bool = True,
    now: float | None = None,
    site_dir: str | Path | None = None,
    base_route: str = "/briefs",
    fetch_json: Callable[[str], Any] = http_get_json,
    fetch_text: Callable[[str], str] = http_get_text,
    fetch_page: Callable[[str], tuple[str, str]] = fetch_url,
) -> dict[str, Any]:
    """Collect, rank, synthesize with agents, and gate a multi-source radar brief."""
    if agent_mode not in ("auto", "opencode"):
        raise ValueError(f"unknown agent mode: {agent_mode}")
    if find_opencode() is None:
        raise OpencodeUnavailable(
            "opencode binary not found on PATH; this radar requires the OpenCode agents"
        )

    source_list = [source.strip().lower() for source in sources if source.strip()]
    if not source_list:
        raise ValueError("no sources selected")
    output_dir = Path(out_dir) if out_dir is not None else Path(DEFAULT_RADAR_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    seen_path = output_dir / "seen.json"
    seen = set() if include_seen else _load_seen(seen_path)

    collected: list[Signal] = []
    source_stats: dict[str, dict[str, Any]] = {}
    for source in source_list:
        stats: dict[str, Any] = {"collected": 0, "new": 0, "error": None}
        try:
            if source == "hackernews":
                items = collect_hackernews(
                    days=days,
                    min_points=min_points,
                    limit=max(limit * 3, 20),
                    now=now,
                    fetch_json=fetch_json,
                )
            elif source == "producthunt":
                items = collect_producthunt(
                    limit=max(limit * 3, 20),
                    fetch_text=fetch_text,
                )
            elif source == "github":
                items = collect_github(
                    days=days,
                    min_stars=min_stars,
                    limit=max(limit, 6),
                    now=now,
                    fetch_json=fetch_json,
                    fetch_text=fetch_text,
                )
            else:
                raise ValueError(f"unknown source: {source}")
        except Exception as exc:
            stats["error"] = f"{type(exc).__name__}: {exc}"
            source_stats[source] = stats
            continue
        fresh = [item for item in items if item.url not in seen]
        stats["collected"] = len(items)
        stats["new"] = len(fresh)
        source_stats[source] = stats
        collected.extend(fresh)

    if not collected:
        errors = {k: v["error"] for k, v in source_stats.items() if v.get("error")}
        if errors:
            raise RuntimeError(f"all selected sources failed or returned no new signals: {errors}")
        raise RuntimeError(
            "no new signals found (all were already seen; use --include-seen to include them)"
        )

    candidate_pool = collected
    if enrich_articles:
        shortlist = _candidate_shortlist(collected, limit=max(limit * 2, 12))
        _enrich_signals(shortlist, fetch_page)
        candidate_pool = shortlist

    selected = select_signals(candidate_pool, limit=limit)
    if not selected:
        raise RuntimeError(
            "no signals met the CTO decision-impact bar for this window; "
            "try a longer --days window or more sources"
        )

    # Mark surfaced signals as seen. Unselected signals remain eligible so a
    # high-value item crowded out by the limit can surface on the next run.
    all_seen = set(seen)
    all_seen.update(signal.url for signal in selected)
    _save_seen(seen_path, all_seen)

    snapshot_text = build_radar_snapshot_text(selected)
    snap = make_snapshot(snapshot_text, RADAR_SNAPSHOT_URL)
    save_snapshot(snap, output_dir / "snapshot.json")
    source_file = output_dir / "source.txt"
    source_file.write_text(snapshot_text, encoding="utf-8")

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

    radar_prompt_base = _resolve(RADAR_PROMPT).read_text(encoding="utf-8")
    radar_prompt = (
        radar_prompt_base.rstrip()
        + "\n\nTriage decision:\n"
        + json.dumps(triage, ensure_ascii=False)
        + "\n"
    )
    brief_run = run_agent(
        radar_prompt,
        "brief",
        files=(str(source_file),),
        model=model,
    )
    draft = brief_run.text
    if not draft.strip():
        raise RuntimeError(
            "radar brief agent produced no text; refusing to generate a deterministic draft"
        )
    brief_summary = _summary_from_run(brief_run)

    ledger_rows = build_ledger_for_draft(draft, snap)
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
            radar_prompt_base.rstrip()
            + "\n\nTriage decision:\n"
            + json.dumps(triage, ensure_ascii=False)
            + "\n\nPrevious draft:\n"
            + draft
            + "\n\nThe deterministic gate blocked the previous draft with these violations:\n"
            + "\n".join(f"- {v}" for v in result.violations)
            + "\n\nRewrite the synthesis using ONLY the attached snapshot. "
            "Fix every violation. Do not invent quotations or numbers.\n"
        )
        repaired = run_agent(
            repair_prompt,
            "brief",
            files=(str(source_file),),
            model=model,
        )
        repair_summaries.append(_summary_from_run(repaired))
        if repaired.text.strip():
            draft = repaired.text
            brief_summary = _summary_from_run(repaired)
            ledger_rows = build_ledger_for_draft(draft, snap)
            gate_result = gate(draft, ledger_rows, snap["sha256"])
            result = WorkflowGateResult(
                published=gate_result.published,
                violations=gate_result.violations,
                checked=gate_result.checked,
            )

    triage_summary = _summary_from_run(triage_run)

    citations = [
        {
            "marker": signal.marker,
            "source": signal.source,
            "title": signal.title,
            "url": signal.url,
            "snapshot_sha256": snap["sha256"],
        }
        for signal in selected
    ]
    payload = _write_payload(
        draft,
        snap,
        result,
        ledger_rows,
        source_label="multi-source radar",
        citations=citations,
    )
    payload["signals"] = [
        {
            "marker": signal.marker,
            "source": signal.source,
            "title": signal.title,
            "url": signal.url,
            "score": signal.score,
            "comments": signal.comments,
            "relevance": _relevance(signal),
            "published": signal.published,
            "summary": signal.summary,
        }
        for signal in selected
    ]
    payload["sources"] = source_stats

    verified_count = sum(1 for row in ledger_rows if row.status == "verified")
    unverified_count = sum(1 for row in ledger_rows if row.status == "unverified")
    preview_html = _render_preview(draft, payload, result, verified_count, unverified_count)

    artifacts = {
        "snapshot": output_dir / "snapshot.json",
        "source": output_dir / "source.txt",
        "signals": output_dir / "signals.json",
        "seen": seen_path,
        "draft": output_dir / "draft.md",
        "brief_md": output_dir / "brief.md",
        "brief_mdx": output_dir / "brief.mdx",
        "brief_json": output_dir / "brief.json",
        "citations": output_dir / "citations.json",
        "preview_html": output_dir / "preview.html",
        "manifest": output_dir / "manifest.json",
    }

    artifacts["signals"].write_text(
        json.dumps(payload["signals"], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    artifacts["draft"].write_text(draft, encoding="utf-8")
    artifacts["brief_md"].write_text(payload["body_markdown"], encoding="utf-8")
    artifacts["brief_mdx"].write_text(_render_mdx(payload), encoding="utf-8")
    artifacts["brief_json"].write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    artifacts["citations"].write_text(
        json.dumps(citations, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    artifacts["preview_html"].write_text(preview_html, encoding="utf-8")

    manifest: dict[str, Any] = {
        "run_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "workflow": "cto-signal-radar",
        "generator": mode,
        "model": model,
        "window": {"days": days, "since_date": datetime.fromtimestamp((now or time.time()) - days * 86400, tz=timezone.utc).strftime("%Y-%m-%d")},
        "source_stats": source_stats,
        "snapshot": {
            "path": str(output_dir / "snapshot.json"),
            "url": snap["url"],
            "sha256": snap["sha256"],
        },
        "signals": payload["signals"],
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
