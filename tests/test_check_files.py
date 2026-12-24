"""`schema_file` resolution for `json_schema` checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.charter_schema import Charter
from covenance.core.checks.builtin import builtin_registry
from covenance.core.checks.engine import evaluate_promise
from covenance.core.exit_codes import UsageError
from covenance.core.trace import MessageStep, Trace
from covenance.core.verdict import VerdictStatus
from covenance.services.check_files import resolve_schema_files


def _charter(check: dict[str, object]) -> Charter:
    return Charter.model_validate(
        {
            "version": 1,
            "agent": "a",
            "promises": [{"id": "p", "kind": "must", "text": "t", "check": check}],
        }
    )


def _trace(reply: str) -> Trace:
    return Trace(steps=(MessageStep(step=1, role="assistant", content=reply),))


def _verdict(charter: Charter, reply: str) -> VerdictStatus:
    return evaluate_promise(
        charter.promises[0], case="c", trace=_trace(reply), level=1, registry=builtin_registry()
    ).status


def test_resolve_schema_files_inlines_the_schema_so_the_check_decides(tmp_path: Path) -> None:
    (tmp_path / "s.json").write_text('{"type": "object", "required": ["a"]}', encoding="utf-8")
    charter = _charter({"type": "json_schema", "schema_file": "s.json"})

    resolved = resolve_schema_files(charter, tmp_path)

    assert _verdict(resolved, '{"a": 1}') is VerdictStatus.KEPT
    assert _verdict(resolved, "{}") is VerdictStatus.BROKEN
    assert "schema_file" not in resolved.promises[0].check.params


def test_resolve_schema_files_leaves_other_checks_untouched(tmp_path: Path) -> None:
    charter = _charter({"type": "max_steps", "value": 3})

    assert resolve_schema_files(charter, tmp_path) == charter


def test_evaluate_promise_unresolved_schema_file_is_undecided() -> None:
    charter = _charter({"type": "json_schema", "schema_file": "s.json"})

    assert _verdict(charter, "{}") is VerdictStatus.UNDECIDED


@pytest.mark.parametrize("reference", ["missing.json", "../outside.json"])
def test_resolve_schema_files_unusable_file_is_a_usage_error_naming_the_promise(
    tmp_path: Path, reference: str
) -> None:
    charter = _charter({"type": "json_schema", "schema_file": reference})

    with pytest.raises(UsageError, match="Promise `p`"):
        resolve_schema_files(charter, tmp_path)
