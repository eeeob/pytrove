"""`data_tools.windows`: sliding windows of event times, alone or one per key."""

from __future__ import annotations as _annotations

import math

import pytest

from pytrove.data_tools import SlidingWindow, SlidingWindowRegistry


def _window(*times: float, length: float = 10) -> SlidingWindow:
    """A window of `length` holding events at `times`."""
    window = SlidingWindow(length)
    for at in times:
        window.add(at)
    return window


@pytest.mark.parametrize("cls", [SlidingWindow, SlidingWindowRegistry])
@pytest.mark.parametrize("length", [0, -1, math.nan])
def test_the_length_must_be_positive(cls: type, length: float) -> None:
    with pytest.raises(ValueError, match="length must be positive"):
        cls(length)


def test_an_empty_window_has_no_events() -> None:
    window = SlidingWindow(10)
    assert window.length == 10
    assert len(window) == 0
    assert not window
    assert list(window) == []
    assert window.oldest is None
    assert window.latest is None
    assert window.next_expiry is None
    assert window.count(100) == 0


def test_a_window_keeps_its_events_in_time_order() -> None:
    window = _window(1, 2, 2, 5)  # an equal time is allowed
    assert list(window) == [1, 2, 2, 5]
    assert len(window) == 4
    assert window.oldest == 1
    assert window.latest == 5
    assert window.next_expiry == 11


def test_a_late_event_is_put_in_its_place() -> None:
    window = _window(1, 5)
    window.add(3)
    window.add(1)  # equal to the oldest: after it
    assert list(window) == [1, 1, 3, 5]
    assert window.oldest == 1
    assert window.latest == 5


@pytest.mark.parametrize(("at", "kept"), [(10, False), (10.5, True)])
def test_a_late_event_outside_the_window_is_dropped_at_once(at: float, kept: bool) -> None:
    window = _window(20)  # the window holds what lies after 20 - 10
    window.add(at)
    assert list(window) == ([at, 20] if kept else [20])


def test_add_drops_the_events_that_left_the_window() -> None:
    window = _window(0, 5)
    window.add(10)  # 0 leaves exactly at 10
    assert list(window) == [5, 10]
    window.add(30)
    assert list(window) == [30]


def test_count_drops_what_left_the_window_at_now() -> None:
    window = _window(0, 5, 8)
    assert window.count(9) == 3
    assert window.count(15) == 1  # 0 and 5 left at 10 and 15
    assert list(window) == [8]
    assert window.count(18) == 0
    assert window.latest is None


def test_len_does_not_drop_anything() -> None:
    window = _window(0, 5)
    assert len(window) == 2
    assert window.count(100) == 0


def test_the_registry_creates_a_window_per_key_with_its_length() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    assert windows.length == 10
    assert windows.get("a", 0) is None
    window = windows.add("a", 0)
    assert window.length == 10
    assert windows.add("a", 1) is window
    assert windows.get("a", 2) is window
    assert list(window) == [0, 1]
    assert windows.get("b", 2) is None


def test_a_key_accepts_a_late_event_and_keeps_its_latest() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 5)
    assert list(windows.add("a", 4)) == [4, 5]
    assert windows.get("a", 14.9) is not None
    assert windows.get("a", 15) is None  # dropped by its latest event, 5


def test_keys_may_interleave_their_times() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 5)
    windows.add("b", 2)  # earlier than "a", allowed: another key
    assert windows.get("b", 11) is not None
    assert windows.get("b", 12) is None  # "b" leaves first, by time not by call order
    assert windows.get("a", 12) is not None
    assert windows.get("a", 15) is None


def test_a_key_is_dropped_exactly_when_its_latest_event_leaves() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)
    windows.add("a", 4)
    assert windows.get("a", 13.9) is not None
    assert windows.get("a", 14) is None


def test_a_busy_key_is_never_dropped() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    first = windows.add("a", 0)
    for at in range(5, 100, 5):  # its first entry surfaces and is queued again
        assert windows.add("a", at) is first
    assert list(first) == [90, 95]


def test_get_does_not_keep_a_key_alive() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)
    for now in (3, 6, 9):
        assert windows.get("a", now) is not None
    assert windows.get("a", 10) is None


def test_get_returns_none_for_a_window_emptied_by_count() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    window = windows.add("a", 0)
    assert window.count(20) == 0
    assert windows.get("a", 1) is None  # still held, but empty


def test_an_emptied_key_is_dropped_in_its_turn() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    old = windows.add("a", 0)
    assert old.count(20) == 0
    windows.add("b", 20)  # the entry of "a" is due: its empty window is dropped
    new = windows.add("a", 21)
    assert new is not old  # a kept key would have given back `old`
    assert list(new) == [21]


def test_keys_that_cannot_be_compared_share_a_time() -> None:
    windows: SlidingWindowRegistry[object] = SlidingWindowRegistry(10)
    keys = [object() for _ in range(3)]
    for key in keys:
        windows.add(key, 0)
    assert all(windows.get(key, 5) is not None for key in keys)
    assert all(windows.get(key, 10) is None for key in keys)


def test_any_clock_works() -> None:
    windows: SlidingWindowRegistry[int] = SlidingWindowRegistry(10)
    windows.add(1, 1_700_000_000.0)
    assert windows.get(1, 1_700_000_005.0) is not None
    assert windows.get(1, 1_700_000_010.0) is None
