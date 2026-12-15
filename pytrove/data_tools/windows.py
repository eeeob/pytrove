"""Sliding windows of event timestamps, alone or one per key."""

from __future__ import annotations as _annotations

import math
from collections import deque
from typing import TYPE_CHECKING, Generic

from ..typings import _KT

if TYPE_CHECKING:
    from ..typings import Number


class SlidingWindow:
    """The timestamps of the events still inside a sliding window, oldest first.

    It knows no window length: the caller drops what has left the window with
    `expire`, then counts or reads `timestamps`.

    Attributes:
        timestamps: The events' timestamps, oldest first.

    Example:
        >>> window = SlidingWindow()
        >>> for now in (1, 2, 5):
        ...     window.add(now)
        >>> window.expire(2)
        >>> window.timestamps
        deque([5])
    """

    __slots__ = ("timestamps",)

    def __init__(self) -> None:
        """Start with no event."""
        self.timestamps: deque[Number] = deque()

    def expire(self, cutoff: Number) -> None:
        """Drop the timestamps at or before `cutoff`.

        Args:
            cutoff: The latest timestamp to drop.
        """
        timestamps = self.timestamps

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def add(self, now: Number) -> None:
        """Record an event at `now`.

        Args:
            now: The event's timestamp, not earlier than the last one.
        """
        self.timestamps.append(now)


class SlidingWindowRegistry(Generic[_KT]):
    """A `SlidingWindow` per key, kept in two generations so idle keys are dropped without a sweep.

    `add(key, now)` records an event and keeps the key in the current
    generation. Once `idle_ttl` has passed, the current generation becomes the
    old one and the old one is dropped whole, so a key with no event for
    `idle_ttl` to `2 * idle_ttl` is gone and nothing ever walks the keys.

    It reads no clock: every `now` comes from the caller, from any clock as long
    as it is always the same one. It takes no lock either: under asyncio, read,
    check and record a key with no `await` in between.

    Attributes:
        window: The window length, in the units of `now`.
        idle_ttl: How long a key goes without an event before it may be dropped;
            never shorter than `window`.

    Example:
        >>> windows = SlidingWindowRegistry(window=60)
        >>> windows.add("user", 0).timestamps
        deque([0])
        >>> windows.add("user", 30).timestamps
        deque([0, 30])
        >>> windows.add("user", 90).timestamps  # 0 and 30 left the window
        deque([90])
        >>> windows.get("guest", 90) is None
        True
    """

    __slots__ = ("window", "idle_ttl", "_new", "_old", "_rotate_at")

    def __init__(self, window: Number, idle_ttl: Number = 0) -> None:
        """Start with no key.

        Args:
            window: The window length; must be positive.
            idle_ttl: How long a key goes without an event before it may be
                dropped. Raised to `window` when shorter, since a key dropped
                while its events are still in the window would start over.

        Raises:
            ValueError: If `window` is not positive.
        """
        if not window > 0:
            msg = f"window must be positive, got {window!r}"
            raise ValueError(msg)

        self.window = window
        self.idle_ttl = max(idle_ttl, window)

        self._new: dict[_KT, SlidingWindow] = {}
        self._old: dict[_KT, SlidingWindow] = {}
        # The first call starts the clock, whatever clock the caller uses.
        self._rotate_at: Number = -math.inf

    def get(self, key: _KT, now: Number) -> SlidingWindow | None:
        """Return the window of `key` to check it; reading does not keep the key alive.

        Its timestamps may include events that have left the window: call
        `expire(now - window)` on it before counting them.

        Args:
            key: The key to look up.
            now: The current time.

        Returns:
            The key's window, or `None` for a key with no recent event.
        """
        self._rotate(now)

        if (window := self._new.get(key)) is None:
            return self._old.get(key)

        return window

    def add(self, key: _KT, now: Number) -> SlidingWindow:
        """Record an event of `key` at `now`, and keep the key for the next generations.

        The events that have left the window are dropped first.

        Args:
            key: The key the event belongs to.
            now: The current time, not earlier than the key's last event.

        Returns:
            The key's window, with the event recorded.
        """
        self._rotate(now)

        if (window := self._new.get(key)) is None:
            if (window := self._old.pop(key, None)) is None:
                window = SlidingWindow()

            self._new[key] = window

        window.expire(now - self.window)
        window.add(now)
        return window

    def _rotate(self, now: Number) -> None:
        """Start a new generation once `idle_ttl` has passed since the last one began."""
        if now < self._rotate_at:
            return

        # A whole `idle_ttl` past the due switch means no event since: both generations are idle.
        self._old = {} if now >= self._rotate_at + self.idle_ttl else self._new
        self._new = {}
        self._rotate_at = now + self.idle_ttl


__all__ = (
    "SlidingWindow",
    "SlidingWindowRegistry",
)
