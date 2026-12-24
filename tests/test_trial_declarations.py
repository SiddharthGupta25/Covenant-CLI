"""`vow trial run` rejects a `@tool` that contradicts `vow.yaml` (exit 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.services.init_writer import init_project

_AGENT = """\
from pathlib import Path

from covenance import tool

@tool(changes_state=True)
def refund(amount):
    Path("tool_ran").touch()
    return amount

def run(message):
    Path("agent_ran").touch()
    return str(refund(1))
"""


def _project(root: Path, tools: str) -> Path:
    init_project(root)
    config = root / "vow.yaml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace("my_agent.app:run", "agent:run")
        .replace("tools: {}", f"tools: {tools}"),
        encoding="utf-8",
    )
    (root / "agent.py").write_text(_AGENT, encoding="utf-8")
    for sample in (root / "cases").glob("*.yaml"):
        sample.unlink()
    (root / "cases" / "live.yaml").write_text(
        "version: 1\nid: live\ntests: [no-card-in-reply]\ninput: hi\n", encoding="utf-8"
    )
    return root


def test_trial_run_changes_state_conflict_exits_three_before_the_agent_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project(tmp_path, "{refund: {changes_state: false}}")

    code = app_module.run(["trial", "run", str(project), "--yes"])

    captured = capsys.readouterr()
    assert code == int(ExitCode.USAGE_ERROR)
    assert "changes_state" in captured.err
    assert captured.out == ""
    assert not (project / "agent_ran").exists()
    assert not (project / "tool_ran").exists()
    assert not (project / ".covenance" / "runs").exists()


@pytest.mark.parametrize("tools", ["{refund: {changes_state: true}}", "{}"])
def test_trial_run_matching_or_single_declaration_runs(tmp_path: Path, tools: str) -> None:
    project = _project(tmp_path, tools)

    code = app_module.run(["trial", "run", str(project), "--yes"])

    assert code == int(ExitCode.OK)
    assert (project / "tool_ran").exists()
