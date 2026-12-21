# Integrating with ctaio.dev

ctaio.dev is a CTO-facing publication network covering AI strategy and
engineering leadership. This workflow produces **verified CTO briefs** from
primary sources — a URL, release notes, docs page, advisory, or local file —
with a deterministic publish gate that blocks fabricated quotes and numbers.

It is not tied to one example source. Two modes:

**Automatic weekly radar** — collects new/trending items itself from Hacker
News, Product Hunt, and popular GitHub repo releases, dedupes against
`seen.json`, ranks for CTO relevance, and synthesizes across the bundle:

```bash
python3 -m dd.cli radar
python3 -m dd.cli radar --days 7 --limit 9 --site-dir dist --base-route /briefs
```

**Single source** — run on any URL/file/text/stdin:

```bash
python3 -m dd.cli run https://example.com/source
python3 -m dd.cli run path/to/source.txt --url https://source.example/page
python3 -m dd.cli run --text "Source text..." --url https://source.example
cat source.txt | python3 -m dd.cli run -
```

Default output is `runs/workflow/`. `--out-dir` writes raw artifacts wherever
you want them, and `--site-dir` exports a published brief into static site
files:

```bash
python3 -m dd.cli run https://source.example/page --out-dir runs/issue --site-dir dist --base-route /briefs
```

The static export (`dd/site.py`) refuses blocked briefs or hash mismatches and
writes:

```text
<site-dir>/briefs/<slug>/index.html   article page
<site-dir>/briefs/index.html           published briefs index
<site-dir>/content/briefs/<slug>.mdx   content-collection copy
<site-dir>/data/briefs/<slug>.json     structured brief payload
<site-dir>/data/briefs/index.json      machine-readable published index
```

## How it plugs into the site

Each run writes portable content artifacts:

| File | Use on ctaio.dev |
|---|---|
| `brief.md` | Editorial Markdown for review or pasting into a CMS |
| `brief.mdx` | Markdown + frontmatter (`title`, `slug`, `type: "cto-brief"`, `summary`, `source_url`, `source_sha256`, `verification`) for a static content collection |
| `brief.json` | Versioned `decisiondelta.brief.v1` payload with title, slug, summary, sections (Markdown + HTML), citations, verification, source |
| `preview.html` | Self-contained visual preview with gate verdict — open directly in a browser |
| `citations.json` | Source URLs/markers, snapshot SHA-256, ledger claim IDs |
| `signals.json` (radar) | Selected HN/Product Hunt/GitHub signals with markers, URLs, scores, summaries |
| `seen.json` (radar) | Previously collected URLs so weekly runs surface only new signals |
| `manifest.json` | Full audit trail: source stats, snapshot hash, triage, ledger rows/statuses, gate verdict, agent run metadata, repair attempts |
| `snapshot.json` / `source.txt` | Reproducible source snapshot and exact fetched/combined text |

A site can load `brief.mdx` into its content collection or render
`brief.json` sections with its existing templates. Only publish when
`brief.json.verification.published` (or `manifest.json.gate.published`) is
true. The workflow writes artifacts for blocked drafts too, but marks
`verification: "blocked"` and records the violations in the manifest/preview.

## Workflow modes

- `--agent auto` (default) and `--agent opencode`: both require the headless
  OpenCode agents on PATH. They run triage then brief/synthesis agents with the
  snapshot attached, parse the triage JSON, and can send gate violations back
  to the brief agent for one bounded repair pass before re-gating. If
  `opencode` is missing or returns no draft, the command fails clearly; there
  is no deterministic draft generator.
- The original fixture pipeline (`pipeline --agent stub`) still supports the
  build spec's fixture-backed stub mode; `run` and `radar` do not.

`python3 -m dd.cli radar-selftest` demonstrates offline that a fixed clean
multi-source draft publishes while versions with a fabricated quote and a
fabricated number are blocked by the same deterministic gate.

## Why it is safe for editorial use

- **No LLM in the verdict path.** `dd/gate.py` is pure deterministic code.
- **Verbatim verification.** Quotes and numbers must appear exactly in the
  snapshot; no similarity, case folding, or normalization.
- **Hash-bound ledger.** Rows only support claims for the matching snapshot
  SHA-256; sources and citations are auditable.
- **Fail closed.** Unsupported body claims, invented caveat claims, or hash
  mismatch block publication.
- **Least-privilege agents.** `opencode.json` allows read/glob/grep and denies
  bash/edit/task/webfetch/websearch, with no `ask` rules that could stall a
  headless run.
- **No deterministic fake memo.** If OpenCode is absent or returns no draft,
  `run`/`radar` fail instead of synthesizing a templated brief and labeling it
  published. Deterministic code is limited to snapshots, ledger verification,
  and the gate.
