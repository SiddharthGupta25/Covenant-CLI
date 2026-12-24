"""`vow trial run` stores and prints only redacted content (VL-40, VL-62)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.services.init_writer import init_project

_CARD = "4111111111111111"
_EMAIL = "pat@example.test"

_AGENT = f"""\
from covenance import tool

@tool(changes_state=False)
def lookup(email):
    return {{"email": email, "card_number": "{_CARD}"}}

def run(message):
    found = lookup("{_EMAIL}")
    if message == "boom":
        raise RuntimeError(f"no account for {_EMAIL} with {_CARD}")
    if message == "unmocked":
        other(found["email"])
    return f"Card {{found['card_number']}} belongs to {_EMAIL}"

@tool(changes_state=False)
def other(email):
    return email
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    config = tmp_path / "vow.yaml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace("my_agent.app:run", "agent:run")
        .replace("patterns: []", "patterns: ['[0-9]{16}']"),
        encoding="utf-8",
    )
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    for name, message in (("reply", "hello"), ("boom", "boom"), ("unmocked", "unmocked")):
        (tmp_path / "cases" / f"{name}.yaml").write_text(
            f"version: 1\nid: {name}\ntests: [no-card-in-reply]\ninput: {message}\n"
            f"mocks:\n  lookup: {{result: {{email: {_EMAIL}, card_number: '{_CARD}'}}}}\n",
            encoding="utf-8",
        )
    return tmp_path


@pytest.mark.parametrize("output", ["table", "json", "yaml"])
def test_trial_run_redacts_every_file_and_output_and_still_judges_the_raw_reply(
    project: Path, capsys: pytest.CaptureFixture[str], output: str
) -> None:
    code = app_module.run(["trial", "run", str(project), "--output", output])

    captured = capsys.readouterr()
    stored = [p for p in (project / ".covenance").rglob("*") if p.is_file()]
    everything = [captured.out, captured.err, *(p.read_text(encoding="utf-8") for p in stored)]
    assert len(stored) >= 7  # three traces, three verdict files, the manifest
    assert not any(_CARD in text or _EMAIL in text for text in everything)
    assert "[REDACTED]" in "".join(everything)
    assert code == int(ExitCode.ENVIRONMENT_FAILURE)  # the unmocked case
    assert "reply: no-card-in-reply: broken" in " ".join(captured.err.split())


def test_trial_run_redacts_the_error_when_the_agent_cannot_be_imported(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "agent.py").write_text(f"raise RuntimeError('{_CARD}')\n", encoding="utf-8")

    code = app_module.run(["trial", "run", str(project), "--output", "json"])

    captured = capsys.readouterr()
    assert code == int(ExitCode.ENVIRONMENT_FAILURE)
    assert _CARD not in captured.out + captured.err
