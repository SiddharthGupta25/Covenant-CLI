"""Merged tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path, PurePosixPath
from typing import NoReturn

import pytest
from pydantic import BaseModel
from ruamel.yaml import YAML

from covenance.cli import app as app_module
from covenance.core.case_schema import Case
from covenance.core.charter_schema import Charter
from covenance.core.exit_codes import EnvironmentFailure, ExitCode
from covenance.core.gate_schema import Gate
from covenance.core.project_schema import Limits, ProjectConfig, RunConfig
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.init_plan import Action, EntryKind, plan_init
from covenance.services.init_templates import STATE_DIR, TEMPLATES
from covenance.services.init_writer import existing_paths, init_project

# --------------------
# test_init_plan
# --------------------

ROOT = PurePosixPath("/proj")
ALL_FILES = {
    "vow.yaml",
    "charter.yaml",
    "gate.yaml",
    "cases/example.yaml",
    ".gitignore",
}


def test_plan_init_empty_project_creates_every_entry() -> None:
    plan = plan_init(ROOT, existing=set())

    assert {e.path for e in plan.entries if e.kind is EntryKind.FILE} == {
        ROOT / name for name in ALL_FILES
    }
    assert all(e.action is Action.CREATE for e in plan.entries)
    assert any(e.kind is EntryKind.DIR and e.path == ROOT / STATE_DIR for e in plan.entries)


def test_plan_init_everything_exists_skips_every_entry() -> None:
    existing = {ROOT / name for name in ALL_FILES} | {ROOT / STATE_DIR}

    plan = plan_init(ROOT, existing=existing)

    assert all(e.action is Action.SKIP for e in plan.entries)


def test_plan_init_partial_project_creates_only_missing() -> None:
    existing = {ROOT / "vow.yaml", ROOT / ".gitignore"}

    plan = plan_init(ROOT, existing=existing)

    skipped = {e.path for e in plan.entries if e.action is Action.SKIP}
    assert skipped == existing
    assert ROOT / "charter.yaml" in {e.path for e in plan.entries if e.action is Action.CREATE}


def test_plan_init_files_carry_template_content_and_dirs_do_not() -> None:
    plan = plan_init(ROOT, existing=set())

    for entry in plan.entries:
        if entry.kind is EntryKind.FILE:
            assert entry.content == TEMPLATES[entry.path.relative_to(ROOT).as_posix()]
        else:
            assert entry.content is None


@pytest.mark.parametrize("name", sorted(n for n in ALL_FILES if n.endswith(".yaml")))
def test_template_yaml_parses_safely_and_declares_version(name: str) -> None:
    data = YAML(typ="safe").load(TEMPLATES[name])

    assert data["version"] == 1


def test_gitignore_template_excludes_whole_state_folder() -> None:
    assert f"{STATE_DIR}/" in TEMPLATES[".gitignore"].splitlines()


def test_charter_template_case_references_a_charter_promise() -> None:
    yaml = YAML(typ="safe")
    charter = yaml.load(TEMPLATES["charter.yaml"])
    case = yaml.load(TEMPLATES["cases/example.yaml"])

    promise_ids = {p["id"] for p in charter["promises"]}
    assert set(case["tests"]) <= promise_ids


# --------------------
# test_init_writer
# --------------------


def _actions(root: Path) -> dict[str, Action]:
    return {p.path.relative_to(root).as_posix(): p.action for p in init_project(root)}


def test_init_project_fresh_directory_creates_everything(tmp_path: Path) -> None:
    result = _actions(tmp_path)

    assert set(result.values()) == {Action.CREATE}
    for name, content in TEMPLATES.items():
        assert (tmp_path / name).read_text(encoding="utf-8") == content
    assert (tmp_path / STATE_DIR).is_dir()


def test_init_project_missing_root_is_created(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"

    init_project(target)

    assert (target / "vow.yaml").is_file()


def test_init_project_second_run_skips_all_and_changes_nothing(tmp_path: Path) -> None:
    init_project(tmp_path)
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    result = _actions(tmp_path)

    assert set(result.values()) == {Action.SKIP}
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before


def test_init_project_edited_file_keeps_edits(tmp_path: Path) -> None:
    init_project(tmp_path)
    (tmp_path / "charter.yaml").write_text("version: 1\nedited: true\n", encoding="utf-8")

    init_project(tmp_path)

    assert (tmp_path / "charter.yaml").read_text(encoding="utf-8") == "version: 1\nedited: true\n"


def test_init_project_partial_directory_creates_only_missing(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").write_text("mine", encoding="utf-8")

    result = _actions(tmp_path)

    assert result["vow.yaml"] is Action.SKIP
    assert result["gate.yaml"] is Action.CREATE
    assert (tmp_path / "vow.yaml").read_text(encoding="utf-8") == "mine"


def test_init_project_file_where_a_folder_is_needed_writes_nothing(tmp_path: Path) -> None:
    (tmp_path / "cases").write_text("mine", encoding="utf-8")

    with pytest.raises(EnvironmentFailure, match="cases is not a directory"):
        init_project(tmp_path)

    assert [path.name for path in tmp_path.iterdir()] == ["cases"]
    assert (tmp_path / "cases").read_text(encoding="utf-8") == "mine"


def test_existing_paths_dangling_symlink_counts_as_existing(tmp_path: Path) -> None:
    try:
        (tmp_path / "vow.yaml").symlink_to(tmp_path / "nowhere")
    except OSError as exc:  # Windows without Developer Mode or admin rights
        pytest.skip(f"cannot create symlinks here: {exc.strerror or exc}")

    assert tmp_path / "vow.yaml" in existing_paths(tmp_path)


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX directory permissions"
)
def test_init_project_read_only_directory_raises_environment_failure(tmp_path: Path) -> None:
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(EnvironmentFailure, match="cannot write"):
            init_project(tmp_path)
    finally:
        tmp_path.chmod(0o700)


def _deny_file_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every file open fail the way Windows reports an ACL-protected folder."""

    def denied(*_args: object, **_kwargs: object) -> NoReturn:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(Path, "open", denied)


