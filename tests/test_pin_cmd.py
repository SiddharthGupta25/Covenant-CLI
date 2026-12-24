"""`vow pin save`, end to end after a real `vow trial run` (VL-51, VL-60, VL-61)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode
from covenance.services.pin_store import load_pin, pins_dir

_CHARTER = """\
version: 1
agent: helper
promises:
  - id: says-ok
    kind: must
    text: Replies ok.
    check: {type: contains, value: ok}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _project(root: Path, said: str = "ok") -> Path:
    _write(
        root / "vow.yaml",
        "version: 1\nagent: {adapter: python, target: app:run}\n"
        "versions: {agent: v1}\nprivacy: {redact: {patterns: ['tok-[0-9]+']}}\n",
    )
    _write(root / "charter.yaml", _CHARTER)
    _write(root / "app.py", "def run(message):\n    return message\n")
    _write(
        root / "cases" / "one.yaml",
        f"version: 1\nid: one\ntests: [says-ok]\ninput: '{said}'\nmocks: {{}}\n",
    )
    return root


@pytest.fixture(autouse=True)
def _plain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")


def test_pin_save_after_a_trial_run_stores_a_pin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path)
    assert run(["trial", "run", str(root)]) == ExitCode.OK
    capsys.readouterr()

    code = run(["pin", "save", "first-good", str(root), "--note", "by hand", "-o", "json"])

    out, err = capsys.readouterr()
    data = json.loads(out)
    assert code == ExitCode.OK
    assert data == load_pin(root, "first-good").model_dump(mode="json")
    assert data["note"] == "by hand"
    assert "warning" not in err
    assert "not in Git" in err


def test_pin_save_table_output_summarises_the_pin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path)
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert run(["pin", "save", "first-good", str(root), "--quiet"]) == ExitCode.OK

    out, err = capsys.readouterr()
    assert "first-good" in out
    assert "1 kept, 0 broken, 0 undecided" in out
    assert err == ""


def test_pin_save_broken_run_warns_even_when_quiet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, said="no")
    assert run(["trial", "run", str(root)]) == ExitCode.PROMISE_BROKEN
    capsys.readouterr()

    code = run(["pin", "save", "as-is", str(root), "--quiet"])

    assert code == ExitCode.OK
    assert "1 broken verdict" in capsys.readouterr().err


def test_pin_save_note_is_redacted_before_it_is_stored(tmp_path: Path) -> None:
    root = _project(tmp_path)
    run(["trial", "run", str(root)])

    run(["pin", "save", "first-good", str(root), "--note", "key tok-12345"])

    note = load_pin(root, "first-good").note
    assert "tok-12345" not in note
    assert note.startswith("key ")


def test_pin_save_chooses_a_run_by_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path)
    run(["trial", "run", str(root), "-o", "json"])
    first = json.loads(capsys.readouterr().out)["run_id"]
    run(["trial", "run", str(root)])

    run(["pin", "save", "older", str(root), "--run", first])

    assert load_pin(root, "older").run_id == first


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["first-good"], "No stored runs"),
        (["Bad Name"], "Pin name"),
    ],
)
def test_pin_save_refusal_exits_3_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str], message: str
) -> None:
    root = _project(tmp_path)

    code = run(["pin", "save", *args, str(root)])

    out, err = capsys.readouterr()
    assert code == ExitCode.USAGE_ERROR
    assert message in " ".join(err.split())
    assert out == ""
    assert not pins_dir(root).exists()


def test_pin_save_missing_directory_exits_3(tmp_path: Path) -> None:
    assert run(["pin", "save", "x", str(tmp_path / "absent")]) == ExitCode.USAGE_ERROR
