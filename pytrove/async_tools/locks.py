"""Locks that know which task holds them."""

from __future__ import annotations as _annotations

import asyncio
from typing import Any, Literal


class OwnedLock(asyncio.Lock):
    """An `asyncio.Lock` that records the task holding it.

    A step that must run under the lock can then check that its own task holds
    it, with `owned()`. Like `asyncio.Lock`, it is not reentrant, and any task
    may release it.

    Example:
        >>> async def main():
        ...     lock = OwnedLock()
        ...     async with lock:
        ...         held = lock.owned(), lock.owner is asyncio.current_task()
        ...     return held, lock.owner
        >>> asyncio.run(main())
        ((True, True), None)
    """

    _owner: asyncio.Task[Any] | None = None

    @property
    def owner(self) -> asyncio.Task[Any] | None:
        """The task holding the lock; `None` when it is free or held outside a task."""
        return self._owner

    async def acquire(self) -> Literal[True]:
        """Acquire the lock as `asyncio.Lock` does, then record the current task as its owner.

        Returns:
            Always `True`.
        """
        await super().acquire()
        self._owner = asyncio.current_task()
        return True

    def release(self) -> None:
        """Release the lock as `asyncio.Lock` does, and forget its owner.

        Raises:
            RuntimeError: If the lock is not held.
        """
        super().release()
        self._owner = None

    def owned(self) -> bool:
        """Tell whether the current task holds the lock.

        Returns:
            `True` only inside the task that acquired it.
        """
        return self._owner is not None and self._owner is asyncio.current_task()


__all__ = ("OwnedLock",)
