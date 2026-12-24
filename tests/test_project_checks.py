"""A project's own checks, registered under `checks:` in `vow.yaml` (VL-16)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from covenance.cli import app as app_module
from covenance.core.checks.builtin import builtin_registry
from covenance.core.exit_codes import ExitCode
from covenance.services.check_plugins import load_registry
from covenance.services.init_writer import init_project
from covenance.services.lint import lint_project
from covenance.services.project_checks import add_project_checks

_CHECKS = """\
from pathlib import Path

from covenance.core.checks.base import Check, CheckParams, Outcome

Path("imported.txt").write_text("yes", encoding="utf-8")


class Limit(CheckParams):
    limit: int


def evaluate(context, params):
    import helper  # a lazy import of a sibling module must still resolve

    step = context.trace.steps[-1]
    if len(step.content) <= params.limit:
        return Outcome.kept(helper.SHORT, step=step.step)
    return Outcome.broken("too long", step=step.step)


def explode(context, params):
    raise RuntimeError("boom")


short = Check("local.short", Limit, evaluate)


def factory():
    return Check("local.short", Limit, evaluate)


raising = Check("local.short", Limit, explode)
traced = Check("local.short", Limit, evaluate, min_level=2)
misnamed = Check("local.other", Limit, evaluate)
wrong = 42
"""

_AGENT = """\
from pathlib import Path


def run(message):
    Path("called.txt").write_text("yes", encoding="utf-8")
    return "hello"
