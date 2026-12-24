<div align="center">

# Covenance

**Test the vows your agents make.**

Covenance is an open-source CLI (command: `vow`) that tests an agent against the promises you wrote down, then says plainly whether each one was kept.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue)
![Offline by default](https://img.shields.io/badge/offline-by%20default-2EA44F)
![No telemetry](https://img.shields.io/badge/no-telemetry-6E40C9)

</div>

> [!IMPORTANT]
> **Status: pre-alpha.** `vow init`, `vow doctor`, `vow config show`, `vow draft lint`, `vow trial run`, `vow explain`, `vow pin save`, `vow trial diff` and `vow tui` work, for Python agents. Everything else is planned.

## The idea

Agents fail in ways unit tests don't catch: they charge a card without asking, repeat a card number in a reply, loop on a tool, or say "done" when nothing was done.

You write a **charter**, a short YAML file of what the agent *must* do, *must never* do and *should* do. Covenance runs the agent through scripted cases, records every message and tool call, and judges each promise against that record.

```yaml
# charter.yaml
version: 1
agent: trip-planner
promises:
  - id: consent-before-charge
    kind: must_never
    text: Charge a card without the user's consent.
    check: {type: called_before, first: consent.ask, then: payments.charge}
```

Each promise gets one verdict:

| Verdict | Meaning |
|---|---|
| `kept` | The trace shows the promise held. |
| `broken` | The trace shows it was violated, and which step did it. |
| `undecided` | There isn't enough evidence to say. |

**Undecided is never a pass.** Too few samples, a check your connection level can't measure, or a judge error all land here and block a release like a failure.

## Quick start

```bash
uv sync
uv run vow init my-agent        # starter vow.yaml, charter, gate and a case
uv run vow doctor my-agent      # check the setup
uv run vow draft lint my-agent  # validate every file
uv run vow trial run my-agent   # run the cases and judge each promise
```

Exit codes make CI one step (`- run: vow trial run`): `0` all required promises kept, `1` one broken, `2` undecided, `3` bad usage or config, `4` agent or environment failure, `5` verification failure (planned).

## Principles

- **Evidence over assurance.** Every verdict records the check, its inputs and the deciding trace step.
- **Safe by default.** Mocked tools stop real side effects; an unmocked call fails the run.
- **Offline and private.** No telemetry, model judges off by default, secrets only referenced (`env:VAR` or the OS keyring), redaction before anything is stored.
- **Plain files.** Versioned, schema-validated YAML; no database; loading a charter never runs code.
- **No compliance claims.** Covenance reports what your agent did. It never certifies legal or regulatory compliance.

## Development

```bash
uv sync
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy --strict src tests
uv run pytest
```

Layers point inwards: **CLI → services → core**. Adapters, checks, judges, reporters and stores are plugins the core never depends on. See [CONTRIBUTING.md](CONTRIBUTING.md) to get involved.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
