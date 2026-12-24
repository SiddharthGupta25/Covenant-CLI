# Contributing to Covenance

Thanks for helping. Contributions are accepted under the [Apache License 2.0](LICENSE): by opening a pull request you agree your work is licensed under it, as described in section 5 of the license.

By taking part you also agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Setup

```bash
git clone git@github.com:SiddharthGupta25/Covenance-CLI.git
cd Covenance-CLI
uv sync
```

Python 3.11+ and [uv](https://docs.astral.sh/uv/) are required.

## Before you open a pull request

All four must pass:

```bash
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy --strict src tests
```

CI runs Linux and Windows, so code must work on both: use `pathlib.Path`, open text files with `encoding="utf-8"`, pass subprocess arguments as lists with `sys.executable`, and skip POSIX-only tests with `pytest.mark.skipif`.

## Guidelines

- **One issue, one branch, one PR.** Name branches `<issue>-<topic>`.
- **Layers point inwards:** CLI → services → core. `core/` must not import from services, the CLI or adapters (a test enforces this).
- **Type everything public** and add short docstrings. No bare `except`, no silent failures.
- **Test your change** with pytest, in Arrange-Act-Assert form, named `test_<unit>_<scenario>_<expected_outcome>`, with `parametrize` for edge cases. Tests must be fast, offline and use `tmp_path`.
- **Keep it small.** Don't add dependencies or abstractions the change doesn't need.
- **Output rules:** stdout carries machine-readable output only; logs go to stderr. Never store secrets, and never claim legal or regulatory compliance in output.

## Reporting bugs and ideas

Open a GitHub issue with the command you ran, what you expected and what happened. For security problems, follow [SECURITY.md](SECURITY.md) instead.
