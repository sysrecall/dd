# decision-delta

**Product thesis:** AI made convincing prose cheap; trust is now the scarce
product. A CTO does not need another summary generator. They need a radar that
surfaces only decisions they would be harmed by missing, and a memo that can
prove every quote and number came from the source.

Decision Delta is an agentic CTO signal system with three stages:

1. **triage** — an OpenCode agent decides whether a signal changes a CTO decision.
2. **brief** — an OpenCode agent writes the memo from the attached snapshot.
3. **gate** — plain, deterministic code publishes or blocks the memo.

The gate is the point: **the model drafts, code decides.** No LLM runs in the
verdict path.

## Architecture

```mermaid
flowchart TD
    subgraph Inputs["Inputs"]
        HN["Hacker News Algolia API"]
        PH["Product Hunt Atom feed"]
        GH["GitHub search + release feeds"]
        Single["URL / file / text / stdin"]
    end

    subgraph Prep["Deterministic collection & preparation"]
        Collect["dd/radar.py<br/>collect, dedupe, enrich links"]
        Select["Decision-impact scoring<br/>noise + prerelease filters"]
        Snapshot["dd/snapshot.py<br/>source.txt + snapshot.json<br/>SHA-256 hash"]
    end

    subgraph Agents["OpenCode agents (untrusted authors)"]
        Triage["triage agent<br/>prompts/triage.md<br/>decision frame JSON"]
        Brief["brief agent<br/>prompts/radar_brief.md / brief.md<br/>Markdown draft"]
    end

    subgraph Trust["Trusted deterministic boundary"]
        Ledger["dd/workflow.py + dd/ledger.py<br/>extract claims, build ledger"]
        Gate["dd/gate.py<br/>pure fail-closed gate<br/>exact quote/number + hash match"]
    end

    subgraph Results["Results"]
        Repair["Bounded repair<br/>violations sent back to brief agent"]
        Publish["Published artifacts<br/>brief.md / mdx / json<br/>preview.html / site export"]
        Block["Blocked<br/>violations recorded<br/>nothing published"]
    end

    HN --> Collect
    PH --> Collect
    GH --> Collect
    Collect --> Select --> Snapshot
    Single --> Snapshot
    Snapshot -->|"source attachment"| Triage
    Triage -->|"decision frame JSON"| Brief
    Snapshot -->|"source attachment"| Brief
    Brief -->|"draft"| Ledger --> Gate
    Gate -->|"published"| Publish
    Gate -->|"blocked, repair left"| Repair
    Repair -->|"violations + previous draft"| Brief
    Gate -->|"blocked"| Block
```

The two agents never decide publication. The snapshot hash and every quoted
string and number are checked by plain Python code outside the LLM path.

## What makes this judgment, not a prompt wrapper

- **Agents cannot approve their own hallucinations.** Every quote and number in
  the draft is extracted and checked by exact substring match against a
  hash-bound snapshot. Fail-closed; no similarity score, no LLM judge.
- **I removed the deterministic “fallback draft.”** It produced fake agentic
  output when OpenCode was unavailable. Now `run`/`radar` fail clearly instead
  of publishing a templated memo.
- **I stopped judging signals by popularity.** HN points/comments and GitHub
  stars made the brief narrate how loud a post was, not why a CTO should care.
  Selection now requires decision impact (security, policy, governance, vendor
  /cost, platform risk); popularity only breaks ties. Launch marketing,
  link-only chatter, and minor high-star releases are dropped instead of filling
  a quota.
- **AI output was treated as a draft to challenge, not a result to ship.**
  Gate violations are sent back to the brief agent for a bounded repair, then
  re-gated. Sources are enriched before selection so headlines are not trusted
  alone.
- **The real failure is documented.** `FAILURE_AUTOPSY.md` records a
  sentence-final decimal bug that briefly made the gate fail open, the fix,
  and the prevention lesson — because trust claims are only credible if
  failures are visible.

## Evidence it runs

`python3 -m dd.cli radar` runs live against Hacker News, Product Hunt, and
GitHub releases, writes a verifiable brief/preview/JSON bundle, and the
deterministic gate checks the result. The test suite covers the original
acceptance gate, real subprocess/NDJSON OpenCode repair flow, collection and
selection, static-site export, and the no-agent fail-closed path.

A real generated artifact is included in `examples/live-radar-preview.html`
and `examples/live-radar-brief.md` — a live radar run whose top signals included
an unpatched iOS sandbox escape and Canada's Bill C-22, with every quote and
number verified against the snapshot. Open the preview to see the product
surface, not just the code.

## Reviewer quickstart

Requirements: Python 3.10+ and `opencode` available on `PATH`.

```bash
python3 -m dd.cli selftest
python3 -m dd.cli radar-selftest
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider
python3 -m dd.cli radar --include-seen --out-dir /tmp/decision-delta-radar
open /tmp/decision-delta-radar/preview.html   # macOS; use xdg-open on Linux
```

`selftest` and `radar-selftest` are offline. The live radar run needs network
and OpenCode; it fails closed if `opencode` is unavailable instead of
generating a fallback memo.

