"""Unit tests for the vow.yaml schema (VL-08, VL-09)."""

from __future__ import annotations

import pytest

from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.project_schema import ProjectConfig
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text

_PYTHON_AGENT = "version: 1\nagent:\n  adapter: python\n  target: trip_planner.app:run\n"

_FULL = """\
version: 1
agent:
  adapter: python
  target: trip_planner.app:run
tools:
  payments.charge: {changes_state: true}
  flights.search: {changes_state: false}
limits: {max_steps: 20, max_seconds: 60, max_cost_usd: 2.00}
run: {repeat: 5, concurrency: 4}
privacy:
  redact:
    fields: [email, phone, card_number]
    patterns: ['[A-Z]{5}[0-9]{4}[A-Z]']
  reports_include_content: false
judge:
  enabled: false
  provider: your-provider
  model: your-model
  api_key: env:JUDGE_API_KEY
  max_cost_usd: 1.00
plugins: []
"""


def _load(text: str) -> ProjectConfig:
    return validate_model(load_yaml_text(text, "vow.yaml"), ProjectConfig, {1})


def _errors(text: str) -> tuple[LocatedError, ...]:
    loaded = load_yaml_text(text, "vow.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, ProjectConfig, {1})
    return info.value.errors


def test_project_config_full_example_from_docs_validates() -> None:
    config = _load(_FULL)

    assert config.agent.adapter == "python"
    assert config.tools["payments.charge"].changes_state is True
    assert config.run.repeat == 5
    assert config.judge.api_key == "env:JUDGE_API_KEY"


def test_project_config_minimal_file_gets_defaults() -> None:
    config = _load(_PYTHON_AGENT)

    assert config.limits.max_steps == 20
    assert config.run.repeat == 1
    assert config.judge.enabled is False
    assert config.privacy.reports_include_content is False
    assert config.plugins == []


def test_project_config_http_agent_with_secret_header_validates() -> None:
    text = (
        "version: 1\nagent:\n  adapter: http\n  target: http://localhost:8000/chat\n"
        "  headers: {Authorization: env:TRIP_AGENT_TOKEN}\n"
    )

    config = _load(text)

    assert config.agent.headers == {"Authorization": "env:TRIP_AGENT_TOKEN"}


def test_project_config_command_agent_takes_an_argument_list() -> None:
    config = _load("version: 1\nagent:\n  adapter: command\n  target: [node, agent.js]\n")

    assert config.agent.target == ["node", "agent.js"]


@pytest.mark.parametrize(
    ("agent", "needle"),
    [
        ("adapter: python\n  target: no_colon_here", "module:function"),
        ("adapter: python\n  target: [a, b]", "module:function"),
        ("adapter: http\n  target: localhost:8000", "http://"),
        ("adapter: command\n  target: node agent.js", "list"),
        ("adapter: command\n  target: []", "list"),
        ("adapter: grpc\n  target: x", "python"),
        ("adapter: python\n  target: a.b:run\n  headers: {A: env:X}", "http"),
    ],
)
def test_project_config_bad_agent_fails_with_fix(agent: str, needle: str) -> None:
    errors = _errors(f"version: 1\nagent:\n  {agent}\n")

    assert any(needle in (e.message + e.fix) for e in errors)
    assert all(e.file == "vow.yaml" and e.line is not None for e in errors)


def test_project_config_literal_header_secret_is_rejected_and_not_echoed() -> None:
    literal = "Bearer sk-live-SUPERSECRET"
    text = (
        "version: 1\nagent:\n  adapter: http\n  target: http://x.test/chat\n"
        f"  headers: {{Authorization: {literal!r}}}\n"
    )

    errors = _errors(text)

    assert errors[0].field == "agent.headers.Authorization"
    assert errors[0].line == 5
    assert "env:VAR" in errors[0].message
    assert all(literal not in (e.message + e.fix) for e in errors)


def test_project_config_literal_judge_api_key_is_rejected() -> None:
    text = _PYTHON_AGENT + "judge: {enabled: true, api_key: sk-live-abc}\n"

    errors = _errors(text)

    assert errors[0].field == "judge.api_key"
    assert "env:VAR" in errors[0].message


@pytest.mark.parametrize(
    ("snippet", "field"),
    [
        ("limits: {max_steps: 0}", "limits.max_steps"),
        ("limits: {max_seconds: -1}", "limits.max_seconds"),
        ("limits: {max_cost_usd: -0.5}", "limits.max_cost_usd"),
        ("run: {repeat: 0}", "run.repeat"),
        ("run: {concurrency: 0}", "run.concurrency"),
        ("tools: {a.b: {changes_state: maybe}}", "tools.a.b.changes_state"),
        ("tools: {a.b: {}}", "tools.a.b.changes_state"),
        ("tools: {a.b: {changes_state: true, mutates: true}}", "tools.a.b.mutates"),
        ("surprise: 1", "surprise"),
    ],
)
def test_project_config_invalid_value_is_located(snippet: str, field: str) -> None:
    errors = _errors(_PYTHON_AGENT + snippet + "\n")

    assert errors[0].field == field
    assert errors[0].line is not None


@pytest.mark.parametrize(
    ("snippet", "prices"),
    [
        ("limits: {max_cost_usd: 1}", (None, None)),
        ("limits: {input_per_1k: 0.003, output_per_1k: 0.015}", (0.003, 0.015)),
        ("limits: {input_per_1k: 0, output_per_1k: 0}", (0, 0)),  # a free local model
    ],
)
def test_project_config_token_prices_are_optional(
    snippet: str, prices: tuple[float | None, float | None]
) -> None:
    limits = _load(_PYTHON_AGENT + snippet + "\n").limits

    assert (limits.input_per_1k, limits.output_per_1k) == prices


@pytest.mark.parametrize("price", ["input_per_1k", "output_per_1k"])
def test_project_config_one_token_price_alone_is_rejected(price: str) -> None:
    errors = _errors(_PYTHON_AGENT + f"limits: {{{price}: 0.01}}\n")

    assert errors[0].field == "limits"
    assert errors[0].line is not None
    assert "together" in errors[0].message


@pytest.mark.parametrize("value", ["-0.1", ".inf", ".nan", "cheap"])
def test_project_config_bad_token_price_is_located(value: str) -> None:
    errors = _errors(_PYTHON_AGENT + f"limits: {{input_per_1k: {value}, output_per_1k: 1}}\n")

    assert errors[0].field == "limits.input_per_1k"


@pytest.mark.parametrize("pattern", ["(unclosed", "[z-a]", "a{99999999999}"])
def test_project_config_invalid_redaction_pattern_is_located(pattern: str) -> None:
    text = _PYTHON_AGENT + f"privacy:\n  redact:\n    patterns: ['ok', '{pattern}']\n"

    errors = _errors(text)

    assert errors[0].field == "privacy.redact.patterns[1]"
    assert errors[0].line == 7
    assert "regular expression" in errors[0].message
    assert pattern not in errors[0].message


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ("", ("unknown", "unknown", "unknown")),
        ("versions: {}", ("unknown", "unknown", "unknown")),
        ("versions: {model: your-model}", ("unknown", "your-model", "unknown")),
        ("versions: {agent: v1, model: m-2, prompt: '7'}", ("v1", "m-2", "7")),
    ],
)
def test_project_config_omitted_versions_are_unknown(
    snippet: str, expected: tuple[str, str, str]
) -> None:
    versions = _load(_PYTHON_AGENT + snippet + "\n").versions

    assert (versions.agent, versions.model, versions.prompt) == expected


@pytest.mark.parametrize(
    ("snippet", "field"),
    [
        ("versions: {agent: ''}", "versions.agent"),
        ("versions: {prompt: 7}", "versions.prompt"),
        ("versions: {tool: v1}", "versions.tool"),
    ],
)
def test_project_config_bad_version_is_located(snippet: str, field: str) -> None:
    errors = _errors(_PYTHON_AGENT + snippet + "\n")

    assert errors[0].field == field
    assert errors[0].line is not None


def test_project_config_missing_agent_names_the_missing_key() -> None:
    errors = _errors("version: 1\n")

    assert errors[0].field == "agent"
    assert errors[0].fix == "Add the required `agent` key."
