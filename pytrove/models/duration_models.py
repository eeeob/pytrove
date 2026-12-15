"""Durations in seconds written as words of a language."""

from __future__ import annotations as _annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar, get_args

try:
    from babel import Locale  # type: ignore[import-not-found]  # Optional: the `locale` extra.
except ImportError:
    HAS_BABEL = False
else:
    HAS_BABEL = True

from .._internal import _has_requirement, _unavailable_class
from ..enums import TimeUnit
from ..typings import DurationUnit, DurationWords
from .base import BaseDataClass

if TYPE_CHECKING:
    from ..typings import Number

# Importable is not enough: a release older than the extra allows may be installed outside it.
HAS_BABEL = HAS_BABEL and _has_requirement("locale", "babel")

if TYPE_CHECKING or HAS_BABEL:

    @dataclass(slots=True)
    class DurationFormatter(BaseDataClass):
        """Writes a duration in seconds as words of one language, such as `2 hours and 5 minutes`.

        The duration is split into years, months, days, hours, minutes and
        seconds (a year is 360 days and a month 30, as in `TimeUnit`) and the
        zero parts are left out. Each part takes the word of its CLDR plural
        category in the language, so `units` can hold the Arabic dual or a word
        that carries its own count.
        """

        UNIT_ORDER: ClassVar[tuple[DurationUnit, ...]] = get_args(DurationUnit)
        """The units from the largest to the smallest, the order `format` writes them in."""

        locale_code: str
        """The Babel locale code, such as `ar` or `en`."""

        and_word: str
        """The word written between two parts."""

        units: DurationWords
        """The words of every unit in this language."""

        locale: Locale = field(init=False)
        """The Babel `Locale` parsed from `locale_code`; it gives the plural categories."""

        def __post_init__(self) -> None:
            """Parse `locale_code` into `locale`.

            Raises:
                babel.UnknownLocaleError: If Babel has no locale by that code.
            """
            self.locale = Locale.parse(self.locale_code)

        def format(self, seconds: Number) -> str:
            """Write `seconds` as words, the largest unit first, leaving out the zero units.

            Args:
                seconds: The duration; its fraction is dropped.

            Returns:
                The parts joined by `and_word`, or the zero-seconds words when no
                part is above zero.

            Raises:
                ValueError: If `seconds` is negative or NaN.
            """
            if seconds < 0:
                msg = f"seconds must not be negative, got {seconds!r}"
                raise ValueError(msg)

            years, rest = divmod(int(seconds), TimeUnit.YEAR)
            months, rest = divmod(rest, TimeUnit.MONTH)
            days, rest = divmod(rest, TimeUnit.DAY)
            hours, rest = divmod(rest, TimeUnit.HOUR)
            minutes, rest = divmod(rest, TimeUnit.MINUTE)
            counts = (years, months, days, hours, minutes, rest)

            parts = [
                self._words(unit, count)
                for unit, count in zip(self.UNIT_ORDER, counts, strict=True)
                if count > 0
            ]

            return f" {self.and_word} ".join(parts) if parts else self._words("second", 0)

        def _words(self, unit: DurationUnit, count: int) -> str:
            """Write `count` of `unit` with the word of its plural category, or of `other`."""
            plurals = self.units[unit]
            category = self.locale.plural_form(count)
            word = plurals[category] if category in plurals else plurals["other"]

            if isinstance(word, str):
                return f"{count} {word}"

            return f"{count} {word['text']}" if word.get("show_count", True) else word["text"]

else:
    DurationFormatter = _unavailable_class("DurationFormatter", "locale")


__all__ = ("DurationFormatter",)
