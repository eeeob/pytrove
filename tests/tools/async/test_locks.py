from __future__ import annotations as _annotations

import asyncio

import pytest

from pytrove.async_tools import OwnedLock


def test_a_new_lock_has_no_owner() -> None:
    lock = OwnedLock()
    assert lock.owner is None
    assert not lock.owned()
    assert not lock.locked()


async def test_acquire_records_the_current_task_and_release_forgets_it() -> None:
    lock = OwnedLock()
    assert await lock.acquire() is True
    assert lock.owner is asyncio.current_task()
    assert lock.owned()
    lock.release()
    assert lock.owner is None
    assert not lock.owned()
    assert not lock.locked()


async def test_async_with_goes_through_acquire_and_release() -> None:
    lock = OwnedLock()
    async with lock:
        assert lock.owned()
    assert lock.owner is None


async def test_owned_is_false_in_a_task_that_does_not_hold_it() -> None:
    lock = OwnedLock()

    async def ask() -> bool:
        return lock.owned()

    async with lock:
        assert not await asyncio.create_task(ask())


async def test_a_waiting_task_becomes_the_owner_once_it_gets_the_lock() -> None:
    lock = OwnedLock()
    await lock.acquire()

    async def take() -> bool:
        async with lock:
            return lock.owner is asyncio.current_task()

    waiter = asyncio.create_task(take())
    await asyncio.sleep(0)
    lock.release()
    assert await waiter


def test_release_of_a_free_lock_raises_and_keeps_no_owner() -> None:
    lock = OwnedLock()
    with pytest.raises(RuntimeError):
        lock.release()
    assert lock.owner is None
