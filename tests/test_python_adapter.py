"""Tests for the Python adapter (#19): sync/async runs, error paths and isolation."""

from __future__ import annotations

import asyncio
import os
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from covenance.adapters.base import AdapterError
from covenance.adapters.python_adapter import PythonAdapter


def _write(root: Path, name: str, source: str) -> None:
    (root / f"{name}.py").write_text(textwrap.dedent(source), encoding="utf-8")


def _fake_clock(*ticks: float) -> Callable[[], float]:
    values = iter(ticks)
    return lambda: next(values)


def _run(adapter: PythonAdapter, message: str = "hello"):  # type: ignore[no-untyped-def]
    return asyncio.run(adapter.run(message))


def test_run_sync_function_returns_valid_trace(tmp_path: Path) -> None:
    _write(tmp_path, "sync_agent", "def run(message, session):\n    return message.upper()\n")
    adapter = PythonAdapter("sync_agent:run", tmp_path, clock=_fake_clock(10.0, 12.5))

    trace = _run(adapter)

    assert [(s.role, s.content) for s in trace.steps] == [
        ("user", "hello"),
        ("assistant", "HELLO"),
    ]
    assert trace.errors == []
    assert trace.usage.seconds == 2.5


def test_run_async_function_is_awaited(tmp_path: Path) -> None:
    _write(tmp_path, "async_agent", "async def run(message, session):\n    return 'done'\n")
    adapter = PythonAdapter("async_agent:run", tmp_path, clock=_fake_clock(0.0, 1.0))

    trace = _run(adapter)

    assert trace.steps[-1].content == "done"
    assert trace.usage.seconds == 1.0


def test_run_awaits_async_function_via_asyncmock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path, "mock_agent", "def run(message, session):\n    return ''\n")
    mock = AsyncMock(return_value="mocked")
    monkeypatch.setattr("covenance.adapters.python_adapter._load", lambda target: mock)
    adapter = PythonAdapter("mock_agent:run", tmp_path, clock=_fake_clock(0.0, 0.5))

    trace = _run(adapter, "hi")

    mock.assert_awaited_once_with("hi", {})
    assert trace.steps[-1].content == "mocked"


def test_run_agent_exception_is_recorded_not_raised(tmp_path: Path) -> None:
    _write(tmp_path, "boom", "def run(message, session):\n    raise ValueError('bad day')\n")
    adapter = PythonAdapter("boom:run", tmp_path, clock=_fake_clock(0.0, 0.25))

    trace = _run(adapter)

    assert [(e.kind, e.message) for e in trace.errors] == [("ValueError", "bad day")]
    assert len(trace.steps) == 1  # the user message only
    assert trace.usage.seconds == 0.25


def test_run_non_string_reply_is_recorded_as_error(tmp_path: Path) -> None:
    _write(tmp_path, "badtype", "def run(message, session):\n    return 42\n")

    trace = _run(PythonAdapter("badtype:run", tmp_path))

    assert trace.errors[0].kind == "InvalidReturn"
    assert "int" in trace.errors[0].message


@pytest.mark.parametrize(
    ("target", "source", "fragment"),
    [
        ("nomodule:run", None, "Cannot import module 'nomodule'"),
        ("present:missing", "def run(m, s):\n    return ''\n", "no function 'missing'"),
        (
            "present:run",
            "def run(a, b, c):\n    return ''\n",
            "must accept (message) or (message, session)",
        ),
        ("present:run", "def run(m, s):\n    return ''\nrun = 3\n", "not callable"),
        ("present:run", "raise RuntimeError('at import')\n", "raised RuntimeError"),
        ("present:run", "def run():\n    return ''\n", "must accept"),
        ("no_colon", None, "module:function"),
    ],
)
def test_run_unrunnable_agent_raises_adapter_error(
    tmp_path: Path, target: str, source: str | None, fragment: str
) -> None:
    if source is not None:
        _write(tmp_path, "present", source)

    with pytest.raises(AdapterError, match=fragment.replace("(", r"\(").replace(")", r"\)")):
        _run(PythonAdapter(target, tmp_path))


