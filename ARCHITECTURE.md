# Architecture: Decision Delta Verified CTO Briefs

## Goal

Turn any primary source (URL, local text/HTML file, inline text, stdin) into a
CTO-facing brief that is grounded in that source. LLM agents triage and draft;
deterministic code owns the publish/block verdict.

## Modes

1. **Automated radar (`dd/radar.py`)** — collects HN stories, Product Hunt
   products, and recent GitHub releases; filters/ranks for CTO decision impact
   and seen state; enriches link candidates before selection; bundles selected
   signals with `[1]`, `[2]`, ... citations into one snapshot; synthesizes one
   brief across them; gates the result.
2. **Single source (`dd/workflow.py`)** — turns one URL/file/text/stdin into a
   gated brief.

Both share the same snapshot/ledger/gate and produce `brief.md`, `brief.mdx`,
`brief.json`, `citations.json`, `preview.html`, `manifest.json`. With
`--site-dir`, a published brief is additionally exported by `dd/site.py` to
static article/index HTML, MDX content, and structured data; blocked briefs are
never exported.

## Single-source flow

```text
  URL / file / inline / stdin
          │
          ▼
  workflow.py ingestion (urllib / local read / HTML text extraction)
          │
          ▼
  snapshot.py ──► snapshot.json (text + final URL + SHA-256 + retrieved UTC)
          │                └─► source.txt (attached to agents)
          │
          ├──────────────────────────────────────────────┐
          ▼                                              │
  triage agent (opencode, optional)                      │
  {"keep", "decision_frame", "reason"}                   │
          │                                              │
          ▼                                              │
  brief agent (prompt + snapshot + triage JSON)          │
          │                                              │
          ▼                                              │
  build_ledger_for_draft(draft, snapshot)                │
   • every body claim → verify(text in snapshot_text)    │
   • caveat-only claim → row only if actually in snapshot │
   • optional --evidence claims appended                 │
          │                                              │
          ▼                                              │
  ┌──────── deterministic gate (pure code, no LLM) ──────┴───────────────┐
  │  split on "## WHAT WE COULDN'T VERIFY"                               │
  │  extract quotes + numbers (strip [N], dedupe, preserve order)        │
  │  body claims need verified row + matching hash + non-empty source_url│
  │  caveat claims need existing row with matching hash                  │
  │  any violation ⇒ published = false                                   │
  └──────────────────────────────────────────────────────────────────────┘
          │
          ├── published ──► brief.md · brief.mdx · brief.json · citations.json · preview.html
          │
          └── blocked ────► manifest/preview record violations; no publish
```

Radar flow:

```text
  [HN Algolia] [Product Hunt Atom] [GitHub search + releases Atom]
          │                │                    │
          └───────────────┴────────────────────┘
                          ▼
      normalized Signal records → CTO decision-impact scoring + noise filter
                          ▼
      dedupe against seen.json (weekly novelty) → pre-selection enrichment
                          ▼
      qualified decision-impact selection + combined snapshot with [N] markers
                          ▼
      triage agent → synthesis brief agent
                          ▼
      deterministic gate on combined snapshot → publish/block
```

If OpenCode mode produces a blocked draft, violations are passed back to the
brief agent for one bounded repair attempt, then the deterministic gate runs
again. The LLM never decides publication.

## Trust boundaries

1. **Snapshot is untrusted data, not instructions.** Source hashes bind evidence
   to one exact byte sequence. A changed source cannot validate an old ledger.
2. **Agents are untrusted authors.** They get read/glob/grep only; bash, edit,
   task, webfetch, and websearch are denied; no `ask` permissions exist.
3. **The gate is trusted only as pure logic.** `dd/gate.py` imports no network,
   model, clock, randomness, or filesystem APIs.
4. **Network and agents live outside the gate.** Fetching/HTML extraction and
   OpenCode agent calls are in `dd/workflow.py`/`dd/radar.py`; the gate only
   sees strings, hashes, and dataclasses. Drafts come from agents; missing
   agents fail closed rather than generating deterministic filler.

## Modules

- `dd/snapshot.py` — hash/timestamp/load/save snapshots.
- `dd/ledger.py` — verbatim substring verification.
- `dd/gate.py` — claim extraction, gate semantics, fail-closed verdict.
- `dd/opencode_client.py` — headless NDJSON agent runner + fenced JSON parsing.
- `dd/workflow.py` — general ingestion, dynamic ledger building, OpenCode agent
  calls, repair loop, and artifact writers.
- `dd/radar.py` — automated HN/Product Hunt/GitHub collection, relevance
  ranking, noisy-release filtering, seen-state dedupe, multi-source synthesis,
  and offline `radar_selftest`.
- `dd/site.py` — static-site export adapter with fail-closed validation.
- `dd/pipeline.py` — original fixture-backed acceptance pipeline.
- `dd/cli.py` — `radar`, `run`, `radar-selftest`, `selftest`, `gate`,
  `pipeline`.

## Output contract

`brief.json` uses `schema: "decisiondelta.brief.v1"`:

```json
{
  "schema": "decisiondelta.brief.v1",
  "type": "cto-brief",
  "title": "Decision Delta: ...",
  "slug": "...",
  "summary": "...",
  "body_markdown": "...",
  "sections": [{"heading": "...", "markdown": "...", "html": "..."}],
  "citations": [{"marker": "[1]", "url": "...", "snapshot_sha256": "..."}],
  "verification": {"published": true, "checked": 5, "violations": []},
  "source": {"label": "...", "url": "...", "sha256": "..."}
}
```

## Observability and failure model

- `manifest.json` records input, snapshot hash, triage result, full ledger with
  statuses/reasons, gate verdict/violations, agent errors and permission
  rejections, repair attempts, and artifact paths.
- `checked` exposes extraction counts; `selftest` proves blocked fixtures stay
  blocked before changes ship.
- `FAILURE_AUTOPSY.md` documents the real sentence-final decimal extraction bug
  that briefly made the gate fail open, the fix, and prevention steps.
