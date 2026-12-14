"""Tests for a whole preflight run: check, clean, record, and what may follow.

`test_preflight.py` covers each module on its own. These drive a throwaway
tool through the real command line and the real front door, with only the
network replaced, because the promises that matter most here are about order:
what is cleaned, what is recorded, and whether the tool then runs.
"""

from __future__ import annotations as _annotations

import json
import os
import time
from typing import TYPE_CHECKING, Any

import pytest

from devtools._preflight import check as _check
from devtools._preflight.cli import Cli
from devtools._preflight.door import Dispatcher
from devtools._preflight.enums import Exit, State
from devtools._preflight.layout import Layout
from devtools._preflight.lock import Lock
from devtools._preflight.models import Source, Verdict
from devtools._preflight.probe import Prober

if TYPE_CHECKING:
    from pathlib import Path

REGISTRY = """
[[source]]
id = "feed"
url = "https://example.org/feed"
cache = "feed.txt"
consumed_by = "src/x.py"
on_removal = "everything"

  [source.fingerprint]
  kind = "regex_max_int"
  pattern = 'v(\\d+)'

[[source]]
id = "other"
url = "https://example.org/other"
cache = "other.txt"
consumed_by = "src/x.py"
on_removal = "nothing"

[[derived]]
id = "harvest"
cache = "harvest.json"
derives_from = ["feed"]
max_age_days = 30
"""


class World:
    """One fake tool, and what its upstreams answer."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.answers: dict[str, bytes | State] = {"feed": b"v1", "other": b"same"}
        self.launched: list[list[str]] = []
        self.probed = 0

    def tool(self, name: str = "fake") -> Path:
        """Declare one more tool with the same sources, and return its directory."""
        folder = self.root / name / Layout.SOURCES
        folder.mkdir(parents=True)
        (folder / Layout.REGISTRY_FILE).write_text(REGISTRY, encoding="utf-8")
        schedule = self.root / name / Layout.SCHEDULE
        schedule.mkdir()
        (schedule / Layout.SCHEDULE_FILE).write_text("[schedule]\nevery_days = 7\n")
        return self.root / name

    def cached(self, name: str, *, days_old: float = 1) -> Path:
        """Put a file in the fake tool's cache, written `days_old` days ago."""
        path = Layout.cache_dir("fake") / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("cached")
        when = time.time() - days_old * 86400
        os.utime(path, (when, when))
        return path

    def entry(self, source: str = "feed") -> dict[str, Any]:
        """What the fake tool's lock holds for `source`."""
        return json.loads(Layout.lock_path("fake").read_text(encoding="utf-8"))["sources"][source]

    def probe(self, source: Source, **_validators: str) -> Verdict:
        """Answer one probe from `answers`, in place of the network."""
        self.probed += 1
        answer = self.answers[source.id]
        if isinstance(answer, State):
            status = 404 if answer is State.GONE else 503
            return Verdict(source.id, answer, http_status=status, error=f"HTTP {status}")
        return Verdict(source.id, State.OK, body=answer, sha256=answer.hex(), bytes_len=len(answer))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """A tool called `fake` whose baseline has been recorded once."""
    world = World(tmp_path)
    monkeypatch.setattr(Layout, "TOOLS_DIR", tmp_path)

    class _Scripted(Prober):
        def probe(self, source: Source, *, etag: str = "", last_modified: str = "") -> Verdict:
            return world.probe(source, etag=etag, last_modified=last_modified)

    def _launch(_tool: str, argv: list[str]) -> int:
        world.launched.append(argv)
        return Exit.OK

    monkeypatch.setattr(_check, "Prober", _Scripted)
    monkeypatch.setattr(Dispatcher, "_run", _launch)
    world.tool()
    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK
    world.probed = 0
    return world


# ============================ a source moved ============================


