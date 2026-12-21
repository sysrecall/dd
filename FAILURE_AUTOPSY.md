# Failure Autopsy: The Gate That Published a Poisoned Draft

## Summary

During the initial build, the deterministic gate briefly **failed open** on
numbers at the end of a sentence. The spec's number regex
`(?<![\w.])\d+(?:\.\d+)*(?![\w.])` did not extract a decimal when a sentence
period followed it. As a result, `gate("Base score: 7.4.", ledger, hash)`
extracted zero claims, checked zero claims, and returned `published=True` —
even though `7.4` was absent from the ledger and snapshot.

An acceptance test caught it immediately. The fix was a small regex change in
`dd/gate.py`, then a full re-run of `selftest` and the test suite.

## Impact

- **Severity:** High if shipped. The gate is the product's safety boundary.
- **Affected input:** Decimal claim at the end of a sentence or line, e.g.
  `Base score: 7.4.` The same failure applied to the last claim in a paragraph
  when it ended with a period.
- **Observed effect:** `extract_claims` returned no number token for `7.4`.
  With zero claims checked, the gate reported no violations and published.
- **Actual exposure:** None in the delivered build; the failure was detected by
  the acceptance suite before submission. No acceptance test or fixture was
  modified.

## Timeline

1. Implemented `dd/gate.py` with the number regex from `SPEC.md`.
2. Ran `python3 -m dd.cli selftest` first: clean published and poisoned blocked,
   because the poisoned fixture's unsupported number (`30`) is followed by a
   space, not a period.
3. Ran `python3 -m pytest -q`: three gate tests failed.
   - `test_number_needs_ledger`: `Base score: 7.4.` unexpectedly published.
   - `test_unverified_row_does_not_support_a_claim`: `Base score: 5.9.`
     unexpectedly published (checked=0).
   - `test_hash_mismatch_blocks`: same input unexpectedly published.
4. Diagnosed the common cause: trailing sentence period blocked the match via
   the `(?![\w.])` lookahead, so `extract_claims` emitted nothing for the
   number and the body loop never ran.
5. Changed number extraction to allow a sentence-ending period after a decimal
   token while keeping bare-integer matching strict (so numbered list markers
   like `1.` are not treated as numbers).
6. Re-ran `selftest` and `pytest`: selftest exit 0, all 14 acceptance tests
   passed; additional general workflow checks also pass.

## Root cause

Two things combined:

1. **Regex blind spot.** `(?![\w.])` excluded a following `.`, and greedy
   matching could not consume a digit after the final period, so a token like
   `7.4` immediately before `.` was rejected entirely. The spec's regex was
   written for tokens embedded in text, not sentence-final decimals.
2. **Silent zero-claim pass.** The gate iterated over extracted claims. When
   extraction yielded nothing, there were no violations and `published` became
   `True`. The `checked=0` field made the problem visible in the failure output,
   but nothing treated zero extracted claims as suspicious by itself.

## What we changed

`dd/gate.py` now uses:

```python
_NUMBER_RE = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)+(?![\w])(?!\.\d)|\d+(?![\w.]))"
)
```

- Decimal/compound tokens may end a sentence (`7.4.`, `1.1.9.`).
- Bare integers still reject a following period, preserving the spec behavior
  for numbered list markers (`1. Upgrade ...` is not a number claim).
- Verbatim substring matching, citation stripping, deduplication, hash checks,
  and all violation prefixes remain unchanged.

## Lessons and prevention

1. **Test punctuation at claim boundaries.** Claim extractors need cases for
   sentence-final periods, commas, citations, quotes, and list markers — not
   just mid-sentence tokens.
2. **Make empty extraction observable and suspicious.** The gate result
   includes `checked`, and manifests record it. A future hardening step should
   warn or block when a non-trivial body yields zero claims.
3. **Keep the gate pure and deterministic.** The fix was auditable in one
   regex and did not add heuristics or LLM judgment.
4. **Fail closed on caveat invention.** In the general workflow, caveat-only
   claims are added to the ledger only when they actually occur in the
   snapshot, so an invented caveat number has no row and is blocked.

## Secondary operational failure (prevented by design)

A headless OpenCode run auto-rejects permission rules set to `ask` and dies.
The project encodes explicit `allow`/`deny` entries only in `opencode.json`
(no `ask` anywhere), and ignores non-JSON lines in the NDJSON stream so a
stray log line cannot corrupt agent output. Agent permission rejections and
errors are surfaced in `manifest.json` instead of disappearing.
