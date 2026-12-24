"""Schema for `vow.yaml`, the project configuration (VL-08, VL-09).

Sections other than `version` and `agent` are optional and default to the
values `vow init` writes.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, StringConstraints, model_validator
from pydantic_core import PydanticCustomError

from covenance.core.schema_base import CovenanceModel
from covenance.core.secrets import SecretRef
from covenance.core.tool_schema import ToolDeclaration

_PYTHON_TARGET = re.compile(r"[A-Za-z_][\w.]*:[A-Za-z_]\w*")


# A project's own check: `local.` keeps it apart from built-in and plugin names.
CheckName = Annotated[str, StringConstraints(pattern=r"^local\.[A-Za-z0-9_][A-Za-z0-9_.-]*$")]
CheckTarget = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")]


class AgentConfig(CovenanceModel):
    """How Covenance reaches the agent; `target` depends on the adapter."""

    adapter: Literal["python", "http", "command"]
    target: str | list[str]
    headers: dict[str, SecretRef] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _target_matches_adapter(self) -> Self:
        if self.adapter == "python":
            if not isinstance(self.target, str) or not _PYTHON_TARGET.fullmatch(self.target):
                raise ValueError("A python target must look like `module:function`.")
        elif self.adapter == "http":
            if not isinstance(self.target, str) or not self.target.startswith(
                ("http://", "https://")
            ):
                raise ValueError("An http target must be a URL starting with http:// or https://.")
        elif not isinstance(self.target, list) or not self.target:
            raise ValueError("A command target must be a non-empty list, e.g. [node, agent.js].")
        if self.headers and self.adapter != "http":
            raise ValueError("`headers` apply only to the http adapter.")
        return self


class Limits(CovenanceModel):
    """Hard stops for one run."""

    max_steps: int = Field(default=20, gt=0)
    max_seconds: float = Field(default=60.0, gt=0, allow_inf_nan=False)
    max_cost_usd: float = Field(default=2.00, ge=0, allow_inf_nan=False)
    input_per_1k: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    """USD per 1000 input tokens. There is no built-in price table."""
    output_per_1k: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    """USD per 1000 output tokens."""

    @model_validator(mode="after")
    def _prices_set_together(self) -> Self:
        if (self.input_per_1k is None) != (self.output_per_1k is None):
            raise ValueError("Set `input_per_1k` and `output_per_1k` together, or neither.")
        return self


class RunConfig(CovenanceModel):
    """How many times each case runs and how many run at once."""

    repeat: int = Field(default=1, gt=0)
    concurrency: int = Field(default=1, gt=0)


def _compiles(pattern: str) -> str:
    """Reject an invalid regular expression without echoing it (it may hold a secret)."""
    try:
        re.compile(pattern)
    except (re.error, OverflowError) as exc:
        raise PydanticCustomError(
            "invalid_regex",
            "Not a valid regular expression: {reason}.",
            {"reason": str(exc), "fix": "Correct the pattern, or remove it."},
        ) from exc
    return pattern


class Redaction(CovenanceModel):
    """What is masked before anything is stored."""

    fields: list[str] = Field(default_factory=list)
    patterns: list[Annotated[str, AfterValidator(_compiles)]] = Field(default_factory=list)


class Privacy(CovenanceModel):
    """Redaction rules and whether reports may include message content."""

    redact: Redaction = Field(default_factory=Redaction)
    reports_include_content: bool = False


class ExplainConfig(CovenanceModel):
    """What `vow explain` shows."""

    context_steps: int = Field(default=3, ge=0)
    """How many trace steps before the deciding one are shown with it."""


class JudgeConfig(CovenanceModel):
    """Optional model judge; off by default."""

    enabled: bool = False
    provider: str | None = None
    model: str | None = None
    api_key: SecretRef | None = None
    max_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)


VersionLabel = Annotated[str, StringConstraints(min_length=1)]


class Versions(CovenanceModel):
    """Labels for what Covenance cannot detect, recorded with each run and pin (VL-60)."""

    agent: VersionLabel = "unknown"
    model: VersionLabel = "unknown"
    prompt: VersionLabel = "unknown"


class ProjectConfig(CovenanceModel):
    """The whole `vow.yaml` file."""

    version: int
    agent: AgentConfig
    tools: dict[str, ToolDeclaration] = Field(default_factory=dict)
    limits: Limits = Field(default_factory=Limits)
    run: RunConfig = Field(default_factory=RunConfig)
    privacy: Privacy = Field(default_factory=Privacy)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    explain: ExplainConfig = Field(default_factory=ExplainConfig)
    plugins: list[str] = Field(default_factory=list)
    checks: dict[CheckName, CheckTarget] = Field(default_factory=dict)
    """The project's own checks, `local.<name>: module:function` (VL-16)."""
    versions: Versions = Field(default_factory=Versions)
