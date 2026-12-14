"""Tests for the download cache: what it believes, and what it refuses to keep."""

from __future__ import annotations as _annotations

from typing import TYPE_CHECKING, Any
from urllib.error import URLError

import pytest

from devtools.device_catalogs.src.cache import Cache

if TYPE_CHECKING:
    from pathlib import Path


def test_a_download_is_cached_and_not_asked_for_again(cache: Any) -> None:
    cache.answers["u"] = [1]

    assert cache.fetch_json("f.json", "u") == cache.fetch_json("f.json", "u") == [1]
    assert cache.asked == ["u"]


def test_a_source_that_does_not_answer_stops_the_platform(cache: Any) -> None:
    # `cli` carries on to the next platform only for a `SystemExit`.
    cache.answers["u"] = URLError("down")

    with pytest.raises(SystemExit, match=r"u did not answer \(URLError"):
        cache.fetch("f", "u")
    assert not cache.has("f")


def test_an_error_page_is_not_kept_for_the_next_run(cache: Any) -> None:
    cache.answers["u"] = b"<html>busy</html>"
    with pytest.raises(SystemExit, match=r"f\.json from u is not JSON"):
        cache.fetch_json("f.json", "u")

    cache.answers["u"] = {"ok": 1}
    assert cache.fetch_json("f.json", "u") == {"ok": 1}


def test_a_damaged_harvest_is_named_and_left_alone(cache: Any) -> None:
    # It may be thousands of requests' worth, so deleting it is for a person.
    cache.path("h.json").write_text("[1,")

    with pytest.raises(SystemExit, match=r"h\.json is not JSON .* delete it"):
        cache.read_json("h.json")
    assert cache.has("h.json")


def test_an_interrupted_write_leaves_no_file_to_believe(
    cache: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _interrupted(self: Path, _data: bytes) -> int:
        self.touch()
        raise KeyboardInterrupt

    monkeypatch.setattr(type(cache.directory), "write_bytes", _interrupted)

    with pytest.raises(KeyboardInterrupt):
        cache.write_json("h.json", [1])
    assert not cache.has("h.json")


def test_offline_never_reaches_for_the_network(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="--offline but"):
        Cache(tmp_path, offline=True).fetch("f", "u")


def test_lines_are_read_back_as_they_were_written(cache: Any) -> None:
    cache.write_lines("l.txt", ["a/b", "é"])

    assert cache.read_lines("l.txt") == ["a/b", "é"]
