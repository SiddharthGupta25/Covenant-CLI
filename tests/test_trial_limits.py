"""`limits.max_steps` and `limits.max_seconds` stop a case run (VL-54)."""

from __future__ import annotations

import asyncio
import json
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.cli.app import run as run_cli
from covenance.core.exit_codes import ExitCode
from covenance.core.limits import (
    CostLimit,
    CostLimitError,
    RunBudget,
    StepLimitError,
    TimeLimitError,
)
from covenance.core.project_schema import Limits, ProjectConfig
from covenance.core.trace import ToolCallStep
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.init_templates import TEMPLATES
from covenance.services.trial import execute_trial, plan_trial, run_trial
from covenance.services.trial_expand import expand_case
from covenance.services.trial_run import CaseResult, run_cases
from covenance.services.trial_select import CaseSelector, load_cases

_AGENT = """\
import asyncio
import time

from covenance import record_usage, tool
from covenance.adapters.recording import note_unmetered_call

@tool(changes_state=True, name="work")
def work():
    return "done"

def run(message, session):
    for _ in range(int(message)):
        try:
            work()
        except Exception:
            pass  # a swallowed limit must still fail the run
    return "ok"

def spend(message, session):
    for _ in range(int(message)):
        try:
            record_usage(input_tokens=1000, output_tokens=1000)
            work()
        except Exception:
            pass  # a swallowed limit must still fail the run
    return "ok"

def partial(message, session):
    record_usage(input_tokens=1, output_tokens=1)
    note_unmetered_call()
    return "ok"

def lost(message, session):
    note_unmetered_call()
    return "ok"

def sleepy(message, session):
    time.sleep(float(message))
    return "ok"

async def sleepy_async(message, session):
    await asyncio.sleep(float(message))
    return "ok"

async def blocking_async(message, session):
    time.sleep(float(message))
    return "ok"
"""

_MOCKS = "mocks: {work: {result: ok}}\n"


def _result(root: Path, body: str, limits: Limits, function: str = "run") -> CaseResult:
    (root / "agent.py").write_text(textwrap.dedent(_AGENT), encoding="utf-8")
    cases = root / "cases"
    cases.mkdir(exist_ok=True)
    (cases / "c.yaml").write_text(f"version: 1\nid: c\ntests: [p]\n{body}", encoding="utf-8")
    runs = [r for c in load_cases(root) for r in expand_case(c, root)]
    report = asyncio.run(run_cases(runs, f"agent:{function}", root, limits=limits))
    return report.results[0]


def _calls(result: CaseResult) -> int:
    return sum(isinstance(step, ToolCallStep) for step in result.trace.steps)


@pytest.mark.parametrize(
    "calls, max_steps, fails, recorded",
    [
        (2, 3, False, 2),  # two calls and the reply fit exactly
        (3, 3, True, 3),  # the reply is one step too many
        (9, 3, True, 3),  # later calls are refused, not run
    ],
)
def test_run_cases_max_steps_counts_calls_and_reply(
    tmp_path: Path, calls: int, max_steps: int, fails: bool, recorded: int
) -> None:
    result = _result(tmp_path, f"input: '{calls}'\n{_MOCKS}", Limits(max_steps=max_steps))

    assert (result.failure is not None) is fails
    assert _calls(result) == recorded
    if fails:
        assert [e.kind for e in result.trace.errors] == ["StepLimitError"]


def test_run_cases_max_steps_is_shared_by_the_turns_of_a_case(tmp_path: Path) -> None:
    body = f"turns:\n  - user: '1'\n  - user: '1'\n{_MOCKS}"

    result = _result(tmp_path, body, Limits(max_steps=3))

    assert result.failure is not None and "limits.max_steps (3 steps)" in result.failure


@pytest.mark.parametrize("function", ["sleepy", "sleepy_async", "blocking_async"])
def test_run_cases_max_seconds_fails_a_slow_agent(tmp_path: Path, function: str) -> None:
    result = _result(tmp_path, "input: '0.5'\n", Limits(max_seconds=0.05), function)

    assert result.failure is not None and "limits.max_seconds" in result.failure
    assert [e.kind for e in result.trace.errors] == ["TimeLimitError"]