def test_a_change_cleans_records_and_then_reads_ok(world: World) -> None:
    feed, harvest, other = (world.cached(n) for n in ("feed.txt", "harvest.json", "other.txt"))
    world.answers["feed"] = b"v2"

    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.CHANGED
    assert not feed.exists() and not harvest.exists()
    assert other.exists(), "an unrelated source lost its cache"
    assert world.entry()["fingerprint"] == 2
    assert "T" in world.entry()["last_changed"], "a change is recorded with its time"

    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK


def test_the_cache_is_cleaned_before_the_lock_is_rewritten(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Saved first, the lock would hold the new value and the comparison the
    # cleaning rests on would be gone.
    feed = world.cached("feed.txt")
    world.answers["feed"] = b"v2"
    seen: list[bool] = []
    save = Lock.save

    def _save(self: Lock, rebuilt: dict[str, Any]) -> bool:
        seen.append(feed.exists())
        return save(self, rebuilt)

    monkeypatch.setattr(Lock, "save", _save)
    Cli.main(["--tool", "fake", "--quiet"])

    assert seen == [False]


@pytest.mark.parametrize("flag", ["--check", "--dry-run"])
def test_looking_changes_nothing(world: World, flag: str) -> None:
    feed = world.cached("feed.txt")
    files = [Layout.lock_path("fake"), Layout.last_run_path("fake"), Layout.state_path("fake")]
    before = [path.read_bytes() for path in files]
    world.answers["feed"] = b"v2"

    assert Cli.main(["--tool", "fake", "--quiet", flag]) == Exit.CHANGED
    assert [path.read_bytes() for path in files] == before
    assert feed.exists()


# ============================ a refused build ============================


def test_the_front_door_runs_the_tool_only_after_a_clean_check(world: World) -> None:
    assert Dispatcher.main(["fake", "--only", "x"]) == Exit.OK
    assert world.launched == [["--only", "x"]]

    world.answers["other"] = State.GONE
    assert Dispatcher.main(["fake", "--allow-flaky"]) == Exit.DEAD
    assert len(world.launched) == 1, "the tool ran past a dead source"


def test_a_refused_build_keeps_the_cache_and_the_next_one_cleans_it(world: World) -> None:
    # The stale files are all an `--offline` build has while the door is shut,
    # and the lock must still remember what there is to clean afterwards.
    feed, harvest = world.cached("feed.txt"), world.cached("harvest.json")
    world.answers |= {"feed": b"v2", "other": State.GONE}

    assert Dispatcher.main(["fake"]) == Exit.DEAD
    assert feed.exists() and harvest.exists()
    assert world.entry()["fingerprint"] == 2

    world.answers["other"] = b"same"
    assert Dispatcher.main(["fake"]) == Exit.OK
    assert not feed.exists() and not harvest.exists()


def test_an_unreachable_source_is_waived_only_when_asked(world: World) -> None:
    world.answers["other"] = State.FLAKY

    assert Dispatcher.main(["fake"]) == Exit.UNREACHABLE
    assert world.launched == []
    assert Dispatcher.main(["fake", "--allow-flaky"]) == Exit.OK
    assert world.launched == [[]]


@pytest.mark.parametrize("state", [State.GONE, State.FLAKY])
def test_a_source_the_tool_builds_without_never_shuts_the_door(world: World, state: State) -> None:
    path = Layout.registry_path("fake")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('on_removal = "nothing"', 'optional = true\non_removal = "x"'))
    world.answers["other"] = state

    for _ in range(3):
        assert Dispatcher.main(["fake"]) == Exit.OK
    assert len(world.launched) == 3
    # Three runs in a row still make it somebody's job to look.
    assert Cli.main(["--tool", "fake", "--quiet", "--allow-flaky"]) == Exit.DEAD


def test_asking_for_help_checks_nothing(world: World) -> None:
    assert Dispatcher.main(["fake", "--help"]) == Exit.OK
    assert world.launched == [["--help"]]
    assert world.probed == 0


# ======================== a produced cache ========================


def test_a_change_a_scheduled_run_recorded_cleans_what_was_built_from_it(world: World) -> None:
    # CI finds the change and pushes the lock; here the source then reads ok.
    world.answers["feed"] = b"v2"
    Cli.main(["--tool", "fake", "--quiet"])
    stale = world.cached("harvest.json")

    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK
    assert not stale.exists()

    fresh = world.cached("harvest.json", days_old=-1)
    Cli.main(["--tool", "fake", "--quiet"])
    assert fresh.exists()


