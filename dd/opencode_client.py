"""Thin wrapper around the `opencode run` NDJSON event stream."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Iterable


class OpencodeUnavailable(RuntimeError):
    """Raised when the opencode binary is not available on PATH."""


@dataclass
class AgentRun:
    text: str
    events: list[dict[str, Any]]
    errors: list[str]
    permission_rejections: list[dict[str, Any]]
    stderr: str
    returncode: int | None


def find_opencode() -> str | None:
    """Return the path to the opencode binary, or None if not on PATH."""
    return shutil.which("opencode")


def parse_events(ndjson: str) -> list[dict[str, Any]]:
    """Parse NDJSON, skipping blank lines and non-object/non-JSON lines."""
    events: list[dict[str, Any]] = []
    for line in ndjson.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def text_from_events(events: Iterable[dict[str, Any]]) -> str:
    """Concatenate text fragments from events with type == 'text'."""
    chunks: list[str] = []
    for event in events:
        if event.get("type") != "text":
            continue
        chunk: str | None = None
        part = event.get("part")
        if isinstance(part, dict):
            value = part.get("text")
            if isinstance(value, str):
                chunk = value
        if chunk is None:
            value = event.get("text")
            if isinstance(value, str):
                chunk = value
        if chunk is not None:
            chunks.append(chunk)
    return "".join(chunks)


def _error_message(error: Any) -> str:
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str):
            return message
        data = error.get("data")
        if isinstance(data, dict):
            message = data.get("message")
            if isinstance(message, str):
                return message
        name = error.get("name")
        if isinstance(name, str):
            return name
        return ""
    if isinstance(error, str):
        return error
    return ""


def errors_from_events(events: Iterable[dict[str, Any]]) -> list[str]:
    """Collect error messages from events with type == 'error'."""
    errors: list[str] = []
    for event in events:
        if event.get("type") != "error":
            continue
        errors.append(_error_message(event.get("error")))
    return errors


def permission_rejections_from_events(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return tool_use events whose part.state.status is 'error'."""
    rejections: list[dict[str, Any]] = []
    for event in events:
        if event.get("type") != "tool_use":
            continue
        part = event.get("part")
        if not isinstance(part, dict):
            continue
        state = part.get("state")
        if isinstance(state, dict) and state.get("status") == "error":
            rejections.append(event)
    return rejections


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the first JSON object from text, tolerating a markdown fence."""
    if not text:
        return None

    candidates: list[str] = []
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        candidates.append(fence.group(1).strip())
    candidates.append(text.strip())

    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            return value

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return None


def run_agent(
    prompt: str,
    agent: str,
    files: Iterable[str] = (),
    model: str | None = None,
    cwd: str | None = None,
    timeout: int = 900,
) -> AgentRun:
    """Run an opencode agent headlessly and parse its NDJSON output."""
    executable = find_opencode()
    if executable is None:
        raise OpencodeUnavailable("opencode binary not found on PATH")

    command = [executable, "run", "--agent", agent, "--format", "json"]
    if model:
        command.extend(["-m", model])
    for path in files:
        command.extend(["-f", str(path)])
    command.append(prompt)

    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return AgentRun(
            text="",
            events=[],
            errors=[f"opencode timed out after {timeout}s"],
            permission_rejections=[],
            stderr=stderr,
            returncode=None,
        )

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    events = parse_events(stdout)
    return AgentRun(
        text=text_from_events(events),
        events=events,
        errors=errors_from_events(events),
        permission_rejections=permission_rejections_from_events(events),
        stderr=stderr,
        returncode=completed.returncode,
    )
