"""Static checks of `DurationFormatter`: `make typecheck` runs `ty` on this file.

`ty` must see the class itself, not the `type[Any]` stand-in used without the
`locale` extra; the test also runs under pytest, so every call is valid at runtime too.
"""

from __future__ import annotations as _annotations

import sys
from typing import TYPE_CHECKING

import pytest

from pytrove.models import DurationFormatter
from pytrove.models.duration_models import HAS_BABEL

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type

if TYPE_CHECKING:
    from pytrove.typings import DurationWords

_WORDS: DurationWords = {
    "year": {"other": "years"},
    "month": {"other": "months"},
    "day": {"other": "days"},
    "hour": {"other": "hours"},
    "minute": {"other": "minutes"},
    "second": {"one": {"text": "a second", "show_count": False}, "other": "seconds"},
}


@pytest.mark.skipif(not HAS_BABEL, reason="needs the locale extra")
def test_duration_formatter_is_typed_as_its_class() -> None:
    formatter: DurationFormatter = DurationFormatter("en", "and", _WORDS)

    assert_type(formatter, DurationFormatter)
    assert_type(formatter.format(1), str)
    assert formatter.format(1) == "a second"
