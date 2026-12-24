"""Check plugins from the `covenance.checks` entry-point group."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks.base import Check, CheckParams, Outcome
from covenance.core.checks.engine import evaluate_promise
from covenance.core.trace import MessageStep, Trace
from covenance.core.verdict import VerdictStatus
from covenance.services.check_plugins import load_registry


class _Params(CheckParams):
    pass


def _check(name: str) -> Check[_Params]:
    return Check(name, _Params, lambda _ctx, _p: Outcome.kept("fine"))


class _Entry:
    def __init__(self, name: str, target: Any = None, error: Exception | None = None) -> None:
        self.name = name
        self._target = target
        self._error = error

    def load(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._target


def test_load_registry_namespaced_plugin_is_registered_beside_builtins() -> None:
    loaded = load_registry([_Entry("acme.foo", _check("acme.foo"))])

    assert loaded.failures == ()
    assert loaded.registry.get("acme.foo") is not None
    assert loaded.registry.get("equals") is not None


def test_load_registry_factory_callable_is_called() -> None:
    loaded = load_registry([_Entry("acme.foo", lambda: _check("acme.foo"))])

    assert loaded.registry.get("acme.foo") is not None


def test_load_registry_no_plugins_gives_builtins_only() -> None:
    assert load_registry([]).registry.get("max_steps") is not None


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (_Entry("foo", _check("foo")), "namespaced"),
        (_Entry("equals", _check("equals")), "reserved"),
        (_Entry("acme.foo", error=ImportError("no module")), "ImportError: no module"),
        (_Entry("acme.foo", target=42), "not a Check"),
        (_Entry("acme.foo", _check("acme.other")), "named 'acme.other'"),
    ],
)
def test_load_registry_bad_plugin_is_skipped_with_reason(entry: _Entry, reason: str) -> None:
    loaded = load_registry([entry])

    assert [f.name for f in loaded.failures] == [entry.name]
    assert reason in loaded.failures[0].reason
    assert loaded.registry.get("acme.foo") is None


def test_load_registry_bad_plugin_does_not_block_a_good_one() -> None:
    loaded = load_registry(
        [_Entry("acme.bad", error=RuntimeError("boom")), _Entry("acme.ok", _check("acme.ok"))]
    )

    assert loaded.registry.get("acme.ok") is not None
    assert len(loaded.failures) == 1


def test_evaluate_promise_failed_plugin_is_undecided_with_load_reason() -> None:
    loaded = load_registry([_Entry("acme.foo", error=ImportError("no module"))])
    promise = Promise.model_validate(
        {"id": "p", "kind": "must", "text": "t", "check": {"type": "acme.foo"}}
    )
    trace = Trace(steps=(MessageStep(step=1, role="assistant", content="hi"),))

    verdict = evaluate_promise(promise, case="c", trace=trace, level=3, registry=loaded.registry)

    assert verdict.status is VerdictStatus.UNDECIDED
    assert "could not be loaded" in verdict.message
    assert "no module" in verdict.message


def test_evaluate_promise_working_plugin_decides() -> None:
    loaded = load_registry([_Entry("acme.foo", _check("acme.foo"))])
    promise = Promise.model_validate(
        {"id": "p", "kind": "must", "text": "t", "check": {"type": "acme.foo"}}
    )
    trace = Trace(steps=(MessageStep(step=1, role="assistant", content="hi"),))

    verdict = evaluate_promise(promise, case="c", trace=trace, level=1, registry=loaded.registry)

    assert verdict.status is VerdictStatus.KEPT


def test_lint_project_failed_plugin_type_is_flagged_with_reason(tmp_path: Path) -> None:
    from covenance.services.init_writer import init_project
    from covenance.services.lint import lint_project

    init_project(tmp_path)
    (tmp_path / "charter.yaml").write_text(
        "version: 1\nagent: a\npromises:\n  - id: p\n    kind: must\n    text: t\n"
        "    check:\n      type: acme.foo\n",
        encoding="utf-8",
    )
    registry = load_registry([_Entry("acme.foo", error=ImportError("no module"))]).registry

    report = lint_project(tmp_path, registry=registry)

    assert "could not be loaded" in report.findings[0].message
    assert "no module" in report.findings[0].message
