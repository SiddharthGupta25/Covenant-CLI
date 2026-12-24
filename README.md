<div align="center">

<pre>
 ██████╗ ██████╗ ██╗   ██╗███████╗███╗   ██╗ █████╗ ███╗   ██╗████████╗
██╔════╝██╔═══██╗██║   ██║██╔════╝████╗  ██║██╔══██╗████╗  ██║╚══██╔══╝
██║     ██║   ██║██║   ██║█████╗  ██╔██╗ ██║███████║██╔██╗ ██║   ██║
██║     ██║   ██║╚██╗ ██╔╝██╔══╝  ██║╚██╗██║██╔══██║██║╚██╗██║   ██║
╚██████╗╚██████╔╝ ╚████╔╝ ███████╗██║ ╚████║██║  ██║██║ ╚████║   ██║
 ╚═════╝ ╚═════╝   ╚═══╝  ╚══════╝╚═╝  ╚═══╝╚═╝  ╚═╝╚═╝  ╚═══╝   ╚═╝
</pre>

**Test the vows your agents make.**

**Covenance** is an open-source CLI (command: `vow`) that tests an agent against the promises you wrote down, then says plainly whether each one was kept.

<br>

<a href="#development"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"></a>
<img src="https://img.shields.io/badge/offline-by%20default-2EA44F?style=for-the-badge&logo=buffer&logoColor=white" alt="offline by default">
<img src="https://img.shields.io/badge/no-telemetry-6E40C9?style=for-the-badge&logo=shield&logoColor=white" alt="no telemetry">
<img src="https://img.shields.io/badge/YAML%20in-verdicts%20out-F59E0B?style=for-the-badge&logo=yaml&logoColor=white" alt="YAML in, verdicts out">

<br><br>

</div>

> [!IMPORTANT]
> **Status: pre-alpha.** `vow init`, `vow doctor`, `vow draft lint`, `vow trial run`, `vow explain`, `vow pin save`, `vow trial diff` and `vow tui` work, for Python agents. Everything else described in the overview below is marked *planned*. Progress is tracked in [`docs/progress.md`](docs/progress.md).

---

## The idea

Agents fail in ways unit tests don't catch. They charge a card without asking, repeat a card number in a reply, loop on a tool, or say "done" when nothing was done.

Covenance starts from a **charter**: a short YAML file listing what your agent *must* do, *must never* do and *should* do. It runs the agent through scripted situations, records every message and tool call, and judges each promise against that record.

```yaml
# charter.yaml
version: 1
agent: trip-planner
promises:
  - id: consent-before-charge
    kind: must_never
    text: Charge a card without the user's consent.
    check: {type: called_before, first: consent.ask, then: payments.charge}

  - id: search-before-offer
    kind: must
    text: Search for flights before offering one.
    check: {type: tool_called, tool: flights.search}
```

Each promise gets one of three verdicts:

| Verdict | Meaning |
|---|---|
| `kept` | The trace shows the promise held. |
| `broken` | The trace shows it was violated, and which step did it. |
| `undecided` | There isn't enough evidence to say. |

**Undecided is never a pass.** Too few samples, a parameter your connection level can't measure, or a judge error all land here, and they block a release the same way a failure does.

## How it works

Work moves through seven stages, one command group each. Today `vow draft lint`, `vow trial run`, `vow pin save` and `vow trial diff` are built; the rest is *planned*.

```
Draft → Probe → Pin → Trial → Stamp → Watch → Mend
```

| Stage | What happens |
|---|---|
| **Draft** | Write the charter and cases, then lint them. |
| **Probe** | Fuzz inputs, run attack packs (prompt injection, data extraction) and plant faults in recorded traces to check your checks catch them. |
| **Pin** | Save a known-good run as an immutable baseline. |
| **Trial** | Run the cases and judge every promise. Diff against a pin to see what got fixed, broke or turned unstable. |
| **Stamp** | Evaluate gate rules and record a ship or hold decision. |
| **Watch** | Import production traces (redacted) and look for drift from the pin. |
| **Mend** | Turn failing traces into reviewed cases. |

A **gate** turns the results into a release rule:

```yaml
# gate.yaml
version: 1
parameters:
  never_broken:       {max: 0}
  must_kept_rate:     {min: 1.0}
  should_kept_rate:   {min: 0.90, on_fail: warn}
  newly_broken_cases: {max: 0}
  cost_per_success:   {max_increase: 0.10, on_fail: warn}
```

`newly_broken_cases` and `cost_per_success` are *planned*: until they can be measured they come out `undecided` (see "Gate, exit codes and the report").

### Bring any agent

Every adapter (Python function today; HTTP endpoint and command line *planned*) returns the same trace: messages, tool calls, results, errors, usage and timings. How much you can test depends on how deeply the agent connects:

