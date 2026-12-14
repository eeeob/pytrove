"""Tests for the web builder: the strings it assembles and the feeds it trusts."""

from __future__ import annotations as _annotations

from typing import Any

import pytest

from devtools.device_catalogs.src.web import WebBuilder


@pytest.fixture
def builder(cache: Any) -> WebBuilder:
    """Every feed answering, with one more major than the catalog keeps."""
    majors = range(150, 150 + WebBuilder.MAJORS + 1)
    for platform in WebBuilder.PLATFORMS:
        cache.answers[WebBuilder.CHROME_URL.format(slug=platform.chrome_slug)] = {
            "releases": [
                {"version": f"{m}.0.1.{patch}", "serving": {"startTime": f"2026-01-0{patch}T00"}}
                for m in majors
                for patch in (2, 1)
            ]
        }
    cache.answers[WebBuilder.FIREFOX_URL] = {f"{m}.0": "2026-01-01" for m in majors}
    releases = [
        {
            "Platform": platform.edge_platform,
            "Architecture": WebBuilder.EDGE_ARCH[platform.edge_platform],
            "ProductVersion": f"{m}.0.1.1",
            "PublishedTime": "2026-01-01T00:00:00",
        }
        for platform in WebBuilder.PLATFORMS
        for m in majors
    ]
    cache.answers[WebBuilder.EDGE_URL] = [
        {"Product": "Dev", "Releases": [dict(releases[0], ProductVersion="999.0.0.0")]},
        {"Product": WebBuilder.EDGE_PRODUCT, "Releases": releases},
    ]
    return WebBuilder(cache)


def test_every_browser_and_system_is_listed_at_its_newest_majors(builder: WebBuilder) -> None:
    (catalog,) = builder.build()

    groups = {d["brand"] for d in catalog.devices}
    assert len(groups) == len(WebBuilder.COMBINATIONS)
    for group in groups:
        majors = [d["major"] for d in catalog.devices if d["brand"] == group]
        assert majors == sorted(range(151, 151 + WebBuilder.MAJORS), reverse=True)


def test_a_major_is_dated_by_the_first_day_it_was_served(builder: WebBuilder) -> None:
    (catalog,) = builder.build()

    chrome = [d for d in catalog.devices if d["browser"] == "Chrome"]
    assert {d["released"] for d in chrome} == {"2026-01-01"}


def test_the_agents_follow_the_frozen_templates(builder: WebBuilder) -> None:
    windows = next(p for p in WebBuilder.PLATFORMS if p.key == "windows")

    chrome = builder.chromium_agent(windows, 155)
    assert chrome.startswith("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
    assert chrome.endswith("Chrome/155.0.0.0 Safari/537.36")
    assert builder.edge_agent(windows, 155) == f"{chrome} Edg/155.0.0.0"
    assert builder.firefox_agent(windows, 155) == (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:155.0) Gecko/20100101 Firefox/155.0"
    )


@pytest.mark.parametrize("feed", ["chrome", "edge"])
def test_a_group_with_no_release_stops_the_build(builder: WebBuilder, feed: str) -> None:
    # A warning let the rest be written, and a browser left the catalog.
    cache: Any = builder.cache
    if feed == "chrome":
        cache.answers[WebBuilder.CHROME_URL.format(slug="linux")] = {"releases": []}
    else:
        for release in cache.answers[WebBuilder.EDGE_URL][1]["Releases"]:
            release["Architecture"] = release["Architecture"].replace("universal", "arm64")

    with pytest.raises(SystemExit, match="no release found for"):
        builder.build()
