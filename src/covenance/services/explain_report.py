"""An `Explanation` as plain data for `--output json|yaml`. Key order is stable."""

from __future__ import annotations

from typing import Any

from covenance.services.explain import ExplainedRun, Explanation

NOT_TESTED = "not_tested"


def _case_run_data(explained: ExplainedRun) -> dict[str, Any]:
    verdict, evidence = explained.verdict, explained.evidence
    return {
        "case": explained.case_run,
        "connection_level": explained.connection_level,
        "status": verdict.status.value,
        "check": verdict.check,
        "check_inputs": verdict.inputs,
        "message": verdict.message,
        "deciding_step": verdict.step,
        "inputs": list(evidence.inputs),
        "steps": [step.model_dump(mode="json") for step in evidence.steps],
        "errors": [error.model_dump(mode="json") for error in evidence.errors],
        "rerun": {"command": explained.rerun.command, "every_row": explained.rerun.every_row},
    }


def explanation_data(explanation: Explanation) -> dict[str, Any]:
    """`run` is null when the promise was not tested in any searched run."""
    promise, run = explanation.promise, explanation.run
    return {
        "promise": {"id": promise.id, "kind": promise.kind, "text": promise.text},
        "status": NOT_TESTED if explanation.status is None else explanation.status.value,
        "run": None
        if run is None
        else {"id": run.run_id, "incomplete": run.incomplete, "fell_back": explanation.fell_back},
        "case_runs": [_case_run_data(c) for c in explanation.case_runs],
    }
