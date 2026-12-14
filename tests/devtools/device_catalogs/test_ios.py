"""Tests for the iOS builder: which phones it lists, and when it must not build."""

from __future__ import annotations as _annotations

from typing import Any
from urllib.error import URLError

import pytest

from devtools.device_catalogs.src.ios import IOSBuilder

TABLE = """
- (NSString *)platformString
{
    if ([platform isEqualToString:@"iPhone11,4"] || [platform isEqualToString:@"iPhone11,6"])
        return @"iPhone XS Max";
    if ([platform isEqualToString:@"iPhone17,1"])
        return @"iPhone 16 Pro";
    if ([platform hasPrefix:@"iPhone"])
        return @"Unknown iPhone";
}
"""


def _firmwares(*versions: str) -> dict[str, Any]:
    return {
        "name": "n",
        "firmwares": [{"version": v, "releasedate": "2025-01-02T00:00:00Z"} for v in versions],
    }


@pytest.fixture
def builder(cache: Any, monkeypatch: pytest.MonkeyPatch) -> IOSBuilder:
    """Three identifiers behind two names, with every source answering."""
    monkeypatch.setattr(IOSBuilder, "REQUEST_PAUSE", 0)
    phones = {"iPhone11,4": "2018-09-21", "iPhone11,6": ["2018-09-21"], "iPhone17,1": "2024-09-20"}
    cache.answers = {
        IOSBuilder.MTAPI_URL: TABLE.encode(),
        IOSBuilder.APPLEDB_URL: [
            {"type": "iPhone", "name": "n", "identifier": [key], "released": released}
            for key, released in phones.items()
        ]
        + [
            {"type": "iPad", "name": "n", "identifier": ["iPad1,1"], "released": "2024-01-01"},
            {"type": "iPhone", "name": "old", "identifier": ["iPhone8,1"], "released": "2015"},
            {"type": "iPhone", "name": "unreleased", "identifier": ["iPhone99,1"]},
        ],
        _url("iPhone11,4"): _firmwares("18.0", "18.1", "17.7"),
        _url("iPhone11,6"): _firmwares("18.0", "18.1", "18.1"),
        _url("iPhone17,1"): _firmwares("18.10", "18.9"),
    }
    return IOSBuilder(cache)


def _url(identifier: str) -> str:
    return IOSBuilder.IPSW_URL.format(identifier=identifier)


def test_each_phone_lists_the_versions_it_ran_in_order(builder: IOSBuilder) -> None:
    (catalog,) = builder.build()

    assert [(d["model"], d["versions"]) for d in catalog.devices] == [
        ("iPhone XS Max", ["18.0", "18.1"]),
        ("iPhone 16 Pro", ["18.9", "18.10"]),
    ]


def test_a_version_with_two_builds_does_not_win_a_tie(builder: IOSBuilder) -> None:
    # Both identifiers cover the same two versions, so the smaller one decides.
    (catalog,) = builder.build()

    assert catalog.devices[0]["identifier"] == "iPhone11,4"


@pytest.mark.parametrize("failure", [URLError("down"), b"<html>", "throttle"])
def test_one_phone_unanswered_stops_the_build_and_caches_nothing(
    builder: IOSBuilder, failure: Any
) -> None:
    # Skipped instead, the phone left the catalog, and the harvest without it
    # was believed on every later run.
    cache: Any = builder.cache
    if failure == "throttle":
        cache.throttle(_url("iPhone17,1"))
    else:
        cache.answers[_url("iPhone17,1")] = failure

    with pytest.raises(SystemExit, match="did not answer for iPhone17,1"):
        builder.build()
    assert not cache.has(IOSBuilder.FIRMWARE_FILE)


def test_a_phone_ipsw_does_not_list_is_only_left_out(builder: IOSBuilder) -> None:
    cache: Any = builder.cache
    del cache.answers[_url("iPhone17,1")]

    (catalog,) = builder.build()

    assert [d["model"] for d in catalog.devices] == ["iPhone XS Max"]


@pytest.mark.parametrize(
    "table",
    [
        TABLE.replace('isEqualToString:@"iPhone17', 'isEqual:@"iPhone17'),
        TABLE.replace("isEqualToString:", "isEqual:"),
        TABLE.replace("platformString", "deviceString"),
    ],
)
def test_a_name_table_read_only_in_part_stops_the_build(builder: IOSBuilder, table: str) -> None:
    cache: Any = builder.cache
    cache.answers[IOSBuilder.MTAPI_URL] = table.encode()

    with pytest.raises(SystemExit, match="no longer reads as it did"):
        builder.build()


def test_no_phone_at_all_is_never_a_catalog(builder: IOSBuilder) -> None:
    cache: Any = builder.cache
    cache.answers[IOSBuilder.APPLEDB_URL] = []

    with pytest.raises(SystemExit, match="no longer fit together"):
        builder.build()
