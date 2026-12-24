"""`vow trial diff`, end to end after real runs and a real pin (VL-70)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from covenance.cli.app import run
from covenance.core.exit_codes import ExitCode

# On CI, usage errors are styled even with NO_COLOR, which splits words such as `--against`.
_STYLE_CODES = re.compile("\x1b\\[[0-9;]*m")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _charter(kind: str = "must") -> str:
    return (
        "version: 1\nagent: helper\npromises:\n"
        f"  - id: says-ok\n    kind: {kind}\n    text: Replies ok.\n"
        "    check: {type: contains, value: ok}\n"
    )


def _case(root: Path, case: str, said: str) -> None:
    _write(
        root / "cases" / f"{case}.yaml",
        f"version: 1\nid: {case}\ntests: [says-ok]\ninput: '{said}'\nmocks: {{}}\n",
    )


def _agent(root: Path, body: str) -> None:
    _write(root / "app.py", f"def run(message):\n    {body}\n")


def _pinned(root: Path, kind: str = "must", **cases: str) -> Path:
    """A project with the given cases, run once and pinned as `base`."""
    _write(
        root / "vow.yaml",
        "version: 1\nagent: {adapter: python, target: app:run}\nversions: {agent: v1}\n",
    )
    _write(root / "charter.yaml", _charter(kind))
    _agent(root, "return message")
    for case, said in (cases or {"one": "ok"}).items():
        _case(root, case, said)
    run(["trial", "run", str(root)])
    assert run(["pin", "save", "base", str(root)]) == ExitCode.OK
    return root


def _diff(root: Path, *extra: str) -> int:
    return run(["trial", "diff", str(root), "--against", "base", *extra])


@pytest.fixture(autouse=True)
def _plain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "200")


@pytest.mark.parametrize(
    ("said", "now", "kind", "code", "label"),
    [
        ("ok", "ok", "must", ExitCode.OK, "unchanged"),
        ("ok", "no", "must", ExitCode.PROMISE_BROKEN, "broken"),
        ("ok", "no", "should", ExitCode.OK, "broken"),
        ("no", "no", "must", ExitCode.OK, "still broken"),
        ("no", "ok", "must", ExitCode.OK, "fixed"),
    ],
)
def test_trial_diff_exit_code_and_label(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    said: str,
    now: str,
    kind: str,
    code: ExitCode,
    label: str,
) -> None:
    root = _pinned(tmp_path, kind, one=said)
    _case(root, "one", now)
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert _diff(root, "-o", "json") == code

    data = json.loads(capsys.readouterr().out)
    [case] = data["cases"]
    assert (case["case"], case["label"]) == ("one", label)
    assert data["exit_code"] == code


@pytest.mark.parametrize(("kind", "code"), [("must", 2), ("should", 0)])
def test_trial_diff_kept_to_undecided_exits_2_for_a_required_promise(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str, code: int
) -> None:
    root = _pinned(tmp_path, kind)
    _agent(root, "raise RuntimeError('down')")
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert _diff(root, "-o", "json") == code

    [case] = json.loads(capsys.readouterr().out)["cases"]
    assert case["label"] == "broken (undecided)"


def test_trial_diff_new_broken_case_exits_1_and_is_listed_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pinned(tmp_path, alpha="ok")
    _case(root, "zulu", "no")
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert _diff(root, "-o", "json") == ExitCode.PROMISE_BROKEN

    cases = json.loads(capsys.readouterr().out)["cases"]
    assert [(c["case"], c["label"]) for c in cases] == [("zulu", "new"), ("alpha", "unchanged")]


def test_trial_diff_json_reports_the_pin_run_and_project_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pinned(tmp_path)
    _write(
        root / "vow.yaml",
        "version: 1\nagent: {adapter: python, target: app:run}\nversions: {agent: v2}\n",
    )
    capsys.readouterr()
    run(["trial", "run", str(root), "-o", "json"])
    run_id = json.loads(capsys.readouterr().out)["run_id"]

    assert _diff(root, "-o", "json", "--run", run_id) == ExitCode.OK

    data = json.loads(capsys.readouterr().out)
    assert (data["pin"], data["run"]) == ("base", run_id)
    assert data["pin_run"] != run_id
    assert data["changes"] == {
        "charter": False,
        "tools": False,
        "cases": [],
        "versions": [{"name": "agent", "before": "v1", "after": "v2"}],
    }
    assert data["cases"][0]["changes"] == [
        {
            "case_run": "one",
            "promise": "says-ok",
            "kind": "must",
            "before": "kept",
            "after": "kept",
            "label": "unchanged",
        }
    ]


def test_trial_diff_table_shows_the_transition_and_what_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pinned(tmp_path)
    _case(root, "one", "no")
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert _diff(root) == ExitCode.PROMISE_BROKEN

    out, err = capsys.readouterr()
    assert "says-ok: kept -> broken" in out
    assert "cases edited: one" in out
    assert "newly broken" in " ".join(err.split())


def test_trial_diff_warns_about_cases_left_out_of_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pinned(tmp_path, one="ok", two="ok")
    run(["trial", "run", str(root), "--case", "one"])
    capsys.readouterr()

    assert _diff(root, "--quiet") == ExitCode.OK

    out, err = capsys.readouterr()
    assert "not compared" in out
    assert "1 case(s) not compared" in err


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--against", "nope"], "No pin named"),
        (["--against", "base", "--run", "20200101T000000Z"], "Unknown run id"),
        ([], "--against"),
    ],
)
def test_trial_diff_refusal_exits_3_with_nothing_on_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str], message: str
) -> None:
    root = _pinned(tmp_path)
    capsys.readouterr()

    assert run(["trial", "diff", str(root), *args]) == ExitCode.USAGE_ERROR

    out, err = capsys.readouterr()
    assert message in _STYLE_CODES.sub("", err)
    assert out == ""


def test_trial_diff_missing_directory_exits_3(tmp_path: Path) -> None:
    assert _diff(tmp_path / "absent") == ExitCode.USAGE_ERROR


@pytest.mark.parametrize(
    ("now", "agent", "line"),
    [
        ("ok", "return message", "Exit 0: nothing required got worse"),
        ("no", "return message", "Exit 1: a required promise is newly broken"),
        ("ok", "raise RuntimeError('down')", "Exit 2: a required promise went from kept to"),
    ],
)
def test_trial_diff_table_ends_with_the_meaning_of_the_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], now: str, agent: str, line: str
) -> None:
    root = _pinned(tmp_path)
    _case(root, "one", now)
    _agent(root, agent)
    run(["trial", "run", str(root)])
    capsys.readouterr()

    _diff(root, "--quiet")

    assert line in capsys.readouterr().out


def test_trial_diff_changed_csv_row_is_a_changed_case(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "data" / "d.csv", "said\nok one\nok two\n")
    _write(
        tmp_path / "cases" / "rows.yaml",
        "version: 1\nid: rows\ntests: [says-ok]\nfor_each: data/d.csv\ninput: '{said}'\n"
        "mocks: {}\n",
    )
    root = _pinned(tmp_path)
    _write(tmp_path / "data" / "d.csv", "said\nok one\nok three\n")
    run(["trial", "run", str(root)])
    capsys.readouterr()

    assert _diff(root) == ExitCode.OK

    assert "cases edited: rows" in capsys.readouterr().out
