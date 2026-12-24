"""End to end through the CLI: reported tokens, the `max_cost` check and the cost limit (VL-54).

Offline: a stub agent reports fixed token counts; no network and no model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode

# 2000 input and 1000 output tokens cost 0.2 + 0.2 = 0.4 USD at the prices used here.
_AGENT = """\
from covenance import record_usage
from covenance.adapters.recording import note_unmetered_call

def partial(message):
    record_usage(input_tokens=2000, output_tokens=1000)
    note_unmetered_call()
    return "Done."

def reports(message):
    record_usage(input_tokens=2000, output_tokens=1000)
    return "Done."

def silent(message):
    return "Done."
"""


def _project(root: Path, function: str, check_max: float, limits: str = "") -> None:
    (root / "agent.py").write_text(_AGENT, encoding="utf-8")
    (root / "vow.yaml").write_text(
        f"version: 1\nagent: {{adapter: python, target: 'agent:{function}'}}\n{limits}\n",
        encoding="utf-8",
    )
    (root / "charter.yaml").write_text(
        "version: 1\nagent: a\npromises:\n"
        "  - id: cheap\n    kind: must\n    text: Stay cheap.\n"
        f"    check: {{type: max_cost, max: {check_max}, input_per_1k: 0.1, output_per_1k: 0.2}}\n",
        encoding="utf-8",
    )
    (root / "cases").mkdir()
    (root / "cases" / "c.yaml").write_text(
        "version: 1\nid: c\ntests: [cheap]\ninput: hello\nmocks: {}\n", encoding="utf-8"
    )


def _trial(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any], str]:
    code = run(["trial", "run", str(root), "--output", "json", "--no-color"])
    out, err = capsys.readouterr()
    return code, json.loads(out), err


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MAX_COST_USD", "INPUT_PER_1K", "OUTPUT_PER_1K"):
        monkeypatch.delenv(f"COVENANCE_LIMITS_{name}", raising=False)


@pytest.mark.parametrize(
    "function, check_max, status, exit_code, tokens",
    [
        ("reports", 0.4, "kept", ExitCode.OK, (2000, 1000)),
        ("reports", 0.3, "broken", ExitCode.PROMISE_BROKEN, (2000, 1000)),
        ("silent", 0.4, "undecided", ExitCode.UNDECIDED, (0, 0)),
        ("partial", 0.4, "undecided", ExitCode.UNDECIDED, (2000, 1000)),
        ("partial", 0.3, "broken", ExitCode.PROMISE_BROKEN, (2000, 1000)),
    ],
)
def test_trial_run_max_cost_check_follows_reported_tokens(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    function: str,
    check_max: float,
    status: str,
    exit_code: ExitCode,
    tokens: tuple[int, int],
) -> None:
    _project(tmp_path, function, check_max)

    code, data, _ = _trial(tmp_path, capsys)

    assert code == exit_code
    cost = data["totals"]["cost"]
    assert data["promises"][0]["status"] == status
    assert (cost["input_tokens"], cost["output_tokens"]) == tokens
    assert cost["unmetered_calls"] == (1 if function == "partial" else 0)


def test_trial_run_over_the_cost_limit_exits_4_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    limits = "limits: {max_cost_usd: 0.3, input_per_1k: 0.1, output_per_1k: 0.2}"
    _project(tmp_path, "reports", 1.0, limits)

    code, data, err = _trial(tmp_path, capsys)

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert data["cases"][0]["status"] == "failed"
    assert "limits.max_cost_usd" in err
    assert data["totals"]["cost"]["input_tokens"] == 2000
