"""Rate limiting for the calls that cost something real.

Most endpoints here read a row and return it, and a caller who asks too often mostly wastes
their own time. The assistant's endpoints are different: each one can occupy a local language
model for several seconds, and this machine has one. A single signed-in user in a loop is
enough to make the clinic's screens stop answering — not a theoretical denial of service but
the ordinary consequence of a retry that nobody capped.

So the limit is not applied everywhere. It is applied where a request is expensive, and the
number is chosen to be far above what a person does and far below what a loop does.

**What this is not.** The counters live in this process's memory. One API process is what
`docker compose up` starts and what the thesis measures, and for that this is exact. Run two
processes behind a load balancer and each gets its own allowance, so the effective limit is
multiplied by the number of processes. Making it shared means Redis, and a dependency that
exists only to count would have to earn its place; the honest position is that this mitigates
accidental and single-user floods and is not a defence against a distributed one. Said again,
with the rest of what is and is not defended, in `docs/threat-model.md`.
"""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Allowance:
    """At most `requests` in any `seconds`-long window."""

    requests: int
    seconds: float

    def __post_init__(self) -> None:
        if self.requests < 1 or self.seconds <= 0:
            raise ValueError("An allowance must permit at least one request in a positive window")

    @property
    def description(self) -> str:
        return f"{self.requests} requests per {int(self.seconds)} seconds"


@dataclass(frozen=True)
class Decision:
    """Whether a request is allowed, and when the caller may try again if it is not."""

    allowed: bool
    remaining: int
    retry_after: int

    @property
    def refused(self) -> bool:
        return not self.allowed


class SlidingWindow:
    """A sliding-window counter, keyed by caller.

    A sliding window rather than a fixed one: a fixed window lets a caller spend the whole
    allowance at the end of one window and the whole of the next at its start, which is twice
    the rate at the moment it matters. The memory cost is one timestamp per request in the
    window, which for allowances of this size is a few dozen floats per caller.

    Keys are forgotten when their last request falls out of the window, so a clinic's worth of
    users does not accumulate. `clock` is injected because a test of a time-based rule that
    sleeps is a test that is slow and still flaky.
    """

    def __init__(self, allowance: Allowance) -> None:
        self.allowance = allowance
        self._seen: defaultdict[str, deque[float]] = defaultdict(deque)
        # Starlette runs sync dependencies in a thread pool, so two requests really can be here
        # at once. Without the lock the check and the append are not one step, and two callers
        # arriving together can each be told they are the last one allowed.
        self._lock = threading.Lock()

    def check(self, key: str, now: float) -> Decision:
        """Record a request from `key` and say whether it may proceed."""
        with self._lock:
            window = self._seen[key]
            cutoff = now - self.allowance.seconds
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) >= self.allowance.requests:
                # The oldest request in the window is the one whose expiry frees a slot.
                retry_after = max(1, int(window[0] + self.allowance.seconds - now) + 1)
                return Decision(allowed=False, remaining=0, retry_after=retry_after)
            window.append(now)
            if not window:  # pragma: no cover - a deque just appended to is never empty
                del self._seen[key]
            return Decision(
                allowed=True,
                remaining=self.allowance.requests - len(window),
                retry_after=0,
            )

    def forget(self, key: str) -> None:
        """Drop a caller's history. Used by tests, and by nothing else."""
        with self._lock:
            self._seen.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._seen.clear()

    @property
    def callers(self) -> int:
        """How many callers are currently remembered, for the tests that check they are not."""
        with self._lock:
            return len(self._seen)

    def tidy(self, now: float) -> None:
        """Forget callers whose last request has fallen out of the window."""
        with self._lock:
            cutoff = now - self.allowance.seconds
            for key in [key for key, window in self._seen.items() if not window or window[-1] <= cutoff]:
                del self._seen[key]
