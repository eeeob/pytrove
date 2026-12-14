"""The download cache: the only module that touches the network."""

from __future__ import annotations as _annotations

import json
import os
import shutil
import stat
import urllib.request
from http.client import HTTPException
from typing import TYPE_CHECKING, Any, NoReturn

from .shared import CACHE_DIR, USER_AGENT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

# =============================== cache ===============================


class Cache:
    """The download cache, and the only place that touches the network.

    The cache always wins over the network, even without `--offline`: that is
    what makes a rebuild deterministic and lets the whole script run with no
    connection. To genuinely refresh a source, delete its file (or the whole
    directory) first.
    """

    def __init__(self, directory: Path = CACHE_DIR, *, offline: bool = False) -> None:
        """Cache under `directory`; `offline` forbids any network access."""
        self.directory = directory
        self.offline = offline

    # --- paths -----------------------------------------------------------

    def path(self, name: str) -> Path:
        """Return the path of the cache entry `name`."""
        return self.directory / name

    def has(self, name: str) -> bool:
        """Return whether the cache entry `name` exists."""
        return self.path(name).is_file()

    def missing(self, hint: str) -> NoReturn:
        """Abort because a cache entry `--offline` needs is not there."""
        raise SystemExit(hint)

    # --- cached downloads -------------------------------------------------

    def fetch(self, name: str, url: str) -> bytes:
        """`url`, from the cache when it is there and from the network when not.

        A source that does not answer stops the platform that needs it: an
        outage is never read as an empty source, and `cli` builds the rest.
        """
        path = self.path(name)
        if path.exists():
            return path.read_bytes()
        if self.offline:
            msg = f"--offline but {path} is missing"
            raise SystemExit(msg)

        try:
            data = self.download(url)
        except (OSError, HTTPException) as exc:
            msg = f"{url} did not answer ({type(exc).__name__}: {exc})"
            raise SystemExit(msg) from exc
        self._store(name, data)
        print(f"  downloaded {name} ({len(data)} bytes)")
        return data

    def fetch_text(
        self, name: str, url: str, *, encoding: str = "utf-8", errors: str = "strict"
    ) -> str:
        """Return the cache entry `name`, fetched from `url` if absent, as text."""
        return self.fetch(name, url).decode(encoding, errors)

    def fetch_json(self, name: str, url: str) -> Any:
        """Return the cache entry `name`, fetched from `url` if absent, as JSON.

        A body that is not JSON is dropped: the cache wins over the network, so
        an error page kept here would be read again on every later run.
        """
        data = self.fetch(name, url)
        try:
            return json.loads(data)
        except ValueError as exc:
            self.path(name).unlink()
            msg = f"{name} from {url} is not JSON ({exc}); it was dropped, so run again"
            raise SystemExit(msg) from exc

    # --- uncached network -------------------------------------------------

    def download(self, url: str, *, timeout: int = 180) -> bytes:
        """Download `url` without caching and return its body."""
        # `with`, not a bare call: the DMI and firmware steps download from a
        # dozen threads at once, and leaving each socket to the garbage
        # collector keeps connections open for as long as it takes to notice.
        request = urllib.request.Request(url, headers=USER_AGENT)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()

    def get_json(self, url: str) -> Any:
        """Make a single uncached JSON request.

        For sources queried per device rather than downloaded whole (ipsw.me).
        """
        return json.loads(self.download(url))

    # --- cache-only storage ----------------------------------------------

    def _store(self, name: str, data: bytes) -> None:
        """Write the cache entry `name` whole or not at all.

        Any file here is believed on sight, so half of one, left by a run that
        was interrupted, would be built from without a word.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        partial = self.path(f"{name}.part")
        partial.write_bytes(data)
        partial.replace(self.path(name))

    def read_json(self, name: str) -> Any:
        """Read the cache entry `name` as JSON."""
        try:
            return json.loads(self.path(name).read_text(encoding="utf-8"))
        except ValueError as exc:
            msg = f"{self.path(name)} is not JSON ({exc}); delete it to harvest again"
            raise SystemExit(msg) from exc

    def write_json(self, name: str, value: Any) -> None:
        """Write `value` to the cache entry `name` as JSON."""
        self._store(name, json.dumps(value).encode())

    def read_lines(self, name: str) -> list[str]:
        """Read the cache entry `name` as a list of lines."""
        return self.path(name).read_text(encoding="utf-8").splitlines()

    def write_lines(self, name: str, lines: Iterable[str]) -> None:
        """Write `lines` to the cache entry `name`, one per line."""
        self._store(name, "\n".join(lines).encode())

    def wipe(self, name: str) -> None:
        """Delete a cached directory, clearing read-only bits as it goes.

        git marks its objects read-only, which makes a plain rmtree fail on
        Windows and silently leave the clone behind.
        """

        def drop_readonly(func: Callable[[str], object], path: str, _exc: object) -> None:
            """Make `path` writable and try again."""
            os.chmod(path, stat.S_IWRITE)
            func(path)

        target = self.path(name)
        if target.exists():
            shutil.rmtree(target, onerror=drop_readonly)
