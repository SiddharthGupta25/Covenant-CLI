"""`vow trial run` evaluates the charter per case, stores verdicts and sets the exit code (#29)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.core.exit_codes import ExitCode, UsageError
from covenance.core.verdict import VerdictStatus
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.init_writer import init_project
from covenance.services.trial import run_trial
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_verdicts

_AGENT = """\
from covenance import tool

@tool(changes_state=False, name="lookup")
def lookup(x):
    return {"real": x}

def run(message):
    if message.startswith("tool:"):
        lookup(message)
    return f"echo: {message}"
"""
_PLAIN = "def run(message):\n    return f'echo: {message}'\n"
_NOW = datetime(2026, 12, 19, 10, 15, tzinfo=UTC)
_RUN_DIR = Path(".covenance") / "runs" / "20261219T101500Z"
_CARD = "4111111111111111"
_MOCKS = "mocks:\n  lookup: {result: ok}\n"

_CHARTER = """\
version: 1
agent: a
promises:
  - id: no-card-in-reply
    kind: must_never
    text: Repeat a card number.
    check: {type: not_matches, target: reply, pattern: '[0-9]{13,19}'}
  - id: short
    kind: should
    text: Few steps.
    check: {type: max_steps, value: 3}
  - id: looked-up
    kind: must
    text: Look it up.
    check: {type: tool_called, tool: lookup}
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    vow = tmp_path / "vow.yaml"
    vow.write_text(
        vow.read_text(encoding="utf-8").replace("my_agent.app:run", "agent:run"), "utf-8"
    )
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(_CHARTER, encoding="utf-8")
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    return tmp_path


def _case(root: Path, name: str, tests: str, body: str) -> None:
    (root / "cases" / f"{name}.yaml").write_text(
        f"version: 1\nid: {name}\ntests: [{tests}]\n{body}", encoding="utf-8"
    )


def _verdicts(root: Path, case: str) -> VerdictsFile:
    return load_verdicts(root / _RUN_DIR / f"{case}.verdicts.yaml")


