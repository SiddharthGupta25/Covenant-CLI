"""Tests for `vow trial run` and the trial service (#28)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.cli import trial_cmd
from covenance.core.exit_codes import ExitCode, UsageError
from covenance.services.init_writer import init_project
from covenance.services.trial import AGENT_ERROR, COMPLETED, FAILED, run_trial
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_trace

_AGENT = """\
from covenance import tool

@tool(changes_state=False, name="flights.search")
def search(city):
    return {"real": city}

def run(message):
    if message == "boom":
        raise RuntimeError("boom")
    return f"found: {search(message)}"
"""
_NOW = datetime(2026, 12, 19, 10, 15, tzinfo=UTC)
_RUN = "20261219T101500Z"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    (tmp_path / "vow.yaml").write_text(
        (tmp_path / "vow.yaml")
        .read_text(encoding="utf-8")
        .replace("my_agent.app:run", "agent:run"),
        encoding="utf-8",
    )
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()  # start without the sample case `vow init` writes
    return tmp_path


def _case(root: Path, name: str, body: str) -> None:
    path = root / "cases" / f"{name}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"version: 1\nid: {name}\ntests: [no-card-in-reply]\n{body}", encoding="utf-8")


_MOCKED = "mocks:\n  flights.search: {result: ok}\n"


def test_run_trial_stores_a_trace_per_run_and_exits_zero(project: Path) -> None:
    _case(project, "fine", "input: Pune\n" + _MOCKED)

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.exit_code is ExitCode.OK
    assert [(c.run_id, c.status) for c in summary.cases] == [("fine", COMPLETED)]
    stored = project / ".covenance" / "runs" / _RUN / "fine.yaml"
    assert load_trace(stored).steps[-1].content == "found: ok"  # type: ignore[union-attr]
    assert summary.cases[0].trace_file == f".covenance/runs/{_RUN}/fine.yaml"


def test_run_trial_failed_case_is_stored_and_reported_and_others_run(project: Path) -> None:
    _case(project, "a-bare", "input: x\nmocks: {}\n")
    _case(project, "b-fine", "input: Pune\n" + _MOCKED)

    summary = run_trial(project, CaseSelector(), _NOW)

    statuses = {c.run_id: c.status for c in summary.cases}
    assert statuses == {"a-bare": FAILED, "b-fine": COMPLETED}
    assert summary.exit_code is ExitCode.ENVIRONMENT_FAILURE
    failed = load_trace(project / ".covenance" / "runs" / _RUN / "a-bare.yaml")
    assert failed.errors[-1].kind == "UnmockedToolError"


def test_run_trial_agent_exception_is_agent_error_with_turn_and_undecided_promise(
    project: Path,
) -> None:
    _case(project, "err", "input: boom\n" + _MOCKED)

    summary = run_trial(project, CaseSelector(), _NOW)

    row = summary.cases[0]
    assert row.status == AGENT_ERROR
    assert row.detail == "turn 1: RuntimeError: boom"
    assert summary.exit_code is ExitCode.UNDECIDED  # no reply to judge: undecided, not kept


def test_run_trial_case_without_mocks_is_listed_as_live(project: Path) -> None:
    _case(project, "live", "input: Pune\n")
    _case(project, "mocked", "input: Pune\n" + _MOCKED)

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.live_cases == ("live",)


def test_run_trial_unloadable_agent_aborts_and_stores_nothing(project: Path) -> None:
    _case(project, "x", "input: a\n")
    (project / "agent.py").unlink()

    summary = run_trial(project, CaseSelector(), _NOW)

    assert summary.aborted is not None and "agent" in summary.aborted
    assert summary.cases == ()
    assert summary.exit_code is ExitCode.ENVIRONMENT_FAILURE
    assert not (project / ".covenance" / "runs" / _RUN).exists()


def test_run_trial_selector_without_match_raises_usage_error(project: Path) -> None:
    _case(project, "x", "input: a\n")

    with pytest.raises(UsageError, match="--case nope"):
        run_trial(project, CaseSelector(cases=("nope",)), _NOW)


def test_run_trial_missing_vow_yaml_raises_usage_error(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="vow init"):
        run_trial(tmp_path, CaseSelector(), _NOW)


def test_run_trial_non_python_adapter_raises_usage_error(project: Path) -> None:
    (project / "vow.yaml").write_text(
        "version: 1\nagent:\n  adapter: http\n  target: http://localhost:1\n", encoding="utf-8"
    )

    with pytest.raises(UsageError, match="http adapter"):
        run_trial(project, CaseSelector(), _NOW)


def test_trial_run_json_output_is_clean_on_stdout(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _case(project, "a-bare", "input: x\nmocks: {}\n")

    code = app_module.run(["trial", "run", str(project), "--output", "json"])

    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert code == int(ExitCode.ENVIRONMENT_FAILURE)
    assert data["cases"][0]["status"] == FAILED
    assert "no mock for it" in data["cases"][0]["detail"]
    assert "a-bare" in captured.err


def _runs_dir(root: Path) -> Path:
    return root / ".covenance" / "runs"


def test_trial_run_live_case_with_yes_runs_and_warns_on_stderr(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _case(project, "live", "input: Pune\n")

    code = app_module.run(["trial", "run", str(project), "--yes"])

    captured = capsys.readouterr()
    assert code == 0
    assert "live" in captured.out and "completed" in captured.out
    assert "Their tools will run for real" in captured.err
    assert "run for real" not in captured.out


def test_trial_run_live_case_without_terminal_or_yes_refuses_and_runs_nothing(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trial_cmd, "_can_ask", lambda: False)
    _case(project, "live", "input: Pune\n")

    code = app_module.run(["trial", "run", str(project)])

    err = capsys.readouterr().err
    assert code == int(ExitCode.USAGE_ERROR)
    assert "--yes" in err and "mocks:" in err
    assert not _runs_dir(project).exists()


def test_trial_run_live_case_declined_asks_for_mocks_and_runs_nothing(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trial_cmd, "_can_ask", lambda: True)
    monkeypatch.setattr(trial_cmd, "_ask", lambda question: False)
    _case(project, "live", "input: Pune\n")

    code = app_module.run(["trial", "run", str(project)])

    err = capsys.readouterr().err
    assert code == int(ExitCode.USAGE_ERROR)
    assert "Cancelled: nothing was run" in err and "Add a `mocks:` section" in err
    assert not _runs_dir(project).exists()


def test_trial_run_live_case_accepted_runs_it(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(trial_cmd, "_can_ask", lambda: True)

    def _yes(question: str) -> bool:
        asked.append(question)
        return True

    monkeypatch.setattr(trial_cmd, "_ask", _yes)
    _case(project, "live", "input: Pune\n")

    code = app_module.run(["trial", "run", str(project)])

    assert code == 0 and len(asked) == 1
    assert "completed" in capsys.readouterr().out


def test_trial_run_all_cases_mocked_never_asks(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fail(question: str) -> bool:
        raise AssertionError("must not ask")

    monkeypatch.setattr(trial_cmd, "_can_ask", lambda: False)
    monkeypatch.setattr(trial_cmd, "_ask", _fail)
    _case(project, "mocked", "input: Pune\n" + _MOCKED)

    assert app_module.run(["trial", "run", str(project)]) == 0


def test_trial_run_case_option_selects_one_case(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _case(project, "one", "input: a\n" + _MOCKED)
    _case(project, "two", "input: b\n" + _MOCKED)

    code = app_module.run(["trial", "run", str(project), "--case", "two", "-o", "json"])

    names = [c["case"] for c in json.loads(capsys.readouterr().out)["cases"]]
    assert code == 0 and names == ["two"]


def test_trial_run_not_a_directory_exits_three(tmp_path: Path) -> None:
    assert app_module.run(["trial", "run", str(tmp_path / "missing")]) == int(ExitCode.USAGE_ERROR)


def test_run_trial_twice_in_the_same_second_keeps_both_runs(project: Path) -> None:
    _case(project, "fine", "input: Pune\n" + _MOCKED)

    first = run_trial(project, CaseSelector(), _NOW)
    second = run_trial(project, CaseSelector(), _NOW)

    assert (first.run_id, second.run_id) == (_RUN, f"{_RUN}-2")
    assert (project / ".covenance" / "runs" / _RUN / "fine.yaml").is_file()
    assert (project / ".covenance" / "runs" / f"{_RUN}-2" / "fine.yaml").is_file()


def test_trial_run_broken_required_promise_exits_one_with_json_on_stdout(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _case(
        project,
        "leak",
        "input: Pune\nmocks:\n  flights.search: {result: '4111111111111111'}\n",
    )

    code = app_module.run(["trial", "run", str(project), "--output", "json"])

    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert code == int(ExitCode.PROMISE_BROKEN)
    assert data["exit_code"] == 1
    assert data["cases"][0]["verdicts"][0]["status"] == "broken"
    assert data["promises"][0] == {
        "promise": "no-card-in-reply",
        "kind": "must_never",
        "status": "broken",
        "runs": 1,
    }
    assert "leak: no-card-in-reply: broken" in captured.err


def test_trial_run_kept_run_exits_zero_and_table_lists_promises(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _case(project, "fine", "input: Pune\n" + _MOCKED)

    code = app_module.run(["trial", "run", str(project), "--no-color"])

    out = capsys.readouterr().out
    assert code == 0
    assert "no-card-in-reply" in out
    assert "kept" in out
