"""`record_usage`: how an agent reports the tokens a model call used (VL-25).

    from covenance import record_usage

    record_usage(input_tokens=812, output_tokens=64)

Call it after each model call; the counts of one run add up on its trace.
Outside a Covenance run it does nothing. On a thread the agent started without
copying the context, the tokens cannot be tied to a run, so the call is counted
as unmetered. In `vow trial run`, a call that takes
the case past `limits.max_cost_usd` raises, and the case fails even if the
agent catches the error.
"""

from __future__ import annotations

from covenance.adapters.recording import current_recorder, note_unmetered_call


def record_usage(*, input_tokens: int, output_tokens: int) -> None:
    """Add one model call's token counts to the run in progress.

    Both counts must be integers >= 0. A bad value raises even outside a run,
    so the mistake shows up wherever the agent is exercised.
    """
    for name, count in (("input_tokens", input_tokens), ("output_tokens", output_tokens)):
        if not isinstance(count, int) or isinstance(count, bool):
            raise TypeError(f"`{name}` must be an integer, not {type(count).__name__}.")
        if count < 0:
            raise ValueError(f"`{name}` must be 0 or more, not {count}.")
    recorder = current_recorder()
    if recorder is None:
        note_unmetered_call()  # does nothing outside a run
    else:
        recorder.add_usage(input_tokens, output_tokens)
