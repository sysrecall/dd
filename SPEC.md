# decision-delta — build spec

Build this project in the current directory. Do not ask questions; make
reasonable choices and record them in README.md.

## Purpose
A "Decision Delta" pipeline for CTO-facing AI briefs. Three stages:
1. triage (LLM agent)  — is this signal worth a memo?
2. brief  (LLM agent)  — write the memo
3. gate   (plain code) — publish or block

The gate is the point of the project. No LLM in the verdict path.

## Invariants — do not violate
I1. dd/gate.py imports no LLM client and makes no network calls. Pure
    functions over strings and dataclasses.
I2. Verification is a VERBATIM SUBSTRING MATCH: `claim in snapshot_text`.
    Never similarity, embeddings, fuzzy matching, case folding, or
    whitespace normalization.
I3. Fail-closed: anything not provably supported is a violation.
I4. Unverified claims may appear only after the literal heading
    `## WHAT WE COULDN'T VERIFY`, and only if a ledger row already exists
    for them. The caveat section cannot invent either.
I5. A verified row supports a claim only if row.snapshot_hash == expected_hash
    and row.source_url is non-empty.
I6. Do NOT edit anything in tests/ or fixtures/. They are the acceptance suite.

## Files to produce
dd/__init__.py  dd/snapshot.py  dd/ledger.py  dd/gate.py
dd/opencode_client.py  dd/pipeline.py  dd/cli.py
opencode.json  prompts/triage.md  prompts/brief.md  README.md  .gitignore

## Contracts

### dd/gate.py
- @dataclass(frozen=True) LedgerRow: claim_id, kind, text, source_url,
  snapshot_hash, status, reason="" (default).
- @dataclass GateResult: published: bool, violations: list[str], checked: int.
- extract_claims(text) -> list[tuple[str, str]]:
    * strip [N] citation markers first (regex \[\\d+\])
    * ("quote", s) for every "..." or “...” span of length >= 3
    * ("number", n) for every token matching (?<![\\w.])\\d+(?:\\.\\d+)*(?![\\w.])
    * dedupe; preserve order of first appearance
    * single apostrophes are NOT quote delimiters
- gate(draft, ledger, expected_hash="") -> GateResult:
    * split draft on the literal heading `## WHAT WE COULDN'T VERIFY`
    * every body claim must be supported by a verified row (see I5)
    * every caveat claim must appear in some row's .text with matching hash
    * published is True only when violations is empty
    * violation strings start with "UNSUPPORTED QUOTE: ", "UNSUPPORTED NUMBER: ",
      "CAVEAT NAMES UNKNOWN QUOTE: ", or "CAVEAT NAMES UNKNOWN NUMBER: "

### dd/ledger.py
- verify(kind, text, snapshot_text, claim_id, url, sha) -> LedgerRow.
  Verbatim substring. Empty text or empty snapshot -> status "unverified".

### dd/snapshot.py
- make_snapshot(text, url) -> dict with url, sha256 (sha256 of utf-8 text),
  retrieved (UTC ISO8601 ending Z), text.
- load_snapshot(path, url), save_snapshot(snap, path) (creates parent dirs).

### dd/opencode_client.py
- @dataclass AgentRun: text, events, errors, permission_rejections, stderr,
  returncode.
- run_agent(prompt, agent, files=(), model=None, cwd=None, timeout=900) -> AgentRun
    * subprocess: [opencode, "run", "--agent", agent, "--format", "json",
      (-m model)?, (-f file)*, prompt]
    * stdout is an NDJSON event stream, NOT a fixed schema. Parse line by line,
      skip lines that are not JSON objects.
    * text = concatenation of .part.text (fall back to .text) for events with
      type == "text"
    * errors = events with type == "error" -> .error.message, else
      .error.data.message, else .error.name
    * permission_rejections = events with type == "tool_use" whose
      .part.state.status == "error"
    * raise OpencodeUnavailable if `opencode` is not on PATH
- extract_json_object(text) -> dict | None; tolerates a ``` fence.
- find_opencode() -> path or None.

### dd/pipeline.py
- Module constants: SNAPSHOT_FILE, SNAPSHOT_URL, EVIDENCE_FILE, TRIAGE_PROMPT,
  BRIEF_PROMPT, STUB_BRIEF, TRIAGE_STUB (see fixtures/evidence_okta.json for the
  source url and claims).
- build_ledger(claims, snap) -> list[LedgerRow], ids L1..Ln.
- run_pipeline(agent_mode="auto", model=None, out_dir=None) -> dict
    * always: hash the snapshot and write runs/snapshot.json
    * "auto": use opencode if find_opencode() else stub
    * opencode: run the triage agent with fixtures/snapshots/okta_cve.txt
      attached, parse its JSON reply (fall back to TRIAGE_STUB); then run the
      brief agent with the snapshot attached plus the triage JSON appended to
      the prompt; its text becomes the draft
    * stub: draft = fixtures/draft_clean.md
    * gate the draft with expected_hash = snap["sha256"]
    * write runs/draft.md and runs/manifest.json
- manifest keys: run_at, generator ("opencode"|"stub"), model,
  snapshot{path,url,sha256}, triage, ledger (list of asdict), ledger_verified,
  ledger_unverified, gate{published,checked,violations},
  agent_runs{triage:…, brief:…} each with returncode, text_chars, event_count,
  errors, permission_rejections, stderr_tail.

### dd/cli.py
- `python -m dd.cli selftest` — gate fixtures/draft_clean.md and
  fixtures/draft_poisoned.md against the ledger built from
  fixtures/evidence_okta.json. Print one line per draft with PUBLISHED or
  BLOCKED and the violation lines. Exit 0 only if clean publishes AND poisoned
  blocks. Must not require network, API key, or the opencode binary.
- `python -m dd.cli gate <path>` — gate one draft, print result.
- `python -m dd.cli pipeline [--agent auto|opencode|stub] [--model provider/model]`
  — run the pipeline, print generator, gate verdict, agent run summary, and
  the manifest path.

### opencode.json
Two agents, "triage" and "brief", both mode "primary". Permission maps:
read/glob/grep allow; bash, edit, task, webfetch, websearch deny. No "ask"
rules anywhere (a headless run auto-rejects "ask" and dies). Top level:
"share": "disabled", "autoupdate": false.

### prompts/triage.md
Instruct: read the attached snapshot, decide whether the signal changes a
decision a CTO has to make. Return ONLY a JSON object, no prose, no fence:
{"keep": true|false, "decision_frame": "...", "reason": "..."}

### prompts/brief.md
Instruct: write a memo for a CTO using ONLY the attached snapshot and the
triage decision. Every quoted string must appear verbatim in the snapshot;
every number must appear in the snapshot; cite as [1]; do not pad. Use exactly
these headings in order:
  # Decision Delta: <short title>
  ## WHAT CHANGED
  ## THE DECISION THIS TOUCHES
  ## RECOMMENDED ACTION
  ## WHAT WE COULDN'T VERIFY
Output only the memo.

## Acceptance
- `python -m dd.cli selftest` exits 0; the poisoned draft is BLOCKED and the
  quote `without clear content boundaries` appears among the violations.
- `python -m pytest -q` passes, with tests/ unmodified.
