"""`phone_tools.time_zones`: the time zone of a phone number and its offset from UTC."""

from __future__ import annotations as _annotations

import importlib.util
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfoNotFoundError

import pytest

from pytrove import parse_phone
from pytrove.errors import ValidationError
from pytrove.phone_tools import time_zones
from pytrove.phone_tools.time_zones import _PRIMARY_ZONES, tz_from_phone, utc_offset_from_phone

if TYPE_CHECKING:
    from collections.abc import Callable

HAS_EXTRAS = all(importlib.util.find_spec(name) is not None for name in ("phonenumbers", "babel"))

HAS_TZDATA = importlib.util.find_spec("tzdata") is not None

needs_extras = pytest.mark.skipif(not HAS_EXTRAS, reason="needs the phone and locale extras")
needs_offset = pytest.mark.skipif(
    not (HAS_EXTRAS and HAS_TZDATA), reason="needs the phone, locale and timezone extras"
)


@needs_extras
@pytest.mark.parametrize(
    ("number", "zone"),
    [
        ("+966501234567", "Asia/Riyadh"),
        (966501234567, "Asia/Riyadh"),
        ("+819012345678", "Asia/Tokyo"),
        ("+12024561111", "America/New_York"),
    ],
)
def test_a_number_with_one_zone_gets_it(number: str | int, zone: str) -> None:
    assert tz_from_phone(number) == zone


@needs_extras
def test_a_parsed_number_is_accepted() -> None:
    assert tz_from_phone(parse_phone("+966501234567", return_numobj=True)) == "Asia/Riyadh"


@needs_extras
@pytest.mark.parametrize(
    ("number", "zone"),
    [
        ("+79123456789", "Europe/Moscow"),  # `+7` also gives Kazakhstan's zones
        ("+77012345678", "Asia/Almaty"),  # and a Kazakh number Russia's
        ("+34612345678", "Europe/Madrid"),
        ("+61412345678", "Australia/Sydney"),
        ("+299551234", "America/Nuuk"),  # `phonenumbers` still says `America/Godthab`
    ],
)
def test_a_mobile_number_of_a_listed_country_gets_its_primary_zone(number: str, zone: str) -> None:
    assert tz_from_phone(number) == zone


@needs_extras
def test_only_the_numbers_own_country_zones_are_kept() -> None:
    get_global = pytest.importorskip("babel.core").get_global
    zone = tz_from_phone("+18002345678")  # toll-free: every North American zone
    assert zone is not None
    assert get_global("zone_territories")[zone] == "US"


@needs_extras
def test_every_primary_zone_belongs_to_its_country() -> None:
    zone_territories = pytest.importorskip("babel.core").get_global("zone_territories")
    # Babel knows a renamed zone by one name only, which depends on its version: an older
    # one lacks `America/Nuuk` (it has `America/Godthab`), so a name it lacks is skipped.
    assert all(
        zone_territories.get(zone, region) == region for region, zone in _PRIMARY_ZONES.items()
    )


@needs_offset
def test_a_non_geographic_number_has_no_zone() -> None:
    assert tz_from_phone("+80012345678") is None
    assert utc_offset_from_phone("+80012345678") is None


@needs_extras
def test_a_number_without_any_zone_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time_zones, "time_zones_for_number", lambda _numobj: ())
    assert tz_from_phone("+966501234567") is None


@needs_offset
@pytest.mark.parametrize("call", [tz_from_phone, utc_offset_from_phone])
def test_an_invalid_number_is_refused(call: Callable[[str], object]) -> None:
    with pytest.raises(ValidationError):
        call("+1234")


@needs_offset
@pytest.mark.parametrize(
    ("number", "offset"),
    [
        ("+966501234567", 3 * 3600),
        ("+967771234567", 3 * 3600),
        ("+79123456789", 3 * 3600),
        ("+819012345678", 9 * 3600),
    ],
)
def test_the_offset_is_the_zones_seconds_ahead_of_utc(number: str, offset: int) -> None:
    # Zones without daylight saving, so the offset does not depend on the date.
    assert utc_offset_from_phone(number) == offset


@needs_offset
def test_the_offset_is_negative_west_of_utc() -> None:
    offset = utc_offset_from_phone("+12024561111")
    assert offset in {-5 * 3600, -4 * 3600}  # EST or EDT


@needs_offset
def test_a_zone_missing_from_the_database_has_no_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(key: str) -> None:
        raise ZoneInfoNotFoundError(key)

    monkeypatch.setattr(time_zones, "ZoneInfo", missing)
    assert utc_offset_from_phone("+966501234567") is None


@pytest.mark.skipif(HAS_EXTRAS, reason="the phone and locale extras are installed")
def test_tz_from_phone_names_both_extras_when_one_is_missing() -> None:
    with pytest.raises(ImportError, match=r"pytrove\[phone, locale\]"):
        tz_from_phone("+966501234567")


@pytest.mark.skipif(HAS_TZDATA, reason="the timezone extra is installed")
def test_utc_offset_from_phone_names_the_timezone_extra_when_it_is_missing() -> None:
    with pytest.raises(ImportError, match=r"pytrove\[timezone\]"):
        utc_offset_from_phone("+966501234567")
