import os
import stat
import sys

import pytest

FAKE_OPENCODE = r'''#!__PY__
import json
import re
import sys

args = sys.argv[1:]
agent = args[args.index("--agent") + 1] if "--agent" in args else ""
snapshot = ""
if "-f" in args:
    with open(args[args.index("-f") + 1], encoding="utf-8") as fh:
        snapshot = fh.read()

if agent == "triage":
    text = json.dumps({
        "keep": True,
        "decision_frame": "Whether the attached signals change a near-term CTO decision.",
        "reason": "The snapshot provides source material to assess.",
    })
elif "=== SIGNAL [" in snapshot:
    matches = re.findall(r"=== SIGNAL (\[\d+\])[^\n]*===\nTITLE: ([^\n]+)", snapshot)
    bullets = "\n".join(f"- {title} {marker}" for marker, title in matches)
    text = (
        "# Decision Delta: Multi-source CTO radar synthesis\n\n"
        "## WHAT CHANGED\n\n"
        f"{bullets}\n\n"
        "## THE DECISION THIS TOUCHES\n\n"
        "Whether the selected signals change near-term platform, vendor, or security priorities.\n\n"
        "## RECOMMENDED ACTION\n\n"
        "1. Verify each cited signal against its primary source. [1]\n\n"
        "## WHAT WE COULDN'T VERIFY\n\n"
        "Whether the signals reflect sustained adoption beyond the attached snapshot.\n"
    )
else:
    lines = [line.strip() for line in snapshot.splitlines() if line.strip()]
    first = lines[0] if lines else "Source brief"
    title = re.split(r"(?<=[.!?])\s+", first, maxsplit=1)[0][:80].strip(" -*#:;")
    excerpt = snapshot.strip()
    if len(excerpt) > 500:
        excerpt = excerpt[:500].rsplit(" ", 1)[0]
    text = (
        f"# Decision Delta: {title}\n\n"
        "## WHAT CHANGED\n\n"
        f"{excerpt} [1]\n\n"
        "## THE DECISION THIS TOUCHES\n\n"
        "Whether this development changes a near-term engineering, vendor, or governance decision for a CTO. [1]\n\n"
        "## RECOMMENDED ACTION\n\n"
        "1. Confirm applicability to the current environment. [1]\n\n"
        "## WHAT WE COULDN'T VERIFY\n\n"
        "Anything not stated in the attached snapshot.\n"
    )

for chunk in (text[:23], text[23:]):
    print(json.dumps({"type": "text", "part": {"text": chunk}}))
print(json.dumps({"type": "step_finish"}))
'''


@pytest.fixture
def fake_opencode(tmp_path, monkeypatch):
    """Install a headless fake `opencode` executable on PATH for offline tests."""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    executable = bin_dir / "opencode"
    executable.write_text(
        FAKE_OPENCODE.replace("__PY__", sys.executable),
        encoding="utf-8",
    )
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    return executable
