"""Connection levels (VL-33): how much of an agent's behaviour Covenance can see.

1 Answers: the reply only. 2 Traced: also the tool calls. 3 Controlled: Covenance
also supplies the tools (mocks). A check that needs more than the level a run
reached is `undecided`.
"""

from __future__ import annotations

ANSWERS = 1
TRACED = 2
CONTROLLED = 3
LEVEL_NAMES = {ANSWERS: "answers", TRACED: "traced", CONTROLLED: "controlled"}


def derive_level(*, instrumented: bool, controlled: bool) -> int:
    """The level reached, from facts an adapter reports.

    `instrumented`: the agent's tool calls are recorded. `controlled`: Covenance
    supplied the tools. Control needs recording (a mock acts through a recorded
    tool), so mocks on an agent that records nothing are level 1, not 3.
    """
    if not instrumented:
        return ANSWERS
    return CONTROLLED if controlled else TRACED
