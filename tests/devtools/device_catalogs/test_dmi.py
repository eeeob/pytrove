"""Tests for the DMI harvest: which probes it asks for, and how many must answer."""

from __future__ import annotations as _annotations

import subprocess
from typing import Any

import pytest

from devtools.device_catalogs.src.dmi import DmiHarvest

PROBE = """BIOS Information
\tVendor: X
\tRelease Date: 01/02/2020

System Information
\tManufacturer: MSI
\tProduct Name: Katana GF66
\tFamily: GF

Base Board Information
\tProduct Name: MS-1582

Chassis Information
\tType: Notebook
"""


def _paths(vendor: str, count: int, category: str = "Notebook") -> list[str]:
    return [f"{category}/{vendor}/F/{vendor} {i:04}/AAAA" for i in range(count)]


def _serve(cache: Any, paths: list[str]) -> None:
    for path in paths:
        cache.answers[DmiHarvest.RAW + path.replace(" ", "%20")] = PROBE.encode()


@pytest.mark.parametrize("count", [1, 5, 421, 839, 840, 2000])
def test_the_sample_reaches_both_ends_of_a_vendor(cache: Any, count: int) -> None:
    # A stride rounded down and cut at `SAMPLES` read the first 420 models of
    # the alphabet, so whole notebook families were never asked about.
    paths = _paths("MSI", count)

    picked = [path for _, path in DmiHarvest(cache).sample(paths)]

    size = min(count, DmiHarvest.SAMPLES)
    assert len(set(picked)) == len(picked) == size
    places = [paths.index(path) for path in picked]
    assert places[0] == 0
    assert places[-1] >= count - 1 - count / size
    gaps = {b - a for a, b in zip(places, places[1:], strict=False)}
    assert not gaps or max(gaps) - min(gaps) <= 1


def test_only_one_probe_per_model_and_only_vendors_with_a_share(cache: Any) -> None:
    paths = [
        "Notebook/MSI/F/A/1",
        "Notebook/MSI/F/A/2",
        "Server/MSI/F/B/1",
        "Notebook/Nobody/F/C/1",
        "README.md",
    ]

    assert DmiHarvest(cache).sample(paths) == [("MSI", "Notebook/MSI/F/A/1")]


def test_a_probe_gives_the_fields_the_client_reads(cache: Any) -> None:
    paths = _paths("MSI", 1)
    _serve(cache, paths)
    cache.write_lines(DmiHarvest.PATHS_FILE, paths)

    assert DmiHarvest(cache).records() == [
        {
            "vendor": "MSI",
            "folder": "MSI",
            "product": "Katana GF66",
            "family": "GF",
            "board": "MS-1582",
            "bios": "01/02/2020",
            "chassis": "Notebook",
        }
    ]


def test_one_vendor_missing_is_not_a_harvest(cache: Any) -> None:
    # 20 of 320 is within the total's allowance and all of MSI's machines.
    lost, kept = _paths("MSI", 20), _paths("Dell", 300)
    _serve(cache, kept)
    cache.write_lines(DmiHarvest.PATHS_FILE, lost + kept)

    with pytest.raises(SystemExit, match="MSI 0/20"):
        DmiHarvest(cache).records()
    assert not cache.has(DmiHarvest.RECORDS_FILE)


def test_a_stray_lost_probe_is_tolerated(cache: Any) -> None:
    paths = _paths("MSI", 20)
    _serve(cache, paths[1:])
    cache.write_lines(DmiHarvest.PATHS_FILE, paths)

    assert len(DmiHarvest(cache).records()) == 19


def test_a_repository_laid_out_anew_is_not_an_empty_one(
    cache: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DmiHarvest, "git", lambda *_args: "Notebook/MSI/one-level-less\n")

    with pytest.raises(SystemExit, match="nothing was written"):
        DmiHarvest(cache).records()
    assert not cache.has(DmiHarvest.PATHS_FILE)


@pytest.mark.parametrize(
    "error,said",
    [
        (FileNotFoundError("git"), "needs git"),
        (subprocess.CalledProcessError(128, "git", stderr=b"fatal: no route"), "fatal: no route"),
    ],
)
def test_git_failing_stops_the_platform_and_says_why(
    monkeypatch: pytest.MonkeyPatch, error: Exception, said: str
) -> None:
    def _run(*_args: object, **_kw: object) -> None:
        raise error

    monkeypatch.setattr(subprocess, "run", _run)

    with pytest.raises(SystemExit, match=said):
        DmiHarvest.git("clone", "x")
