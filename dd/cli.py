"""Command-line interface for Decision Delta."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dd.gate import GateResult, gate
from dd.pipeline import (
    EVIDENCE_FILE,
    SNAPSHOT_FILE,
    SNAPSHOT_URL,
    build_ledger,
    run_pipeline,
)
from dd.radar import DEFAULT_RADAR_DIR, radar_selftest, run_radar
from dd.snapshot import load_snapshot
from dd.workflow import DEFAULT_WORKDIR, run_workflow

_ROOT = Path(__file__).resolve().parent.parent


def _resolve(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    rooted = _ROOT / candidate
    if rooted.exists():
        return rooted
    return candidate


def _load_ledger() -> tuple[list[Any], str]:
    snap = load_snapshot(_resolve(SNAPSHOT_FILE), SNAPSHOT_URL)
    evidence = json.loads(_resolve(EVIDENCE_FILE).read_text(encoding="utf-8"))
    ledger = build_ledger(evidence.get("claims", []), snap)
    return ledger, snap["sha256"]


def _print_result(label: str, result: GateResult) -> None:
    verdict = "PUBLISHED" if result.published else "BLOCKED"
    print(f"{label}: {verdict} (checked={result.checked})")
    for violation in result.violations:
        print(f"  {violation}")


def _cmd_selftest() -> int:
    ledger, expected_hash = _load_ledger()
    clean_path = _resolve("fixtures/draft_clean.md")
    poisoned_path = _resolve("fixtures/draft_poisoned.md")

    clean_result = gate(clean_path.read_text(encoding="utf-8"), ledger, expected_hash)
    poisoned_result = gate(poisoned_path.read_text(encoding="utf-8"), ledger, expected_hash)

    _print_result("fixtures/draft_clean.md", clean_result)
    _print_result("fixtures/draft_poisoned.md", poisoned_result)

    ok = clean_result.published and not poisoned_result.published
    return 0 if ok else 1


def _cmd_gate(path: str) -> int:
    ledger, expected_hash = _load_ledger()
    draft = _resolve(path).read_text(encoding="utf-8")
    result = gate(draft, ledger, expected_hash)
    _print_result(path, result)
    return 0 if result.published else 1


def _cmd_pipeline(args: argparse.Namespace) -> int:
    manifest = run_pipeline(agent_mode=args.agent, model=args.model)
    print(f"generator: {manifest['generator']}")
    gate_info = manifest["gate"]
    verdict = "PUBLISHED" if gate_info["published"] else "BLOCKED"
    print(f"gate: {verdict} (checked={gate_info['checked']})")
    for violation in gate_info["violations"]:
        print(f"  {violation}")
    for name, run in manifest["agent_runs"].items():
        print(
            f"agent {name}: returncode={run['returncode']} "
            f"text_chars={run['text_chars']} event_count={run['event_count']} "
            f"errors={len(run['errors'])} "
            f"permission_rejections={len(run['permission_rejections'])}"
        )
    out_dir = Path("runs")
    print(f"manifest: {out_dir / 'manifest.json'}")
    return 0 if gate_info["published"] else 1


def _cmd_run(args: argparse.Namespace) -> int:
    manifest = run_workflow(
        source=args.source,
        text=args.text,
        url=args.url,
        agent_mode=args.agent,
        model=args.model,
        out_dir=args.out_dir,
        evidence_file=args.evidence,
        repair_attempts=args.repair_attempts,
        site_dir=args.site_dir,
        base_route=args.base_route,
    )
    print(f"source: {manifest['snapshot']['url']}")
    print(f"sha256: {manifest['snapshot']['sha256']}")
    print(f"generator: {manifest['generator']}")
    gate_info = manifest["gate"]
    verdict = "PUBLISHED" if gate_info["published"] else "BLOCKED"
    print(f"gate: {verdict} (checked={gate_info['checked']})")
    for violation in gate_info["violations"]:
        print(f"  {violation}")
    brief = manifest["brief"]
    print(f"title: {brief['title']}")
    for name, run in (
        ("triage", manifest["agent_runs"]["triage"]),
        ("brief", manifest["agent_runs"]["brief"]),
    ):
        print(
            f"agent {name}: returncode={run['returncode']} "
            f"text_chars={run['text_chars']} event_count={run['event_count']} "
            f"errors={len(run['errors'])} "
            f"permission_rejections={len(run['permission_rejections'])}"
        )
    if manifest.get("repair_attempts"):
        print(f"repair attempts: {manifest['repair_attempts']}")
    artifacts = manifest["artifacts"]
    print(f"brief: {artifacts['brief_md']}")
    print(f"site payload: {artifacts['brief_json']}")
    print(f"preview: {artifacts['preview_html']}")
    print(f"manifest: {artifacts['manifest']}")
    site_info = manifest.get("site")
    if site_info and site_info.get("exported"):
        print(f"site page: {site_info['page']}")
    return 0 if gate_info["published"] else 1


def _cmd_radar(args: argparse.Namespace) -> int:
    sources = [part.strip() for part in args.sources.split(",") if part.strip()]
    manifest = run_radar(
        sources=sources,
        days=args.days,
        limit=args.limit,
        min_points=args.min_points,
        min_stars=args.min_stars,
        agent_mode=args.agent,
        model=args.model,
        out_dir=args.out_dir,
        repair_attempts=args.repair_attempts,
        include_seen=args.include_seen,
        enrich_articles=not args.no_enrich,
        site_dir=args.site_dir,
        base_route=args.base_route,
    )
    print("sources:")
    for name, stats in manifest["source_stats"].items():
        error = f" error={stats['error']}" if stats.get("error") else ""
        print(f"  {name}: collected={stats['collected']} new={stats['new']}{error}")
    print("selected signals:")
    for signal in manifest["signals"]:
        score = "" if signal["score"] is None else f" score={signal['score']}"
        print(f"  {signal['marker']} [{signal['source']}] {signal['title']}{score}")
    print(f"generator: {manifest['generator']}")
    gate_info = manifest["gate"]
    verdict = "PUBLISHED" if gate_info["published"] else "BLOCKED"
    print(f"gate: {verdict} (checked={gate_info['checked']})")
    for violation in gate_info["violations"]:
        print(f"  {violation}")
    print(f"title: {manifest['brief']['title']}")
    artifacts = manifest["artifacts"]
    print(f"brief: {artifacts['brief_md']}")
    print(f"site payload: {artifacts['brief_json']}")
    print(f"signals: {artifacts['signals']}")
    print(f"preview: {artifacts['preview_html']}")
    print(f"manifest: {artifacts['manifest']}")
    site_info = manifest.get("site")
    if site_info and site_info.get("exported"):
        print(f"site page: {site_info['page']}")
    return 0 if gate_info["published"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m dd.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("selftest", help="check clean and poisoned fixtures")
    subparsers.add_parser(
        "radar-selftest",
        help="offline multi-source radar clean vs poisoned quote/number check",
    )

    gate_parser = subparsers.add_parser("gate", help="gate one draft")
    gate_parser.add_argument("path")

    pipeline_parser = subparsers.add_parser("pipeline", help="run the full pipeline")
    pipeline_parser.add_argument(
        "--agent",
        choices=("auto", "opencode", "stub"),
        default="auto",
    )
    pipeline_parser.add_argument("--model", default=None)

    run_parser = subparsers.add_parser(
        "run",
        help="run the general workflow on any URL, file, text, or stdin",
    )
    run_parser.add_argument(
        "source",
        nargs="?",
        default=None,
        help="URL, local file path, or '-' for stdin (omit to read stdin)",
    )
    run_parser.add_argument("--text", default=None, help="inline source text")
    run_parser.add_argument(
        "--agent",
        choices=("auto", "opencode"),
        default="auto",
    )
    run_parser.add_argument("--model", default=None)
    run_parser.add_argument("--out-dir", default=DEFAULT_WORKDIR)
    run_parser.add_argument("--url", default=None, help="source URL override for file/text input")
    run_parser.add_argument("--evidence", default=None, help="optional evidence claims JSON")
    run_parser.add_argument("--repair-attempts", type=int, default=1)
    run_parser.add_argument(
        "--site-dir",
        default=None,
        help="also export the verified brief as static site files into this directory",
    )
    run_parser.add_argument("--base-route", default="/briefs", help="site route for exported briefs")

    radar_parser = subparsers.add_parser(
        "radar",
        help="collect HN/Product Hunt/GitHub signals and synthesize a gated CTO brief",
    )
    radar_parser.add_argument(
        "--sources",
        default="hackernews,producthunt,github",
        help="comma-separated sources: hackernews,producthunt,github",
    )
    radar_parser.add_argument("--days", type=int, default=7)
    radar_parser.add_argument("--limit", type=int, default=9)
    radar_parser.add_argument("--min-points", type=int, default=80)
    radar_parser.add_argument("--min-stars", type=int, default=100)
    radar_parser.add_argument(
        "--agent",
        choices=("auto", "opencode"),
        default="auto",
    )
    radar_parser.add_argument("--model", default=None)
    radar_parser.add_argument("--out-dir", default=DEFAULT_RADAR_DIR)
    radar_parser.add_argument("--repair-attempts", type=int, default=1)
    radar_parser.add_argument("--include-seen", action="store_true")
    radar_parser.add_argument("--no-enrich", action="store_true")
    radar_parser.add_argument(
        "--site-dir",
        default=None,
        help="also export the verified radar brief as static site files into this directory",
    )
    radar_parser.add_argument("--base-route", default="/briefs", help="site route for exported briefs")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "selftest":
        return _cmd_selftest()
    if args.command == "radar-selftest":
        report = radar_selftest()
        for name, case in report["cases"].items():
            verdict = "PUBLISHED" if case["published"] else "BLOCKED"
            print(f"{name}: {verdict} (checked={case['checked']})")
            for violation in case["violations"]:
                print(f"  {violation}")
        print(f"radar-selftest: {'OK' if report['ok'] else 'FAILED'}")
        return 0 if report["ok"] else 1
    if args.command == "gate":
        return _cmd_gate(args.path)
    if args.command == "pipeline":
        return _cmd_pipeline(args)
    if args.command == "run":
        try:
            return _cmd_run(args)
        except Exception as exc:  # network/file/input errors should be readable
            print(f"error: {exc}", file=sys.stderr)
            return 1
    if args.command == "radar":
        try:
            return _cmd_radar(args)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
