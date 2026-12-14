"""Tests for the desktop builder: strings that can occur, and only those."""

from __future__ import annotations as _annotations

from collections import defaultdict
from typing import Any

import pytest

from devtools.device_catalogs.src.desktop import DesktopBuilder
from devtools.device_catalogs.src.dmi import DmiHarvest
from devtools.device_catalogs.src.libbase import LibBase


def _weights() -> dict[str, dict[str, float]]:
    """Desktop -> session -> weight, over the Linux strings."""
    found: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    sessions = [share.name for share in DesktopBuilder.SESSIONS]
    for row in DesktopBuilder.unix_versions():
        kernel, _, rest = row["version"].partition(" ")
        if kernel == "Linux":
            session = next(s for s in sessions if f" {s}" in f" {rest}")
            found[rest.partition(f" {session}")[0]][session] += row["weight"]
    return found


def test_a_desktop_is_paired_only_with_a_server_it_runs_on() -> None:
    found = _weights()

    assert set(found["Unity"]) == set(found["LXDE"]) == {"X11"}
    for compositor in ("Hyprland", "sway", "COSMIC"):
        assert "X11" not in found[compositor]
    assert set(found["KDE"]) == {"Wayland", "X11", "Xwayland"}


def test_a_desktop_with_one_server_keeps_its_whole_share() -> None:
    found = _weights()
    total = {name: sum(sessions.values()) for name, sessions in found.items()}

    # Equal shares in the table stay equal whatever each can be paired with.
    assert total["Unity"] == pytest.approx(total["sway"], rel=1e-3)


def test_no_bsd_names_a_glibc_or_a_distribution() -> None:
    rows = [r["version"] for r in DesktopBuilder.unix_versions() if r["version"][0] == "F"]

    assert rows
    assert not [r for r in rows if "glibc" in r or "ubuntu" in r or "pop" in r]


def test_every_version_string_is_distinct() -> None:
    rows = [r["version"] for r in DesktopBuilder.unix_versions()]

    assert len(rows) == len(set(rows))


def test_a_hypervisor_that_names_itself_is_reported_by_either_os(cache: Any) -> None:
    # The client reads the product name before it asks systemd-detect-virt, so
    # the fallback's own word for these two is never sent.
    cache.write_json(DmiHarvest.RECORDS_FILE, [])

    (catalog,) = DesktopBuilder(cache).build()

    found = {d["model"]: d["os"] for d in catalog.devices}
    for share in DesktopBuilder.PC_VIRT:
        assert LibBase.product_name_to_device_model(share.name) == share.name
        assert found[share.name] == ["windows", "linux"]
    assert not found.keys() & {"ORACLE", "MICROSOFT"}
