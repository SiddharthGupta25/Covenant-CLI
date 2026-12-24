"""The terminal report and JSON/YAML output of `vow trial run` (#30)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from covenance.cli import app as app_module
from covenance.services.init_writer import init_project

_AGENT = "def run(message):\n    return f'please: {message}'\n"
_CHARTER = """\
version: 1
agent: a
promises:
  - id: no-card
    kind: must_never
    text: No card number.
    check: {type: not_matches, target: reply, pattern: '[0-9]{13,19}'}
  - id: used-tool
    kind: must
    text: Look it up.
    check: {type: tool_called, tool: lookup}
  - id: polite
    kind: should
    text: Say please.
    check: {type: contains, value: please}
"""
_ANSI = re.compile("\x1b\\[")
_BANNED = ("complian", "certif", "legal", "regulat")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    vow = tmp_path / "vow.yaml"
    vow.write_text(vow.read_text("utf-8").replace("my_agent.app:run", "agent:run"), "utf-8")
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")
    (tmp_path / "charter.yaml").write_text(_CHARTER, encoding="utf-8")
    (tmp_path / "gate.yaml").write_text(
        "version: 1\nparameters:\n  never_broken: {max: 0}\n", encoding="utf-8"
    )
    for sample in (tmp_path / "cases").glob("*.yaml"):
        sample.unlink()
    for name, message in (("a-leak", "'4111111111111111'"), ("b-fine", "hello")):
        (tmp_path / "cases" / f"{name}.yaml").write_text(
            f"version: 1\nid: {name}\ntests: [no-card, used-tool, polite]\n"
            f"input: {message}\nmocks: {{}}\n",
            encoding="utf-8",
        )
    return tmp_path


def test_table_report_lists_broken_then_undecided_then_totals(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = app_module.run(["trial", "run", str(project), "--no-color"])

    out = capsys.readouterr().out
    assert code == 1
    positions = [out.index(title) for title in ("Broken (", "Undecided (", "Promises", "Totals")]
    assert positions == sorted(positions)
    assert "a-leak: no-card" in out
    assert "b-fine: used-tool" in out
    assert "runs  " in out and "verdicts  " in out and "cost  " in out
    flat = " ".join(out.split())
    assert "2 of 2 finished: 2 completed, 0 agent error(s), 0 infrastructure failure(s)" in flat
    assert out.index("a-leak: no-card") < out.index("b-fine: used-tool")


def test_table_report_has_no_compliance_wording(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app_module.run(["trial", "run", str(project), "--no-color"])

    captured = capsys.readouterr()
    text = (captured.out + captured.err).lower()
    assert not [word for word in _BANNED if word in text]


@pytest.mark.parametrize("use_flag", [True, False])
def test_no_color_report_has_no_ansi_codes(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    fake_terminal: None,
    use_flag: bool,
) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")
    args = ["trial", "run", str(project)]
    if use_flag:
        args.append("--no-color")
    else:
        monkeypatch.setenv("NO_COLOR", "1")

    app_module.run(args)

    captured = capsys.readouterr()
    assert "Broken (" in captured.out
    assert not _ANSI.search(captured.out)
    assert not _ANSI.search(captured.err)


def test_colour_report_on_a_terminal_does_use_ansi_codes(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    fake_terminal: None,
) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")

    app_module.run(["trial", "run", str(project)])

    assert _ANSI.search(capsys.readouterr().out)


def test_json_output_has_a_stable_shape(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = app_module.run(["trial", "run", str(project), "--output", "json"])

    data = json.loads(capsys.readouterr().out)
    assert code == 1
    assert list(data) == [
        "run_id",
        "directory",
        "exit_code",
        "aborted",
        "incomplete",
        "runs_planned",
        "runs_done",
        "gate",
        "cases",
        "promises",
        "broken",
        "undecided",
        "totals",
    ]
    assert [e["promise"] for e in data["broken"]] == ["no-card"]
    assert data["broken"][0]["case"] == "a-leak"
    assert [e["promise"] for e in data["undecided"]][0] == "used-tool"
    assert data["totals"]["verdicts"] == {"kept": 3, "broken": 1, "undecided": 2}
    assert data["totals"]["infrastructure_failures"] == 0
    assert data["gate"]["rules"][0]["status"] == "broken"


def test_yaml_output_matches_json_data(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app_module.run(["trial", "run", str(project), "--output", "json"])
    as_json = json.loads(capsys.readouterr().out)
    for run_dir in (project / ".covenance" / "runs").iterdir():
        for file in run_dir.iterdir():
            file.unlink()
        run_dir.rmdir()

    app_module.run(["trial", "run", str(project), "--output", "yaml"])

    as_yaml = YAML(typ="safe").load(capsys.readouterr().out)
    assert as_yaml.keys() == as_json.keys()
    for data in (as_yaml, as_json):
        del data["totals"]["cost"]["seconds"]  # wall-clock time differs between the two runs
    assert as_yaml["totals"] == as_json["totals"]
    assert as_yaml["broken"] == as_json["broken"]