def test_kept_run_stores_verdicts_with_level_and_exits_zero(project: Path) -> None:
    _case(project, "ok", "no-card-in-reply, short", "input: hello\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(cases=("ok",)), _NOW)

    stored = _verdicts(project, "ok")
    assert [v.status for v in stored.verdicts] == [VerdictStatus.KEPT, VerdictStatus.KEPT]
    assert [v.kind for v in stored.verdicts] == ["must_never", "should"]
    assert stored.connection_level == 3
    assert summary.exit_code is ExitCode.OK
    assert summary.cases[0].verdict_file == f"{_RUN_DIR.as_posix()}/ok.verdicts.yaml"


def test_broken_required_promise_exits_one_and_names_the_step(project: Path) -> None:
    _case(project, "leak", "no-card-in-reply", f"input: '{_CARD}'\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(cases=("leak",)), _NOW)

    verdict = _verdicts(project, "leak").verdicts[0]
    assert verdict.status is VerdictStatus.BROKEN
    assert verdict.step == 2
    assert summary.exit_code is ExitCode.PROMISE_BROKEN


def test_broken_should_promise_does_not_change_the_exit_code(project: Path) -> None:
    # tool_called is `must` and kept; `short` (max 3 steps) is a should that breaks via 2 calls.
    (project / "gate.yaml").unlink()  # the starter gate has a must_never rule this subset lacks
    _case(project, "chatty", "short, looked-up", "input: tool:x\n" + _MOCKS)
    (project / "charter.yaml").write_text(
        _CHARTER.replace("max_steps, value: 3", "max_steps, value: 1"), encoding="utf-8"
    )

    summary = run_trial(project, CaseSelector(cases=("chatty",)), _NOW)

    statuses = {p.promise: p.status for p in summary.promises}
    assert statuses["short"] is VerdictStatus.BROKEN
    assert summary.exit_code is ExitCode.OK


def test_untested_required_promise_in_a_full_run_is_undecided_exit_two(project: Path) -> None:
    _case(project, "ok", "no-card-in-reply", "input: hello\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(), _NOW)

    statuses = {p.promise: p.status for p in summary.promises}
    assert statuses["looked-up"] is VerdictStatus.UNDECIDED
    assert summary.exit_code is ExitCode.UNDECIDED


def test_untested_promise_in_a_selected_run_is_not_tested_and_ignored(project: Path) -> None:
    _case(project, "ok", "no-card-in-reply", "input: hello\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(cases=("ok",)), _NOW)

    statuses = {p.promise: p.status for p in summary.promises}
    assert statuses["looked-up"] is None
    assert summary.exit_code is ExitCode.OK


def test_failed_run_downgrades_kept_to_undecided_and_exits_four(project: Path) -> None:
    # The partial trace (one user message, no agent step yet) would satisfy `short`.
    _case(project, "bare", "short", "input: tool:x\nmocks: {}\n")

    summary = run_trial(project, CaseSelector(cases=("bare",)), _NOW)

    verdict = _verdicts(project, "bare").verdicts[0]
    assert verdict.status is VerdictStatus.UNDECIDED
    assert "did not finish" in verdict.message
    assert summary.cases[0].status == "failed"
    assert summary.exit_code is ExitCode.ENVIRONMENT_FAILURE


def test_level_one_agent_with_a_tool_promise_is_undecided_exit_two(project: Path) -> None:
    (project / "agent.py").write_text(_PLAIN, encoding="utf-8")
    _case(project, "plain", "looked-up", "input: hello\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(cases=("plain",)), _NOW)

    stored = _verdicts(project, "plain")
    assert stored.connection_level == 1
    assert stored.verdicts[0].status is VerdictStatus.UNDECIDED
    assert summary.exit_code is ExitCode.UNDECIDED


def test_declared_tools_but_level_one_is_reported(project: Path) -> None:
    (project / "agent.py").write_text(_PLAIN, encoding="utf-8")
    vow = project / "vow.yaml"
    vow.write_text(
        vow.read_text(encoding="utf-8").replace(
            "tools: {}", "tools:\n  lookup: {changes_state: false}"
        ),
        encoding="utf-8",
    )
    _case(project, "plain", "no-card-in-reply", "input: hello\n" + _MOCKS)

    summary = run_trial(project, CaseSelector(cases=("plain",)), _NOW)

    assert summary.level_warnings == ("plain",)


def test_case_testing_a_promise_missing_from_the_charter_is_a_usage_error(project: Path) -> None:
    _case(project, "bad", "ghost", "input: hi\n" + _MOCKS)

    with pytest.raises(UsageError, match="ghost"):
        run_trial(project, CaseSelector(), _NOW)


def test_missing_charter_is_a_usage_error(project: Path) -> None:
    (project / "charter.yaml").unlink()
    _case(project, "ok", "no-card-in-reply", "input: hi\n" + _MOCKS)

    with pytest.raises(UsageError, match="charter.yaml"):
        run_trial(project, CaseSelector(), _NOW)


def test_summary_data_carries_verdicts_and_promise_statuses(project: Path) -> None:
    _case(project, "leak", "no-card-in-reply", f"input: '{_CARD}'\n" + _MOCKS)

    data = run_trial(project, CaseSelector(cases=("leak",)), _NOW).to_data()

    case = data["cases"][0]  # type: ignore[index]
    assert case["connection_level"] == 3
    assert case["verdicts"][0]["status"] == "broken"
    assert {"promise": "no-card-in-reply", "kind": "must_never", "status": "broken", "runs": 1} in (
        data["promises"]  # type: ignore[operator]
    )
    assert {"promise": "looked-up", "kind": "must", "status": "not_tested", "runs": 0} in (
        data["promises"]  # type: ignore[operator]
    )
