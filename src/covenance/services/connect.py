"""`vow doctor --connect`: send one test turn to the configured agent.

The trace and any error text are redacted (`privacy.redact`) before they leave
this module, so the doctor table and `--trace-out` never see the raw values.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from covenance.adapters.base import AdapterError
from covenance.adapters.python_adapter import PythonAdapter
from covenance.core.exit_codes import EnvironmentFailure, UsageError, VowError
from covenance.core.levels import LEVEL_NAMES
from covenance.core.located_error import ConfigError
from covenance.core.project_schema import ProjectConfig
from covenance.core.redaction import Redactor
from covenance.core.trace import Trace
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.declarations import declaration_check
from covenance.services.doctor import CheckResult, Status
from covenance.services.lint import SUPPORTED_VERSIONS

TEST_MESSAGE = "Hello. This is a connection test from Covenance."


def connect_agent(root: Path, message: str = TEST_MESSAGE) -> tuple[Trace, int]:
    """Run one turn against the agent in `root/vow.yaml`.

    Returns the redacted trace and the connection level reached. The turn runs
    the agent's real tools, so the level is at most 2 (traced).

    Raises `UsageError` for an unreadable config, and `EnvironmentFailure`
    (exit 4) when the agent cannot be run or its adapter is not available yet.
    An agent that runs and raises is not a failure here: it is in the trace.
    """
    path = root / "vow.yaml"
    if not path.is_file():
        raise UsageError(f"No vow.yaml in {root}. Run `vow init` first.")
    loaded = load_yaml_file(path, "vow.yaml")
    config = validate_model(
        loaded, ProjectConfig, SUPPORTED_VERSIONS
    )  # raises ConfigError (exit 3)
    agent = config.agent
    if agent.adapter != "python" or not isinstance(agent.target, str):
        raise EnvironmentFailure(f"The {agent.adapter} adapter is not available yet.")
    adapter = PythonAdapter(
        agent.target,
        root.resolve(),
        check_tools=declaration_check(loaded, config),
    )
    redactor = Redactor(config.privacy.redact.fields, config.privacy.redact.patterns)
    try:
        trace = asyncio.run(adapter.run(message))
    except AdapterError as exc:
        raise EnvironmentFailure(redactor.text(str(exc))) from exc
    return redactor.for_trace(trace).trace(trace), adapter.level


@dataclass(frozen=True)
class ConnectCheck:
    """The doctor row, plus the config error behind it when the cause is bad config."""

    result: CheckResult
    config_error: ConfigError | None = None
    trace: Trace | None = None


def connect_result(root: Path) -> ConnectCheck:
    """Run the connection test as a doctor check; never raises.

    A failure to run the agent is a `fail` row (the command then exits 4, with
    no traceback). A config problem found on the way, such as a `@tool` that
    contradicts `vow.yaml`, is also a `fail` row, carrying the `ConfigError` so
    the command can exit 3. An agent that ran but raised is a `warn`.
    """
    try:
        trace, level = connect_agent(root)
    except ConfigError as exc:
        first = exc.errors[0]
        detail = f"{first.location()}: {first.message}"
        row = CheckResult("agent_connect", Status.FAIL, detail, first.fix)
        return ConnectCheck(row, exc)
    except VowError as exc:
        row = CheckResult(
            "agent_connect", Status.FAIL, str(exc), "Fix the agent target in vow.yaml."
        )
        return ConnectCheck(row)
    seconds = f"{trace.usage.seconds:.2f}s"
    reached = f"connection level {level} ({LEVEL_NAMES[level]})"
    if trace.errors:
        error = trace.errors[0]
        detail = f"agent raised {error.kind}: {error.message} ({seconds}, {reached})"
        row = CheckResult("agent_connect", Status.WARN, detail, "Check the agent runs on its own.")
        return ConnectCheck(row, trace=trace)
    return ConnectCheck(
        CheckResult("agent_connect", Status.PASS, f"agent replied in {seconds}, {reached}", ""),
        trace=trace,
    )
