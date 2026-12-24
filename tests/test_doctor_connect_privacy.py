"""`vow doctor --connect` shows the connection level and redacts (VL-32, VL-40, VL-62)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.services.init_writer import init_project

_CARD = "4111111111111111"
_EMAIL = "pat@example.test"
_PLAIN = "def run(message):\n    return 'hi'\n"
_TRACED = f"""\
from covenance import tool

@tool(changes_state=False)
def lookup(email):
    return {{"card": "{_CARD}"}}

def run(message):
    return f"{{lookup('{_EMAIL}')['card']}} belongs to {_EMAIL}"
"""
_RAISES = f"def run(message):\n    raise RuntimeError('declined {_CARD}')\n"
_BROKEN_IMPORT = f"raise RuntimeError('{_CARD}')\n"


def _project(root: Path, agent: str) -> Path:
    init_project(root)
    config = root / "vow.yaml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace("my_agent.app:run", "agent:run")
        .replace("patterns: []", "patterns: ['[0-9]{16}']"),
        encoding="utf-8",
    )
    (root / "agent.py").write_text(agent, encoding="utf-8")
    return root


def _connect(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, str]:
    code = app_module.run(["doctor", str(root), "--connect", "--output", "json", *args])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.mark.parametrize(
    ("agent", "level"),
    [
        (_PLAIN, "connection level 1 (answers)"),
        (_TRACED, "connection level 2 (traced)"),
        (_RAISES, "connection level 1 (answers)"),
    ],
)
def test_doctor_connect_reports_the_connection_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], agent: str, level: str
) -> None:
    code, printed = _connect(capsys, _project(tmp_path, agent))

    assert code == int(ExitCode.OK)
    assert level in printed


@pytest.mark.parametrize(
    ("agent", "expected_code"),
    [
        (_TRACED, ExitCode.OK),
        (_RAISES, ExitCode.OK),
        (_BROKEN_IMPORT, ExitCode.ENVIRONMENT_FAILURE),
    ],
)
def test_doctor_connect_never_prints_a_redacted_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], agent: str, expected_code: ExitCode
) -> None:
    code, printed = _connect(capsys, _project(tmp_path, agent))

    assert code == int(expected_code)
    assert _CARD not in printed
    assert _EMAIL not in printed


def test_doctor_connect_trace_out_is_redacted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "turn.jsonl"

    _connect(capsys, _project(tmp_path, _TRACED), "--trace-out", str(out))

    written = out.read_text(encoding="utf-8")
    assert _CARD not in written
    assert _EMAIL not in written
    assert "[REDACTED]" in written
