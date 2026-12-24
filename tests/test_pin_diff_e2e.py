"""S6 end to end: run, pin, change the agent, run again, diff (VL-51, VL-60, VL-70).

The agent is a local stub that calls one mocked tool; no model or network is used.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode

_FILES = {
    "vow.yaml": (
        "version: 1\nagent: {adapter: python, target: app:run}\nversions: {agent: v1}\n"
        "tools:\n  orders.lookup: {changes_state: false}\n"
    ),
    "charter.yaml": (
        "version: 1\nagent: shop\npromises:\n"
        "  - id: quotes-status\n    kind: must\n    text: Tells the order status.\n"
        "    check: {type: contains, value: shipped}\n"
        "  - id: says-sorry\n    kind: must\n    text: Apologises for a delay.\n"
        "    check: {type: contains, value: sorry}\n"
    ),
    "cases/status.yaml": (
        "version: 1\nid: status\ntests: [quotes-status]\ninput: Where is my order?\n"
        "mocks:\n  orders.lookup: {result: {status: shipped}}\n"
    ),
    "cases/delay.yaml": (
        "version: 1\nid: delay\ntests: [says-sorry]\ninput: My order is late.\n"
        "mocks:\n  orders.lookup: {result: {status: delayed}}\n"
    ),
}
_AGENT = """\
from covenance import tool


@tool(name="orders.lookup", changes_state=False)
def lookup():
    return {{"status": "unknown"}}


def run(message):
    status = lookup()["status"]
    return {reply}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def test_pin_then_diff_reports_what_a_changed_agent_broke_and_fixed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    for name, text in _FILES.items():
        _write(tmp_path / name, text)
    _write(tmp_path / "app.py", _AGENT.format(reply='f"Your order is {status}."'))
    root = str(tmp_path)

    # The first agent quotes the status but never apologises.
    assert run(["trial", "run", root]) == ExitCode.PROMISE_BROKEN
    assert run(["pin", "save", "before", root]) == ExitCode.OK

    # The changed agent apologises and no longer quotes the status.
    _write(tmp_path / "app.py", _AGENT.format(reply='"We are sorry."'))
    _write(tmp_path / "vow.yaml", _FILES["vow.yaml"].replace("agent: v1", "agent: v2"))
    assert run(["trial", "run", root]) == ExitCode.PROMISE_BROKEN
    capsys.readouterr()

    code = run(["trial", "diff", root, "--against", "before", "-o", "json"])

    data = json.loads(capsys.readouterr().out)
    assert code == ExitCode.PROMISE_BROKEN
    assert data["exit_code"] == ExitCode.PROMISE_BROKEN
    assert [(c["case"], c["label"]) for c in data["cases"]] == [
        ("status", "broken"),
        ("delay", "fixed"),
    ]
    assert data["changes"] == {
        "charter": False,
        "tools": False,
        "cases": [],
        "versions": [{"name": "agent", "before": "v1", "after": "v2"}],
    }
