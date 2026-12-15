"""Doctor checks: small independent functions, each returning one `CheckResult`.

Checks never touch the network and never import or run project code: module
existence is resolved from the filesystem only.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from covenant.services.doctor import Check, CheckResult, Status
from covenant.services.init_templates import STATE_DIR

MIN_PYTHON = (3, 11)
PLACEHOLDER_MODULE = "my_agent"
_REQUIRED_FILES = ("vow.yaml", "charter.yaml")
_OPTIONAL_FILES = ("gate.yaml",)
_FIX_INIT = "Run `vow init` in this directory."


def _pass(name: str, detail: str) -> CheckResult:
    return CheckResult(name, Status.PASS, detail, "")


def _read_yaml(path: Path) -> Any:
    """Safe-mode load: custom tags raise instead of running code."""
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def load_vow_config(root: Path) -> Mapping[str, Any] | None:
    """Return `vow.yaml` as a mapping, or None when absent. Raises on invalid YAML."""
    path = root / "vow.yaml"
    if not path.is_file():
        return None
    data = _read_yaml(path)
    return data if isinstance(data, dict) else {}


def check_python_version(version: tuple[int, ...] | None = None) -> CheckResult:
    """Python must be at least 3.11. `version` is injectable for tests."""
    current = version if version is not None else tuple(sys.version_info[:3])
    shown = ".".join(str(p) for p in current)
    if current[:2] >= MIN_PYTHON:
        return _pass("python_version", f"Python {shown}")
    need = ".".join(str(p) for p in MIN_PYTHON)
    return CheckResult(
        "python_version",
        Status.FAIL,
        f"Python {shown} is too old",
        f"Install Python {need} or newer and reinstall covenant-cli with it.",
    )


def check_expected_files(root: Path) -> CheckResult:
    """Project files created by `vow init`. Charter and vow.yaml are required."""
    missing_required = [f for f in _REQUIRED_FILES if not (root / f).is_file()]
    if missing_required:
        return CheckResult(
            "expected_files",
            Status.FAIL,
            f"missing: {', '.join(missing_required)}",
            _FIX_INIT,
        )
    missing = [f for f in _OPTIONAL_FILES if not (root / f).is_file()]
    cases = root / "cases"
    if not cases.is_dir() or not any(cases.glob("*.yaml")):
        missing.append("cases/*.yaml")
    if missing:
        return CheckResult(
            "expected_files",
            Status.WARN,
            f"missing: {', '.join(missing)}",
            "Add the missing files, or run `vow init` to create the starter ones.",
        )
    return _pass("expected_files", "vow.yaml, charter.yaml, gate.yaml and cases found")


def _yaml_files(root: Path) -> list[Path]:
    found = [root / f for f in (*_REQUIRED_FILES, *_OPTIONAL_FILES) if (root / f).is_file()]
    cases = root / "cases"
    if cases.is_dir():
        found.extend(sorted(cases.glob("*.yaml")))
    return found


def check_versions_declared(root: Path) -> CheckResult:
    """Each project YAML must parse safely and declare `version`.

    Full schema validation arrives in S2 (VL-05, VL-13).
    """
    problems: list[str] = []
    files = _yaml_files(root)
    for path in files:
        label = path.relative_to(root).as_posix()
        try:
            data = _read_yaml(path)
        except (YAMLError, UnicodeDecodeError) as exc:
            reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            problems.append(f"{label}: cannot parse ({reason})")
            continue
        if not isinstance(data, dict) or "version" not in data:
            problems.append(f"{label}: no `version` key")
    if problems:
        return CheckResult(
            "versions_declared",
            Status.FAIL,
            "; ".join(problems),
            "Make each file valid YAML (no custom tags) and add `version: 1` at the top.",
        )
    return _pass("versions_declared", f"{len(files)} file(s) declare a version")


def _module_file(root: Path, module: str) -> Path | None:
    """Find a module's source without importing it: project first, then installed."""
    rel = Path(*module.split("."))
    for candidate in (root / rel.with_suffix(".py"), root / rel / "__init__.py"):
        if candidate.is_file():
            return candidate
    try:
        spec = importlib.util.find_spec(module.split(".")[0])
    except (ImportError, ValueError):
        return None
    if spec is None or "." in module:
        # Dotted installed modules would need their parents imported; treat as not found.
        return None
    origin = spec.origin
    return Path(origin) if origin and origin.endswith(".py") else None


def check_adapter_import(root: Path) -> CheckResult:
    """The python adapter's `module:function` target must exist and define the function."""
    name = "adapter_import"
    try:
        config = load_vow_config(root)
    except (YAMLError, UnicodeDecodeError):
        return CheckResult(name, Status.FAIL, "vow.yaml cannot be parsed", "Fix vow.yaml first.")
    if config is None:
        return CheckResult(name, Status.FAIL, "vow.yaml not found", _FIX_INIT)
    raw_agent = config.get("agent")
    agent: Mapping[str, Any] = raw_agent if isinstance(raw_agent, dict) else {}
    adapter = str(agent.get("adapter", "python"))
    if adapter != "python":
        return _pass(name, f"{adapter} adapter needs no import")
    target = str(agent.get("target", ""))
    module, sep, func = target.partition(":")
    if not (sep and module and func):
        return CheckResult(
            name,
            Status.FAIL,
            f"target {target!r} is not module:function",
            "Set agent.target in vow.yaml to `module:function`, e.g. `my_agent.app:run`.",
        )
    source = _module_file(root, module)
    if source is None:
        status = Status.WARN if module.split(".")[0] == PLACEHOLDER_MODULE else Status.FAIL
        hint = " (still the starter placeholder)" if status is Status.WARN else ""
        return CheckResult(
            name,
            status,
            f"module {module!r} not found{hint}",
            "Point agent.target in vow.yaml at your agent as `module:function`, "
            "or run vow from the directory that contains it.",
        )
    if f"def {func}(" not in source.read_text(encoding="utf-8", errors="replace"):
        return CheckResult(
            name,
            Status.FAIL,
            f"function {func!r} not found in {module}",
            f"Define `{func}` in {source.name} or fix agent.target in vow.yaml.",
        )
    return _pass(name, f"{module}:{func} found")


def check_writable_state(root: Path) -> CheckResult:
    """The state folder must accept writes (probe file is created and removed)."""
    name = "writable_state"
    state = root / STATE_DIR
    if not state.is_dir():
        return CheckResult(name, Status.WARN, f"{STATE_DIR}/ does not exist yet", _FIX_INIT)
    try:
        with tempfile.TemporaryFile(dir=state):
            pass
    except OSError as exc:
        return CheckResult(
            name,
            Status.FAIL,
            f"cannot write to {STATE_DIR}/ ({exc.strerror or exc})",
            f"Make it writable, e.g. `chmod u+rwx {state}`.",
        )
    return _pass(name, f"{STATE_DIR}/ is writable")


def vow_yaml_problem(root: Path) -> str | None:
    """Why `vow.yaml` is unusable (missing or unparseable), or None. Drives exit code 3."""
    try:
        config = load_vow_config(root)
    except (YAMLError, UnicodeDecodeError):
        return "vow.yaml is not valid YAML"
    return "vow.yaml not found" if config is None else None


def build_checks(root: Path) -> list[Check]:
    """All checks for a project directory, in report order."""
    return [
        check_python_version,
        lambda: check_expected_files(root),
        lambda: check_versions_declared(root),
        lambda: check_adapter_import(root),
        lambda: check_writable_state(root),
    ]
