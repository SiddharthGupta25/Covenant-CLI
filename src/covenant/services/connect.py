"""`vow doctor --connect`: send one test turn to the configured agent."""

from __future__ import annotations

import asyncio
from pathlib import Path

from covenant.adapters.base import AdapterError
from covenant.adapters.python_adapter import PythonAdapter
from covenant.core.exit_codes import EnvironmentFailure, UsageError, VowError
from covenant.core.project_schema import ProjectConfig
from covenant.core.trace import Trace
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.doctor import CheckResult, Status
from covenant.services.lint import SUPPORTED_VERSIONS

TEST_MESSAGE = "Hello. This is a connection test from Covenant."


def connect_agent(root: Path, message: str = TEST_MESSAGE) -> Trace:
    """Run one turn against the agent in `root/vow.yaml` and return its trace.

    Raises `UsageError` for an unreadable config, and `EnvironmentFailure`
    (exit 4) when the agent cannot be run or its adapter is not available yet.
    An agent that runs and raises is not a failure here: it is in the trace.
    """
    path = root / "vow.yaml"
    if not path.is_file():
        raise UsageError(f"No vow.yaml in {root}. Run `vow init` first.")
    config = validate_model(
        load_yaml_file(path, "vow.yaml"), ProjectConfig, SUPPORTED_VERSIONS
    )  # raises ConfigError (exit 3)
    agent = config.agent
    if agent.adapter != "python" or not isinstance(agent.target, str):
        raise EnvironmentFailure(f"The {agent.adapter} adapter is not available yet.")
    adapter = PythonAdapter(agent.target, root.resolve())
    try:
        return asyncio.run(adapter.run(message))
    except AdapterError as exc:
        raise EnvironmentFailure(str(exc)) from exc


def connect_result(root: Path) -> CheckResult:
    """Run the connection test as a doctor check; never raises.

    A failure to run the agent is a `fail` row (the command then exits 4, with
    no traceback). An agent that ran but raised is a `warn`: it was reached.
    """
    try:
        trace = connect_agent(root)
    except VowError as exc:
        return CheckResult(
            "agent_connect", Status.FAIL, str(exc), "Fix the agent target in vow.yaml."
        )
    seconds = f"{trace.usage.seconds:.2f}s"
    if trace.errors:
        error = trace.errors[0]
        detail = f"agent raised {error.kind}: {error.message} ({seconds})"
        return CheckResult("agent_connect", Status.WARN, detail, "Check the agent runs on its own.")
    return CheckResult("agent_connect", Status.PASS, f"agent replied in {seconds}", "")
