"""`limits.max_steps` and `limits.max_seconds` stop a case run (VL-54)."""

from __future__ import annotations

import asyncio
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenant.core.exit_codes import ExitCode
from covenant.core.limits import RunBudget, StepLimitError, TimeLimitError
from covenant.core.project_schema import Limits
from covenant.core.trace import ToolCallStep
from covenant.services.trial import plan_trial, run_trial
from covenant.services.trial_expand import expand_case
from covenant.services.trial_run import CaseResult, run_cases
from covenant.services.trial_select import CaseSelector, load_cases

_AGENT = """\
import asyncio
import time

from covenant import tool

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

    plan = plan_trial(tmp_path, CaseSelector(), {"COVENANT_LIMITS_MAX_STEPS": "9"})

    assert plan.limits.max_steps == 9
