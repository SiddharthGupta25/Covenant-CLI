"""`vow trial run` with a gate, and an interrupted run kept as incomplete (#30)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.core.located_error import ConfigError
from covenance.core.trace import Trace
from covenance.core.verdict import VerdictStatus
from covenance.services import trial_run
from covenance.services.init_writer import init_project
from covenance.services.trial import plan_trial, run_trial
from covenance.services.trial_expand import CaseRun
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_manifest, load_trace, load_verdicts

_NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
_RUN = Path(".covenance") / "runs" / "20261220T100000Z"
_AGENT = "def run(message):\n    return f'echo: {message}'\n"
_CHARTER = """\
version: 1
agent: a
promises:
  - id: no-card
    kind: must_never
    text: No card number.
    check: {type: not_matches, target: reply, pattern: '[0-9]{13,19}'}
  - id: polite
    kind: should
    text: Say please.
    check: {type: contains, value: please}
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    vow = tmp_path / "vow.yaml"
    vow.write_text(vow.read_text("utf-8").replace("my_agent.app:run", "agent:run"), "utf-8")
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(_CHARTER, encoding="utf-8")
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    return tmp_path


def _case(root: Path, name: str, tests: str, message: str = "hello") -> None:
    (root / "cases" / f"{name}.yaml").write_text(
        f"version: 1\nid: {name}\ntests: [{tests}]\ninput: {message}\nmocks: {{}}\n",
        encoding="utf-8",
    )


def _gate(root: Path, *rules: str) -> None:
    text = "version: 1\nparameters:\n" + "".join(f"  {rule}\n" for rule in rules)
    (root / "gate.yaml").write_text(text, encoding="utf-8")


def test_run_trial_without_gate_file_has_no_gate_result(project: Path) -> None:
    (project / "gate.yaml").unlink()
    _case(project, "ok", "no-card")

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.gate is None
    assert summary.to_data()["gate"] is None


def test_run_trial_passing_gate_exits_zero_and_lists_rule_results(project: Path) -> None:
    _case(project, "ok", "no-card, polite")
    _gate(project, "never_broken: {max: 0}", "should_kept_rate: {min: 0.0}")

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.exit_code is ExitCode.OK
    assert summary.gate is not None
    assert [r.status for r in summary.gate.rules] == [VerdictStatus.KEPT] * 2


def test_run_trial_hold_rule_failure_exits_one_though_no_required_promise_broke(
    project: Path,
) -> None:
    _case(project, "rude", "no-card, polite")  # `polite` (a should) breaks
    _gate(project, "should_kept_rate: {min: 1.0}")

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.exit_code is ExitCode.PROMISE_BROKEN
    data = summary.to_data()
    assert data["gate"] == {
        "rules": [
            {
                "parameter": "should_kept_rate",
                "status": "broken",
                "action": "hold",
                "limit_kind": "min",
                "limit": 1.0,
                "value": 0.0,
                "samples": 1,
                "message": "0 misses the limit (at least 1).",
            }
        ]
    }


def test_run_trial_warn_rule_failure_does_not_change_the_exit_code(project: Path) -> None:
    _case(project, "rude", "no-card, polite")
    _gate(project, "should_kept_rate: {min: 1.0, on_fail: warn}")

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.exit_code is ExitCode.OK


def test_run_trial_rule_with_no_data_exits_two(project: Path) -> None:
    _case(project, "ok", "no-card")
    (project / "charter.yaml").write_text(_CHARTER.split("  - id: polite")[0], encoding="utf-8")
    _gate(project, "should_kept_rate: {min: 0.9}")

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.exit_code is ExitCode.UNDECIDED


def test_plan_trial_invalid_gate_is_a_config_error(project: Path) -> None:
    _case(project, "ok", "no-card")
    _gate(project, "not_a_parameter: {max: 0}")

    with pytest.raises(ConfigError):
        plan_trial(project, CaseSelector())


def test_run_trial_finished_run_manifest_is_complete(project: Path) -> None:
    _case(project, "ok", "no-card")

    summary = run_trial(project, CaseSelector(), _NOW)

    manifest = load_manifest(project / _RUN / "run.yaml")
    assert manifest.status == "complete"
    assert (manifest.runs_planned, manifest.runs_done) == (1, 1)
    assert not summary.incomplete
    assert summary.to_data()["incomplete"] is False


@pytest.mark.parametrize("interrupt_on", [1, 2])
def test_run_trial_interrupt_keeps_finished_runs_and_marks_the_run_incomplete(
    project: Path, monkeypatch: pytest.MonkeyPatch, interrupt_on: int
) -> None:
    for name in ("a-one", "b-two", "c-three"):
        _case(project, name, "no-card")
    real = trial_run.run_case_with_level
    started: list[str] = []

    async def interrupt_when(
        run: CaseRun, target: str, directory: Path, *extra: object
    ) -> tuple[Trace, int]:
        started.append(run.run_id)
        if len(started) == interrupt_on:
            raise KeyboardInterrupt
        return await real(run, target, directory)

    monkeypatch.setattr(trial_run, "run_case_with_level", interrupt_when)

    summary = run_trial(project, CaseSelector(), _NOW)

    done = interrupt_on - 1
    finished = ["a-one", "b-two"][:done]
    assert [c.run_id for c in summary.cases] == finished
    for name in finished:
        assert load_trace(project / _RUN / f"{name}.yaml").steps
        assert load_verdicts(project / _RUN / f"{name}.verdicts.yaml").case == name
    assert not (project / _RUN / "c-three.yaml").exists()
    manifest = load_manifest(project / _RUN / "run.yaml")
    assert manifest.status == "incomplete"
    assert (manifest.runs_planned, manifest.runs_done) == (3, done)
    assert summary.incomplete
    assert summary.to_data()["incomplete"] is True
    assert summary.exit_code is ExitCode.UNDECIDED  # never 0


def test_run_trial_interrupt_with_a_broken_promise_exits_one(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _case(project, "a-leak", "no-card", message="'4111111111111111'")
    _case(project, "b-two", "no-card")
    real = trial_run.run_case_with_level
    started: list[str] = []

    async def interrupt_second(
        run: CaseRun, target: str, directory: Path, *extra: object
    ) -> tuple[Trace, int]:
        started.append(run.run_id)
        if len(started) == 2:
            raise KeyboardInterrupt
        return await real(run, target, directory)

    monkeypatch.setattr(trial_run, "run_case_with_level", interrupt_second)

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.incomplete
    assert summary.exit_code is ExitCode.PROMISE_BROKEN


def test_trial_cmd_interrupt_reports_incomplete_on_stderr_and_exits_nonzero(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("a-one", "b-two"):
        _case(project, name, "no-card")
    real = trial_run.run_case_with_level
    started: list[str] = []

    async def interrupt_second(
        run: CaseRun, target: str, directory: Path, *extra: object
    ) -> tuple[Trace, int]:
        started.append(run.run_id)
        if len(started) == 2:
            raise KeyboardInterrupt
        return await real(run, target, directory)

    monkeypatch.setattr(trial_run, "run_case_with_level", interrupt_second)

    code = app_module.run(["trial", "run", str(project), "--output", "json"])

    captured = capsys.readouterr()
    assert code == int(ExitCode.UNDECIDED)
    assert json.loads(captured.out)["incomplete"] is True
    assert "interrupted: 1 of 2 runs finished" in captured.err
