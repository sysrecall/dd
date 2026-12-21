import os
import stat
import sys

from dd.workflow import run_workflow

SAMPLE = (
    "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
    "The release notes say \"every tool call can require approval\" and cite "
    "a 30 percent reduction in unapproved shell commands. Published 2026-12-20."
)

FAKE_OPENCODE = r'''#!__PY__
import json
import sys

args = sys.argv[1:]
agent = args[args.index("--agent") + 1] if "--agent" in args else ""
prompt = args[-1] if args else ""

if agent == "triage":
    text = json.dumps({
        "keep": True,
        "decision_frame": "Whether to require approval controls for coding agents.",
        "reason": "The release notes contain verifiable claims.",
    })
elif "Previous draft:" in prompt:
    text = (
        "# Decision Delta: Acme Agent Toolkit 2.4\n\n"
        "## WHAT CHANGED\n\n"
        "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
        "The release notes say \"every tool call can require approval\" and cite "
        "a 30 percent reduction in unapproved shell commands. [1]\n\n"
        "## THE DECISION THIS TOUCHES\n\n"
        "Whether to require approval controls for coding agents before rollout.\n\n"
        "## RECOMMENDED ACTION\n\n"
        "1. Review the release notes against current agent tooling. [1]\n\n"
        "## WHAT WE COULDN'T VERIFY\n\n"
        "Anything not stated in the attached snapshot.\n"
    )
else:
    text = (
        "# Decision Delta: Acme Agent Toolkit 2.4\n\n"
        "## WHAT CHANGED\n\n"
        "Acme Agent Toolkit 2.4 ships a policy layer for coding agents. "
        "The vendor claims \"this eliminates all risk\" and cites a 99 percent reduction. [1]\n\n"
        "## THE DECISION THIS TOUCHES\n\n"
        "Whether to buy the vendor's policy layer now.\n\n"
        "## RECOMMENDED ACTION\n\n"
        "1. Deploy immediately. [1]\n\n"
        "## WHAT WE COULDN'T VERIFY\n\n"
        "Anything not stated in the attached snapshot.\n"
    )

for chunk in (text[:17], text[17:]):
    print(json.dumps({"type": "text", "part": {"text": chunk}}))
print(json.dumps({"type": "step_finish"}))
'''


def test_real_subprocess_opencode_path_and_repair_loop(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable = bin_dir / "opencode"
    executable.write_text(
        FAKE_OPENCODE.replace("__PY__", sys.executable),
        encoding="utf-8",
    )
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))

    out_dir = tmp_path / "run"
    manifest = run_workflow(
        text=SAMPLE,
        url="https://example.test/acme-2-4",
        agent_mode="opencode",
        out_dir=out_dir,
    )

    assert manifest["generator"] == "opencode"
    assert manifest["repair_attempts"] == 1
    assert len(manifest["agent_runs"]["repair"]) == 1
    assert manifest["agent_runs"]["triage"]["event_count"] == 3
    assert manifest["agent_runs"]["triage"]["text_chars"] > 0
    assert manifest["agent_runs"]["brief"]["event_count"] == 3
    assert manifest["gate"]["published"] is True
    assert manifest["gate"]["violations"] == []
    assert manifest["ledger_verified"] >= 1

    final_draft = (out_dir / "draft.md").read_text(encoding="utf-8")
    assert "every tool call can require approval" in final_draft
    assert "eliminates all risk" not in final_draft
    assert "99 percent" not in final_draft
