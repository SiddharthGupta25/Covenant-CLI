"""`/doctor --connect`: run `vow doctor --connect` in its own process. No Textual.

The agent is imported and called only in that process, so its output, working
directory, environment and `sys.path` changes never reach the screen.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from covenance.cli.tui.commands import DOCTOR_CONNECT
from covenance.cli.tui.results import Item, Report
from covenance.core.exit_codes import ExitCode

_FIELDS = {"name", "status", "detail", "fix"}
_ERROR_MARK = "\u2718 error "
_RUN_CLI = "from covenance.cli.app import main; main()"


def resolve_trace_path(root: Path, text: str) -> Path:
    """The trace file `text` names, which must be inside the project folder.

    Raises:
        ValueError: with a message for the user, before the agent is run.
    """
    try:
        project = root.resolve()
        target = (project / text).resolve()
        is_folder = target.is_dir()
        has_folder = target.parent.is_dir()
    except (OSError, ValueError) as exc:
        raise ValueError("That is not a usable file name.") from exc
    if not target.is_relative_to(project):
        raise ValueError("The trace file must be inside the project folder.")
    if is_folder:
        raise ValueError("That is a folder; name a file.")
    if not has_folder:
        raise ValueError("The folder for the trace file does not exist.")
    return target


def connect_warning(trace: Path | None) -> str:
    """What the user is asked to confirm."""
    lines = [
        "This imports your agent and sends it one test message.",
        "Its real tools run, not mocks: anything it does really happens.",
    ]
    if trace is not None:
        lines += ["", f"The trace will be saved to {trace}"]
        if trace.exists():
            lines.append("That file exists and will be overwritten.")
    return "\n".join(lines)


def _rows(output: str) -> list[dict[str, str]] | None:
    """The doctor records in `output`, which the agent may also have printed to."""
    decoder = json.JSONDecoder()
    for start in reversed([match.start() for match in re.finditer(r"\[\s*\{", output)]):
        try:
            value, _ = decoder.raw_decode(output, start)
        except json.JSONDecodeError:
            continue
        if all(isinstance(row, dict) and set(row) == _FIELDS for row in value):
            return [{key: str(row[key]) for key in _FIELDS} for row in value]
    return None


def _terminal_hint(root: Path) -> str:
    """How to see the agent's own output, which the screen never shows."""
    path = "" if root == Path(".") else f' "{root}"'
    return f"\nTo see what your agent printed, run in a terminal: vow doctor{path} --connect"


def _report(root: Path, code: int, output: str, errors: str, trace: Path | None) -> Report:
    # Only the CLI's own error line is shown: the agent's stderr is not redacted.
    _, mark, message = errors.rpartition(_ERROR_MARK)
    error = " ".join(message.split()) if mark else ""
    rows = _rows(output)
    if rows is None:
        summary = error or f"vow doctor gave no result (exit code {code})"
        return Report(DOCTOR_CONNECT.name, (), summary + _terminal_hint(root), True)

    items = tuple(Item(row["name"], row["status"], row["detail"], row["fix"]) for row in rows)
    failed = code != ExitCode.OK
    summary = (error or f"vow doctor exited with code {code}") if failed else "all checks passed"
    if trace is not None:
        ran = any(i.label == "agent_connect" and i.status != "fail" for i in items)
        summary += f"\ntrace saved to {trace}" if ran else "\nno trace was saved"
    if not any(i.label == "agent_connect" and i.status == "pass" for i in items):
        summary += _terminal_hint(root)
    return Report(DOCTOR_CONNECT.name, items, summary, failed)


async def _run(root: Path, trace: Path | None, no_color: bool) -> Report:
    arguments = ["doctor", str(root.resolve()), "--connect", "--output", "json"]
    arguments += ["--quiet", "--no-color"]
    if trace is not None:
        arguments += ["--trace-out", str(trace)]
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if no_color:
        environment["NO_COLOR"] = "1"  # Textual removes it from this process
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-P",  # nothing in the current folder can shadow the CLI's imports
        "-c",
        _RUN_CLI,
        *arguments,
        stdin=subprocess.DEVNULL,  # the agent must not read the keys meant for the screen
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        output, errors = await process.communicate()
    finally:
        if process.returncode is None:  # cancelled: the user left or quit
            process.kill()
            await process.wait()
    return _report(
        root,
        process.returncode or 0,
        output.decode("utf-8", errors="replace"),
        errors.decode("utf-8", errors="replace"),
        trace,
    )


async def run_connect(root: Path, trace: Path | None, *, no_color: bool) -> Report:
    """Run the check and return its report. Cancelling stops the process.

    An error becomes the report, never a traceback.
    """
    try:
        return await _run(root, trace, no_color)
    except Exception as exc:  # noqa: BLE001 - the screen must survive any failure
        summary = f"unexpected error: {type(exc).__name__}: {exc}"
        return Report(DOCTOR_CONNECT.name, (), summary, True)
