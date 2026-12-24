"""Fingerprint a project's charter, cases and tools (VL-60). Reads files only.

Not covered: the code of the agent, its tools and project checks, which the
`versions:` labels in `vow.yaml` stand for.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from covenance.core.charter_schema import Charter
from covenance.core.fingerprint import Fingerprints, fingerprint
from covenance.core.located_error import ConfigError
from covenance.core.yaml_loader import LoadedYaml
from covenance.services.datasets import load_rows
from covenance.services.trial_select import ProjectCase


def project_fingerprints(
    root: Path,
    config_source: LoadedYaml,
    charter_source: LoadedYaml,
    charter: Charter,
    cases: Sequence[ProjectCase],
) -> Fingerprints:
    """The fingerprints of the project as loaded.

    `charter` must have its `schema_file` references resolved, so that editing a
    schema file changes the charter's fingerprint. `cases` is every case of the
    project, not only the selected ones.
    """
    schemas = {
        p.id: p.check.params["schema"] for p in charter.promises if "schema" in p.check.params
    }
    return Fingerprints(
        charter=fingerprint({"charter": charter_source.data, "schemas": schemas}),
        cases={case.model.id: _case_fingerprint(case, root) for case in cases},
        tools=fingerprint(config_source.data.get("tools") or {}),
    )


def _case_fingerprint(case: ProjectCase, root: Path) -> str:
    rows = None
    if case.model.for_each is not None:
        try:
            rows = load_rows(case.source, case.model.for_each, root)
        except ConfigError:
            # A selected case with a bad dataset has already stopped the run; an
            # unselected one must not.
            rows = None
    return fingerprint({"case": case.source.data, "rows": rows})
