"""What the device catalog tests share: a cache whose network is a dictionary."""

from __future__ import annotations as _annotations

import json
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError

import pytest

from devtools.device_catalogs.src.cache import Cache

if TYPE_CHECKING:
    from pathlib import Path


class FakeNetCache(Cache):
    """A cache in a temporary directory, downloading out of `answers`.

    An answer is a body, anything JSON can hold, or the exception to raise. A
    url with no answer is a 404, which is what a missing file is upstream.
    """

    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.answers: dict[str, Any] = {}
        self.asked: list[str] = []

    def throttle(self, url: str) -> None:
        """Make `url` answer the way a rate limit does."""
        self.answers[url] = HTTPError(url, 429, "Too Many Requests", {}, None)  # type: ignore[arg-type]

    def download(self, url: str, *, timeout: int = 180) -> bytes:
        """Answer `url` from `answers`."""
        del timeout
        self.asked.append(url)
        answer = self.answers.get(url, HTTPError(url, 404, "Not Found", {}, None))  # type: ignore[arg-type]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, bytes) else json.dumps(answer).encode()


@pytest.fixture
def cache(tmp_path: Path) -> FakeNetCache:
    """An empty cache with nothing to download."""
    return FakeNetCache(tmp_path)
