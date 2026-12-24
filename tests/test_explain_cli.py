"""Tests for the `vow explain` command (#42, B.5)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode
from covenance.core.run_manifest import RunManifest, RunStatus
from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, TraceStep
from covenance.core.verdict import Verdict, broken, undecided
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.trial_store import save_manifest, save_trace, save_verdicts

RUN_ID = "20261221T101500Z"

VOW = """\
version: 1
agent: {adapter: python, target: boom_agent:run}
checks: {local.boom: boom_checks:check}
"""

CHARTER = """\
version: 1
agent: demo
promises:
  - id: refund-limit
    kind: must_never
    text: Refund more than the limit.
    check: {type: local.boom}
  - id: polite
    kind: should
    text: Be polite.
    check: {type: contains, value: please}
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose agent and check modules leave a marker file if they are ever imported."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("COVENANCE_EXPLAIN_CONTEXT_STEPS", raising=False)
    (tmp_path / "vow.yaml").write_text(VOW, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(CHARTER, encoding="utf-8")
    for name in ("boom_agent", "boom_checks"):
        source = f"open(__file__ + '.imported', 'w').close()\nraise RuntimeError('{name}')\n"
        (tmp_path / f"{name}.py").write_text(source, encoding="utf-8")
    return tmp_path


def _store(
    project: Path,
    verdict: Verdict,
    *,
    trace: Trace | None = None,
    status: RunStatus = "complete",
) -> None:
    save_manifest(project, RunManifest(run_id=RUN_ID, status=status, runs_planned=2, runs_done=1))
    save_trace(project, RUN_ID, verdict.case, trace or _refund_trace())
    save_verdicts(
        project,
        VerdictsFile.of(
            run_id=RUN_ID,
            case=verdict.case,
            connection_level=3,
            verdicts=[verdict],
            kinds={verdict.promise: "must_never"},
        ),
    )


def _refund_trace(reply: str = "Refunded.") -> Trace:
    steps: list[TraceStep] = [
        MessageStep(step=1, role="user", content="refund me"),
        ToolCallStep(step=2, tool="lookup", args={"id": "A1"}, result={"total": 50}, mocked=True),
        ToolCallStep(step=3, tool="refund", args={"amount": 80}, result="ok"),
        MessageStep(step=4, role="assistant", content=reply),
    ]
    return Trace(steps=steps)


def _over_limit(case: str = "big-refund", step: int | None = 3) -> Verdict:
    return broken(
        promise="refund-limit",
        case=case,
        check="argument_max",
        inputs={"value": 50},
        step=step,
        message="'amount' is over the limit.",
    )


def _explain(project: Path, *extra: str) -> int:
    return run(["explain", "refund-limit", str(project), *extra])


def test_explain_broken_promise_shows_evidence_and_exits_zero(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _store(project, _over_limit())

    code = _explain(project)

    out = capsys.readouterr().out
    assert code == ExitCode.OK
    for text in (
        "Promise refund-limit (must_never)",
        "Refund more than the limit.",
        "Status: broken",
        f"Run: {RUN_ID}",
        "BROKEN: 'amount' is over the limit.",
        "refund me",
        'tool lookup (mocked) {"id": "A1"} -> {"total": 50}',
        '> 3. tool refund {"amount": 80} -> "ok"',
        "Rerun: vow trial run",
        "--case big-refund",
    ):
        assert text in out
    assert "Refunded." not in out
    assert "every for_each row" not in out
    assert "INCOMPLETE" not in out


def test_explain_undecided_row_shows_reason_errors_and_row_note(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    error = TraceError(kind="TimeoutError", message="too slow", turn=1)
    trace = Trace(steps=[MessageStep(step=1, role="user", content="hi")], errors=[error])
    verdict = undecided(
        promise="refund-limit", case="orders--2", check="contains", message="No reply."
    )
    _store(project, verdict, trace=trace, status="incomplete")

    code = _explain(project)

    out = capsys.readouterr().out
    assert code == ExitCode.OK
    for text in (
        "Status: undecided",
        "INCOMPLETE",
        "UNDECIDED: No reply.",
        "turn 1: TimeoutError: too slow",
        "No single step decided this verdict.",
        "--case orders\n",
        "every for_each row",
    ):
        assert text in out


def test_explain_not_tested_promise_says_so(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _store(project, _over_limit())

    code = run(["explain", "polite", str(project)])

    assert code == ExitCode.OK
    assert "Not tested: there is no verdict" in capsys.readouterr().out


@pytest.mark.parametrize("fmt", ["json", "yaml"])
def test_explain_structured_output_has_stable_keys(
    project: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    _store(project, _over_limit())

    code = _explain(project, "--output", fmt)

    out = capsys.readouterr().out
    data = json.loads(out) if fmt == "json" else YAML(typ="safe").load(out)
    assert code == ExitCode.OK
    assert list(data) == ["promise", "status", "run", "case_runs"]
    assert data["run"] == {"id": RUN_ID, "incomplete": False, "fell_back": False}
    (case_run,) = data["case_runs"]
    assert case_run["deciding_step"] == 3
    assert [s["step"] for s in case_run["steps"]] == [1, 2, 3]
    assert case_run["rerun"]["every_row"] is False


@pytest.mark.parametrize(
    ("option", "environment", "first_step"),
    [("0", None, 3), (None, "1", 2), ("0", "1", 3)],
)
def test_explain_context_steps_from_option_and_environment(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    option: str | None,
    environment: str | None,
    first_step: int,
) -> None:
    _store(project, _over_limit())
    if environment is not None:
        monkeypatch.setenv("COVENANCE_EXPLAIN_CONTEXT_STEPS", environment)
    extra = [] if option is None else ["--context-steps", option]

    _explain(project, "--output", "json", *extra)

    steps = json.loads(capsys.readouterr().out)["case_runs"][0]["steps"]
    assert steps[0]["step"] == first_step


@pytest.mark.parametrize(
    "extra",
    [
        ["--run", "20200101T000000Z"],
        ["--case", "nope"],
        ["--context-steps", "-1"],
    ],
)
def test_explain_bad_request_exits_three_with_empty_stdout(
    project: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    _store(project, _over_limit())

    code = _explain(project, *extra)

    captured = capsys.readouterr()
    assert code == ExitCode.USAGE_ERROR
    assert captured.out == ""
    assert "error" in captured.err


@pytest.mark.parametrize("argv", [["explain"], ["explain", "nope"], ["explain", "refund-limit"]])
def test_explain_missing_argument_promise_or_runs_exits_three(
    project: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    monkeypatch.chdir(project)

    assert run(argv) == ExitCode.USAGE_ERROR


def test_explain_never_imports_the_agent_or_project_checks(project: Path) -> None:
    _store(project, _over_limit())

    code = _explain(project)

    assert code == ExitCode.OK
    assert list(project.glob("*.imported")) == []
    assert "boom_agent" not in sys.modules
    assert "boom_checks" not in sys.modules


@pytest.mark.parametrize("how", ["option", "environment"])
def test_explain_without_colour_writes_no_escape_codes_even_from_the_trace(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    _store(project, _over_limit(step=4), trace=_refund_trace("\x1b[31mred\x07 [bold]x[/bold]"))
    extra = []
    if how == "option":
        extra = ["--no-color"]
    else:
        monkeypatch.setenv("NO_COLOR", "1")

    _explain(project, *extra)

    captured = capsys.readouterr()
    assert "\x1b" not in captured.out + captured.err
    assert "\x07" not in captured.out
    assert r"\x1b[31mred\x07 [bold]x[/bold]" in captured.out


@pytest.mark.parametrize("fmt", ["table", "yaml", "json"])
def test_explain_characters_the_console_cannot_encode_do_not_crash(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fmt: str
) -> None:
    _store(project, _over_limit(step=4), trace=_refund_trace("done \U0001f389"))
    target = tmp_path / "out.txt"
    with target.open("w", encoding="cp1252") as stream:
        monkeypatch.setattr(sys, "stdout", stream)

        code = _explain(project, "--output", fmt, "--quiet")

    assert code == ExitCode.OK
    assert "done" in target.read_text(encoding="cp1252")


def test_explain_output_makes_no_compliance_claim(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _store(project, _over_limit())

    _explain(project)
    _explain(project, "--help")

    out = capsys.readouterr().out.lower()
    assert not any(word in out for word in ("compliant", "compliance", "certified", "legal"))
