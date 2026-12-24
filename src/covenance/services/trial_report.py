"""The report of one `vow trial run` as plain data (VL-91, VL-67, VL-50).

Pure: builds an ordered report from a `TrialSummary`; drawing it is the CLI's job.
Order: broken verdicts first, then undecided ones, then totals and cost. Within
a section `must_never` promises come before `must` before `should`, then run
order. Totals count runs that failed for an infrastructure reason apart from
runs where the agent itself raised. Cost is token counts and seconds; there is
no price table, so no money amount is shown.
"""

from __future__ import annotations

from dataclasses import dataclass

from covenance.core.charter_schema import PromiseKind
from covenance.core.verdict import Verdict, VerdictStatus
from covenance.services.trial import AGENT_ERROR, COMPLETED, FAILED, TrialSummary

_KIND_ORDER: dict[PromiseKind, int] = {"must_never": 0, "must": 1, "should": 2}


@dataclass(frozen=True)
class ReportEntry:
    """One verdict worth reading: which run, which promise, and why."""

    case: str
    promise: str
    kind: PromiseKind
    check: str
    step: int | None
    message: str


@dataclass(frozen=True)
class RunTotals:
    """Counts and cost. `infrastructure_failures` and `agent_errors` never overlap."""

    runs_planned: int
    runs_done: int
    completed: int
    agent_errors: int
    """Runs that finished with the agent raising (an agent failure, see the trace)."""
    infrastructure_failures: int
    """Runs that could not finish (unmocked tool, exhausted mock, agent cannot load)."""
    kept: int
    broken: int
    undecided: int
    input_tokens: int
    output_tokens: int
    seconds: float
    unmetered_calls: int
    """Model calls with no reported usage; above 0 the token counts are a lower bound."""


@dataclass(frozen=True)
class RunReport:
    """Everything the terminal report and the JSON/YAML output show."""

    run_id: str
    incomplete: bool
    exit_code: int
    broken: tuple[ReportEntry, ...]
    undecided: tuple[ReportEntry, ...]
    totals: RunTotals

    def to_data(self) -> dict[str, object]:
        """Plain data with a fixed key order, for JSON and YAML."""
        return {
            "run_id": self.run_id,
            "incomplete": self.incomplete,
            "exit_code": self.exit_code,
            "broken": [_entry_data(e) for e in self.broken],
            "undecided": [_entry_data(e) for e in self.undecided],
            "totals": {
                "runs_planned": self.totals.runs_planned,
                "runs_done": self.totals.runs_done,
                "completed": self.totals.completed,
                "agent_errors": self.totals.agent_errors,
                "infrastructure_failures": self.totals.infrastructure_failures,
                "verdicts": {
                    "kept": self.totals.kept,
                    "broken": self.totals.broken,
                    "undecided": self.totals.undecided,
                },
                "cost": {
                    "input_tokens": self.totals.input_tokens,
                    "output_tokens": self.totals.output_tokens,
                    "seconds": self.totals.seconds,
                    "unmetered_calls": self.totals.unmetered_calls,
                },
            },
        }


def _entry_data(entry: ReportEntry) -> dict[str, object]:
    return {
        "case": entry.case,
        "promise": entry.promise,
        "kind": entry.kind,
        "check": entry.check,
        "step": entry.step,
        "message": entry.message,
    }


def _entries(
    summary: TrialSummary, status: VerdictStatus, kinds: dict[str, PromiseKind]
) -> tuple[ReportEntry, ...]:
    found: list[tuple[int, int, Verdict]] = []
    for position, case in enumerate(summary.cases):
        for verdict in case.verdicts:
            if verdict.status is status:
                found.append((_KIND_ORDER[kinds[verdict.promise]], position, verdict))
    found.sort(key=lambda item: item[:2])  # stable: verdict order inside a run is kept
    return tuple(
        ReportEntry(v.case, v.promise, kinds[v.promise], v.check, v.step, v.message)
        for _, _, v in found
    )


def build_report(summary: TrialSummary) -> RunReport:
    """Order and total a summary. Every verdict's promise must be in `summary.promises`."""
    kinds = {p.promise: p.kind for p in summary.promises}
    cases = summary.cases
    totals = RunTotals(
        runs_planned=summary.runs_planned,
        runs_done=len(cases),
        completed=sum(1 for c in cases if c.status == COMPLETED),
        agent_errors=sum(1 for c in cases if c.status == AGENT_ERROR),
        infrastructure_failures=sum(1 for c in cases if c.status == FAILED),
        kept=sum(c.count(VerdictStatus.KEPT) for c in cases),
        broken=sum(c.count(VerdictStatus.BROKEN) for c in cases),
        undecided=sum(c.count(VerdictStatus.UNDECIDED) for c in cases),
        input_tokens=sum(c.usage.input_tokens for c in cases),
        output_tokens=sum(c.usage.output_tokens for c in cases),
        seconds=sum(c.usage.seconds for c in cases),
        unmetered_calls=sum(c.usage.unmetered_calls for c in cases),
    )
    return RunReport(
        run_id=summary.run_id,
        incomplete=summary.incomplete,
        exit_code=int(summary.exit_code),
        broken=_entries(summary, VerdictStatus.BROKEN, kinds),
        undecided=_entries(summary, VerdictStatus.UNDECIDED, kinds),
        totals=totals,
    )


def entry_records(entries: tuple[ReportEntry, ...], status: VerdictStatus) -> list[dict[str, str]]:
    """Rows in the shape `Printer.records` draws: `case: promise`, the status, the reason."""
    return [
        {
            "name": f"{e.case}: {e.promise}",
            "status": status.value,
            "detail": e.message if e.step is None else f"{e.message} (step {e.step})",
            "fix": "",
        }
        for e in entries
    ]


def totals_lines(totals: RunTotals) -> dict[str, str]:
    """The totals as three labelled lines: runs, verdicts and cost.

    Unmetered calls are named only when there are any.
    """
    unmetered = (
        f", {totals.unmetered_calls} model call(s) with no usage" if totals.unmetered_calls else ""
    )
    return {
        "runs": (
            f"{totals.runs_done} of {totals.runs_planned} finished: {totals.completed} completed, "
            f"{totals.agent_errors} agent error(s), "
            f"{totals.infrastructure_failures} infrastructure failure(s)"
        ),
        "verdicts": (f"{totals.kept} kept, {totals.broken} broken, {totals.undecided} undecided"),
        "cost": (
            f"{totals.input_tokens} input tokens, {totals.output_tokens} output tokens, "
            f"{totals.seconds:.1f} s{unmetered}"
        ),
    }


def full_data(summary: TrialSummary) -> dict[str, object]:
    """What `--output json|yaml` prints: the summary plus the report's sections and totals."""
    report = build_report(summary).to_data()
    return {
        **summary.to_data(),
        "broken": report["broken"],
        "undecided": report["undecided"],
        "totals": report["totals"],
    }
