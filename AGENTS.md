# Project rules

## Build rules
- Python 3.10+, standard library only. pytest for tests. No third-party deps.
- Do not edit tests/ or fixtures/. They are the acceptance suite.
- dd/gate.py must stay deterministic: no network, no model, no randomness,
  no clock, no filesystem.
- Type hints and small functions. Dataclasses over dicts for records.
- After writing files, run:
      python -m dd.cli selftest && python -m pytest -q
  Fix failures. If a test in tests/ looks wrong, stop and report it instead of
  changing it.
- Write README.md last, from what you actually built, not from this spec.

## Runtime rules (for the triage and brief agents)
- Never invent a quotation. Every quoted string must appear verbatim in the
  attached snapshot.
- Never write a number that is not in the attached snapshot.
- Cite the snapshot as [1].
- Missing information goes under "## WHAT WE COULDN'T VERIFY". Invent nothing
  there either.
