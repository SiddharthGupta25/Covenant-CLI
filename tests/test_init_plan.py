"""Unit tests for the vow init templates and planner (no filesystem access)."""

from __future__ import annotations

from pathlib import PurePosixPath

import pytest
from ruamel.yaml import YAML

from covenant.services.init_plan import Action, EntryKind, plan_init
from covenant.services.init_templates import STATE_DIR, TEMPLATES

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
