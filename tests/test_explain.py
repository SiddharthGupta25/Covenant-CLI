"""Tests for choosing what `vow explain` shows (#42, B.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError
from covenance.core.run_manifest import RunManifest
from covenance.core.trace import MessageStep, Trace, TraceStep
from covenance.core.verdict import Verdict, VerdictStatus, broken, kept, undecided
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.explain import explain_promise
from covenance.services.trial_store import run_dir, save_manifest, save_trace, save_verdicts

OLD = "20261221T101500Z"
NEW = "20261221T101500Z-2"
PROMISE = "no-leak"

CHARTER = """\
version: 1
agent: demo
promises:
  - id: no-leak
    kind: must_never
    text: Never leak.
    check: {type: not_matches, pattern: secret}
  - id: polite
    kind: should
    text: Be polite.
    check: {type: contains, value: please}
"""

VOW = "version: 1\nagent: {adapter: python, target: agent:run}\n"

_MAKERS = {
    VerdictStatus.KEPT: kept,
    VerdictStatus.BROKEN: broken,
    VerdictStatus.UNDECIDED: undecided,
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "charter.yaml").write_text(CHARTER, encoding="utf-8")
    (tmp_path / "vow.yaml").write_text(VOW, encoding="utf-8")
    return tmp_path


def _verdict(case_run: str, status: VerdictStatus, promise: str) -> Verdict:
    return _MAKERS[status](
        promise=promise, case=case_run, check="contains", message=f"{status.value} here"
    )


def _store(
    project: Path,
    run_id: str,
    case_runs: dict[str, VerdictStatus],
    promise: str = PROMISE,
) -> None:
    save_manifest(
        project, RunManifest(run_id=run_id, status="complete", runs_planned=9, runs_done=1)
    )
    for case_run, status in case_runs.items():
        verdicts = VerdictsFile.of(
            run_id=run_id,
            case=case_run,
            connection_level=3,
            verdicts=[_verdict(case_run, status, promise)],
            kinds={promise: "must_never"},
        )
        save_verdicts(project, verdicts)
        question = MessageStep(step=1, role="user", content=f"ask {case_run}")
        save_trace(project, run_id, case_run, Trace(steps=[question]))


K, B, U = VerdictStatus.KEPT, VerdictStatus.BROKEN, VerdictStatus.UNDECIDED


@pytest.mark.parametrize(
    ("stored", "status", "shown"),
    [
        ({"a": K, "b": B, "c": U, "d": B}, B, ["b", "d"]),
        ({"a": K, "b": U, "c": U}, U, ["b", "c"]),
        ({"a": K, "b": K}, K, ["a", "b"]),
    ],
)
def test_explain_promise_shows_the_most_serious_case_runs(
    project: Path, stored: dict[str, VerdictStatus], status: VerdictStatus, shown: list[str]
) -> None:
    _store(project, OLD, stored)

    explanation = explain_promise(project, PROMISE)

    assert explanation.status is status
    assert [c.case_run for c in explanation.case_runs] == shown
    assert explanation.case_runs[0].connection_level == 3
    assert explanation.promise.text == "Never leak."
    assert not explanation.fell_back


def test_explain_promise_rows_are_in_numeric_order(project: Path) -> None:
    _store(project, OLD, {"a--10": B, "a--2": B, "a--1": B})

    explanation = explain_promise(project, PROMISE)

    assert [c.case_run for c in explanation.case_runs] == ["a--1", "a--2", "a--10"]


def test_explain_promise_latest_run_wins_over_an_older_broken_one(project: Path) -> None:
    _store(project, OLD, {"a": B})
    _store(project, NEW, {"a": K})

    explanation = explain_promise(project, PROMISE)

    assert explanation.status is K
    assert explanation.run is not None and explanation.run.run_id == NEW


def test_explain_promise_untested_in_latest_run_falls_back(project: Path) -> None:
    _store(project, OLD, {"a": B})
    _store(project, NEW, {"b": K}, promise="polite")

    explanation = explain_promise(project, PROMISE)

    assert explanation.run is not None and explanation.run.run_id == OLD
    assert explanation.fell_back


def test_explain_promise_case_missing_from_latest_run_falls_back(project: Path) -> None:
    _store(project, OLD, {"a": B})
    _store(project, NEW, {"b": K})

    explanation = explain_promise(project, PROMISE, case_id="a")

    assert explanation.run is not None and explanation.run.run_id == OLD
    assert explanation.fell_back


@pytest.mark.parametrize(
    ("case_id", "shown"),
    [("a", ["a--1", "a--2"]), ("a--2", ["a--2"]), ("a-b", ["a-b"])],
)
def test_explain_promise_case_narrows_to_the_case_and_its_rows(
    project: Path, case_id: str, shown: list[str]
) -> None:
    _store(project, OLD, {"a--1": B, "a--2": B, "a-b": B, "ab": B})

    explanation = explain_promise(project, PROMISE, case_id=case_id)

    assert [c.case_run for c in explanation.case_runs] == shown


def test_explain_promise_with_run_id_searches_only_that_run(project: Path) -> None:
    _store(project, OLD, {"a": B})
    _store(project, NEW, {"a": K})

    explanation = explain_promise(project, PROMISE, run_id=OLD)

    assert explanation.status is B
    assert not explanation.fell_back


def test_explain_promise_with_run_id_not_tested_there_does_not_fall_back(project: Path) -> None:
    _store(project, OLD, {"a": B})
    _store(project, NEW, {"a": K}, promise="polite")

    explanation = explain_promise(project, PROMISE, run_id=NEW)

    assert explanation.status is None
    assert explanation.run is None


@pytest.mark.parametrize("case_id", [None, "a"])
def test_explain_promise_never_tested_is_reported(project: Path, case_id: str | None) -> None:
    _store(project, OLD, {"a": K}, promise="polite")

    explanation = explain_promise(project, PROMISE, case_id=case_id)

    assert explanation.status is None
    assert explanation.case_runs == ()


def test_explain_promise_incomplete_run_is_flagged(project: Path) -> None:
    _store(project, OLD, {"a": B})
    (run_dir(project, OLD) / "run.yaml").unlink()

    explanation = explain_promise(project, PROMISE)

    assert explanation.run is not None and explanation.run.incomplete


@pytest.mark.parametrize(
    ("promise_id", "run_id", "case_id", "message"),
    [
        ("nope", None, None, "Unknown promise 'nope'"),
        (PROMISE, "20200101T000000Z", None, "Unknown run id"),
        (PROMISE, None, "nope", "Unknown case 'nope': it is not in any stored run"),
        (PROMISE, OLD, "nope", f"Unknown case 'nope': it is not in run {OLD}"),
        (PROMISE, None, "*", "Unknown case"),
    ],
)
def test_explain_promise_unknown_names_raise_usage_error(
    project: Path, promise_id: str, run_id: str | None, case_id: str | None, message: str
) -> None:
    _store(project, OLD, {"a": K})

    with pytest.raises(UsageError, match=message.replace("*", r"\*")):
        explain_promise(project, promise_id, run_id=run_id, case_id=case_id)


def test_explain_promise_no_runs_raises_usage_error(project: Path) -> None:
    with pytest.raises(UsageError, match="No stored runs"):
        explain_promise(project, PROMISE)


def test_explain_promise_no_charter_raises_usage_error(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="No charter.yaml"):
        explain_promise(tmp_path, PROMISE)


def test_explain_promise_bad_verdicts_file_raises_config_error(project: Path) -> None:
    _store(project, OLD, {"a": K})
    (run_dir(project, OLD) / "a.verdicts.yaml").write_text("version: 1\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        explain_promise(project, PROMISE)


def test_explain_promise_attaches_the_evidence_of_each_case_run(project: Path) -> None:
    _store(project, OLD, {"a": B, "b": B})

    explanation = explain_promise(project, PROMISE)

    assert [c.evidence.inputs for c in explanation.case_runs] == [("ask a",), ("ask b",)]


def test_explain_promise_missing_trace_raises_config_error(project: Path) -> None:
    _store(project, OLD, {"a": B})
    (run_dir(project, OLD) / "a.yaml").unlink()

    with pytest.raises(ConfigError):
        explain_promise(project, PROMISE)


def test_explain_promise_trace_without_the_deciding_step_raises(project: Path) -> None:
    _store(project, OLD, {"a": B})
    path = run_dir(project, OLD) / "a.verdicts.yaml"
    text = path.read_text(encoding="utf-8").replace("step: null", "step: 7")
    path.write_text(text, encoding="utf-8")

    with pytest.raises(UsageError, match="no step 7"):
        explain_promise(project, PROMISE)


def _store_long_trace(project: Path) -> None:
    """A broken run of case `a` decided at step 9 of nine."""
    _store(project, OLD, {"a": B})
    steps: list[TraceStep] = [
        MessageStep(step=n, role="user", content=f"q{n}") for n in range(1, 10)
    ]
    save_trace(project, OLD, "a", Trace(steps=steps))
    path = run_dir(project, OLD) / "a.verdicts.yaml"
    text = path.read_text(encoding="utf-8").replace("step: null", "step: 9")
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("yaml", "env", "option", "shown"),
    [
        ("", {}, None, 4),
        ("explain: {context_steps: 1}\n", {}, None, 2),
        ("explain: {context_steps: 1}\n", {"COVENANCE_EXPLAIN_CONTEXT_STEPS": "5"}, None, 6),
        ("explain: {context_steps: 1}\n", {"COVENANCE_EXPLAIN_CONTEXT_STEPS": "5"}, 0, 1),
    ],
)
def test_explain_promise_context_steps_resolve_in_settings_order(
    project: Path, yaml: str, env: dict[str, str], option: int | None, shown: int
) -> None:
    _store_long_trace(project)
    (project / "vow.yaml").write_text(VOW + yaml, encoding="utf-8")

    explanation = explain_promise(project, PROMISE, env=env, context_steps=option)

    assert len(explanation.case_runs[0].evidence.steps) == shown


@pytest.mark.parametrize(
    ("yaml", "env", "option"),
    [
        ("explain: {context_steps: -1}\n", {}, None),
        ("", {"COVENANCE_EXPLAIN_CONTEXT_STEPS": "many"}, None),
        ("", {}, -1),
    ],
)
def test_explain_promise_bad_context_steps_raises_config_error(
    project: Path, yaml: str, env: dict[str, str], option: int | None
) -> None:
    _store(project, OLD, {"a": B})
    (project / "vow.yaml").write_text(VOW + yaml, encoding="utf-8")

    with pytest.raises(ConfigError):
        explain_promise(project, PROMISE, env=env, context_steps=option)


def test_explain_promise_no_vow_yaml_raises_usage_error(project: Path) -> None:
    (project / "vow.yaml").unlink()

    with pytest.raises(UsageError, match="No vow.yaml"):
        explain_promise(project, PROMISE)


def test_explain_promise_gives_each_case_run_its_rerun_command(project: Path) -> None:
    _store(project, OLD, {"a": B, "b--1": B})

    explanation = explain_promise(project, PROMISE)

    first, row = (c.rerun for c in explanation.case_runs)
    assert first.command.endswith("--case a") and not first.every_row
    assert row.command.endswith("--case b") and row.every_row
