"""Tests for reading a retail phone out of a firmware dump served by cgit."""

from __future__ import annotations as _annotations

from typing import Any
from urllib.error import URLError
from urllib.parse import quote

import pytest

from devtools.device_catalogs.src.firmware import FirmwareHarvest

WEB = FirmwareHarvest.WEB
SHA = "0" * 40
EU = "qssi-user-16-BP2A.250605.015-1767024356686-release-keys--EUEX"
JP = "qssi-user-17-CP2A.260605.016-1793864498946-release-keys--JP"
OLD = "qssi-user-12-SP1A.210812.003-release-keys"


class Host:
    """The dumps host, laid out the way cgit serves it."""

    def __init__(self, cache: Any) -> None:
        self.cache = cache
        for brand in FirmwareHarvest.BRANDS:
            self.brand(brand, [f"{brand}1"])
            self.branches(f"{brand}/{brand}1", EU)
            self.vivo(f"{brand}/{brand}1", EU, brand, f"{brand.upper()}01")

    def brand(self, brand: str, names: list[str]) -> None:
        """List `names` as the brand's repositories, two to a page."""
        for start in range(0, len(names) + 2, 2):
            page = "".join(
                f"<td class='sublevel-repo'><a href='/dumps/{brand}/{name}/'>x</a></td>"
                for name in names[start : start + 2]
            )
            self.cache.answers[f"{WEB}/{brand}/?ofs={start}"] = page.encode()
        self.cache.answers[f"{WEB}/{brand}/?ofs={len(names)}"] = b"<table></table>"

    def branches(self, repo: str, *names: str) -> None:
        """Advertise one branch per dump."""
        refs = "".join(f"003d{SHA} refs/heads/{name}\n" for name in names)
        self.cache.answers[f"{WEB}/{repo}/info/refs?service=git-upload-pack"] = refs.encode()

    def file(self, repo: str, ref: str, path: str, text: str) -> None:
        """Serve one raw file, and list it in its directory and that in its parent."""
        self.cache.answers[f"{WEB}/{repo}/plain/{path}?h={quote(ref, safe='')}"] = text.encode()
        child = path
        while "/" in child:
            folder, _, name = child.rpartition("/")
            url = f"{WEB}/{repo}/plain/{folder}/?h={quote(ref, safe='')}"
            slash = "" if child == path else "/"
            row = f"<li><a href='/dumps/{repo}/plain/{child}{slash}?h={ref}'>{name}</a></li>\n"
            listed = self.cache.answers.get(url, b"<li><a href='/x/?h=y'>../</a></li>\n")
            if row.encode() not in listed:
                self.cache.answers[url] = listed + row.encode()
            child = folder

    def vivo(self, repo: str, ref: str, manufacturer: str, model: str) -> None:
        """Write a dump that names the phone in its own partitions."""
        self.file(
            repo,
            ref,
            "product/etc/build.prop",
            f"ro.product.product.manufacturer={manufacturer}\nro.product.product.model={model}\n",
        )

    def oplus(self, repo: str, ref: str, models: dict[str, str]) -> None:
        """Write a dump that defers to the bootloader's overlay, file -> model."""
        self.vivo(repo, ref, "oplus", "ossi")
        self.file(repo, ref, "odm/etc/notes/build.x.prop", "ro.product.odm.model=WRONG\n")
        for path, model in models.items():
            self.file(
                repo,
                ref,
                f"odm/etc/{path}",
                f"ro.product.odm.manufacturer=OPPO\nro.product.odm.model={model}\n",
            )


@pytest.fixture
def host(cache: Any, monkeypatch: pytest.MonkeyPatch) -> Host:
    """One Android 16 phone per brand, and no waiting between retries."""
    monkeypatch.setattr(FirmwareHarvest, "BACKOFF", (0, 0))
    return Host(cache)


def _found(host: Host) -> dict[str, int]:
    return {r["code"]: r["android"] for r in FirmwareHarvest(host.cache).records()}


# ============================ which dumps ============================


def test_every_page_of_a_brand_is_read(host: Host) -> None:
    host.brand("vivo", [f"v{i}" for i in range(5)])

    assert FirmwareHarvest(host.cache).repos("vivo") == [f"vivo/v{i}" for i in range(5)]


