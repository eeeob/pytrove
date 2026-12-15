"""Sliding windows of event times, alone or one per key."""

from __future__ import annotations as _annotations

import heapq
import itertools
from collections import deque
from typing import TYPE_CHECKING, Generic

from ..typings import _KT

if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..typings import Number


class SlidingWindow:
    """The times of the events still inside a sliding window of `length`, oldest first.

    Events come in time order: one earlier than the latest is refused, so the
    times stay sorted and those that leave the window drop from the front. It
    reads no clock: every call takes the time, from any clock as long as it is
    always the same one.

    Attributes:
        length: How long an event stays in the window, in the units of the times.

    Example:
        >>> window = SlidingWindow(60)
        >>> for at in (0, 30, 45):
        ...     window.add(at)
        >>> window.count(70)  # 0 left the window at 60
        2
        >>> window.oldest, window.next_expiry
        (30, 90)
        >>> window.add(40)
        Traceback (most recent call last):
            ...
        ValueError: event at 40 is earlier than the latest one, 45
    """

    __slots__ = ("length", "_timestamps")

    def __init__(self, length: Number) -> None:
        """Start with no event.

        Args:
            length: How long an event stays in the window; must be positive.

        Raises:
            ValueError: If `length` is not positive.
        """
        if not length > 0:
            msg = f"length must be positive, got {length!r}"
            raise ValueError(msg)

        self.length = length
        self._timestamps: deque[Number] = deque()

    def __len__(self) -> int:
        """Return how many events the window holds, without dropping any."""
        return len(self._timestamps)

    def __iter__(self) -> Iterator[Number]:
        """Iterate over the event times, oldest first."""
        return iter(self._timestamps)

    @property
    def oldest(self) -> Number | None:
        """The earliest event's time; `None` when the window is empty."""
        return self._timestamps[0] if self._timestamps else None

    @property
    def latest(self) -> Number | None:
        """The latest event's time; `None` when the window is empty."""
        return self._timestamps[-1] if self._timestamps else None

    @property
    def next_expiry(self) -> Number | None:
        """When the earliest event leaves the window and the count drops; `None` when empty."""
        return None if (oldest := self.oldest) is None else oldest + self.length

    def add(self, at: Number) -> None:
        """Record an event at `at`, then drop the events that have left the window by then.

        Args:
            at: The event's time, not earlier than the latest event.

        Raises:
            ValueError: If `at` is earlier than the latest event.
        """
        if (latest := self.latest) is not None and at < latest:
            msg = f"event at {at!r} is earlier than the latest one, {latest!r}"
            raise ValueError(msg)

        self._timestamps.append(at)
        self._expire(at)

    def count(self, now: Number) -> int:
        """Drop the events that have left the window at `now`, and return how many remain.

        Args:
            now: The current time.

        Returns:
            The events inside the window at `now`.
        """
        self._expire(now)
        return len(self._timestamps)

    def _expire(self, now: Number) -> None:
        """Drop the events at or before `now - length`."""
        cutoff = now - self.length
        timestamps = self._timestamps

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()


class SlidingWindowRegistry(Generic[_KT]):
    """A `SlidingWindow` per key, each key dropped as soon as its latest event leaves the window.

    Each key's events come in time order, as `SlidingWindow.add` requires, but
    times may interleave freely between keys: the keys are dropped in the
    order their latest events leave the window, kept in a heap. It reads no
    clock, and takes no lock: under asyncio, read, check and record a key with
    no `await` in between.

    Attributes:
        length: How long an event stays in the window, in the units of the times.

    Example:
        >>> windows = SlidingWindowRegistry(60)
        >>> windows.add("user", 0).count(0)
        1
        >>> windows.add("user", 30).count(30)
        2
        >>> windows.get("user", 75).count(75)  # 0 left the window at 60
        1
        >>> windows.get("user", 90) is None  # 30 left at 90: so did the key
        True
    """

    __slots__ = ("length", "_windows", "_expiry", "_seq")

    def __init__(self, length: Number) -> None:
        """Start with no key.

        Args:
            length: How long an event stays in the window; must be positive.

        Raises:
            ValueError: If `length` is not positive.
        """
        if not length > 0:
            msg = f"length must be positive, got {length!r}"
            raise ValueError(msg)

        self.length = length
        self._windows: dict[_KT, SlidingWindow] = {}
        # One `(time, seq, key)` per key, `time` never after the key's latest event;
        # `seq` breaks ties, so two keys are never compared.
        self._expiry: list[tuple[Number, int, _KT]] = []
        self._seq = itertools.count()

    def get(self, key: _KT, now: Number) -> SlidingWindow | None:
        """Return the window of `key` to check it; reading does not keep the key alive.

        Args:
            key: The key to look up.
            now: The current time.

        Returns:
            The key's window, or `None` when no event of the key is inside the
            window at `now`. Its `count(now)` drops the events that have left.
        """
        self._drop_expired(now)
        return window if (window := self._windows.get(key)) else None

    def add(self, key: _KT, at: Number) -> SlidingWindow:
        """Record an event of `key` at `at`.

        Args:
            key: The key the event belongs to.
            at: The event's time, not earlier than the key's latest event.

        Returns:
            The key's window, with the event recorded.

        Raises:
            ValueError: If `at` is earlier than the key's latest event.
        """
        if (window := self._windows.get(key)) is None:
            window = self._windows[key] = SlidingWindow(self.length)
            heapq.heappush(self._expiry, (at, next(self._seq), key))

        window.add(at)
        self._drop_expired(at)
        return window

    def _drop_expired(self, now: Number) -> None:
        """Drop the keys whose latest event has left the window at `now`, oldest first."""
        cutoff = now - self.length
        expiry = self._expiry
        windows = self._windows

        while expiry and expiry[0][0] <= cutoff:
            key = expiry[0][2]

            if (latest := windows[key].latest) is not None and latest > cutoff:
                # An event came after this entry: queue the key again at its latest one.
                heapq.heapreplace(expiry, (latest, next(self._seq), key))
            else:
                heapq.heappop(expiry)
                del windows[key]


__all__ = (
    "SlidingWindow",
    "SlidingWindowRegistry",
)