## Product scope and next moves

This is a working product wedge, not a claim of a finished platform: the hard
problem is trustworthy AI synthesis for decision-makers, so I spent the build
on the trust boundary, source quality, and a usable output contract rather
than a vanity dashboard.

- **Who it is for:** CTOs, CIOs, and strategy/security teams who need a weekly
  signal memo they can forward without fact-checking every quote.
- **Why now:** AI text is abundant and vendor/policy/security changes are
  fast; the bottleneck is no longer summary generation, it is verification and
  relevance.
- **What I deliberately left out:** accounts, a database, and a live dashboard
  until the signal and verification loop earns them. The static site/JSON/MDX
  adapter is the integration seam for `ctaio.dev`.
- **Next 30 days if shipping:** add a small human review queue for “important
  but missed” feedback, measure precision/recall on CTO-selected briefs, add
  source-specific adapters (NVD, vendor status feeds, regulator notices), and
  track which briefs drive a decision or action.

## Automated CTO signal radar

`python3 -m dd.cli radar` collects new/trending signals automatically — no URL
list or evidence file required:

- **Hacker News** popular recent stories (Algolia API)
- **Product Hunt** new products (Atom feed)
- **GitHub** recent releases from popular active repos (Search API + release feeds)

It dedupes and ranks signals by **CTO decision impact** — security exposure,
platform/policy changes, governance/audit/compliance, vendor or cost risk, and
infrastructure exposure — not popularity. Product Hunt launch marketing,
link-only chatter, minor high-star release notes, and low-signal items are
rejected rather than used to fill a quota; popularity only breaks ties between
relevant items. Link posts are enriched before final selection so relevance is
judged on attached substance, not just the headline.

Selected signals are marked in `seen.json` so weekly runs surface what is new
without losing an important item that was crowded out by the slot limit. The
selected signals are bundled into one snapshot, OpenCode agents synthesize one
brief across them (judgment/pattern/decision), and the deterministic gate checks
every quote and number. If `opencode` is unavailable the command fails clearly;
it never fabricates a brief with a deterministic template.

```bash
python3 -m dd.cli radar
python3 -m dd.cli radar --days 7 --limit 9 --sources hackernews,producthunt,github
python3 -m dd.cli radar --out-dir runs/radar --agent auto
python3 -m dd.cli radar --include-seen   # re-include already-seen URLs
```

Default output: `runs/radar/` with `brief.md`, `brief.mdx`, `brief.json`,
`signals.json`, `citations.json`, `preview.html`, `snapshot.json`, `source.txt`,
`seen.json`, and `manifest.json`. For a weekly schedule, run the radar every
Wednesday (for example from cron) and point `--out-dir` at your review queue.

Pass `--site-dir <path>` (with optional `--base-route /briefs`) to export a
published brief directly as static site files: an article page, a route index,
a content-collection MDX copy, and structured JSON data. Blocked briefs are
never exported.

## Ready-to-run single-source workflow

`python3 -m dd.cli run` works on any real input — a URL, a local text/HTML
file, inline text, or stdin:

```bash
python3 -m dd.cli run https://example.com/an-article
python3 -m dd.cli run path/to/source.txt --url https://source.example/page
python3 -m dd.cli run --text "Your source text..." --url https://source.example
cat source.txt | python3 -m dd.cli run -
```

What it does end to end:

1. Fetches a URL or reads a file/stdin and turns HTML into readable text.
2. Creates a snapshot (`snapshot.json`) with SHA-256, URL, timestamp, and text.
3. Runs the triage and brief agents through headless `opencode`. If
   `opencode` is not installed the command fails clearly.
4. Builds ledger rows from the draft claims and verifies them against the
   snapshot by verbatim substring.
5. Gates the draft with the pure deterministic gate. If the brief agent
   produced a blocked draft, optionally sends the violations back to the brief
   agent once and re-gates.
7. Writes the result to `runs/workflow/` by default:
   - `brief.md` — verified brief Markdown
   - `brief.mdx` — same brief with site frontmatter
   - `brief.json` — structured `decisiondelta.brief.v1` payload for a site/CMS
   - `preview.html` — self-contained HTML preview with gate verdict
   - `citations.json` — `[1]` source URL, snapshot hash, ledger claim IDs
   - `snapshot.json`, `source.txt`, `draft.md`, `manifest.json`

`--agent auto` and `--agent opencode` both run the OpenCode agents; the
command exits with an error if `opencode` is not on PATH. Use
`--evidence path.json` if you want to supply additional claims in the same
`kind`/`text` shape as `fixtures/evidence_okta.json`. Use
`--site-dir dist --base-route /briefs` to export the verified result into
static site files (same adapter as radar). `python3 -m dd.cli radar-selftest`
runs an offline multi-source gate check: a fixed clean draft publishes while
fabricated quote and number versions are blocked.

See `INTEGRATION.md` for how the output drops into ctaio.dev, `ARCHITECTURE.md`
for the flow and trust boundaries, and `FAILURE_AUTOPSY.md` for the real
deterministic-gate bug found and fixed during the build.

## Layout