"""


def _project(root: Path, target: str = "checks:short", params: str = "limit: 10") -> Path:
    init_project(root)
    config = root / "vow.yaml"
    text = config.read_text(encoding="utf-8").replace("my_agent.app:run", "agent:run")
    config.write_text(f"{text}checks:\n  local.short: {target}\n", encoding="utf-8")
    (root / "agent.py").write_text(_AGENT, encoding="utf-8")
    (root / "checks.py").write_text(_CHECKS, encoding="utf-8")
    (root / "helper.py").write_text("SHORT = 'short enough'\n", encoding="utf-8")
    (root / "charter.yaml").write_text(
        "version: 1\nagent: a\npromises:\n  - id: brief\n    kind: must_never\n    text: t\n"
        f"    check:\n      type: local.short\n      {params}\n",
        encoding="utf-8",
    )
    for sample in (root / "cases").glob("*.yaml"):
        sample.unlink()
    (root / "cases" / "one.yaml").write_text(
        "version: 1\nid: one\ntests: [brief]\ninput: hi\nmocks: {}\n", encoding="utf-8"
    )
    return root


def _run(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = app_module.run(["trial", "run", str(root), "--output", "json"])
    captured = capsys.readouterr()
    return code, captured.out, " ".join(captured.err.split())


@pytest.mark.parametrize(
    ("target", "limit", "status", "exit_code"),
    [
        ("checks:short", 10, "kept", ExitCode.OK),
        ("checks:factory", 10, "kept", ExitCode.OK),
        ("checks:short", 2, "broken", ExitCode.PROMISE_BROKEN),
    ],
)
def test_trial_run_project_check_records_name_inputs_and_step(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    target: str,
    limit: int,
    status: str,
    exit_code: ExitCode,
) -> None:
    root = _project(tmp_path, target, f"limit: {limit}")

    code, out, _ = _run(root, capsys)

    (verdict,) = json.loads(out)["cases"][0]["verdicts"]
    assert code == int(exit_code)
    assert verdict["status"] == status
    assert verdict["check"] == "local.short"
    assert verdict["inputs"] == {"limit": limit}
    assert verdict["step"] == 2


@pytest.mark.parametrize(
    ("target", "reason"),
    [
        ("nowhere:short", "No module named 'nowhere'"),
        ("checks:absent", "AttributeError"),
        ("checks:wrong", "is not a Check"),
        ("checks:misnamed", "named 'local.other'"),
    ],
)
def test_trial_run_unloadable_project_check_is_undecided_with_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], target: str, reason: str
) -> None:
    root = _project(tmp_path, target)

    code, out, err = _run(root, capsys)

    (verdict,) = json.loads(out)["cases"][0]["verdicts"]
    assert code == int(ExitCode.UNDECIDED)
    assert verdict["status"] == "undecided"
    assert reason in verdict["message"]
    assert "project check 'local.short' skipped" in err


@pytest.mark.parametrize(
    ("target", "reason"),
    [("checks:raising", "boom"), ("checks:traced", "needs connection level 2")],
)
def test_trial_run_project_check_that_cannot_decide_is_undecided(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], target: str, reason: str
) -> None:
    root = _project(tmp_path, target)

    code, out, _ = _run(root, capsys)

    (verdict,) = json.loads(out)["cases"][0]["verdicts"]
    assert code == int(ExitCode.UNDECIDED)
    assert reason in verdict["message"]


@pytest.mark.parametrize(
    "command", [["trial", "run"], ["draft", "lint", "--load-checks"]], ids=["trial", "lint"]
)
def test_invalid_project_check_params_exit_3_with_line_and_no_agent_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    root = _project(tmp_path, params="limit: lots")

    code = app_module.run([*command, str(root)])

    captured = capsys.readouterr()
    everything = " ".join((captured.out + captured.err).split())
    assert code == int(ExitCode.USAGE_ERROR)
    assert "charter.yaml" in everything
    assert "limit" in everything
    assert not (root / "called.txt").exists()


def test_lint_project_invalid_params_are_located(tmp_path: Path) -> None:
    root = _project(tmp_path, params="limit: lots")

    (finding,) = lint_project(root, load_checks=True).findings

    assert (finding.file, finding.line) == ("charter.yaml", 9)


def test_lint_project_without_load_checks_imports_nothing(tmp_path: Path) -> None:
    root = _project(tmp_path, params="limit: lots")

    report = lint_project(root)

    assert report.clean
    assert not (root / "imported.txt").exists()


@pytest.mark.parametrize("load_checks", [False, True])
def test_lint_project_unregistered_local_type_is_located(tmp_path: Path, load_checks: bool) -> None:
    root = _project(tmp_path)
    charter = root / "charter.yaml"
    charter.write_text(
        charter.read_text(encoding="utf-8").replace("local.short", "local.shrot"),
        encoding="utf-8",
    )

    (finding,) = lint_project(root, load_checks=load_checks).findings

    assert (finding.file, finding.line) == ("charter.yaml", 8)
    assert "not registered" in finding.message


def test_lint_project_load_failure_is_reported_once_in_vow_yaml(tmp_path: Path) -> None:
    root = _project(tmp_path, "checks:wrong")

    (finding,) = lint_project(root, load_checks=True).findings

    assert finding.file == "vow.yaml"
    assert "is not a Check" in finding.message


@pytest.mark.parametrize(
    "entry", ["short: checks:short", "local.: checks:short", "local.short: checks.short"]
)
def test_lint_project_bad_checks_entry_is_an_error(tmp_path: Path, entry: str) -> None:
    root = _project(tmp_path)
    config = root / "vow.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("local.short: checks:short", entry),
        encoding="utf-8",
    )

    report = lint_project(root)

    assert [f.file for f in report.findings] == ["vow.yaml"]


def test_add_project_checks_same_module_name_in_two_projects_does_not_leak(
    tmp_path: Path,
) -> None:
    modules, path, cwd = set(sys.modules), list(sys.path), Path.cwd()
    levels = []
    for name, level in (("a", 1), ("b", 3)):
        root = tmp_path / name
        root.mkdir()
        (root / "rules.py").write_text(
            "from covenance.core.checks.base import Check, CheckParams, Outcome\n"
            "c = Check('local.c', CheckParams, lambda *_: Outcome.kept('k'), "
            f"min_level={level})\n",
            encoding="utf-8",
        )
        registry = builtin_registry()
        assert add_project_checks(registry, {"local.c": "rules:c"}, root) == ()
        check = registry.get("local.c")
        assert check is not None
        levels.append(check.min_level)

    assert levels == [1, 3]
    assert "rules" not in set(sys.modules) - modules
    assert (sys.path, Path.cwd()) == (path, cwd)


@pytest.mark.parametrize("body", ["raise SystemExit(1)\n", "def broken(:\n"])
def test_add_project_checks_module_that_cannot_import_is_a_failure(
    tmp_path: Path, body: str
) -> None:
    (tmp_path / "rules.py").write_text(body, encoding="utf-8")
    registry = builtin_registry()

    (failure,) = add_project_checks(registry, {"local.c": "rules:c"}, tmp_path)

    assert registry.unavailable_reason("local.c") == failure.reason


def test_load_registry_plugin_cannot_take_a_local_name() -> None:
    class _Entry:
        name = "local.short"

        def load(self) -> None:
            raise AssertionError("must not be loaded")

    (failure,) = load_registry([_Entry()]).failures

    assert "reserved" in failure.reason
