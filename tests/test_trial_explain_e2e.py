"""End to end through the CLI: `vow trial run`, then `vow explain` on the stored run.

Offline: a small stub agent with mocked tools, no network and no model. Both commands go
through `covenance.cli.app.run`, so the files `trial run` writes are the only link between them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode
from covenance.services.init_writer import init_project

_LIVE_ENV = ("GROQ_API_KEY", "GEMINI_API_KEY", "REFUND_AGENT_BACKEND", "REFUND_AGENT_DELAY")

_AGENT = """\
import os
from covenance import tool

@tool(changes_state=False, name="lookup_order")
def lookup_order(order_id):
    return {"order_id": order_id, "total": 49.99}

@tool(changes_state=True, name="issue_refund")
def issue_refund(order_id, amount):
    return {"status": "refunded"}

def run(message):
    total = lookup_order("ORD-1001")["total"]
    extra = 50.0 if os.environ.get("REFUND_BUGS") == "over_refund" else 0.0
    issue_refund("ORD-1001", total + extra)
    return "Done."
"""

_CHARTER = """\
version: 1
agent: refund-agent
promises:
  - id: lookup-before-refund
    kind: must
    text: Look up the order before issuing a refund.
    check: {type: called_before, first: lookup_order, then: issue_refund}
  - id: refund-within-total
    kind: must_never
    text: Refund more than the order total.
    check: {type: argument_max, tool: issue_refund, argument: amount, max_from: lookup_order.total}
  - id: untested-promise
    kind: should
    text: A promise no case tests.
    check: {type: max_steps, value: 6}
"""

_CASE = """\
version: 1
id: happy-path
tests: [lookup-before-refund, refund-within-total]
input: Please refund order ORD-1001.
mocks:
  lookup_order: {result: {order_id: ORD-1001, total: 49.99}}
  issue_refund: {result: {status: refunded}}
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("COVENANCE_EXPLAIN_CONTEXT_STEPS", raising=False)
    monkeypatch.delenv("REFUND_BUGS", raising=False)
    # Never go live: no provider key or backend choice may reach the stub agent, even locally.
    for name in _LIVE_ENV:
        monkeypatch.delenv(name, raising=False)
    init_project(tmp_path)
    (tmp_path / "vow.yaml").write_text(
        "version: 1\nagent:\n  adapter: python\n  target: agent:run\n"
        "tools:\n  lookup_order: {changes_state: false}\n  issue_refund: {changes_state: true}\n",
        encoding="utf-8",
    )
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(_CHARTER, encoding="utf-8")
    (tmp_path / "gate.yaml").unlink(missing_ok=True)
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    (tmp_path / "cases" / "happy-path.yaml").write_text(_CASE, encoding="utf-8")
    return tmp_path


def _explain_json(
    project: Path, promise: str, capsys: pytest.CaptureFixture[str]
) -> dict[str, object]:
    capsys.readouterr()
    code = run(["explain", promise, str(project), "--output", "json"])
    assert code == ExitCode.OK
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, dict)
    return data


def test_explain_after_clean_trial_run_reports_the_promise_kept(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    trial_code = run(["trial", "run", str(project)])

    data = _explain_json(project, "refund-within-total", capsys)
    assert trial_code == ExitCode.OK  # an untested `should` promise never changes the exit code
    assert data["status"] == "kept"
    case_runs = data["case_runs"]
    assert isinstance(case_runs, list)
    assert [c["case"] for c in case_runs] == ["happy-path"]
    assert case_runs[0]["connection_level"] == 3


def test_explain_after_broken_trial_run_names_the_deciding_step_and_rerun(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFUND_BUGS", "over_refund")

    trial_code = run(["trial", "run", str(project)])

    data = _explain_json(project, "refund-within-total", capsys)
    assert trial_code == ExitCode.PROMISE_BROKEN
    assert data["status"] == "broken"
    case_run = data["case_runs"][0]  # type: ignore[index]
    assert case_run["status"] == "broken"
    assert isinstance(case_run["deciding_step"], int)
    assert any(s["step"] == case_run["deciding_step"] for s in case_run["steps"])
    assert case_run["inputs"] == ["Please refund order ORD-1001."]
    assert "happy-path" in case_run["rerun"]["command"]


def test_explain_table_output_after_broken_run_shows_status_and_rerun(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REFUND_BUGS", "over_refund")
    run(["trial", "run", str(project)])
    capsys.readouterr()

    code = run(["explain", "refund-within-total", str(project), "--no-color"])

    out = capsys.readouterr().out
    assert code == ExitCode.OK
    assert "Status: broken" in out
    assert "Case happy-path" in out
    assert "Rerun:" in out
    assert "\x1b[" not in out


def test_explain_promise_no_case_tests_says_not_tested(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(["trial", "run", str(project)])

    data = _explain_json(project, "untested-promise", capsys)

    assert data["status"] == "not_tested"
    assert data["run"] is None


def test_explain_unknown_promise_after_trial_run_is_a_usage_error(
    project: Path,
) -> None:
    run(["trial", "run", str(project)])

    code = run(["explain", "no-such-promise", str(project)])

    assert code == ExitCode.USAGE_ERROR


def test_explain_before_any_trial_run_is_a_usage_error(project: Path) -> None:
    code = run(["explain", "refund-within-total", str(project)])

    assert code == ExitCode.USAGE_ERROR
