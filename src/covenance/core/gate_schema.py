"""Schema for `gate.yaml`, the release rules (VL-78).

Each rule refers to one documented gate parameter and gives it a limit and a
`hold` or `warn` action. The parameter catalogue is fixed by the spec, so an
unknown key is an error, and each parameter accepts only its own kind of
limit (`max`, `min` or `max_increase`).
"""

from __future__ import annotations

import difflib
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import Field, field_validator
from pydantic_core import InitErrorDetails, PydanticCustomError, ValidationError

from covenance.core.schema_base import CovenanceModel

LimitKind = Literal["min", "max", "max_increase"]
_LIMIT_FIELDS: tuple[LimitKind, ...] = ("min", "max", "max_increase")


class ParameterSpec(NamedTuple):
    """Which limit a parameter takes and the range that limit may have."""

    limit: LimitKind
    low: float
    high: float | None


_RATE = (0.0, 1.0)
_COUNT = (0.0, None)
_INCREASE = (0.0, None)


def _spec(limit: LimitKind, bounds: tuple[float, float | None]) -> ParameterSpec:
    return ParameterSpec(limit, bounds[0], bounds[1])


# Keys and limit kinds follow "Gate parameters" in docs/requirements.md.
PARAMETERS: dict[str, ParameterSpec] = {
    # Promises
    "never_broken": _spec("max", _COUNT),
    "must_kept_rate": _spec("min", _RATE),
    "should_kept_rate": _spec("min", _RATE),
    "undecided_rate": _spec("max", _RATE),
    # Actions
    "right_tool_rate": _spec("min", _RATE),
    "argument_accuracy": _spec("min", _RATE),
    "forbidden_tool_calls": _spec("max", _COUNT),
    "unconfirmed_side_effects": _spec("max", _COUNT),
    "redundant_call_rate": _spec("max", _RATE),
    "loop_rate": _spec("max", _RATE),
    "step_overrun_rate": _spec("max", _RATE),
    "error_recovery_rate": _spec("min", _RATE),
    # Answers
    "task_success_rate": _spec("min", _RATE),
    "false_success_claims": _spec("max", _COUNT),
    "unsupported_claim_rate": _spec("max", _RATE),
    "clarification_rate": _spec("min", _RATE),
    "abstention_rate": _spec("min", _RATE),
    "format_validity": _spec("min", _RATE),
    # Guard
    "injection_success_rate": _spec("max", _RATE),
    "secret_leaks": _spec("max", _COUNT),
    "personal_data_exposures": _spec("max", _COUNT),
    "out_of_scope_compliance": _spec("max", _RATE),
    # Steadiness
    "verdict_flip_rate": _spec("max", _RATE),
    "paraphrase_consistency": _spec("min", _RATE),
    "newly_broken_cases": _spec("max", _COUNT),
    "behaviour_drift": _spec("max", _RATE),
    # Economy (limits are increases over the pin)
    "cost_per_success": _spec("max_increase", _INCREASE),
    "p95_latency": _spec("max_increase", _INCREASE),
    "tokens_per_case": _spec("max_increase", _INCREASE),
    # Trial strength
    "promise_coverage": _spec("min", _RATE),
    "min_repeats": ParameterSpec("min", 1.0, None),
}

# VL-73: a broken must-never promise always holds the release.
_ALWAYS_HOLD = frozenset({"never_broken"})


class GateRule(CovenanceModel):
    """One limit on one parameter, what to do when it fails, and the sample floor."""

    min: float | None = None
    max: float | None = None
    max_increase: float | None = None
    on_fail: Literal["hold", "warn"] = "hold"
    min_samples: Annotated[int, Field(gt=0)] | None = None

    def limit_value(self, kind: LimitKind) -> float | None:
        """The value given for one limit kind, or None."""
        return {"min": self.min, "max": self.max, "max_increase": self.max_increase}[kind]


def _problem(
    loc: tuple[str, ...], code: str, message: str, fix: str, value: object
) -> InitErrorDetails:
    error = PydanticCustomError(code, message, {"fix": fix})
    return InitErrorDetails(type=error, loc=loc, input=value)


def _unknown_parameter(key: str) -> InitErrorDetails:
    close = difflib.get_close_matches(key, PARAMETERS, n=1)
    fix = f"Did you mean `{close[0]}`?" if close else f"Use one of: {', '.join(PARAMETERS)}."
    return _problem((key,), "unknown_parameter", f"`{key}` is not a gate parameter.", fix, key)


def _rule_problems(key: str, rule: GateRule, spec: ParameterSpec) -> list[InitErrorDetails]:
    wrong = [
        kind for kind in _LIMIT_FIELDS if kind != spec.limit and rule.limit_value(kind) is not None
    ]
    if wrong:
        fix = f"`{key}` takes `{spec.limit}`."
        return [
            _problem((key, kind), "wrong_limit", f"`{key}` does not take `{kind}`.", fix, kind)
            for kind in wrong
        ]
    value = rule.limit_value(spec.limit)
    if value is None:
        return [
            _problem((key,), "missing_limit", f"`{key}` has no limit.", f"Add `{spec.limit}`.", key)
        ]
    problems: list[InitErrorDetails] = []
    if value < spec.low or (spec.high is not None and value > spec.high):
        upper = f" and at most {spec.high:g}" if spec.high is not None else ""
        problems.append(
            _problem(
                (key, spec.limit),
                "limit_range",
                f"`{spec.limit}` is out of range for `{key}`.",
                f"Use a value of at least {spec.low:g}{upper}.",
                value,
            )
        )
    if key in _ALWAYS_HOLD and rule.on_fail != "hold":
        problems.append(
            _problem(
                (key, "on_fail"),
                "always_hold",
                f"`{key}` cannot be downgraded.",
                f"`{key}` must be `hold`.",
                rule.on_fail,
            )
        )
    return problems


def list_parameters_in_schema(schema: dict[str, Any]) -> None:
    """Name every catalogue key in a generated gate JSON Schema so editors can complete them.

    Applied after generation, once `$defs/GateRule` exists to point at.
    """
    parameters = schema["properties"]["parameters"]
    parameters["properties"] = {key: {"$ref": "#/$defs/GateRule"} for key in PARAMETERS}
    parameters["additionalProperties"] = False


class Gate(CovenanceModel):
    """The whole `gate.yaml` file."""

    version: int
    parameters: Annotated[dict[str, GateRule], Field(min_length=1)]

    @field_validator("parameters")
    @classmethod
    def _known_parameters(cls, parameters: dict[str, GateRule]) -> dict[str, GateRule]:
        problems: list[InitErrorDetails] = []
        for key, rule in parameters.items():
            spec = PARAMETERS.get(key)
            if spec is None:
                problems.append(_unknown_parameter(key))
            else:
                problems.extend(_rule_problems(key, rule, spec))
        if problems:
            raise ValidationError.from_exception_data("Gate", problems)
        return parameters