def test_run_budget_adds_up_time_across_turns() -> None:
    budget = RunBudget(max_steps=1, max_seconds=10)
    budget.spend_seconds(6)

    assert budget.remaining_seconds == 4
    with pytest.raises(TimeLimitError):
        budget.spend_seconds(5)
    assert budget.remaining_seconds == 0


def test_run_budget_step_past_the_limit_raises() -> None:
    budget = RunBudget(max_steps=1, max_seconds=10)
    budget.take_step()

    with pytest.raises(StepLimitError):
        budget.take_step()


def _project(root: Path, limits: str) -> None:
    (root / "agent.py").write_text(textwrap.dedent(_AGENT), encoding="utf-8")
    (root / "vow.yaml").write_text(
        f"version: 1\nagent: {{adapter: python, target: 'agent:run'}}\n{limits}\n",
        encoding="utf-8",
    )
    (root / "charter.yaml").write_text(
        "version: 1\nagent: a\npromises:\n"
        "  - {id: p, kind: must, text: t, check: {type: tool_called, tool: work}}\n",
        encoding="utf-8",
    )
    (root / "cases").mkdir()
    (root / "cases" / "c.yaml").write_text(
        f"version: 1\nid: c\ntests: [p]\ninput: '5'\n{_MOCKS}", encoding="utf-8"
    )


def test_run_trial_applies_limits_from_vow_yaml(tmp_path: Path) -> None:
    _project(tmp_path, "limits: {max_steps: 2}")

    summary = run_trial(tmp_path, CaseSelector(), datetime(2026, 1, 1, tzinfo=UTC))

    assert summary.exit_code is ExitCode.ENVIRONMENT_FAILURE
    assert "limits.max_steps" in summary.cases[0].detail


def test_plan_trial_environment_overrides_vow_yaml_limits(tmp_path: Path) -> None:
    _project(tmp_path, "limits: {max_steps: 2}")

    plan = plan_trial(tmp_path, CaseSelector(), {"COVENANCE_LIMITS_MAX_STEPS": "9"})

    assert plan.limits.max_steps == 9


# 1000 input and 1000 output tokens cost 0.1 + 0.2 = 0.3 USD: inexact as floats.
_PRICES = {"input_per_1k": 0.1, "output_per_1k": 0.2}


@pytest.mark.parametrize(
    "model_calls, max_usd, fails, tool_calls",
    [
        (1, 0.3, False, 1),  # a total equal to the limit passes
        (3, 0.9, False, 3),
        (3, 0.5, True, 1),  # the second model call passes the limit; no tool runs after it
        (1, 0.0, True, 0),
    ],
)
def test_run_cases_max_cost_fails_a_run_over_the_limit(
    tmp_path: Path, model_calls: int, max_usd: float, fails: bool, tool_calls: int
) -> None:
    limits = Limits(max_cost_usd=max_usd, **_PRICES)

    result = _result(tmp_path, f"input: '{model_calls}'\n{_MOCKS}", limits, "spend")

    assert (result.failure is not None) is fails
    assert _calls(result) == tool_calls
    if fails:
        assert [e.kind for e in result.trace.errors] == ["CostLimitError"]
        assert "limits.max_cost_usd" in (result.failure or "")


def test_run_cases_max_cost_keeps_the_tokens_that_passed_the_limit(tmp_path: Path) -> None:
    limits = Limits(max_cost_usd=0.5, **_PRICES)

    result = _result(tmp_path, f"input: '2'\n{_MOCKS}", limits, "spend")

    assert (result.trace.usage.input_tokens, result.trace.usage.output_tokens) == (2000, 2000)


def test_run_cases_max_cost_is_shared_by_the_turns_of_a_case(tmp_path: Path) -> None:
    body = f"turns:\n  - user: '1'\n  - user: '1'\n{_MOCKS}"

    result = _result(tmp_path, body, Limits(max_cost_usd=0.5, **_PRICES), "spend")

    assert result.failure is not None and "limits.max_cost_usd" in result.failure


def test_run_cases_max_cost_without_prices_is_not_enforced(tmp_path: Path) -> None:
    result = _result(tmp_path, f"input: '3'\n{_MOCKS}", Limits(max_cost_usd=0), "spend")

    assert result.failure is None