- `dd/snapshot.py` — hash snapshot text (`sha256` of UTF-8), timestamp with a
  UTC `...Z` value, and load/save JSON snapshots (creating parent dirs).
- `dd/ledger.py` — `verify(...)` performs a verbatim substring check
  (`text in snapshot_text`) with no normalization. Empty claims or snapshots
  are `unverified`.
- `dd/gate.py` — pure `gate(draft, ledger, expected_hash)` and
  `extract_claims(text)`, plus `LedgerRow` and `GateResult`. No network, model,
  clock, randomness, or filesystem access.
- `dd/opencode_client.py` — `run_agent(...)` invokes
  `opencode run --agent ... --format json`, parses NDJSON events line by line,
  assembles text/errors/permission rejections, and tolerates fenced JSON.
- `dd/workflow.py` — general ready-to-run workflow: URL/file/stdin ingestion,
  HTML text extraction, automatic ledger building, OpenCode agent calls with
  bounded repair, and artifact writers.
- `dd/radar.py` — automated HN/Product Hunt/GitHub collectors, decision-impact
  relevance scoring, pre-selection enrichment, noisy-release filtering,
  seen-state dedupe, multi-source snapshot bundling, OpenCode synthesis calls
  with bounded repair, radar artifacts, and offline `radar_selftest`.
- `dd/site.py` — fail-closed static-site export adapter: article page, route
  index, MDX content copy, structured JSON data, and published index.
- `dd/pipeline.py` — original fixture-backed pipeline contract and manifest.
- `dd/cli.py` — `radar`, `run`, `radar-selftest`, `selftest`, `gate <path>`,
  and `pipeline` commands.
- `opencode.json` — `triage` and `brief` primary agents restricted to
  read/glob/grep; bash, edit, task, webfetch, and websearch are denied. No
  `ask` permissions. Sharing is disabled and autoupdate is off.
- `prompts/triage.md`, `prompts/brief.md`, `prompts/radar_brief.md` — agent
  instructions requiring verbatim quotes, snapshot-only numbers, citation
  markers, and fixed headings.
- `qa/test_workflow.py`, `qa/test_radar.py`, `qa/test_site.py`,
  `qa/test_opencode_flow.py` — workflow, radar, static-site, and real
  subprocess/NDJSON OpenCode repair-loop checks (original `tests/` and
  `fixtures/` remain unmodified).

## Gate semantics

- Citation markers like `[1]` are stripped before claim extraction.
- Quotes are straight `"..."` or curly `“...”` spans of length at least 3;
  single apostrophes are not delimiters.
- Numbers are numeric tokens; deduped claims preserve first-appearance order.
- The draft is split on the literal heading `## WHAT WE COULDN'T VERIFY`.
- Every body claim must be a substring of at least one row with
  `status == "verified"`, matching `snapshot_hash`, and non-empty `source_url`.
- Every caveat claim must be a substring of at least one row whose
  `snapshot_hash` matches; unverified rows may appear only in the caveat.
- Any unsupported claim produces a violation and `published` is false.

In the general workflow, body claims from the draft are verified directly
against the snapshot, while caveat-only claims are added as ledger rows only if
they actually occur in the snapshot. Invented caveat claims therefore have no
row and are blocked.

## Original acceptance commands

```bash
python3 -m dd.cli selftest
python3 -m dd.cli radar-selftest
python3 -m dd.cli gate fixtures/draft_clean.md
python3 -m dd.cli pipeline --agent auto
python3 -m dd.cli radar --agent opencode
python3 -m pytest -q
```

`selftest` needs no network, API key, or `opencode` binary. It prints the
verdict for the clean and poisoned fixtures and exits 0 only when the clean
draft publishes and the poisoned draft blocks.

## Design choices and deviations

- **Decimal sentence endings:** the spec's literal number regex
  `(?<![\w.])\d+(?:\.\d+)*(?![\w.])` fails to extract a decimal immediately
  followed by a sentence period (for example `7.4.`), which the acceptance
  suite requires the gate to catch. `dd/gate.py` therefore allows a trailing
  period after a decimal token (when not followed by another digit or word
  character). Bare integers still stop before a period, so numbered list
  markers such as `1.` are not treated as numbers.
- Body claims are matched as a substring of any verified row's text. This is
  required because extracted numeric tokens (such as `2026` from
  `CVE-2026-135413`) can be contained in a verified claim row, including a
  verified quote row.
- Path constants in `dd/pipeline.py` are repo-relative strings; file lookups
  resolve them against the project root when present, then fall back to the
  current directory.
- `TRIAGE_STUB` is a dict used when an opencode triage reply cannot be parsed
  in the original fixture pipeline; the general workflow uses a neutral triage
  frame if only triage JSON parsing fails, while the brief still comes from the
  brief agent.
- The original fixture pipeline keeps its `stub` mode per the build spec, which
  reads `fixtures/draft_clean.md`; the ready `run` and `radar` workflows have no
  deterministic draft generator and require OpenCode.
- In the fixture pipeline's `stub` mode, manifest `agent_runs` entries use
  `returncode: null` and empty diagnostics because no agent process ran.
