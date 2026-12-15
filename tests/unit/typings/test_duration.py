from __future__ import annotations as _annotations

from typing import Any, get_args, get_origin

import pytest

from pytrove.typings import DurationPlurals, DurationUnit, DurationWord, DurationWords, duration

_UNITS = ("year", "month", "day", "hour", "minute", "second")


def test_the_module_exports_its_four_types_all_prefixed() -> None:
    assert duration.__all__ == ("DurationUnit", "DurationWord", "DurationPlurals", "DurationWords")
    assert all(name.startswith("Duration") for name in duration.__all__)


def test_the_units_run_from_the_largest() -> None:
    assert get_args(DurationUnit) == _UNITS


def test_plurals_map_a_category_to_a_plain_word_or_a_word_dict() -> None:
    assert get_origin(DurationPlurals) is dict
    key, value = get_args(DurationPlurals)
    assert key is str
    assert set(get_args(value)) == {str, DurationWord}


@pytest.mark.parametrize(
    ("typed_dict", "required", "optional"),
    [
        (DurationWord, {"text"}, {"show_count"}),
        (DurationWords, set(_UNITS), set()),
    ],
)
def test_duration_typed_dicts_report_their_required_and_optional_keys(
    typed_dict: Any, required: set[str], optional: set[str]
) -> None:
    assert typed_dict.__required_keys__ == required
    assert typed_dict.__optional_keys__ == optional