def test_an_old_harvest_outlives_the_source_that_would_rebuild_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    # Deleting it by age while the feed is down leaves a build nothing at all.
    harvest = world.cached("harvest.json", days_old=31)
    world.answers["feed"] = State.FLAKY

    Cli.main(["--tool", "fake", "--allow-flaky"])
    assert harvest.exists()
    assert "nothing to rebuild it from while feed is failing" in capsys.readouterr().out

    world.answers["feed"] = b"v1"
    Cli.main(["--tool", "fake", "--quiet"])
    assert not harvest.exists()


# ===================== a feed that lost its content =====================


def test_a_fingerprint_that_finds_nothing_is_a_broken_source(world: World) -> None:
    # The contract may hold over an empty release list. Read as a value it was
    # one `changed`, a deleted cache, and `ok` for ever after.
    feed = world.cached("feed.txt")
    world.answers["feed"] = b"no versions here"

    for _ in range(2):
        assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.DEAD
    assert feed.exists()
    assert world.entry()["fingerprint"] == 1, "the baseline was lost"

    world.answers["feed"] = b"v1"
    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK


def test_a_source_that_first_answers_after_failing_is_new(world: World) -> None:
    # Its entry holds a counter and no baseline, so nothing can have changed.
    Layout.lock_path("fake").unlink()
    world.answers["feed"] = State.FLAKY
    Cli.main(["--tool", "fake", "--quiet", "--allow-flaky"])
    world.answers["feed"] = b"v1"

    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK
    assert "last_changed" not in world.entry()


# ===================== what is not a check at all =====================


def test_a_run_the_network_spoiled_leaves_the_tool_due(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_check.Checker, "DEGRADED_AT_LEAST", 2)
    Layout.last_run_path("fake").unlink()
    world.answers = {"feed": State.FLAKY, "other": State.FLAKY}

    Cli.main(["--tool", "fake", "--quiet", "--allow-flaky"])
    assert not Layout.last_run_path("fake").exists()

    world.answers = {"feed": b"v1", "other": b"same"}
    Cli.main(["--tool", "fake", "--quiet"])
    assert Layout.last_run_path("fake").exists()


def test_a_watched_value_is_compared_to_its_declaration_every_run(world: World) -> None:
    config = Layout.config_path("fake")
    config.parent.mkdir()
    config.write_text(
        '[[watch]]\nid = "page"\nurl = "https://example.org/page"\nvalue = 1\n'
        'used_by = "src/x.py"\ndecision = "by hand"\n'
        "[watch.fingerprint]\nkind = \"regex_max_int\"\npattern = 'v(\\d+)'\n",
        encoding="utf-8",
    )
    world.answers["page"] = b"v1"
    assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.OK

    world.answers["page"] = b"v2"
    for _ in range(2):
        assert Cli.main(["--tool", "fake", "--quiet"]) == Exit.CHANGED


# ======================== several tools at once ========================


def test_all_runs_every_tool_and_prints_one_document(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = world.tool("aaa") / Layout.SOURCES / Layout.REGISTRY_FILE
    broken.write_text("[[sources]]\n", encoding="utf-8")

    assert Cli.main(["--all", "--json"]) == Exit.REGISTRY
    first, second = json.loads(capsys.readouterr().out)
    assert first["tool"] == "aaa" and "unknown top-level" in first["error"]
    assert second["tool"] == "fake" and second["may_proceed"]


def test_the_json_gate_answers_for_the_flags_it_was_given(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.answers["other"] = State.FLAKY

    Cli.main(["--tool", "fake", "--json"])
    assert json.loads(capsys.readouterr().out)["may_proceed"] is False
    Cli.main(["--tool", "fake", "--json", "--allow-flaky"])
    assert json.loads(capsys.readouterr().out)["may_proceed"] is True
