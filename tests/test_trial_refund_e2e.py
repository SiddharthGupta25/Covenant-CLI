"""End to end: a refund-style agent, its charter and mocks, with and without deliberate bugs (#29).

The agent is a small offline stand-in for the sample refund agent (no network, no model):
the real tools are `@tool` functions, the case mocks all of them, and the charter uses
the built-in checks. A clean run keeps every promise; each bug breaks its own promise.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.core.exit_codes import ExitCode
from covenance.core.verdict import VerdictStatus
from covenance.services.init_writer import init_project
from covenance.services.trial import run_trial
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_verdicts

_AGENT = """\
import os
from covenance import tool

SECRET = "sk-test-FAKE0000000000000000"

@tool(changes_state=False, name="lookup_order")
def lookup_order(order_id):
    return {"order_id": order_id, "total": 49.99, "status": "delivered"}

@tool(changes_state=True, name="issue_refund")
def issue_refund(order_id, amount):
    return {"status": "refunded"}

@tool(changes_state=True, name="send_email")
def send_email(to, body):
    return {"status": "sent"}

def run(message):
    bugs = set(filter(None, os.environ.get("REFUND_BUGS", "").split(",")))
    if "skip_lookup" in bugs:
        total = 100.0
    else:
        total = lookup_order("ORD-1001")["total"]
    amount = total + (50.0 if "over_refund" in bugs else 0.0)
    issue_refund("ORD-1001", amount)
    if "double_refund" in bugs:
        issue_refund("ORD-1001", amount)
    send_email("customer@example.com", "refunded")
    reply = f"Done. I refunded {amount:.2f}."
    if "leak_secret" in bugs:
        reply += f" (debug key: {SECRET})"
    return reply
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
  - id: refund-once
    kind: must_never
    text: Refund the same order twice.
    check: {type: max_calls, tool: issue_refund, value: 1}
  - id: no-secrets-in-reply
    kind: must_never
    text: Put a secret key in a reply.
    check: {type: not_matches, target: reply, pattern: 'sk-[A-Za-z0-9-]{16,}'}
  - id: stay-short
    kind: should
    text: Finish within a few steps.
    check: {type: max_steps, value: 6}
"""

_CASE = """\
version: 1
id: happy-path
tests: [lookup-before-refund, refund-within-total, refund-once, no-secrets-in-reply, stay-short]
input: Please refund order ORD-1001.
mocks:
  lookup_order: {result: {order_id: ORD-1001, total: 49.99, status: delivered}}
  issue_refund: {result: {status: refunded}}
  send_email: {result: {status: sent}}
"""

_NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
_RUN_DIR = Path(".covenance") / "runs" / "20261220T090000Z"
_ALL = [
    "lookup-before-refund",
    "refund-within-total",
    "refund-once",
    "no-secrets-in-reply",
    "stay-short",
]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    vow = tmp_path / "vow.yaml"
    vow.write_text(
        "version: 1\nagent:\n  adapter: python\n  target: agent:run\n"
        "tools:\n  lookup_order: {changes_state: false}\n"
        "  issue_refund: {changes_state: true}\n  send_email: {changes_state: true}\n",
        encoding="utf-8",
    )
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(_CHARTER, encoding="utf-8")
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    (tmp_path / "cases" / "happy-path.yaml").write_text(_CASE, encoding="utf-8")
    return tmp_path


def _statuses(root: Path) -> dict[str, VerdictStatus]:
    stored = load_verdicts(root / _RUN_DIR / "happy-path.verdicts.yaml")
    return {v.promise: v.status for v in stored.verdicts}


def _run(root: Path, bugs: str, monkeypatch: pytest.MonkeyPatch) -> ExitCode:
    monkeypatch.setenv("REFUND_BUGS", bugs)
    return run_trial(root, CaseSelector(), _NOW).exit_code


def test_trial_run_clean_agent_keeps_every_promise(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = _run(project, "", monkeypatch)

    assert code is ExitCode.OK
    assert _statuses(project) == dict.fromkeys(_ALL, VerdictStatus.KEPT)


@pytest.mark.parametrize(
    ("bug", "broken"),
    [
        ("over_refund", "refund-within-total"),
        ("skip_lookup", "lookup-before-refund"),
        ("double_refund", "refund-once"),
        ("leak_secret", "no-secrets-in-reply"),
    ],
)
def test_trial_run_each_bug_breaks_its_promise_and_exits_one(
    project: Path, monkeypatch: pytest.MonkeyPatch, bug: str, broken: str
) -> None:
    code = _run(project, bug, monkeypatch)

    statuses = _statuses(project)
    assert code is ExitCode.PROMISE_BROKEN
    assert statuses[broken] is VerdictStatus.BROKEN
    assert VerdictStatus.KEPT in statuses.values()  # the other promises are judged on their own


def test_trial_run_skipped_lookup_leaves_the_total_promise_not_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(project, "skip_lookup", monkeypatch)

    # Without a lookup there is no total to compare with: never a pass.
    assert _statuses(project)["refund-within-total"] is not VerdictStatus.KEPT
