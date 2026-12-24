"""Whether a standard stream really is a terminal someone can use."""

from __future__ import annotations

import sys
from typing import IO


def is_terminal(stream: IO[str]) -> bool:
    """Like `stream.isatty()`, but False for the Windows `NUL` device.

    Windows calls every character device a tty, `NUL` included, so only a
    stream that also has a console mode counts. A stream with no OS handle
    (a replaced `sys.stdin`) is taken at its word.
    """
    if not stream.isatty():
        return False
    if sys.platform != "win32":
        return True

    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(stream.fileno())
    except (OSError, ValueError):
        return True
    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)))
