"""`models.duration_models`: durations written as words of a language."""

from __future__ import annotations as _annotations

import math
from typing import TYPE_CHECKING

import pytest

from pytrove.enums import TimeUnit
from pytrove.models import DurationFormatter
from pytrove.models.duration_models import HAS_BABEL

if TYPE_CHECKING:
    from pytrove.typings import DurationPlurals, DurationWords

needs_locale = pytest.mark.skipif(not HAS_BABEL, reason="needs the `locale` extra")

_EN: DurationWords = {
    "year": {"one": "year", "other": "years"},
    "month": {"one": "month", "other": "months"},
    "day": {"one": "day", "other": "days"},
    "hour": {"one": "hour", "other": "hours"},
    "minute": {"one": "minute", "other": "minutes"},
    "second": {"one": "second", "other": "seconds"},
}

_AR_HOUR: DurationPlurals = {
    "one": {"text": "ساعة واحدة", "show_count": False},
    "two": {"text": "ساعتان", "show_count": False},
    "few": "ساعات",
    "other": "ساعة",
}


def _english() -> DurationFormatter:
    """An English formatter."""
    return DurationFormatter("en", "and", _EN)


@needs_locale
def test_the_unit_order_runs_from_the_largest_unit() -> None:
    assert DurationFormatter.UNIT_ORDER == ("year", "month", "day", "hour", "minute", "second")


@needs_locale
def test_the_locale_is_parsed_from_its_code() -> None:
    assert str(_english().locale) == "en"


@needs_locale
def test_an_unknown_locale_code_is_refused() -> None:
    with pytest.raises(Exception, match="unknown locale 'xx'"):  # `babel.UnknownLocaleError`
        DurationFormatter("xx", "and", _EN)


@needs_locale
@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (1, "1 second"),
        (59, "59 seconds"),
        (TimeUnit.HOUR + 5 * TimeUnit.MINUTE, "1 hour and 5 minutes"),
        (TimeUnit.YEAR + 2 * TimeUnit.DAY + 5, "1 year and 2 days and 5 seconds"),
        (TimeUnit.MONTH + TimeUnit.MINUTE, "1 month and 1 minute"),
        (61.9, "1 minute and 1 second"),
    ],
)
def test_format_writes_the_non_zero_units_largest_first(seconds: float, expected: str) -> None:
    assert _english().format(seconds) == expected


@needs_locale
@pytest.mark.parametrize("seconds", [0, 0.5])
def test_a_duration_under_a_second_is_written_as_zero_seconds(seconds: float) -> None:
    assert _english().format(seconds) == "0 seconds"


@needs_locale
@pytest.mark.parametrize("seconds", [-1, -0.5, math.nan])
def test_a_negative_or_nan_duration_is_refused(seconds: float) -> None:
    with pytest.raises(ValueError):
        _english().format(seconds)


@needs_locale
@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (1, "ساعة واحدة"),
        (2, "ساعتان"),
        (3, "3 ساعات"),
        (11, "11 ساعة"),  # `many` is not given: `other` is used
    ],
)
def test_each_count_takes_the_word_of_its_plural_category(hours: int, expected: str) -> None:
    units: DurationWords = {**_EN, "hour": _AR_HOUR}  # only `hour` is Arabic: it is the one checked
    formatter = DurationFormatter("ar", "و", units)
    assert formatter.format(hours * TimeUnit.HOUR) == expected


@needs_locale
def test_other_is_needed_only_when_a_category_is_missing() -> None:
    units: DurationWords = {**_EN, "second": {"one": "second"}}
    formatter = DurationFormatter("en", "and", units)
    assert formatter.format(1) == "1 second"
    with pytest.raises(KeyError, match="other"):
        formatter.format(2)


@needs_locale
def test_from_dict_builds_a_working_formatter() -> None:
    formatter = DurationFormatter.from_dict({"locale_code": "en", "and_word": "and", "units": _EN})
    assert str(formatter.locale) == "en"
    assert formatter.format(TimeUnit.DAY) == "1 day"


@pytest.mark.skipif(HAS_BABEL, reason="needs the `locale` extra to be missing")
def test_without_the_extra_the_class_raises_on_use() -> None:
    with pytest.raises(ImportError, match=r"pytrove\[locale\]"):
        DurationFormatter("en", "and", _EN)