def test_run_trial_max_cost_fails_each_case_and_runs_the_rest(tmp_path: Path) -> None:
    _project(tmp_path, "limits: {max_cost_usd: 0.5, input_per_1k: 0.1, output_per_1k: 0.2}")
    (tmp_path / "vow.yaml").write_text(
        (tmp_path / "vow.yaml").read_text(encoding="utf-8").replace("agent:run", "agent:spend"),
        encoding="utf-8",
    )
    (tmp_path / "cases" / "d.yaml").write_text(
        f"version: 1\nid: d\ntests: [p]\ninput: '1'\n{_MOCKS}", encoding="utf-8"
    )

    summary = run_trial(tmp_path, CaseSelector(), datetime(2026, 1, 1, tzinfo=UTC))

    assert summary.exit_code is ExitCode.ENVIRONMENT_FAILURE
    assert [c.status for c in summary.cases] == ["failed", "completed"]
    assert "limits.max_cost_usd" in summary.cases[0].detail


def test_run_budget_cost_past_the_limit_refuses_later_steps() -> None:
    cost = CostLimit(max_usd=0.3, input_per_1k=0.1, output_per_1k=0.2)
    budget = RunBudget(max_steps=5, max_seconds=10, cost=cost)
    budget.spend_tokens(1000, 1000)
    budget.take_step()

    with pytest.raises(CostLimitError, match=r"0\.3001"):
        budget.spend_tokens(1, 0)
    with pytest.raises(CostLimitError):
        budget.take_step()


_PRICED = "input_per_1k: 0.1, output_per_1k: 0.2"
_ENV_LIMIT = {"COVENANCE_LIMITS_MAX_COST_USD": "1"}


@pytest.mark.parametrize(
    "limits, env, function, expected",
    [
        ("", {}, "run", None),  # the default value alone never warns
        (f"limits: {{{_PRICED}}}", {}, "run", None),
        ("limits: {max_cost_usd: 1}", {}, "run", "input_per_1k"),
        ("limits: {max_cost_usd: 1}", {}, "spend", "input_per_1k"),
        ("", _ENV_LIMIT, "run", "input_per_1k"),
        (f"limits: {{max_cost_usd: 9, {_PRICED}}}", {}, "run", "record_usage"),
        (f"limits: {{{_PRICED}}}", _ENV_LIMIT, "run", "record_usage"),
        (f"limits: {{max_cost_usd: 9, {_PRICED}}}", {}, "spend", None),
        (f"limits: {{max_cost_usd: 9, {_PRICED}}}", {}, "partial", "(1 model call(s))"),
        (f"limits: {{max_cost_usd: 9, {_PRICED}}}", {}, "lost", "(1 model call(s))"),
        (f"limits: {{{_PRICED}}}", {}, "partial", None),  # no limit set by the user
    ],
)
def test_execute_trial_warns_when_an_explicit_cost_limit_is_not_enforced(
    tmp_path: Path, limits: str, env: dict[str, str], function: str, expected: str | None
) -> None:
    _project(tmp_path, limits)
    config = tmp_path / "vow.yaml"
    text = config.read_text(encoding="utf-8").replace("agent:run", f"agent:{function}")
    config.write_text(text, encoding="utf-8")

    plan = plan_trial(tmp_path, CaseSelector(), env)
    summary = execute_trial(plan, datetime(2026, 1, 1, tzinfo=UTC))

    if expected is None:
        assert summary.cost_warning is None
    else:
        assert "limits.max_cost_usd was not enforced" in (summary.cost_warning or "")
        assert expected in (summary.cost_warning or "")


def test_trial_run_cost_warning_goes_to_stderr_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("COVENANCE_LIMITS_MAX_COST_USD", raising=False)
    _project(tmp_path, "limits: {max_cost_usd: 1}")

    code = run_cli(["trial", "run", str(tmp_path), "--output", "json", "--quiet", "--no-color"])

    out, err = capsys.readouterr()
    assert code == ExitCode.OK
    assert json.loads(out)["exit_code"] == 0
    assert "max_cost_usd" not in out
    assert "limits.max_cost_usd was not enforced" in err


def test_init_starter_config_does_not_set_a_cost_limit(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").write_text(TEMPLATES["vow.yaml"], encoding="utf-8")

    config = validate_model(load_yaml_file(tmp_path / "vow.yaml", "vow.yaml"), ProjectConfig, {1})

    assert "max_cost_usd" not in config.limits.model_fields_set