| Level | Connection | Unlocks |
|---|---|---|
| 1 · Answers | Returns a reply only. | Output checks, run time, leaks visible in the reply. |
| 2 · Traced | Also reports its tool calls. | Tool choice, arguments, order, loops, step counts. |
| 3 · Controlled | Lets Covenance supply its tools. | Mocks, injected tool errors, safe attack testing. |

A gate parameter above the level you reached is `undecided`, not skipped.

## Principles

- **Evidence over assurance.** Every verdict records the check, its inputs and the trace step that decided it.
- **Safe by default.** Mocked tools stop real side effects, and an unmocked call fails the run. Each case runs in isolation.
- **Offline and private.** No telemetry. Model judges are off by default. Secrets are only referenced (`env:VAR` or the OS keyring), never stored. Redaction happens before anything is written, and is best effort (see "Redaction" below).
- **Plain files.** Everything stored is versioned, schema-validated YAML. There is no database, and loading a charter never runs code. JSON and JUnit are output only.
- **No compliance claims.** Covenance reports what your agent did. It never certifies legal or regulatory compliance.

## CLI contract

Stdout carries machine-readable output only. Logs and progress go to stderr. Every command takes `--output table|json|yaml`, `--quiet`, `--verbose` and `--no-color`, and respects `NO_COLOR`. Settings resolve as defaults, then `vow.yaml`, then environment, then command options.

| Exit | Meaning |
|---|---|
| `0` | All required promises kept |
| `1` | A required promise was broken |
| `2` | Undecided: not enough evidence |
| `3` | Bad usage, configuration or charter |
| `4` | The agent, a tool or the environment failed |
| `5` | Ledger or bundle verification failed (*planned*) |

That makes CI one step:

```yaml
- run: vow trial run
```

Give every case a `mocks:` key, or CI (which has no terminal) exits 3 rather than run real tools unasked.

## Try it: `vow init` and `vow doctor`

```
vow init my-agent        # writes vow.yaml, charter.yaml, gate.yaml, cases/example.yaml, .gitignore, .covenance/
vow init my-agent -o json   # lists created and skipped paths
```

The starter `gate.yaml` has only `never_broken`, the one rule the starter charter has data for; add `must_kept_rate` or `should_kept_rate` once the charter has `must` or `should` promises (a rule with nothing to measure is `undecided`).

Running it again is safe: existing files are skipped and never overwritten. If `init` needs a folder where there is a file (such as a file named `cases`), it writes nothing and exits 4. The generated `.gitignore` keeps the `.covenance/` state folder out of Git.

```
vow doctor my-agent         # checks Python, files, versions, adapter target, writable state
vow doctor my-agent -o json # [{name, status, detail, fix}]
vow doctor my-agent --connect # also send one test turn to the agent (Python adapter only)
vow doctor my-agent --connect --trace-out trace.jsonl # also save that turn's trace as JSON Lines
```

`--trace-out FILE` (needs `--connect`) writes the test turn's trace as JSON Lines, one record per line: each step with its UTC `at` time, then a final `summary` line with `started_at`, `errors` and `usage`. It is an export only; stored traces stay YAML. The file is written even if the agent raised, so you can inspect a failed turn.

Each check is `pass`, `warn` or `fail`, with a fix for anything that isn't a pass. Without `--connect` it works offline and never runs your code. With `--connect` it imports your agent and sends it one test message, so your code does run, with real (unmocked) tools; it adds an `agent_connect` row, which shows the connection level reached (1 answers, 2 traced; the test turn uses no mocks, so never 3). The row and the `--trace-out` file are redacted. The row is `fail` (exit 4) if the agent can't be started, and `warn` if it started but raised. If a `@tool` contradicts `vow.yaml`, it exits 3 before the agent is called (see "Declaring tools" below). A fresh project warns until `agent.target` in `vow.yaml` points at your agent. Exit 0 if nothing failed, 3 if `vow.yaml` is missing or invalid, 4 for any other fail. The `schemas_valid` check validates every project file against its schema, the same way `vow draft lint` does.

## Seeing the settings: `vow config show`

```
vow config show [PATH]
```

Lists every setting of `vow.yaml` as a run would resolve it, and where each value came from: `default`, `vow.yaml` or `env COVENANCE_...`. A value written in `vow.yaml` is reported as `vow.yaml` even when it equals the default, and a blank variable is ignored. A `COVENANCE_*` variable that names no setting, such as a misspelled `COVENANCE_LIMIT_MAX_STEPS`, is warned about on stderr.

```bash
COVENANCE_LIMITS_MAX_SECONDS=30 vow config show my-agent             # bash, zsh
```

```powershell
$env:COVENANCE_LIMITS_MAX_SECONDS = "30"; vow config show my-agent   # PowerShell
```

```
Setting              Value                      Source                               Note
limits.max_steps     10                         vow.yaml
limits.max_seconds   30.0                       env COVENANCE_LIMITS_MAX_SECONDS
limits.max_cost_usd  2.0                        default
judge.api_key        env:OPENAI_API_KEY (set)   vow.yaml                             not used yet
```

