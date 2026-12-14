"""Tests for the Android builder: which code is which phone, and how new it runs."""

from __future__ import annotations as _annotations

from typing import Any

import pytest

from devtools.device_catalogs.src.android import AndroidBuilder
from devtools.device_catalogs.src.firmware import FirmwareHarvest

PLAY = """Retail Branding,Marketing Name,Device,Model
Samsung,Galaxy S23 5G,dm1q,SM-S911B
Samsung,Galaxy S23 5G,dm1q,S23 for arm64
Samsung,Galaxy Tab S9,t,SM-X710
Google,Pixel 8 Pro,husky,Pixel 8 Pro
OnePlus,OnePlus 12,op,CPH2581
Motorola,ThinkPhone by Motorola,bronco,ThinkPhone
Motorola,ThinkPhone by Motorola,bronco,motorola edge 30 pro
Motorola,motorola edge 30 pro,hiphi,motorola edge 30 pro
Motorola,motorola razr plus 2024,glory,motorola razr plus 2024
Motorola,moto g stylus (2023),gnevan,moto g stylus (2023)
Redmi,Redmi Note 12 Turbo,marble,23049RAD8C
POCO,POCO F5,marble,23049PCD8G
Redmi,Redmi K90,annibale,2510DRK44C
POCO,POCO F8 Pro,annibale,2510DPC44G
Redmi,Redmi Note 10 Pro,sweet,M2101K6G
Redmi,Redmi Note 10 Pro,chopin,M2104K10AC
Xiaomi,Xiaomi MIX Flip,ruyi,2405CPX3DC
OPPO,Find X8,op1,CPH2651
OPPO,Find X8,op1,PKB110
realme,realme GT 7,re1,RMX5090
vivo,X200,pd1,V2415A
"""

LATEST = """
- android: '15.0'
  branch: Stable
  codename: marble
  date: 2026-04-23
  name: Redmi Note 12 Turbo China
- android: '14.0'
  branch: Stable
  codename: marble_global
  date: 2026-05-28
  name: POCO F5 Global
- android: '17.0'
  branch: Weekly
  codename: marble_global
  date: 2026-05-28
  name: POCO F5 Global
- android: '17.0'
  branch: Stable
  codename: annibale
  date: 2026-10-23
  name: Redmi K90 China
- android: '16.0'
  branch: Stable
  codename: annibale_global
  date: 2026-07-25
  name: Redmi K90 / POCO F8 Pro Global
- android: '15.0'
  branch: Stable
  codename: ruyi
  date: 2026-07-25
  name: MIX Flip China
- android: '13.0'
  branch: Stable
  codename: sweet
  date: 2024-01-01
  name: Redmi Note 10 Pro Global
- android: '14.0'
  branch: Stable
  codename: chopin
  date: 2024-01-01
  name: Redmi Note 10 Pro 5G China
"""


def _cycle(cycle: str, released: str, support: str | None = None) -> dict[str, Any]:
    dates = {"support": support} if support else {}
    return {"cycle": cycle, "releaseDate": released, "eol": "2031-01-01", **dates}


def _record(brand: str, code: str, android: int) -> dict[str, Any]:
    maker = AndroidBuilder.MANUFACTURER[brand]
    return {"brand": brand, "manufacturer": maker, "code": code, "android": android}


@pytest.fixture
def builder(cache: Any) -> AndroidBuilder:
    """One phone or two of every brand, with every source answering."""
    eol = {
        "samsung-mobile": [_cycle("galaxy-s23", "2023-02-17", "2027-02-17")],
        "pixel": [_cycle("8pro", "2023-10-12", "2030-10-01")],
        "oneplus": [_cycle("12", "2024-01-23", "2028-01-23")],
        "motorola-mobility": [
            _cycle("thinkphone-by-motorola", "2023-01-01"),
            _cycle("motorola-edge-30-pro", "2022-02-01"),
            _cycle("motorola-razr+-2024", "2024-06-25"),
            _cycle("moto-g-stylus-(2023)", "2023-05-05"),
        ],
    }
    cache.answers = {
        AndroidBuilder.PLAY_URL: PLAY.encode("utf-16"),
        AndroidBuilder.XIAOMI_BASE + AndroidBuilder.XIAOMI_LATEST: LATEST.encode(),
        AndroidBuilder.XIAOMI_BASE + AndroidBuilder.XIAOMI_DEVICES: (
            b"marble_global:\n- POCO F5 Global\n- MARBLEGlobal\n"
        ),
        **{AndroidBuilder.EOL_URL.format(product=p): rows for p, rows in eol.items()},
    }
    cache.write_json(
        FirmwareHarvest.RECORDS_FILE,
        [
            _record("oppo", "CPH2651", 15),
            _record("oppo", "PKB110", 16),
            _record("realme", "RMX5090", 15),
            _record("vivo", "V2415A", 15),
            _record("vivo", "UNKNOWN", 15),
        ],
    )
    return AndroidBuilder(cache)


def _versions(builder: AndroidBuilder) -> dict[str, list[str]]:
    (catalog,) = builder.build()
    return {d["code"]: d["versions"] for d in catalog.devices}


# ========================= a code and its phone =========================


def test_a_codename_sold_under_two_names_is_two_phones(builder: AndroidBuilder) -> None:
    # Grouped by codename, the Chinese name won and POCO left the catalog.
    found = _versions(builder)

    assert found["23049RAD8C"] == ["SDK 35"]
    assert found["23049PCD8G"] == ["SDK 34"], "a ceiling comes from the regions with that name"