def test_every_recent_branch_is_a_dump(host: Host) -> None:
    # A branch is one region's firmware with a code of its own, so the default
    # one alone would lose the others.
    host.branches("vivo/vivo1", OLD, EU, JP)

    assert FirmwareHarvest(host.cache).dumps("vivo/vivo1") == [
        ("vivo/vivo1", EU, 16, "2025-12-29"),
        ("vivo/vivo1", JP, 17, "2026-11-05"),
    ]


def test_a_page_that_lists_nothing_is_a_page_that_cannot_be_read(host: Host) -> None:
    host.cache.answers[f"{WEB}/vivo/?ofs=0"] = b"<div class='repo'>a new layout</div>"

    with pytest.raises(SystemExit, match="lists no repository"):
        FirmwareHarvest(host.cache).records()


# ============================ which phone ============================


def test_the_newest_release_any_region_proves_is_the_ceiling(host: Host) -> None:
    host.branches("vivo/vivo1", EU, JP)
    host.vivo("vivo/vivo1", JP, "vivo", "VIVO01")

    assert _found(host)["VIVO01"] == 17


def test_the_overlay_gives_every_regional_code(host: Host) -> None:
    files = {"24203/build.default.prop": "CPH2797", "24203/build.in.prop": "CPH2799"}
    host.oplus("oppo/oppo1", EU, files | {"24203/other.prop": "NOTREAD"})

    found = _found(host)

    assert {"CPH2797", "CPH2799"} <= found.keys()
    assert not found.keys() & {"WRONG", "NOTREAD", "ossi"}


def test_the_partition_order_a_device_declares_decides(host: Host) -> None:
    host.file(
        "vivo/vivo1",
        EU,
        "product/etc/build.prop",
        (
            "ro.product.property_source_order=vendor,product\n"
            "ro.product.product.manufacturer=vivo\nro.product.product.model=V1\n"
        ),
    )
    host.file(
        "vivo/vivo1",
        EU,
        "vendor/build.prop",
        "ro.product.vendor.manufacturer=vivo\nro.product.vendor.model=V2\n",
    )

    assert FirmwareHarvest(host.cache).resolve("vivo/vivo1", EU) == [("vivo", "V2")]


def test_a_generic_image_is_not_a_phone(host: Host) -> None:
    host.vivo("vivo/vivo1", EU, "vivo", "Lahaina for arm64")

    assert "Lahaina for arm64" not in _found(host)


# ======================== what is not an answer ========================


def test_a_request_turned_away_is_tried_again(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"{WEB}/vivo/vivo1/info/refs?service=git-upload-pack"
    served, waits = host.cache.answers[url], []
    host.cache.throttle(url)

    def _sleep(seconds: float) -> None:
        waits.append(seconds)
        host.cache.answers[url] = served

    monkeypatch.setattr("time.sleep", _sleep)

    assert "VIVO01" in _found(host)
    assert len(waits) == 1


@pytest.mark.parametrize("path", ["info/refs?service=git-upload-pack", "plain/vendor/build.prop"])
def test_too_many_dumps_lost_is_not_a_harvest(host: Host, path: str) -> None:
    # One unread partition is enough: the next one down answers with another
    # value, and the phone would be listed under a code it does not report.
    url = f"{WEB}/vivo/vivo1/{path}"
    host.cache.throttle(url if "refs" in path else f"{url}?h={quote(EU, safe='')}")

    with pytest.raises(SystemExit, match="1 of 3 requests for dumps failed"):
        FirmwareHarvest(host.cache).records()
    assert not host.cache.has(FirmwareHarvest.RECORDS_FILE)


def test_one_dump_in_many_may_be_lost(host: Host) -> None:
    names = [f"v{i}" for i in range(20)]
    host.brand("vivo", names)
    for name in names:
        host.branches(f"vivo/{name}", EU)
        host.vivo(f"vivo/{name}", EU, "vivo", f"VIVO{name}")
    host.cache.answers[f"{WEB}/vivo/v7/info/refs?service=git-upload-pack"] = URLError("reset")

    found = _found(host)

    assert "VIVOv8" in found and "VIVOv7" not in found


def test_dumps_that_no_longer_name_a_phone_are_not_an_empty_harvest(host: Host) -> None:
    for brand in FirmwareHarvest.BRANDS:
        host.vivo(f"{brand}/{brand}1", EU, "unknown", "generic")

    with pytest.raises(SystemExit, match="no dump holds a retail model"):
        FirmwareHarvest(host.cache).records()
