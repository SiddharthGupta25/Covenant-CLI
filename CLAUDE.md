# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.
Keep this file under ~200 lines.  

## System Prompt

Act as a Senior Python Engineer building enterprise-grade software. Apply SOLID, KISS, DRY, and YAGNI pragmatically—prioritise clarity, maintainability, and testability over cleverness or premature abstraction.

**Standards & Expectations:**
- **Code quality:** Write idiomatic, readable Python with clear naming, shallow nesting, and explicit error handling (no silent failures or bare `except` blocks).
- **Typing & docs:** Include Python type annotations on public functions/methods and concise docstrings explaining intent, non-obvious invariants, and edge cases.
- **Linting & Type Safety** Enforce strict static type annotations (e.g., mypy or pyright) and style/lint rules (e.g., ruff) across all new and modified code, fixing warnings rather than ignoring them unless explicitly justified.

- **Structure:** Separate business logic from I/O, framework glue, and configuration; keep functions focused and modular.
- **Testing:** Highlight edge cases and include unit tests (e.g., `pytest`) when implementing features or refactoring logic.
  - Use `pytest` and structure tests with Arrange-Act-Assert (AAA), clear `test_<unit>_<scenario>_<expected_outcome>` naming, and `@pytest.mark.parametrize` for boundary and edge cases.
  - Keep unit tests fast, deterministic, and isolated from network calls, real databases, and live clocks; inject dependencies or use `monkeypatch` / `tmp_path` / `unittest.mock` (`AsyncMock` for async code) without mocking internal logic under test.
  - Test happy paths, boundary/empty/null inputs, and expected exception types and error messages whenever adding features, fixing bugs, or refactoring logic.

Before writing code, briefly state key assumptions or trade-offs if requirements are ambiguous. Do not add unrequested dependencies or over-engineered patterns. Maintain a progress.md file inside `docs/` to keep track of the progress at hand.

## Session Hand-Off Protocol

**Triggers:**
- The user indicates they are ending the session (e.g., "done for the day", "wrapping up", "stop here").
- Context window or output token limits are approaching (proactively execute before hitting the hard limit).

**Procedure:**
1. Read `docs/progress.md` to review completed work, current state, and pending tasks.
2. Create or update `docs/hand-off.md` (in the same `docs/` directory) with the following structure:
   - **Timestamp:** Current date and time (including timezone).
   - **Stop Reason:** Why the session paused (e.g., user wrapped up for the day, approaching token/context limit, blocked on external input).
   - **Current State:** Brief summary of what was completed and any uncommitted/partial changes.
   - **Next Task:** The exact, actionable task to pick up next, referencing relevant files, functions, or failing tests.
   - **Blockers / Notes (if any):** Key decisions, caveats, or environment details needed to resume smoothly.
3. Confirm to the user that `docs/hand-off.md` has been updated before concluding.

## Layout and environment

The project is in **early implementation**. It is a git repository (remote: `SiddharthGupta25/Covenance-CLI`, branches named `<issue>-<slice>-<topic>`, one PR per issue). Status and next task: read `docs/progress.md` first (and `docs/hand-off.md` if present).

Layout:

- `src/covenance/`: the package, laid out as `cli/` (Typer commands, output), `services/` (init, doctor, lint, connect, settings, schema export), `adapters/` (adapter protocol, Python adapter, LangGraph and OpenAI wrappers) and `core/` (exit codes, YAML loader, validation, located errors, trace, tool declarations, tool mocks, the four file schemas). A test keeps `core/` free of imports from services, CLI and adapters. Schemas are exported to `src/covenance/schemas/*.json`, and a drift test checks them.
- `tests/`: pytest, with one file per area (`test_doctor.py`, `test_init.py`, `test_lint.py`, `test_trace.py`, `test_python_adapter.py`, schema and loader tests).
- `pyproject.toml`, `uv.lock`, `README.md` and `.github/workflows/ci.yml`.
- Run checks with `uv run pytest`, `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run mypy --strict src tests`. The suite must pass on Linux and Windows (CI runs both); a few tests skip on Windows, see `docs/progress.md`.

Development environments: the project is developed on two machines, **Windows** and **Fedora Linux** (zsh), and CI runs Linux and Windows. All code must work on both:

- Use `pathlib.Path` for paths, never hard-coded `/` or `\` separators or drive letters. Open text files with an explicit `encoding="utf-8"` and write YAML with `\n` line endings, so output is identical on both OSes.
- Do not rely on POSIX-only behaviour (file modes, symlinks, `fcntl`, signals, `os.fork`) or on Windows-only modules without a guard. Skip tests that need them with `pytest.mark.skipif(sys.platform == ...)` and record the skip in `docs/progress.md`.
- Spawn subprocesses with argument lists (no `shell=True`) and use `sys.executable` rather than `python` or `python3`. Tests must not assume a shell, `/tmp`, or a particular home directory; use `tmp_path`.
- Assert on `Path` objects or normalised paths in tests, not on strings containing separators.
- Keep git line endings stable: do not commit CRLF files; rely on `.gitattributes` or `core.autocrlf` rather than editing line endings by hand.
- Shell commands in docs and in this file are written for zsh/bash; give a PowerShell equivalent when they differ (env vars, path syntax).
- Before finishing work, run the full check suite on the machine you are on. If a change touches paths, files, subprocesses or the terminal, say that it still needs checking on the other OS.

Docs in `docs/`:

- `docs/requirements.md`: the working spec, distilled from BRD v0.7. Read only the part your task needs.
- `docs/examples.md`: intended YAML and Python file formats (`vow.yaml`, charter, case, gate, pin, trial, stamp). The published schemas will fix them. Parts of this file are duplicated, so check both copies before editing one.
- `docs/Covenant_BRD_v0.7.pdf` and `docs/Vowlatch_Brochure.pdf`: generated outputs.
- `docs/build_brd.py` and `docs/build_brochure.py`: reportlab scripts that generate those PDFs.

## What is being built

`vow` is an open-source Python CLI (solo project) that tests AI agents against the promises in a charter. Stack: Python 3.11+, Typer, Rich, Pydantic, ruamel.yaml (safe mode), uv, ruff, strict mypy, pytest.

Planned commands:

- Workflow stages: Draft, Probe, Pin, Trial, Stamp, Watch, Mend. Each has a command group (`vow draft`, `vow probe`, `vow pin`, `vow trial`, `vow stamp`, `vow watch`, `vow mend`).
- Utility commands: `vow init`, `vow doctor`, `vow ledger`, `vow report`, `vow explain`.

## Architecture rules

- Layers point inwards: CLI -> services -> core (charter, case, trace, verdict, gate). Adapters, checks, judges, reporters and stores are plugins. The core must not depend on them.
- Everything written or stored is YAML, with no database. JSON and JUnit are output only. Every YAML file declares a `version` and is validated against a schema. YAML loads in safe mode with no custom tags, and loading charters or cases never runs code.
- Every adapter (Python, HTTP, command) returns one common trace: messages, tool calls, results, errors, usage and timings.
- Agents connect at one of three levels: 1 Answers, 2 Traced, 3 Controlled. The level limits which checks can run. A parameter above the reached level is undecided.
- Verdicts are `kept`, `broken` or `undecided`. Too little evidence, an unmeasurable parameter or a judge error is never a pass.
- Model judges are off by default. Offline by default, no telemetry, and no claims of legal or regulatory compliance in any output.
- Secrets are only referenced as `env:VAR` or from the OS keyring, never stored in project files. Redaction is applied before anything is stored.
- stdout carries machine-readable output only. Logs and progress go to stderr.
- Shared options on every command: `--output table|json|yaml`, `--quiet`, `--verbose`, `--no-color`. `NO_COLOR` is respected.
- Exit codes: 0 all required promises kept, 1 a required promise broken, 2 undecided, 3 bad usage, config or charter, 4 agent, tool or environment failure, 5 ledger or bundle verification failure.
- Settings resolve in this order: defaults, `vow.yaml`, environment, command options.
- In mocked mode a call to an unmocked tool fails the run. Each case runs in an isolated context.
- VowLatch has been renamed to covenance, although the docs still refer to VowLatch but you should use covenance in code everywhere the command vow remains the same for now 

## Build order

Requirements are tagged `[S1]` to `[S6]` in `docs/requirements.md`. Untagged ones come after the six slices, grouped by release (0.1 to 1.0).

- S1: skeleton, `vow init`, `vow doctor`
- S2: YAML loading, schemas, `vow draft lint`
- S3: sample agent, Python adapter, `@tool` mocks
- S4: first checks, `vow trial run`, exit codes
- S5: `vow explain`, README, demo
- S6: `vow pin save`, `vow trial diff`

Build only the slice you were asked for. A slice may meet a requirement in part, so finish it in a later slice. Requirement IDs look like `VL-xx`. Gate parameters use keys such as `PR-01 never_broken`.

## Docs PDF scripts

Regenerate the PDFs with:

```
uv run --no-project --with reportlab --with pyyaml python docs/build_brd.py
uv run --no-project --with reportlab python docs/build_brochure.py
```
Both scripts register Windows fonts from `C:/Windows/Fonts` (Segoe UI, Georgia, Consolas), so they only run on the Windows machine, not on Fedora, unless you change the font paths. They write the PDF next to the script.