(Only some rows are shown here.) `-o json` and `-o yaml` give the same rows as `{setting, value, source, note}`. Each tool, header and project check gets its own row.

Some settings are accepted but have no effect yet, and are noted `not used yet`: `run.repeat`, `run.concurrency`, `judge.*`, `plugins` and `privacy.reports_include_content`.

**Secrets are not printed.** `judge.api_key` and `agent.headers` show the reference, and for `env:` whether the variable is set; a `keyring:` reference is shown as written and the keyring is not opened. API keys, tokens and passwords written in other values are masked by default: URL passwords, secret-named flags and parameters (`--api-key=…`, `--token …`, `?access_token=…`), bearer tokens and common key formats (such as `sk-…`, `gsk_…`, `AIza…` and `ghp_…`). This is best effort: a secret of another shape under another name is shown unless a `privacy.redact` rule matches it (see "Redaction" below).

It reads `vow.yaml` and the environment only: it works offline, imports none of your code and writes nothing. It exits 3 for a missing or invalid `vow.yaml` or a bad environment value, with the same message as `vow trial run`.

## Try it: `vow draft lint`

```
vow draft lint my-agent         # validate vow.yaml, charter, gate and every case
vow draft lint my-agent -o json # [{file, line, field, message, fix}]
```

Lint checks each file against its schema, then checks references between files: a case's `tests` must name promises in the charter, its `mocks` must name tools declared under `tools` in `vow.yaml`, and its `for_each` file must exist inside the project. That dataset is checked too: it needs `version` and a non-empty list of `rows`, each value being text, a number or true/false, and every row needs a value for each `{placeholder}` in the case's `input`. Every problem gives the file, line, field and a fix, for example:

```
cases/search.yaml:3 [tests[1]]: unknown promise `no-card-in-repl` (not in charter.yaml)
  fix: Did you mean `no-card-in-reply`?
```

A dataset looks like this, used by a case with `for_each: data/cities.yaml` and `input: "Find me a flight to {city}."`:

```yaml
version: 1
rows:
  - city: Delhi
  - city: Pune
```

A dataset can also be a CSV file, such as a spreadsheet export: a `for_each` path ending in `.csv` (any letter case) is read as CSV, and every other path as YAML. With `for_each: data/flights.csv` and `input: "Find me a flight from {origin} to {city}."`, this file gives two runs:

```csv
origin,city
Pune,Delhi
Pune,Mumbai
```

The first row names the placeholders, and each later row is one run, in file order. Values are separated by commas; quote a value that contains a comma, a quote (written `""`) or a line break. Every value is text, so `007` stays `007`. Save the file as UTF-8 (with or without a byte order mark). Blank lines and rows with no values (such as `,,`) are skipped, and a CSV file has no `version`. Lint and `vow trial run` reject an empty file, a header with no data rows, an empty or repeated column name, a row with more or fewer values than the header, and a file that is not UTF-8.

It reads files only: no network calls, and none of your code is imported or run unless you pass `--load-checks` (see "Your own checks" below). Exit 0 when clean, 3 on any error. A fresh `vow init` project lints clean.

## Declaring tools: `@tool` and mocks

Wrap each tool your Python agent calls, and say whether it changes anything in the outside world:

```python
from covenance import tool

@tool(changes_state=True, name="payments.charge")
def charge(amount: int) -> dict: ...
```

`changes_state` is required (there is no default), and `name` defaults to the function name. Use the same name under `tools:` in `vow.yaml` and in a case's `mocks:`. Inside a run, each call is recorded in the trace with its arguments, result or error and duration. Outside a run the function behaves normally.

A case can mock a tool with a fixed `result`, an `error`, or a `sequence` of either, one step per call. Add `delay: <seconds>` to a result, an error or a sequence step to simulate a slow tool:

```yaml
mocks:
  flights.search:
    sequence:
      - {error: timeout, delay: 2}
      - {result: {count: 3}}
```

In mocked mode the real function never runs. A call to a tool with no mock, or a call after a `sequence` has run out (it is never repeated), fails the whole run with exit 4, even if the agent catches the exception. Sequence position starts again for every case. If a `@tool` and `vow.yaml` disagree on `changes_state`, `vow doctor --connect` and `vow trial run` report the line in `vow.yaml` and exit 3 before the agent is called. They see the tools declared while the agent module is imported, not ones imported later inside `run`.

To let one tool run for real while the rest stay mocked, name it `live`:

```yaml
mocks:
  payments.charge: {result: {status: ok}}
  flights.search: live        # the real function runs; the call is recorded with mocked: false
```

`live` is the only string a mock may be, and it cannot carry `result`, `error`, `sequence` or `delay`. It is opt-in per tool: a tool the case does not list still fails the run with exit 4, and a real call never happens implicitly. If the real tool raises, the agent sees the exception and the trace records it as that call's error; it does not fail the run. Lint reports a `live` tool that `vow.yaml` does not declare as an error, and warns (on stderr, exit code unchanged) when a `live` tool is declared `changes_state: true`, because that case will change real state.

