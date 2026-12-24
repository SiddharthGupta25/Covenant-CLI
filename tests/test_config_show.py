"""`show_config`: every setting, with nothing secret in any row (VL-09, VL-10)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from covenant.core.exit_codes import UsageError
from covenant.core.located_error import ConfigError
from covenant.core.redaction import MASK, mask_url_passwords
from covenant.services.config_show import show_config

SECRET = "sk-very-secret-value"


def _project(root: Path, body: str) -> Path:
    text = f"version: 1\n{body}"
    (root / "vow.yaml").write_text(text, encoding="utf-8", newline="\n")
    return root


def _rows(root: Path, env: dict[str, str] | None = None) -> dict[str, tuple[Any, str]]:
    return {r["setting"]: (r["value"], r["source"]) for r in show_config(root, env or {})}


PYTHON_AGENT = "agent: {adapter: python, target: 'app:run'}\n"


@pytest.mark.parametrize(
    ("env", "state"),
    [({"MY_KEY": SECRET}, "set"), ({}, "not set"), ({"MY_KEY": "  "}, "not set")],
)
def test_show_config_env_secret_shows_reference_and_state(
    tmp_path: Path, env: dict[str, str], state: str
) -> None:
    _project(tmp_path, PYTHON_AGENT + "judge: {api_key: 'env:MY_KEY'}\n")

    rows = _rows(tmp_path, env)

    assert rows["judge.api_key"] == (f"env:MY_KEY ({state})", "vow.yaml")
    assert SECRET not in str(rows)


def test_show_config_secret_headers_and_keyring_reference(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "agent:\n  adapter: http\n  target: https://example.test/chat\n"
        "  headers: {Authorization: 'env:MY_KEY', X-Key: 'keyring:svc/key'}\n"
        "privacy: {redact: {fields: [Authorization], patterns: ['env']}}\n",
    )

    rows = _rows(tmp_path, {"MY_KEY": SECRET})

    # A reference is not a secret, so redaction rules leave it readable.
    assert rows["agent.headers.Authorization"][0] == "env:MY_KEY (set)"
    assert rows["agent.headers.X-Key"][0] == "keyring:svc/key"
    assert SECRET not in str(rows)


def test_show_config_redacts_other_values_by_field_and_pattern(tmp_path: Path) -> None:
    _project(
        tmp_path,
        PYTHON_AGENT + "judge: {provider: acme, model: tok-12345}\n"
        "versions: {prompt: hidden}\nlimits: {max_steps: 4}\n"
        "privacy: {redact: {fields: [provider, versions], patterns: ['tok-[0-9]+']}}\n",
    )

    rows = _rows(tmp_path)

    assert rows["judge.provider"][0] == MASK
    assert rows["judge.model"][0] == MASK
    assert rows["versions.prompt"][0] == MASK
    assert rows["limits.max_steps"][0] == 4


def test_show_config_masks_url_password_in_command_target(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "agent: {adapter: command, target: [node, 'postgres://bob:p@ss@db.test/x']}\n",
    )

    rows = _rows(tmp_path)

    assert rows["agent.target"][0] == ["node", f"postgres://bob:{MASK}@db.test/x"]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://u:pw@h.test/a", f"https://u:{MASK}@h.test/a"),
        ("https://:pw@h.test", f"https://:{MASK}@h.test"),
        ("https://h.test:8080/a@b", "https://h.test:8080/a@b"),
        ("https://user@h.test", "https://user@h.test"),
        ("app:run", "app:run"),
    ],
)
def test_mask_url_passwords(url: str, expected: str) -> None:
    assert mask_url_passwords(url) == expected


def test_show_config_imports_no_project_code_and_writes_nothing(tmp_path: Path) -> None:
    (tmp_path / "boom.py").write_text("raise SystemExit('imported')\n", encoding="utf-8")
    _project(
        tmp_path,
        "agent: {adapter: python, target: 'boom:run'}\nchecks: {local.x: 'boom:x'}\n",
    )
    before = sorted(tmp_path.rglob("*"))

    rows = _rows(tmp_path)

    assert rows["checks.local.x"] == ("boom:x", "vow.yaml")
    assert sorted(tmp_path.rglob("*")) == before


def test_show_config_without_vow_yaml_raises_usage_error(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="vow init"):
        show_config(tmp_path, {})


def test_show_config_invalid_file_raises_located_error(tmp_path: Path) -> None:
    _project(tmp_path, PYTHON_AGENT + "judge: {api_key: sk-very-secret-value}\n")

    with pytest.raises(ConfigError) as caught:
        show_config(tmp_path, {})

    assert "vow.yaml" in str(caught.value)
    assert SECRET not in str(caught.value)