def test_a_region_that_names_two_phones_proves_both(builder: AndroidBuilder) -> None:
    found = _versions(builder)

    assert found["2510DPC44G"] == ["SDK 36"]
    assert found["2510DRK44C"] == ["SDK 37"]


def test_a_code_belongs_to_the_phone_it_spells(builder: AndroidBuilder) -> None:
    # Google lists the 2022 edge 30 pro under the 2023 ThinkPhone as well, and
    # it was shipped with that phone's name, date and versions.
    found = _versions(builder)

    assert "ThinkPhone" in found
    assert "motorola edge 30 pro" not in found


def test_a_guess_at_the_5g_suffix_never_takes_a_code_from_its_own_phone(
    builder: AndroidBuilder,
) -> None:
    (catalog,) = builder.build()

    phone = next(d for d in catalog.devices if d["code"] == "M2101K6G")
    assert (phone["name"], phone["versions"]) == ("Redmi Note 10 Pro", ["SDK 33"])


@pytest.mark.parametrize(
    "code", ["SM-S911B", "motorola razr plus 2024", "moto g stylus (2023)", "2405CPX3DC"]
)
def test_a_spelling_the_sources_disagree_on_is_matched(builder: AndroidBuilder, code: str) -> None:
    assert code in _versions(builder)


def test_neither_a_tablet_nor_a_generic_image_is_a_phone(builder: AndroidBuilder) -> None:
    builder.load_play_catalog()

    assert not builder.add("samsung", "Galaxy Tab S9", "2023-08-11", 35, "x")
    assert "S23 for arm64" not in _versions(builder)


def test_a_phone_no_code_matches_is_named(
    builder: AndroidBuilder, capsys: pytest.CaptureFixture[str]
) -> None:
    cache: Any = builder.cache
    url = AndroidBuilder.EOL_URL.format(product="oneplus")
    cache.answers[url].append(_cycle("nord-99", "2024-01-01"))

    builder.build()

    assert "not in the Play catalog: OnePlus Nord 99" in capsys.readouterr().out


# ============================ how new it runs ============================


def test_the_newest_release_any_variant_proves_is_the_ceiling(builder: AndroidBuilder) -> None:
    found = _versions(builder)

    assert found["CPH2651"] == found["PKB110"] == ["SDK 36"]


@pytest.mark.parametrize(
    "cycle,count",
    [
        (_cycle("x", "2024-01-01", "2026-01-01"), 2),
        (_cycle("x", "2024-01-01", "2031-01-01"), 7),
        (_cycle("x", "2024-01-01"), AndroidBuilder.MAX_OS_UPGRADES),
        ({"releaseDate": "2024-01-01", "support": True}, AndroidBuilder.MAX_OS_UPGRADES),
        ({"releaseDate": "2024", "support": "soon"}, AndroidBuilder.MAX_OS_UPGRADES),
    ],
)
def test_the_support_window_is_the_number_of_upgrades(cycle: dict[str, Any], count: int) -> None:
    assert AndroidBuilder.upgrades(cycle) == count


def test_support_bounds_a_phone_before_its_security_window_does() -> None:
    assert AndroidBuilder.horizon({"support": "2025-01-01", "eol": "2027-01-01"}) == "2025-01-01"
    assert AndroidBuilder.horizon({"support": False, "eol": "2027-01-01"}) == "2027-01-01"


def test_a_range_starts_at_launch_and_stops_at_the_lowest_bound(cache: Any) -> None:
    builder = AndroidBuilder(cache)

    assert builder.sdk_range("2024-01-01", 37, 1) == ["SDK 34", "SDK 35"]
    assert builder.sdk_range("2024-01-01", 34) == ["SDK 34"]
    assert builder.sdk_range("2024-01-01", 99, 99)[-1] == f"SDK {builder.API_LEVELS[-1].api}"


def test_a_release_the_table_lacks_stops_the_build(builder: AndroidBuilder) -> None:
    # Dropped in silence, the newest phones were the first to leave.
    newer = int(AndroidBuilder.API_LEVELS[-1].android) + 1
    records = [*builder.cache.read_json(FirmwareHarvest.RECORDS_FILE)]
    builder.cache.write_json(
        FirmwareHarvest.RECORDS_FILE, [*records, _record("vivo", "V2415A", newer)]
    )

    with pytest.raises(SystemExit, match=f"ships Android {newer}"):
        builder.build()
    assert AndroidBuilder.sdk_of_android("12") is None


def test_a_brand_that_matched_nothing_stops_the_build(builder: AndroidBuilder) -> None:
    cache: Any = builder.cache
    cache.answers[AndroidBuilder.EOL_URL.format(product="pixel")] = []

    with pytest.raises(SystemExit, match="no device matched for google"):
        builder.build()


# ============================== the readers ==============================


def test_the_trackers_flat_yaml_is_read_without_a_parser() -> None:
    assert AndroidBuilder.parse_flat_yaml("- a: '1'\n  b: x: y\n- a: \"2\"\n") == [
        {"a": "1", "b": "x: y"},
        {"a": "2"},
    ]
    assert AndroidBuilder.parse_codenames("marble:\n- First\n- SECOND\nruyi:\n- 'Flip'\n") == {
        "marble": "First",
        "ruyi": "Flip",
    }


def test_a_release_cycle_becomes_the_name_google_prints() -> None:
    assert AndroidBuilder.title_name("galaxy-s23-fe") == "Galaxy S23 FE"
    assert AndroidBuilder.oneplus_name("nord-4") == "OnePlus Nord 4"
    assert AndroidBuilder.pixel_name("9proxl") == "Pixel 9 Pro XL"
    assert AndroidBuilder.pixel_name("fold") == "Pixel Fold"