def test_run_restores_cwd_environment_and_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LEAKED", raising=False)
    _write(
        tmp_path,
        "leaky",
        """
        import os, tempfile
        os.environ['LEAKED'] = 'yes'
        os.chdir(tempfile.gettempdir())

        def run(message, session):
            return os.environ['LEAKED']
        """,
    )
    cwd_before = os.getcwd()
    path_before = list(sys.path)

    trace = _run(PythonAdapter("leaky:run", tmp_path))

    assert trace.steps[-1].content == "yes"
    assert os.getcwd() == cwd_before
    assert "LEAKED" not in os.environ
    assert sys.path == path_before
    assert "leaky" not in sys.modules


def test_run_twice_does_not_share_module_state(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "counter",
        """
        calls = []

        def run(message, session):
            calls.append(1)
            session['seen'] = True
            return str(len(calls))
        """,
    )
    adapter = PythonAdapter("counter:run", tmp_path)

    first = _run(adapter)
    second = _run(adapter)

    assert first.steps[-1].content == second.steps[-1].content == "1"


def test_run_runs_agent_inside_project_dir(tmp_path: Path) -> None:
    _write(tmp_path, "where", "import os\ndef run(m, s):\n    return os.getcwd()\n")

    trace = _run(PythonAdapter("where:run", tmp_path))

    assert Path(trace.steps[-1].content).resolve() == tmp_path.resolve()


def test_run_sync_agent_does_not_block_running_event_loop(tmp_path: Path) -> None:
    _write(tmp_path, "slow", "import time\ndef run(m, s):\n    time.sleep(0.2)\n    return 'ok'\n")
    adapter = PythonAdapter("slow:run", tmp_path)
    ticks = 0

    async def scenario() -> None:
        nonlocal ticks
        task = asyncio.create_task(adapter.run("x"))
        while not task.done():
            ticks += 1
            await asyncio.sleep(0.01)

    asyncio.run(scenario())

    assert ticks > 3


@pytest.mark.parametrize(
    "signature", ["message", "message, session=None", "*args", "msg: str, ctx: dict"]
)
def test_run_accepts_supported_signatures(tmp_path: Path, signature: str) -> None:
    _write(tmp_path, "shape", f"def run({signature}):\n    return 'ok'\n")

    trace = _run(PythonAdapter("shape:run", tmp_path))

    assert trace.steps[-1].content == "ok"


def test_run_one_argument_agent_gets_no_session(tmp_path: Path) -> None:
    _write(tmp_path, "single", "def run(message):\n    return message[::-1]\n")

    trace = _run(PythonAdapter("single:run", tmp_path))

    assert trace.steps[-1].content == "olleh"


# Every way an agent can write to stdout, at import and while it runs.
_NOISY = """\
import os
import subprocess
import sys

print("noise at import")


def run(message):
    print("noise from print")
    sys.__stdout__.write("noise from __stdout__\\n")
    os.write(1, b"noise from the descriptor\\n")
    subprocess.run([sys.executable, "-c", "print('noise from a child')"], check=True)
    return "hello"
"""
_NOISE = ("at import", "from print", "from __stdout__", "from the descriptor", "from a child")


def test_run_sends_everything_the_agent_prints_to_stderr(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "noisy_agent", _NOISY)

    _run(PythonAdapter("noisy_agent:run", tmp_path))
    print("after the run")

    captured = capfd.readouterr()
    assert captured.out == "after the run\n"
    for noise in _NOISE:
        assert f"noise {noise}" in captured.err


def test_run_restores_stdout_when_the_agent_cannot_load(tmp_path: Path) -> None:
    _write(tmp_path, "broken_agent", "raise ImportError('no')\n")
    stdout = sys.stdout

    with pytest.raises(AdapterError):
        _run(PythonAdapter("broken_agent:run", tmp_path))

    assert sys.stdout is stdout
