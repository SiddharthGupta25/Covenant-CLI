"""Frame playback for terminal animations. Presentation only; callers decide when to play."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable

from rich.console import Console, RenderableType
from rich.live import Live

Sleep = Callable[[float], None]


def play(
    console: Console,
    frames: Iterable[RenderableType],
    *,
    delay: float,
    sleep: Sleep | None = None,
) -> None:
    """Show `frames` in place on `console`, pausing `delay` seconds between them.

    The last frame stays on screen, so it should be the finished, static output.
    `sleep` defaults to `time.sleep`; tests inject a no-op.
    """
    pause = sleep if sleep is not None else time.sleep
    with Live(console=console, auto_refresh=False) as live:
        for index, frame in enumerate(frames):
            if index:
                pause(delay)
            live.update(frame, refresh=True)
