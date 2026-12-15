"""The words `models.DurationFormatter` writes a duration with.

Every name is prefixed `Duration`, since `pytrove.typings` re-exports its
modules flat, where an unprefixed `Word` would read as a package-wide type.
"""

from __future__ import annotations as _annotations

from typing import Literal, TypeAlias, TypedDict

DurationUnit: TypeAlias = Literal["year", "month", "day", "hour", "minute", "second"]
"""A unit a duration is split into, from the largest to the smallest."""


class _DurationWordRequiredDict(TypedDict):
    """The keys every `DurationWord` must have."""

    text: str
    """The word, written after the count unless `show_count` is false."""


class DurationWord(_DurationWordRequiredDict, total=False):
    """A unit's word for one plural category, when the count is not simply written before it."""

    show_count: bool
    """Whether the count goes before `text`; true when missing. False for a word that holds its count, such as the Arabic dual `ساعتان`."""


DurationPlurals: TypeAlias = dict[str, str | DurationWord]
"""A unit's words by CLDR plural category (`zero`, `one`, `two`, `few`, `many`, `other`); `other` is required. A plain `str` is written after the count."""


class DurationWords(TypedDict):
    """The words of every unit, in one language."""

    year: DurationPlurals
    """The words for years (360 days each, as `TimeUnit.YEAR`)."""

    month: DurationPlurals
    """The words for months (30 days each, as `TimeUnit.MONTH`)."""

    day: DurationPlurals
    """The words for days."""

    hour: DurationPlurals
    """The words for hours."""

    minute: DurationPlurals
    """The words for minutes."""

    second: DurationPlurals
    """The words for seconds."""


__all__ = (
    "DurationUnit",
    "DurationWord",
    "DurationPlurals",
    "DurationWords",
)
