"""An interrupt must not wait for a blocking agent call to finish (VL-50)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from covenance.adapters.python_adapter import PythonAdapter

_BLOCKING = """\
import time
from pathlib import Path

def run(message):
    # Absolute paths: the abandoned thread outlives the switch back to the caller's folder.
    here = Path(__file__).parent
    (here / "started").touch()
    time.sleep(5)
    (here / "finished").touch()
    return "done"
"""


async def _cancel_once_started(adapter: PythonAdapter, started: Path) -> None:
    task = asyncio.create_task(adapter.run("hi"))
    while not started.exists():
        await asyncio.sleep(0.01)
    task.cancel()
    await task


def test_python_adapter_cancelled_sync_agent_is_not_waited_for(tmp_path: Path) -> None:
    (tmp_path / "blocking_agent.py").write_text(_BLOCKING, encoding="utf-8")
    adapter = PythonAdapter("blocking_agent:run", tmp_path)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_cancel_once_started(adapter, tmp_path / "started"))

    assert not (tmp_path / "finished").exists()


def test_python_adapter_sync_agent_runs_on_a_daemon_thread(tmp_path: Path) -> None:
    (tmp_path / "daemon_agent.py").write_text(
        "import threading\n\ndef run(message):\n"
        "    return str(threading.current_thread().daemon)\n",
        encoding="utf-8",
    )

    trace = asyncio.run(PythonAdapter("daemon_agent:run", tmp_path).run("hi"))

    assert trace.steps[-1].content == "True"  # type: ignore[union-attr]
