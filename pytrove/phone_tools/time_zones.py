"""The time zone a phone number belongs to, and its current offset from UTC."""

from __future__ import annotations as _annotations

from datetime import datetime
from typing import TYPE_CHECKING, Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    from phonenumbers import region_code_for_number  # type: ignore[import-not-found]  # Optional: the `phone` extra.
    from phonenumbers.timezone import UNKNOWN_TIMEZONE, time_zones_for_number  # type: ignore[import-not-found]  # Optional: the `phone` extra.
except ImportError:
    pass

try:
    from babel.core import get_global  # type: ignore[import-not-found]  # Optional: the `locale` extra.
except ImportError:
    pass

from .._internal import _optional_import
from .parse import parse_phone

if TYPE_CHECKING:
    from phonenumbers import PhoneNumber as PhoneNumberObj  # type: ignore[import-not-found]  # Optional: the `phone` extra.

    from ..typings import PhoneNumber

_PRIMARY_ZONES: Final[dict[str, str]] = {
    "AU": "Australia/Sydney",
    "CD": "Africa/Kinshasa",
    "EC": "America/Guayaquil",
    "ES": "Europe/Madrid",
    "GL": "America/Nuuk",
    "KI": "Pacific/Tarawa",
    "KZ": "Asia/Almaty",
    "MN": "Asia/Ulaanbaatar",
    "NZ": "Pacific/Auckland",
    "PF": "Pacific/Tahiti",
    "PT": "Europe/Lisbon",
    "RU": "Europe/Moscow",
}
"""The most populous zone of each country whose mobile numbers span several UTC offsets.

A mobile number names no city, so `phonenumbers` gives every zone of its country.
"""


@_optional_import("phone", "locale")
def tz_from_phone(phone_number: PhoneNumber | int | PhoneNumberObj) -> str | None:
    """Return the IANA time zone a phone number belongs to.

    Of the zones `phonenumbers` gives, only those of the number's own country
    are kept: a `+7` number gets Kazakhstan's zones with Russia's, and a
    non-geographic `+1` number all of North America's. When several remain, as
    for a mobile number, the country's most populous zone is taken for the
    countries `_PRIMARY_ZONES` lists, and the first one otherwise.

    Args:
        phone_number: The number, as text or parsed; a parsed one is validated too.

    Returns:
        The zone's IANA name, such as `"Asia/Riyadh"`, or `None` when the number
        has no known zone, as a non-geographic `+800` number has none.

    Raises:
        ValidationError: If it is not a valid number.
    """
    numobj = parse_phone(phone_number, return_numobj=True)
    zones = time_zones_for_number(numobj)
    region = region_code_for_number(numobj)

    zone_territories = get_global("zone_territories")
    own = [zone for zone in zones if zone_territories.get(zone) == region] or list(zones)

    if len(own) > 1 and region in _PRIMARY_ZONES:
        return _PRIMARY_ZONES[region]

    if not own or own[0] == UNKNOWN_TIMEZONE:
        return None

    return own[0]


@_optional_import("timezone")  # `tz_from_phone` checks `phone` and `locale` itself.
def utc_offset_from_phone(phone_number: PhoneNumber | int | PhoneNumberObj) -> int | None:
    """Return how many seconds the number's time zone is ahead of UTC now, daylight saving included.

    The zone is the one `tz_from_phone` gives.

    Args:
        phone_number: The number, as text or parsed; a parsed one is validated too.

    Returns:
        The offset in seconds, negative west of UTC, or `None` when the number
        has no known zone or the time zone database lacks it.

    Raises:
        ValidationError: If it is not a valid number.
    """
    if (zone := tz_from_phone(phone_number)) is None:
        return None

    try:
        tz = ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        return None

    offset = datetime.now(tz).utcoffset()
    return None if offset is None else int(offset.total_seconds())


__all__ = (
    "tz_from_phone",
    "utc_offset_from_phone",
)
