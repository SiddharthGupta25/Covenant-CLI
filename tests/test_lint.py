"""Tests for `vow draft lint` and the lint service (VL-07, VL-22)."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from typing import Any, NoReturn

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.core.located_error import ConfigError
from covenance.services.doctor import Status
from covenance.services.doctor_checks import check_schemas_valid
from covenance.services.init_writer import init_project
from covenance.services.lint import lint_project
from covenance.services.trial_expand import expand_case
from covenance.services.trial_select import load_cases


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A fresh `vow init` project."""
    init_project(tmp_path)
    return tmp_path


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _case(tests: str = "[no-card-in-reply]", extra: str = "") -> str:
    return f"version: 1\nid: extra\ntests: {tests}\ninput: hello\n{extra}"


def _lint(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, str, str]:
    code = app_module.run(["draft", "lint", str(root), *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- service: clean and cross-file checks ------------------------------------------


def test_lint_project_fresh_init_project_is_clean(project: Path) -> None:
    report = lint_project(project)

    assert report.clean
    assert report.to_records() == []


def test_lint_project_unknown_promise_is_located_on_the_listed_id(project: Path) -> None:
    _write(project, "cases/extra.yaml", _case("[no-card-in-reply, ghost-promise]"))

    (finding,) = lint_project(project).findings

    assert finding.file == "cases/extra.yaml"
    assert finding.field == "tests[1]"
    assert finding.line == 3
    assert "ghost-promise" in finding.message
    assert finding.fix


def test_lint_project_unknown_promise_suggests_the_close_match(project: Path) -> None:
    _write(project, "cases/extra.yaml", _case("[no-card-in-repl]"))

    (finding,) = lint_project(project).findings

    assert "no-card-in-reply" in finding.fix


def test_lint_project_unknown_tool_is_located_on_the_mock(project: Path) -> None:
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  search_flights: {result: []}\n"))

    (finding,) = lint_project(project).findings

    assert finding.file == "cases/extra.yaml"
    assert finding.field == "mocks.search_flights"
    assert finding.line == 6
    assert "vow.yaml" in finding.fix


def test_lint_project_declared_tool_mock_is_clean(project: Path) -> None:
    (project / "vow.yaml").write_text(
        (project / "vow.yaml")
        .read_text(encoding="utf-8")
        .replace("tools: {}", "tools:\n  search_flights: {changes_state: false}"),
        encoding="utf-8",
    )
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  search_flights: {result: []}\n"))

    assert lint_project(project).clean


def test_lint_project_missing_for_each_file_is_reported(project: Path) -> None:
    _write(project, "cases/extra.yaml", _case(extra="for_each: data/cities.yaml\n"))

    (finding,) = lint_project(project).findings

    assert finding.field == "for_each"
    assert "data/cities.yaml" in finding.message
    assert finding.line == 5


def test_lint_project_existing_for_each_file_is_clean(project: Path) -> None:
    _write(project, "data/cities.yaml", "version: 1\nrows:\n  - city: Paris\n")
    _write(project, "cases/extra.yaml", _case(extra="for_each: data/cities.yaml\n"))

    assert lint_project(project).clean


def test_lint_project_for_each_outside_project_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    init_project(root)
    (tmp_path / "secret.yaml").write_text("- x: 1\n", encoding="utf-8")
    _write(root, "cases/extra.yaml", _case(extra="for_each: ../secret.yaml\n"))

    (finding,) = lint_project(root).findings

    assert "outside the project" in finding.message


# --- service: datasets -------------------------------------------------------------


def _dataset_case(case_id: str = "extra", template: str = "hello") -> str:
    return (
        f"version: 1\nid: {case_id}\ntests: [no-card-in-reply]\n"
        f"for_each: data/d.yaml\ninput: '{template}'\n"
    )


@pytest.mark.parametrize(
    ("dataset", "field", "message"),
    [
        ("version: 1\nrows: [\n", None, ""),
        ("rows:\n  - a: 1\n", None, "version"),
        ("version: 2\nrows:\n  - a: 1\n", "version", "unsupported"),
        ("version: 1\n", None, ""),
        ("version: 1\nrows: []\n", "rows", ""),
        ("version: 1\nrows:\n  - a: 1\nrow: 1\n", "row", ""),
        ("version: 1\nrows:\n  - a: [1]\n", None, ""),
    ],
    ids=["bad-yaml", "no-version", "new-version", "no-rows", "empty-rows", "extra-key", "nested"],
)
def test_lint_project_broken_dataset_is_located_on_the_dataset(
    project: Path, dataset: str, field: str | None, message: str
) -> None:
    _write(project, "data/d.yaml", dataset)
    _write(project, "cases/extra.yaml", _dataset_case())

    findings = lint_project(project).findings

    assert findings
    assert {f.file for f in findings} == {"data/d.yaml"}
    assert all(f.fix and f.message for f in findings)
    assert any(message in f.message for f in findings)
    if field is not None:
        assert field in {f.field for f in findings}


@pytest.mark.parametrize("value", ["[1]", "{b: 1}", ""], ids=["list", "mapping", "null"])
def test_lint_project_non_scalar_dataset_value_is_one_error(project: Path, value: str) -> None:
    _write(project, "data/d.yaml", f"version: 1\nrows:\n  - a: {value}\n")
    _write(project, "cases/extra.yaml", _dataset_case())

    (finding,) = lint_project(project).findings

    assert (finding.file, finding.line, finding.field) == ("data/d.yaml", 3, "rows[0].a")
    assert "text, a number or true/false" in finding.message


def test_lint_project_shared_broken_dataset_is_reported_once(project: Path) -> None:
    _write(project, "data/d.yaml", "version: 1\nrows: []\n")
    _write(project, "cases/a.yaml", _dataset_case("a"))
    _write(project, "cases/b.yaml", _dataset_case("b").replace("data/d", "./data/d"))

    (finding,) = lint_project(project).findings

    assert finding.file == "data/d.yaml"


def test_lint_project_missing_placeholder_names_row_and_placeholder(project: Path) -> None:
    _write(project, "data/d.yaml", "version: 1\nrows:\n  - city: Pune\n  - town: Delhi\n")
    _write(project, "cases/extra.yaml", _dataset_case(template="Fly to {city}"))

    (finding,) = lint_project(project).findings

    assert (finding.file, finding.field, finding.line) == ("cases/extra.yaml", "input", 5)
    assert finding.message == "row 2 of `data/d.yaml` has no value for `city`"


def test_lint_project_shared_dataset_is_checked_against_each_case(project: Path) -> None:
    _write(project, "data/d.yaml", "version: 1\nrows:\n  - city: Pune\n")
    _write(project, "cases/a.yaml", _dataset_case("a", "{city}"))
    _write(project, "cases/b.yaml", _dataset_case("b", "{town}"))

    (finding,) = lint_project(project).findings

    assert finding.file == "cases/b.yaml"


# --- service: schema problems and required files -----------------------------------


def test_lint_project_schema_error_is_located_with_file_line_field_and_fix(project: Path) -> None:
    _write(
        project,
        "charter.yaml",
        "version: 1\nagent: a\npromises:\n  - id: p\n    kind: sometimes\n    text: t\n"
        "    check: {type: x}\n",
    )

    (finding,) = lint_project(project).findings

    assert (finding.file, finding.line, finding.field) == ("charter.yaml", 5, "promises[0].kind")
    assert finding.fix


def test_lint_project_invalid_charter_skips_promise_cross_check(project: Path) -> None:
    _write(project, "charter.yaml", "version: 1\nagent: a\npromises: []\n")
    _write(project, "cases/extra.yaml", _case("[ghost-promise]"))

    files = {f.file for f in lint_project(project).findings}

    assert files == {"charter.yaml"}


def test_lint_project_reports_every_bad_file_in_one_run(project: Path) -> None:
    _write(project, "gate.yaml", "version: 1\nparameters:\n  never_brokn: {max: 0}\n")
    _write(project, "cases/extra.yaml", _case("[ghost]"))

    files = [f.file for f in lint_project(project).findings]

    assert files == ["gate.yaml", "cases/extra.yaml"]


@pytest.mark.parametrize("name", ["vow.yaml", "charter.yaml"])
def test_lint_project_missing_core_file_is_an_error_by_default(project: Path, name: str) -> None:
    (project / name).unlink()

    findings = lint_project(project).findings

    assert any(f.file == name and "not found" in f.message for f in findings)


def test_lint_project_missing_core_files_can_be_left_to_the_caller(tmp_path: Path) -> None:
    assert lint_project(tmp_path, require_core_files=False).clean


def test_lint_project_gate_and_cases_are_optional(project: Path) -> None:
    (project / "gate.yaml").unlink()
    (project / "cases" / "example.yaml").unlink()

    assert lint_project(project).clean


def test_lint_project_makes_no_network_calls_and_runs_no_project_code(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = project / "ran.txt"
    _write(project, "my_agent/__init__.py", "")
    _write(
        project,
        "my_agent/app.py",
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
        "def run(message):\n    return message\n",
    )

    def forbidden(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("lint attempted network access")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    before = set(sys.modules)

    report = lint_project(project)

    assert report.clean
    assert not marker.exists()
    assert not {m for m in set(sys.modules) - before if m.startswith("my_agent")}


def test_lint_project_custom_yaml_tag_is_rejected_not_executed(project: Path) -> None:
    _write(project, "cases/evil.yaml", "version: 1\nx: !!python/object/apply:os.getcwd []\n")

    (finding,) = lint_project(project).findings

    assert finding.file == "cases/evil.yaml"
    assert "tag" in finding.message


# --- command ------------------------------------------------------------------------


def test_lint_cmd_clean_project_exits_zero_with_empty_json_list(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _lint(capsys, project, "--output", "json")

    assert code == ExitCode.OK
    assert json.loads(out) == []


def test_lint_cmd_errors_exit_three_with_stable_json_records(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(project, "cases/extra.yaml", _case("[ghost-promise]", "for_each: nope.yaml\n"))

    code, out, err = _lint(capsys, project, "--output", "json")

    records: list[dict[str, Any]] = json.loads(out)
    assert code == ExitCode.USAGE_ERROR
    assert len(records) == 2
    assert all(list(r) == ["file", "line", "field", "message", "fix"] for r in records)
    assert isinstance(records[0]["line"], int)
    assert "2 lint errors" in err


def test_lint_cmd_json_output_is_deterministic(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(project, "cases/extra.yaml", _case("[ghost-promise]"))

    _, first, _ = _lint(capsys, project, "-o", "json")
    _, second, _ = _lint(capsys, project, "-o", "json")

    assert first == second


def test_lint_cmd_yaml_output_is_a_list(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(project, "cases/extra.yaml", _case("[ghost-promise]"))

    _, out, _ = _lint(capsys, project, "-o", "yaml")

    assert out.startswith("- file: cases/extra.yaml")


def test_lint_cmd_table_shows_location_field_message_and_fix(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(project, "cases/extra.yaml", _case("[ghost-promise]"))

    code, out, _ = _lint(capsys, project, "--no-color")

    assert code == ExitCode.USAGE_ERROR
    assert "cases/extra.yaml:3 [tests[0]]" in out
    assert "fix:" in out


def test_lint_cmd_clean_table_keeps_stdout_empty(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _lint(capsys, project, "--no-color")

    assert code == ExitCode.OK
    assert out == ""
    assert "no problems found" in err


def test_lint_cmd_path_not_a_directory_exits_three(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _lint(capsys, tmp_path / "nope")

    assert code == ExitCode.USAGE_ERROR
    assert out == ""
    assert "directory" in err


def test_lint_cmd_defaults_to_the_current_directory(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)

    code = app_module.run(["draft", "lint", "--output", "json"])

    assert code == ExitCode.OK
    assert json.loads(capsys.readouterr().out) == []


# --- doctor reuses the service ------------------------------------------------------


def test_doctor_schema_failure_reports_file_line_and_fix(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(project, "gate.yaml", "version: 1\nparameters:\n  never_brokn: {max: 0}\n")

    code = app_module.run(["doctor", str(project), "--output", "json"])

    records = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    schema = records["schemas_valid"]
    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert schema["status"] == "fail"
    assert "gate.yaml:3" in schema["detail"]
    assert "never_broken" in schema["fix"]


def test_check_schemas_valid_catches_what_version_only_check_missed(project: Path) -> None:
    _write(project, "charter.yaml", "version: 1\nagent: a\npromises: []\n")

    result = check_schemas_valid(project)

    assert result.status is Status.FAIL
    assert "charter.yaml" in result.detail


def test_check_schemas_valid_broken_dataset_fails(project: Path) -> None:
    _write(project, "data/d.yaml", "version: 1\nrow:\n  - a: 1\n")
    _write(project, "cases/extra.yaml", _dataset_case())

    result = check_schemas_valid(project)

    assert result.status is Status.FAIL
    assert "data/d.yaml" in result.detail


# --- live tools --------------------------------------------------------------------


def _declare_tools(root: Path, tools: str) -> None:
    text = (root / "vow.yaml").read_text(encoding="utf-8")
    (root / "vow.yaml").write_text(text.replace("tools: {}", f"tools:\n{tools}"), encoding="utf-8")


_TOOLS = "  search_flights: {changes_state: false}\n  book_flight: {changes_state: true}"


def test_lint_project_live_tool_declared_read_only_is_clean(project: Path) -> None:
    _declare_tools(project, _TOOLS)
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  search_flights: live\n"))

    report = lint_project(project)

    assert report.clean
    assert report.warnings == ()


def test_lint_project_live_tool_not_declared_is_an_error_with_file_and_line(project: Path) -> None:
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  search_flights: live\n"))

    (finding,) = lint_project(project).findings

    assert (finding.file, finding.field, finding.line) == (
        "cases/extra.yaml",
        "mocks.search_flights",
        6,
    )
    assert "vow.yaml" in finding.fix


def test_lint_project_live_state_changing_tool_is_a_warning_not_an_error(project: Path) -> None:
    _declare_tools(project, _TOOLS)
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  book_flight: live\n"))

    report = lint_project(project)

    assert report.clean
    (warning,) = report.warnings
    assert (warning.file, warning.field, warning.line) == (
        "cases/extra.yaml",
        "mocks.book_flight",
        6,
    )
    assert "real state" in warning.message


def test_lint_project_mocked_state_changing_tool_has_no_warning(project: Path) -> None:
    _declare_tools(project, _TOOLS)
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  book_flight: {result: ok}\n"))

    assert lint_project(project).warnings == ()


def test_draft_lint_live_state_changing_tool_warns_on_stderr_and_exits_0(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _declare_tools(project, _TOOLS)
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  book_flight: live\n"))

    code, out, err = _lint(capsys, project, "--output", "json")

    assert code == 0
    assert json.loads(out) == []
    assert "warning" in err
    assert "cases/extra.yaml:6" in err


def test_draft_lint_warning_is_still_shown_with_quiet(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _declare_tools(project, _TOOLS)
    _write(project, "cases/extra.yaml", _case(extra="mocks:\n  book_flight: live\n"))

    code, _out, err = _lint(capsys, project, "--quiet")

    assert code == 0
    assert "book_flight" in err


# --- charter checks ------------------------------------------------------------------


def _charter(check: str) -> str:
    return (
        "version: 1\nagent: a\npromises:\n"
        "  - id: no-card-in-reply\n    kind: must\n    text: t\n"
        f"    check:\n{check}"
    )


_SCHEMA_FILE_CHECK = "      type: json_schema\n      schema_file: schema.json\n"


def _messages(root: Path) -> list[str]:
    return [f.message for f in lint_project(root).findings]


def test_lint_project_unknown_check_type_is_flagged_with_suggestion(project: Path) -> None:
    _write(project, "charter.yaml", _charter("      type: max_stpes\n      value: 3\n"))

    report = lint_project(project)

    assert [f.field for f in report.findings] == ["promises[0].check.type"]
    assert "unknown check type `max_stpes`" in report.findings[0].message
    assert "max_steps" in report.findings[0].fix


def test_lint_project_bad_check_parameter_is_flagged_with_position(project: Path) -> None:
    _write(project, "charter.yaml", _charter("      type: max_steps\n      value: lots\n"))

    report = lint_project(project)

    assert [f.field for f in report.findings] == ["promises[0].check.value"]
    assert report.findings[0].line == 9


def test_lint_project_missing_check_parameter_is_flagged(project: Path) -> None:
    _write(project, "charter.yaml", _charter("      type: max_steps\n"))

    assert any("invalid parameter" in m for m in _messages(project))


def test_lint_project_valid_check_is_clean(project: Path) -> None:
    _write(project, "charter.yaml", _charter("      type: max_steps\n      value: 3\n"))

    assert lint_project(project).clean


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "not found"),
        ("{nope", "not valid JSON"),
        ("[1]", "must hold a JSON object"),
        ('{"type": 5}', "not a valid JSON Schema"),
    ],
)
def test_lint_project_bad_schema_file_is_flagged(
    project: Path, content: str | None, expected: str
) -> None:
    if content is not None:
        _write(project, "schema.json", content)
    _write(
        project,
        "charter.yaml",
        _charter("      type: json_schema\n      schema_file: schema.json\n"),
    )

    report = lint_project(project)

    assert [f.field for f in report.findings] == ["promises[0].check.schema_file"]
    assert expected in report.findings[0].message


def test_lint_project_schema_file_outside_project_is_flagged(project: Path) -> None:
    _write(
        project, "charter.yaml", _charter("      type: json_schema\n      schema_file: ../x.json\n")
    )

    assert any("outside the project" in m for m in _messages(project))


def test_lint_project_good_schema_file_is_clean(project: Path) -> None:
    _write(project, "schema.json", '{"type": "object"}')
    _write(
        project,
        "charter.yaml",
        _charter("      type: json_schema\n      schema_file: schema.json\n"),
    )

    assert lint_project(project).clean


def test_lint_project_json_schema_with_both_sources_is_flagged(project: Path) -> None:
    _write(project, "schema.json", '{"type": "object"}')
    _write(
        project,
        "charter.yaml",
        _charter(
            "      type: json_schema\n      schema_file: schema.json\n"
            "      schema: {type: object}\n"
        ),
    )

    assert any("exactly one" in m for m in _messages(project))


def _gate(project: Path, *rules: str) -> None:
    _write(
        project,
        "gate.yaml",
        "version: 1\nparameters:\n" + "".join(f"  {rule}\n" for rule in rules),
    )


def test_lint_project_starter_gate_has_no_warnings(project: Path) -> None:
    assert lint_project(project).warnings == ()


@pytest.mark.parametrize(
    ("rule", "needed"),
    [
        ("must_kept_rate: {min: 1.0}", "must"),
        ("should_kept_rate: {min: 0.9, on_fail: warn}", "should"),
    ],
)
def test_lint_project_gate_rule_without_its_promise_kind_is_a_located_warning(
    project: Path, rule: str, needed: str
) -> None:
    _gate(project, "never_broken: {max: 0}", rule)

    report = lint_project(project)

    assert report.clean
    (warning,) = report.warnings
    assert (warning.file, warning.field, warning.line) == (
        "gate.yaml",
        f"parameters.{rule.split(':')[0]}",
        4,
    )
    assert f"no `{needed}` promise" in warning.message
    assert "exit 2" in warning.fix


def test_lint_project_gate_never_broken_without_must_never_warns(project: Path) -> None:
    charter = (project / "charter.yaml").read_text(encoding="utf-8")
    _write(project, "charter.yaml", charter.replace("kind: must_never", "kind: must"))
    _gate(project, "never_broken: {max: 0}")

    (warning,) = lint_project(project).warnings

    assert "no `must_never` promise" in warning.message


def test_lint_project_gate_rule_not_measured_yet_warns(project: Path) -> None:
    _gate(project, "never_broken: {max: 0}", "argument_accuracy: {min: 0.95}")

    (warning,) = lint_project(project).warnings

    assert "`argument_accuracy` is always undecided: it cannot be measured yet" in warning.message


def test_lint_project_gate_warning_is_skipped_when_the_charter_is_invalid(project: Path) -> None:
    _write(project, "charter.yaml", "version: 1\n")
    _gate(project, "must_kept_rate: {min: 1.0}")

    report = lint_project(project)

    assert report.findings  # the charter error is reported, not a second guess about the gate
    assert report.warnings == ()


def test_draft_lint_gate_warning_goes_to_stderr_and_exit_stays_zero(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _gate(project, "never_broken: {max: 0}", "must_kept_rate: {min: 1.0}")

    code = app_module.run(["draft", "lint", str(project)])

    captured = capsys.readouterr()
    assert code == 0
    assert "must_kept_rate" in captured.err
    assert "must_kept_rate" not in captured.out


@pytest.mark.parametrize("command", [["draft", "lint"], ["trial", "run"]])
def test_invalid_redaction_pattern_exits_usage_error_before_anything_runs(
    project: Path, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    config = (project / "vow.yaml").read_text(encoding="utf-8")
    _write(project, "vow.yaml", config.replace("patterns: []", "patterns: ['(unclosed']"))

    code = app_module.run([*command, str(project)])

    captured = capsys.readouterr()
    assert code == int(ExitCode.USAGE_ERROR)
    assert "regular expression" in " ".join((captured.out + captured.err).split())
    assert not (project / ".covenance" / "runs").exists()


@pytest.mark.parametrize(
    ("dataset", "file", "message"),
    [
        ("", "data/d.csv", "file is empty"),
        ("city\n", "data/d.csv", "no data rows"),
        ("city,city\nPune,Delhi\n", "data/d.csv", "duplicate column name"),
        ("city\nPune,Delhi\n", "data/d.csv", "2 values"),
        ("town\nPune\n", "cases/extra.yaml", "row 1 of `data/d.csv` has no value for `city`"),
    ],
)
def test_lint_project_csv_dataset_reports_what_trial_run_reports(
    project: Path, dataset: str, file: str, message: str
) -> None:
    _write(project, "data/d.csv", dataset)
    _write(project, "cases/extra.yaml", _dataset_case(template="{city}").replace(".yaml", ".csv"))
    case = next(c for c in load_cases(project) if c.model.id == "extra")

    (finding,) = lint_project(project).findings
    with pytest.raises(ConfigError) as caught:
        expand_case(case, project)

    assert finding.file == file
    assert message in finding.message
    assert caught.value.errors == (finding,)


def test_lint_project_valid_csv_dataset_is_clean(project: Path) -> None:
    _write(project, "data/d.csv", "city\nPune\n")
    _write(project, "cases/extra.yaml", _dataset_case(template="{city}").replace(".yaml", ".csv"))

    assert lint_project(project).clean