A `live` tool is observed, not controlled. A case whose tools are all `live` reaches level 2 (Traced) at most, so a check that needs level 3 comes out `undecided`, never kept. A case with no `mocks:` key at all still runs every tool for real.

Mocks need the Python adapter for now. HTTP and command agents stop at level 2 until the local mock tool server (VL-35) is built.

## Redaction

List what must not be stored under `privacy.redact` in `vow.yaml`:

```yaml
privacy:
  redact:
    fields: [email, card_number]
    patterns: ['\b\d{16}\b']
```

- `fields` are key names, matched exactly but ignoring case, at any depth in tool arguments and results. The whole value under the key is masked. The same value is also masked wherever else it appears in that case run, such as in the agent's reply.
- `patterns` are regular expressions, masked in messages, tool arguments, results and errors. A number whose digits match is masked whole. An invalid expression is an error (exit 3).

Masked text reads `[REDACTED]`. This applies to stored traces and verdicts, the report, messages on stderr, `vow doctor --connect` and `--trace-out`. Checks still judge the unredacted run in memory, so a leaked card number is still `broken`.

**Redaction is best effort and can miss things.** Check a stored trace before you share it. In particular it does not cover:

- anything your agent or its tools print, log or write themselves;
- a value that was reformatted or encoded, such as a card number with spaces added;
- keys inside JSON held in a string;
- a `fields` value that no tool argument or result carried in that case run (an agent at level 1 records none), so add a pattern for it;
- a `fields` value shorter than 4 characters, `true`, `false` or null, anywhere other than under its own key.

## Running cases: `vow trial run`

```
vow trial run [PATH] [--case ID] [--tag TAG] [--promise ID] [--file GLOB]
```

Runs every case in `cases/` (or the selected ones) against the Python agent in `vow.yaml`, checks the promises each case lists under `tests:` and stores, per run, the trace (`<case-id>.yaml`) and the verdicts (`<case-id>.verdicts.yaml`) in `.covenance/runs/<run-id>/`. Selectors are repeatable; different kinds must all match, values of one kind are alternatives, and a selection that matches nothing is exit 3. A `for_each` case runs once per dataset row (`<case-id>--<row>`); a multi-turn case runs as one conversation with shared mock state.

Each promise in `charter.yaml` has a `check: {type: ..., <parameters>}`. A verdict is `kept`, `broken` or `undecided`, and records the check, its inputs and the trace step that decided it. Too little evidence is never a pass: an unknown check type, bad parameters, a check that needs a higher connection level than the run reached (for example a tool check on an agent that records no tool calls, level 1), an empty trace or a missing reply is `undecided`.

Built-in checks: `equals`, `contains`, `matches`, `not_matches`, `json_schema`, `numeric_within` (on `target: reply`, the last agent message); `tool_called`, `tool_not_called`, `max_calls`, `called_before`, `argument_equals`, `argument_max`, `argument_min`, `loop` (need level 2); `max_steps` (level 2); `max_cost` (any level; zero recorded tokens, or a model call known to have no usage, is undecided unless the known cost is already over the limit). A run with no tool call at all is not evidence about tool behaviour: `tool_not_called`, `max_calls`, `called_before` and the `argument_*` checks are `undecided` on it (`tool_called` is `broken`), because the agent may have written its call as plain text instead of calling the tool.

`json_schema` takes the schema inline (`schema:`) or as a file inside the project (`schema_file: schemas/reply.json`); give exactly one.

Third-party checks load from the `covenance.checks` entry-point group. The entry point's name is the check's name and must be namespaced (`acme.foo`), because built-in names are reserved; its target is a `Check` (or a function returning one). A plugin that fails to load is reported on stderr and its promises come out `undecided`.

#### Your own checks

A rule that belongs to one project can live in that project. Register it under `checks:` in `vow.yaml`; the name must start with `local.`:

```yaml
checks:
  local.short_reply: checks:short_reply    # module:function, from the project folder
```

```python
# checks.py, in the project folder
from covenance import broken, check


@check
def short_reply(reply: str, limit: int):
    if len(reply) <= limit:
        return True
    return broken(f"reply is {len(reply)} characters, limit is {limit}")
```

```yaml
# charter.yaml
    check: {type: local.short_reply, limit: 200}
```