# Windows has no `chmod` for directories, so the POSIX tests above cannot run there.
# On Linux the real-permission tests already cover this path, so these run on Windows only.
@pytest.mark.skipif(sys.platform != "win32", reason="Linux covers this with real permissions")
def test_init_project_permission_denied_raises_environment_failure_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _deny_file_creation(monkeypatch)

    with pytest.raises(EnvironmentFailure, match="cannot write .*Access is denied"):
        init_project(tmp_path)


# --------------------
# test_init_files_validate
# --------------------

_MODELS: dict[str, type[BaseModel]] = {
    "vow.yaml": ProjectConfig,
    "charter.yaml": Charter,
    "gate.yaml": Gate,
    "cases/example.yaml": Case,
}


def _validate(root: Path, name: str) -> BaseModel:
    loaded = load_yaml_file(root / name, name)
    return validate_model(loaded, _MODELS[name], {1})


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    return tmp_path


def test_init_every_yaml_template_has_a_schema() -> None:
    yaml_templates = {name for name in TEMPLATES if name.endswith(".yaml")}

    assert yaml_templates == set(_MODELS)


@pytest.mark.parametrize("name", sorted(_MODELS))
def test_init_written_file_validates_against_its_schema(project: Path, name: str) -> None:
    model = _validate(project, name)

    assert isinstance(model, _MODELS[name])


def test_init_example_case_tests_promises_that_the_charter_declares(project: Path) -> None:
    charter = _validate(project, "charter.yaml")
    case = _validate(project, "cases/example.yaml")
    assert isinstance(charter, Charter) and isinstance(case, Case)

    declared = {promise.id for promise in charter.promises}

    assert set(case.tests) <= declared


def test_init_vow_yaml_limits_and_run_match_the_schema_defaults(project: Path) -> None:
    config = _validate(project, "vow.yaml")
    assert isinstance(config, ProjectConfig)

    assert config.limits == Limits()
    assert config.run == RunConfig()


def test_init_judge_is_off_in_the_generated_project(project: Path) -> None:
    config = _validate(project, "vow.yaml")
    assert isinstance(config, ProjectConfig)

    assert config.judge.enabled is False
    assert config.judge.api_key is None


# --------------------
# test_init_cmd
# --------------------

EXPECTED_FILES = set(TEMPLATES)


def _run_json(path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, object]]:
    code = app_module.run(["init", str(path), "--output", "json"])
    return code, json.loads(capsys.readouterr().out)


def test_init_fresh_directory_json_lists_all_created(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert set(data["created"]) == EXPECTED_FILES | {".covenance/"}  # type: ignore[call-overload]
    assert data["skipped"] == []


def test_init_second_run_json_lists_only_skipped_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run_json(tmp_path, capsys)

    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert data["created"] == []
    assert len(data["skipped"]) == len(EXPECTED_FILES) + 1  # type: ignore[arg-type]


def test_init_partial_directory_creates_only_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "gate.yaml").write_text("version: 1\n", encoding="utf-8")

    _, data = _run_json(tmp_path, capsys)

    assert data["skipped"] == ["gate.yaml"]
    assert "gate.yaml" not in data["created"]  # type: ignore[operator]


def test_init_table_output_shows_path_and_action(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = app_module.run(["init", str(tmp_path), "--no-color"])

    out = capsys.readouterr().out
    assert code == ExitCode.OK
    assert "vow.yaml" in out
    assert "created" in out


def test_init_defaults_to_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    code = app_module.run(["init", "--quiet"])

    assert code == ExitCode.OK
    assert (tmp_path / "vow.yaml").is_file()


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX directory permissions"
)
def test_init_read_only_directory_exits_environment_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp_path.chmod(0o500)
    try:
        code = app_module.run(["init", str(tmp_path)])
    finally:
        tmp_path.chmod(0o700)

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert "cannot write" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "win32", reason="Linux covers this with real permissions")
def test_init_permission_denied_exits_environment_failure_windows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _deny_file_creation(monkeypatch)

    code = app_module.run(["init", str(tmp_path)])

    assert code == ExitCode.ENVIRONMENT_FAILURE
    err = capsys.readouterr().err
    assert "cannot write" in err
    assert "Access is denied" in err


def test_init_edited_file_keeps_edits_and_is_reported_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run_json(tmp_path, capsys)
    (tmp_path / "charter.yaml").write_text("version: 1\nmine: true\n", encoding="utf-8")

    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert "charter.yaml" in data["skipped"]  # type: ignore[operator]
    assert (tmp_path / "charter.yaml").read_text(encoding="utf-8") == "version: 1\nmine: true\n"


def test_init_path_is_a_file_exits_environment_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "afile"
    target.write_text("x", encoding="utf-8")

    code = app_module.run(["init", str(target)])

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert "cannot write" in capsys.readouterr().err


# Live redraws erase the previous frame; a static banner never emits this sequence.
_ERASE_LINE = "\x1b[2K"


def test_init_first_run_on_terminal_plays_animated_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    app_module.run(["init", str(tmp_path)])

    err = capsys.readouterr().err
    assert _ERASE_LINE in err
    assert "promises, kept." in err


def test_init_rerun_on_terminal_shows_static_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    app_module.run(["init", str(tmp_path)])
    capsys.readouterr()

    app_module.run(["init", str(tmp_path)])

    err = capsys.readouterr().err
    assert _ERASE_LINE not in err
    assert "promises, kept." in err
