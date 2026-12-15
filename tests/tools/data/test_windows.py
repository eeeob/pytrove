"""`data_tools.windows`: sliding windows of timestamps, alone or one per key."""

from __future__ import annotations as _annotations

import math

import pytest

from pytrove.data_tools import SlidingWindow, SlidingWindowRegistry


def test_a_window_starts_empty() -> None:
    assert not SlidingWindow().timestamps


def test_a_window_keeps_its_events_in_order() -> None:
    window = SlidingWindow()
    for now in (1, 2, 3):
        window.add(now)
    assert list(window.timestamps) == [1, 2, 3]


def test_expire_drops_up_to_and_including_the_cutoff() -> None:
    window = SlidingWindow()
    for now in (1, 2, 3):
        window.add(now)
    window.expire(2)
    assert list(window.timestamps) == [3]
    window.expire(10)
    assert not window.timestamps
    window.expire(10)  # an empty window stays empty
    assert not window.timestamps


@pytest.mark.parametrize("window", [0, -1, math.nan])
def test_the_window_must_be_positive(window: float) -> None:
    with pytest.raises(ValueError, match="window must be positive"):
        SlidingWindowRegistry(window)


def test_idle_ttl_is_raised_to_the_window() -> None:
    assert SlidingWindowRegistry(60).idle_ttl == 60
    assert SlidingWindowRegistry(60, idle_ttl=10).idle_ttl == 60
    assert SlidingWindowRegistry(60, idle_ttl=600).idle_ttl == 600


def test_add_records_and_get_returns_the_same_window() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(60)
    assert windows.get("a", 0) is None
    window = windows.add("a", 0)
    assert windows.add("a", 1) is window
    assert windows.get("a", 2) is window
    assert list(window.timestamps) == [0, 1]
    assert windows.get("b", 2) is None


def test_add_drops_the_events_that_left_the_window() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)
    windows.add("a", 5)
    assert list(windows.add("a", 15).timestamps) == [15]


def test_get_does_not_expire_the_timestamps() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10, idle_ttl=100)
    windows.add("a", 0)
    window = windows.get("a", 50)
    assert window is not None
    assert list(window.timestamps) == [0]


def test_a_key_survives_one_rotation_and_is_dropped_after_two() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)  # the first generation ends at 10
    assert windows.get("a", 10) is not None  # moved to the old generation, still there
    assert windows.get("a", 19) is not None
    assert windows.get("a", 20) is None  # second rotation drops it


def test_get_does_not_keep_a_key_alive() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)  # the first generation ends at 10
    for now in (5, 12, 21):  # the read at 12 rotates; the next rotation is due at 22
        assert windows.get("a", now) is not None
    assert windows.get("a", 22) is None


def test_add_keeps_a_key_alive_across_rotations() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    first = windows.add("a", 0)
    for now in (12, 24, 36):
        assert windows.add("a", now) is first  # carried from the old generation each time
    assert list(first.timestamps) == [36]


def test_a_long_silence_drops_both_generations_at_once() -> None:
    windows: SlidingWindowRegistry[str] = SlidingWindowRegistry(10)
    windows.add("a", 0)
    windows.add("b", 15)  # rotation at 15: "a" goes old, "b" new; next due at 25
    assert windows.get("a", 16) is not None
    assert windows.get("b", 40) is None  # 40 >= 25 + 10: no event for a whole generation
    assert windows.get("a", 40) is None


def test_any_clock_works_since_the_first_call_starts_it() -> None:
    windows: SlidingWindowRegistry[int] = SlidingWindowRegistry(10)
    windows.add(1, 1_700_000_000.0)
    assert windows.get(1, 1_700_000_005.0) is not None
    assert windows.get(1, 1_700_000_020.0) is None