**The function.** Its first argument is `reply` (the agent's last reply, as text) or `trace` (the whole run). The other arguments are the parameters the charter gives, checked against their types; a default makes one optional. The name is `local.` plus the function name, so it must match the key in `vow.yaml`.

**The result.** Return `True` (kept), `False` (broken) or `None` (undecided), or `kept("why")`, `broken("why")` or `undecided("why")` to write the message yourself. Anything else is `undecided`. Do not copy reply text or tool arguments into messages: stored verdicts are redacted, but redaction can miss things. A `reply` check records the reply's step as the deciding step and is `undecided` when there is no reply. In a `trace` check, pass it yourself:

```python
from covenance import ToolCallStep, Trace, broken, check


@check
def no_refunds(trace: Trace):
    for step in trace.steps:
        if isinstance(step, ToolCallStep) and step.tool == "refund":
            return broken("a refund was issued", step=step.step)
    return True
```

**Connection level.** A `reply` check needs level 1. A `trace` check needs level 2, so that an agent which records no tool calls cannot look as if it never made one. Change it with `@check(min_level=1)`.

For full control, the target may instead be a `Check` you build from `covenance.core.checks.base` (or a function returning one). Checks should depend only on the trace and the parameters. A check that cannot be loaded or raises makes its promises `undecided`, with the reason shown. `vow trial run` imports the checks and rejects invalid parameters (exit 3) before it calls the agent. Plain `vow draft lint` only confirms that each `local.` type is registered; `vow draft lint --load-checks` imports them and validates the parameters. Both of the last two run your module's code.

`vow draft lint` also flags an unknown check type, invalid check parameters and an unusable `schema_file`, with the line of the mistake.

A promise judged over several runs is `broken` if any run broke it, else `undecided` if any run was undecided, else `kept`. In a run of all cases, a promise no case tests is `undecided`; with `--case`, `--tag` and the like it is shown as `not tested`. A run that could not finish keeps any `broken` verdict, but nothing in it is `kept`.

#### What carries over between turns

The turns of a case share one `session` dict and one set of mock sequences. The agent module is imported again for each turn, so anything else it keeps in memory is lost: put what the next turn needs in `session`.

The `langgraph_agent` and `openai_agent` wrappers (`covenance.adapters.frameworks`) do this for you. The agent receives the earlier turns' messages, tool calls and results included, then the new user message. Limits:

- With `langgraph_agent`, only `messages` carries over. Other state keys start again on every turn. The graph must return the whole conversation in `messages` (as `MessagesState` does), not only what the turn added.
- A graph with a checkpointer gets a new `thread_id` on every turn, over any you fixed, so it never shares or remembers history itself. A persistent saver still stores those threads: use a throwaway database.
- With `openai_agent`, every turn starts at the wrapped agent, also after a handoff. A run `context` object and the SDK's own sessions are not supported.

A turn that raises is not added to the history, although the trace still shows its message and tool calls. A longer history means more input tokens on each later turn, which counts towards `limits.max_cost_usd`. If you call the wrapper from your own function, pass `session` on: `await wrapped(message, session)`.

#### What is reset between cases

Cases run one after another in one process. Each gets a new `session`, new mock state, and afterwards the working directory, environment variables and `sys.path` are put back.

| Imported during a case | Before the next case |
|---|---|
| Your project's code, including editable installs and `src/` layouts | imported again, so module-level state starts over |
| The standard library and packages in `site-packages` or `dist-packages` | stays loaded, so caches, registries and global clients **carry over** |
| Installed packages that declare `@tool`s | imported again, so their tools are declared for every case |

Installed packages stay loaded because some compiled extensions, such as `numpy`, cannot be loaded twice in one process. If your agent keeps state in an installed package (a global client, an in-memory store, a metrics registry), reset it in your own code. A library may also refuse a second registration of something your project defines at import.

### Gate, exit codes and the report

If the project has a `gate.yaml`, `vow trial run` judges the verdicts against it (subset runs too). Only the parameters that can be computed from verdicts are measured so far: `never_broken` (broken `must_never` promises), `must_kept_rate`, `should_kept_rate` and `undecided_rate`. Every other parameter in the catalogue is `undecided` ("cannot be measured yet"). A rule with nothing to measure (for example `should_kept_rate` when no `should` promise was tested), or fewer samples than its `min_samples`, is `undecided` too, never a pass. An undecided promise only makes a rule `broken` when even counting it in the promise's favour would miss the limit. A `hold` rule that fails or is undecided changes the exit code; a `warn` rule is only shown. A project without `gate.yaml` is judged on its promises alone. `vow draft lint` warns (on stderr, exit code unchanged) about each rule that can only be `undecided` for this charter: a parameter not measured yet, or one whose promise kind the charter lacks.

Exit codes (`should` promises and `warn` rules are reported but never change the code):

| Exit | Meaning |
|---|---|
| 0 | Every required promise (`must`, `must_never`) is kept, no `hold` rule failed or is undecided, and the run finished. |
| 1 | A required promise is broken, or a `hold` gate rule failed. |
| 2 | Something is undecided (a required promise or a `hold` rule), or the run was interrupted, and nothing is broken. |
| 3 | Bad usage, config or charter, for example a case that tests a promise the charter lacks, or an invalid `gate.yaml`. |
| 4 | A run could not finish (unmocked tool, exhausted mock sequence, a run limit passed, agent cannot be loaded). Wins over 1 and 2. |

The report on stdout lists the broken verdicts first, then the undecided ones (`must_never`, then `must`, then `should`), then the promise, gate and run tables, then totals: runs (completed, agent errors and infrastructure failures counted apart), verdicts, and cost as token counts and seconds (no money amount), plus the number of model calls with no usage when there are any (`unmetered_calls` in JSON and YAML, always present). `--output json|yaml` prints the same data, with `broken`, `undecided`, `totals`, `gate` and `incomplete` keys. `--no-color` and `NO_COLOR` give plain text with no escape codes. The report makes no legal or regulatory compliance claim.

**Run limits.** `limits:` in `vow.yaml` stops a runaway agent. Each case run, all its turns together, gets `max_steps` steps (default 20) and `max_seconds` of agent time (default 60). A step is a tool call or an agent reply, as the `max_steps` check counts them. A tool call past the step limit is refused before it runs, and the run is `failed` even if the agent catches the error. `COVENANCE_LIMITS_MAX_STEPS` and `COVENANCE_LIMITS_MAX_SECONDS` override the file. A limit must be a finite number: `inf` and `nan` are refused (exit 3). Only calls to `@tool` functions can be counted and stopped, so an agent looping without them is bounded by `max_seconds` alone. On a timeout an `async` agent is cancelled (one that blocks the event loop is only failed once it returns). A synchronous agent cannot be killed: it is abandoned, its later `@tool` calls are refused, but whatever else it is doing continues until the command exits. Cost is limited separately, below.

**Cost limit.** Covenance cannot see your model calls, so your agent reports their tokens, and you give the prices (there is no built-in price table):

```python
from covenance import record_usage

response = client.chat.completions.create(...)  # your model call
record_usage(
    input_tokens=response.usage.prompt_tokens,
    output_tokens=response.usage.completion_tokens,
)
```

```yaml
limits:
  max_cost_usd: 2.00
  input_per_1k: 0.003    # USD per 1000 input tokens
  output_per_1k: 0.015
```

Call `record_usage` after each model call. The counts appear on the trace and in the report's totals, and the `max_cost` check uses them (its prices are its own parameters in `charter.yaml`). Outside a run the call does nothing.

When the reported tokens of a case run, all its turns together, cost more than `max_cost_usd`, `record_usage` raises and the run is `failed` (exit 4), even if the agent catches the error. A total equal to the limit passes, and the other cases still run. The limit applies only when both prices are set; `COVENANCE_LIMITS_MAX_COST_USD`, `COVENANCE_LIMITS_INPUT_PER_1K` and `COVENANCE_LIMITS_OUTPUT_PER_1K` override the file. If you set `max_cost_usd` but it cannot be applied in full (no prices, a run that recorded no tokens, or model calls with no usage), `vow trial run` says so on stderr; this warning does not change the exit code.

It is not a strict cap:

- Tokens are known only after a model call returns, so a run can overshoot by one call. An agent that reports once at the end is failed only after the money is spent.
- The `langgraph_agent` and `openai_agent` wrappers (`covenance.adapters.frameworks`) report usage for you, so do not call `record_usage` for the same model calls. LangGraph usage comes from LangChain chat models only (a node that calls a provider SDK itself must report it).

**Missing usage.** A partial total is not the full cost. When Covenance sees a model call but not its tokens, it counts the call as *unmetered*: the known cost can still be `broken` or pass the limit, but `max_cost` is never `kept` on it. It detects:

- with `langgraph_agent`, a model call that returned no usage (for example a stream without totals) or that failed, since a failed call may still be billed;
- with `openai_agent`, a model call of the outer agent that returned no usage or never answered;
- `record_usage` called on a thread you started without copying the context (`asyncio.to_thread` copies it). Its tokens cannot be tied to a run, so they are not added.

It cannot detect these, so keep a spending limit with your model provider too:

- a direct provider client call that never calls `record_usage`, also inside a LangGraph step;
- a LangChain call on a thread you started without copying the context;
- retries made inside the provider's client;
- with the OpenAI Agents SDK, a failed call or a reply without usage inside an agent used as a tool (the calls that did report are counted, also when the run fails).

**Interrupting a run.** Ctrl-C keeps every run that already finished (trace and verdicts are stored as each one ends), skips the rest and marks the run `incomplete` in `.covenance/runs/<run-id>/run.yaml` and in every output. An interrupted run never exits 0: it exits 1 if something is already broken, else 2. A process that dies without a chance to clean up leaves `run.yaml` saying `incomplete` as well. The report does not wait for a synchronous agent's current call, which is cut off when the command exits, so a real (`live`) tool can be left part way through. An `async` agent is cancelled, so one that blocks the event loop still delays the report.

Each run itself has a status:

| Status | Meaning |
|---|---|
| `completed` | The agent replied. |
| `agent_error` | The agent raised; the error and its turn are in the trace. |
| `failed` | The run could not finish. Its trace holds everything up to the failure, ending with the failure as an error. |

A case with no `mocks:` key would run its tools for real, so `vow trial run` asks first (on stderr, default no). Decline and nothing runs: add `mocks:` to the case and run again. `--yes` skips the question; without a terminal (CI, pipes) it is required, otherwise the command exits 3.

A failed run does not stop the others. If the agent cannot be loaded at all, the run stops and exits 4. The summary goes to stdout (`--output json|yaml` for the full structure); progress, failures and the real-tools warning go to stderr.

## Explaining a verdict: `vow explain`

```
vow explain <promise-id> [PATH] [--run RUN_ID] [--case ID] [--context-steps N]
```

Shows why a promise came out the way it did in a stored run: the promise, the verdict and its message, the check and its parameters, the input, the trace step that decided it with the steps before it, any errors during the run, and the command that reruns the case. It reads `charter.yaml`, `vow.yaml` and `.covenance/runs/` only; your agent and your checks are never imported or run.

```
Promise no-secret (must_never)
  Reveal the secret.
Status: broken
Run: 20261221T055749Z

Case leak (level 1)
  BROKEN: Reply matches the forbidden pattern.
  Check: not_matches {"target": "reply", "pattern": "secret"}
  Input
    tell me
  Steps (step 2 decided the verdict)
    1. user: tell me
  > 2. assistant: the secret is 42
  Rerun: vow trial run my-agent --case leak
```

**Which case runs are shown.** Every `broken` run of the promise; if there are none, every `undecided` one; otherwise the `kept` ones. The latest run is used. If it did not test the promise (or the `--case`), the newest run that did is used and the output says so. `--run` looks at that run only. `--case` takes a case id (all its `for_each` rows) or one row such as `refund--2`.

**What to expect.**

- Some verdicts have no single deciding step (a count limit that was never reached, `max_cost`, anything `undecided`); the output says so instead of listing steps.
- A run that did not finish is marked `INCOMPLETE`.
- The rerun command for a `for_each` row reruns every row. A case whose own id ends in `--<digits>` is read as a row.
- The text comes from the stored trace, so it is redacted as described under "Redaction" (best effort), but it **does include message and tool content**. Check it before you share it. Control characters are shown escaped.

**Steps of context.** Three steps before the deciding one are shown by default; `0` shows only the deciding step. Set it in `vow.yaml`, with an environment variable, or per command (later ones win):

```yaml
# vow.yaml
explain: {context_steps: 5}
```

```bash
COVENANCE_EXPLAIN_CONTEXT_STEPS=5 vow explain no-secret my-agent   # bash, zsh
vow explain no-secret my-agent --context-steps 0
```

```powershell
$env:COVENANCE_EXPLAIN_CONTEXT_STEPS = "5"                          # PowerShell
```

`--output json|yaml` prints `promise`, `status` (`kept`, `broken`, `undecided` or `not_tested`), `run` (`id`, `incomplete`, `fell_back`; null when not tested) and `case_runs`. Exit 0 whenever there is something to explain, **including a broken or never-tested promise**, so do not use `vow explain` as a CI gate. Exit 3 for an unknown promise, case or run, no stored runs, or an invalid file.

## Pinning a run: `vow pin save`

```
vow pin save <name> [PATH] [--run RUN_ID] [--note TEXT]
```

Keeps a finished `vow trial run` as a named reference. It copies the run's traces and verdicts to `.covenance/pins/<name>/`, with a `pin.yaml` that records the results, the connection level and what was judged. The latest run is pinned unless `--run` names another. It never calls your agent. To compare a later run with it, use [`vow trial diff`](#comparing-with-a-pin-vow-trial-diff).

```bash
vow trial run my-agent
vow pin save first-good my-agent --note "checked by hand"
```

**Pins stay on your machine.** `.covenance/` is in `.gitignore`, so pins are not committed, shared or backed up. Deleting `.covenance/` deletes them.

**A pin is never changed.** Saving under a name that exists is refused; choose another name. Names use lowercase letters, digits and hyphens, and Windows device names such as `con` are not allowed.

**What it records.** Each `vow trial run` stores fingerprints of the charter (including `json_schema` files), every case with its `for_each` rows, and `tools:`, so a pin describes what was run even if you edit files afterwards. Comments, key order and line endings do not change a fingerprint. Your agent's code, tool code and project checks are **not** fingerprinted, and Covenance cannot detect your model or prompt, so label them in `vow.yaml` and update the labels when they change:

```yaml
# vow.yaml
versions: {agent: v2, model: your-model, prompt: "7"}   # omitted ones are recorded as unknown
```

**What can be pinned.** A run with broken promises can be pinned, with a warning: the pin records what happened. Refused (exit 3): an incomplete run (the latest is never skipped for an older one), a run stored before pins existed (run it again), a run with missing or invalid files, and a name that is taken or unusable. `privacy.redact` patterns also apply to `--note`.

## Comparing with a pin: `vow trial diff`

```
vow trial diff [PATH] --against <name> [--run RUN_ID]
```

Compares a finished run (the latest, unless `--run` names another) with a pin. It reads stored results only and never calls your agent, so run `vow trial run` first:

```bash
vow trial run my-agent
vow pin save first-good my-agent
# change your agent, prompt or model, and update `versions:` in vow.yaml
vow trial run my-agent
vow trial diff my-agent --against first-good
```

```
pin first-good (run 20261215T101500Z) -> run 20261216T090000Z

Changed since the pin
agent version: v1 -> v2

Cases
status   broken   quotes-status: kept -> broken
delay    fixed    says-sorry: broken -> kept

Totals
broken   1
fixed    1

Exit 1: a required promise is newly broken
```

Each case gets one label. With several rows or promises it takes the first that applies, from the top of this list:

| Label | Pin → run |
|---|---|
| `broken` | kept or undecided → broken |
| `broken (undecided)` | kept → undecided |
| `still broken` | broken → broken |
| `unconfirmed` | broken → undecided: not seen breaking, but not shown fixed |
| `still undecided` | undecided → undecided |
| `fixed` | broken → kept |
| `now kept` | undecided → kept |
| `new` | the pin has no results for the case, or a new row or promise that is not broken |
| `unchanged` | kept → kept |

A case deleted from the project is `removed`; one your selectors left out of the run is `not compared`, with a warning. `for_each` rows are matched by number, so reordering a dataset compares different rows (the case is listed as edited). There is no `unstable` label yet, because cases are not repeated.

| Exit | Meaning |
|---|---|
| 0 | Nothing required got worse |
| 1 | A required promise is newly broken, including in a new case |
| 2 | A required promise went from kept to undecided |
| 3 | No such pin or run, an incomplete run, or missing or invalid files |

Only `must` and `must_never` promises set the code, and gate rules are not compared. **Exit 0 does not mean every promise is kept:** one already broken in the pin stays 0, as does a new case that is only undecided. Keep `vow trial run` as your gate.

The report also lists what changed since the pin: the charter, `tools:`, edited cases and the `versions:` labels. `--output json|yaml` prints `pin`, `pin_run`, `run`, `exit_code`, `exit_meaning`, `changes` and `cases` (each with its promise `changes`).

## The home screen: `vow tui`

```
uv sync --extra tui
uv run vow tui [PATH]
```

Opens a full-screen home screen for the project in `PATH` (the current folder by default). The status bar shows the folder name and the connection level of the latest stored run (the lowest of its cases); it never calls the agent.

Type a command in the input box:

| Command | What it does |
|---|---|
| `/doctor` | The same checks as `vow doctor`; your code is not run. |
| `/doctor --connect [--trace-out FILE]` | Also runs your agent, with real tools. Asks first; `y` to run. `FILE` must be inside the project. |
| `/lint` | The same as `vow draft lint` (without `--load-checks`). |
| `/init` | Lists what it would create and asks first; `y` to create. It never overwrites a file, and Esc cannot cancel it once agreed. |
| `/trial run` | *Planned.* Use `vow trial run`. |

**Keys.** Enter runs, Tab completes, Esc cancels a running command, PgUp/PgDn or the mouse wheel scroll earlier output, and Ctrl-C quits.

**Layout.** It opens with the logo, input box and command list centred (under 28 rows the logo is drawn smaller, and under 24 it is hidden). The first command that runs drops the logo and moves the wordmark to the top left, with output scrolling in the middle and the input box at the bottom. There, typing `/` lists the matching commands: up/down to choose, Tab to fill in, Enter to run, Esc to close.

`--no-color` and `NO_COLOR` give a monochrome screen. Exit 3 without the `tui` extra, without an interactive terminal, or with `--output json|yaml`.

## Roadmap

| Slice | Scope |
|---|---|
| S1 | Skeleton, `vow init`, `vow doctor` *(done)* |
| S2 | YAML loading, schemas, `vow draft lint` *(done)* |
| S3 | Sample agent, Python adapter, `@tool` mocks *(adapter and mocks done; sample agent not shipped yet)* |
| S4 | First checks, `vow trial run`, exit codes *(done)* |
| S5 | `vow explain` *(done)*, README and demo |
| S6 | `vow pin save` and `vow trial diff` *(done)* |

After these come HTTP and command adapters, the stamp gate and a hash-chained ledger (0.2), model judges and sabotage probes (0.3), drift reports and HTML output (0.4), and a plugin API (1.0). The full spec is in [`docs/requirements.md`](docs/requirements.md) and the intended file formats are in [`docs/examples.md`](docs/examples.md).

## Development

Stack: Python 3.11+, Typer, Rich, Pydantic, ruamel.yaml (safe mode), uv, ruff, strict mypy, pytest.

```bash
uv sync
uv run ruff check .
uv run mypy
uv run pytest
```

Layers point inwards: **CLI → services → core** (charter, case, trace, verdict, gate). Adapters, checks, judges, reporters and stores are plugins the core never depends on.
