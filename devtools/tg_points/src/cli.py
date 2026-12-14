"""The argument parsing that drives the build."""

from __future__ import annotations as _annotations

import argparse
from datetime import date
from typing import TYPE_CHECKING

from .blocks import Blocks
from .cache import Cache
from .points import Points

if TYPE_CHECKING:
    from pathlib import Path


def build(cache: Cache, today: date, data_dir: Path = Points.DATA_DIR) -> None:
    """Build the points and the blocks, then write both; nothing is written if either stops.

    Each is written beside its file first and moved over it only once both are
    on disk: the library reads the two together, so new points with old blocks
    would be worse than neither.
    """
    points = Points(cache, data_dir)
    blocks = Blocks(points)
    rows = points.collect(today)
    spans = blocks.collect(today)

    files = {Points.OUT_FILE: points.render(rows), Blocks.OUT_FILE: blocks.render(spans)}
    ready = {data_dir / name: data_dir / f"{name}.part" for name in files}
    before = {out: out.read_bytes() for out in ready if out.is_file()}
    try:
        for out, part in ready.items():
            part.write_text(files[out.name], encoding="utf-8", newline="\n")
        for out, part in ready.items():
            part.replace(out)
    except OSError as exc:
        # The first may be in place when the second turns out to be locked.
        for out, data in before.items():
            if out.read_bytes() != data:
                out.write_bytes(data)
        msg = f"could not write ({type(exc).__name__}: {exc})"
        raise SystemExit(msg) from exc
    finally:
        for part in ready.values():
            part.unlink(missing_ok=True)
    print(f"wrote {len(rows)} points and {len(spans)} blocks -> {data_dir}")


def main(argv: list[str] | None = None) -> int:
    """Parse the command line, build the data, return the exit code."""
    parser = argparse.ArgumentParser(
        description="Regenerate pytrove/data/tg_points.json and tg_blocks.json from public sources."
    )
    parser.add_argument("--offline", action="store_true", help="rebuild from the cache only")
    args = parser.parse_args(argv)

    # A build says it cannot run by raising SystemExit, and leaves the files
    # it would have replaced in place.
    try:
        build(Cache(offline=args.offline), date.today())
    except SystemExit as exc:
        why = str(exc.code).replace("\n", "\n  ")
        print(f"not built: {why}\n  the data was left as it was")
        return 1
    return 0
