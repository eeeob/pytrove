"""The gated order, which is the whole point of this package.

    1. check the sources   -- a failure stops everything
    2. clean the cache     -- only what the check proved stale
    3. run the tool        -- reached only if both succeeded

Steps 1 and 2 are here. Step 3 belongs to whoever asked: the front door runs
the tool, and `python -m devtools._preflight` stops after step 2.

The critical ordering is inside step 2: **the janitor runs before the lock is
rewritten.** The lock records what upstream looked like last time and the
cleaning is decided by comparing against it -- save it first and the evidence
is gone, so every later run concludes "unchanged" and the cache stays stale
forever. That is the original defect this package exists to remove: a tool's
cache layer returns a cached file whenever one exists, even with a network
available, so without something cleaning from the outside a changed source is
never noticed.
"""

from __future__ import annotations as _annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .check import Checker
from .enums import Health
from .janitor import Janitor
from .layout import Layout
from .lock import LastRun, Lock, RunState
from .registry import find_schedule, load

if TYPE_CHECKING:
    from datetime import date

    from .models import Action, Registry, Report, Schedule

# ============================== one tool ==============================


class Preflight:
    """One tool's check and clean, in the order that keeps them meaningful."""

    def __init__(self, tool: str, *, dry_run: bool = False) -> None:
        """Load the declarations, the lock and the run files of `tool`."""
        self.tool = tool
        self.dry_run = dry_run
        self.registry: Registry = load(tool)
        self.schedule: Schedule | None = find_schedule(tool)
        self.lock = Lock(Layout.lock_path(tool))
        self.last_run = LastRun(Layout.last_run_path(tool))
        self.state = RunState(Layout.state_path(tool))

    def skip_reason(self, today: date) -> str:
        """Why a scheduled run leaves this tool alone today, or "" when it is due.

        A tool with no schedule is never due: it is checked only by hand.
        """
        if self.schedule is None:
            return "declares no schedule, so only a run by hand checks it"
        checked = self.last_run.read()
        if checked is None or self.schedule.due(checked, today):
            return ""
        return f"checked {checked}, not due until {self.schedule.next_due(checked)}"

    # --- step 1 -----------------------------------------------------------

    def check(self) -> Report:
        """Ask every upstream how it is, and change nothing."""
        return Checker(self.registry, self.lock).run()

    # --- step 2 -----------------------------------------------------------

    def clean(self, report: Report, *, allow_flaky: bool = False) -> list[Action]:
        """Runs before the lock is saved, deliberately. See the module docstring.

        A report that may not proceed cleans nothing: the build that would
        refill the cache is not going to run, and until then the stale files
        are all an `--offline` build has. The lock records when each change was
        found, so the next run that may proceed still cleans for it.
        """
        if not report.may_proceed(allow_flaky=allow_flaky):
            return []
        return Janitor(self.registry, dry_run=self.dry_run).run(report)

    def record(self, report: Report, actions: list[Action], duration_s: float) -> bool:
        """Persist the lock, the day of this check and the run state. Returns whether the lock changed.

        A run the network spoiled is not a check: its day is left unrecorded,
        so the tool is still due tomorrow rather than in `every_days`.
        """
        if self.dry_run:
            return False
        wrote = self.lock.save(self.lock.rebuild(self.registry, list(report.verdicts)))
        if report.network is Health.OK:
            self.last_run.write(datetime.now(timezone.utc).date())
        self.state.write(
            verdicts=list(report.verdicts),
            network=report.network,
            pruned=Janitor.removed(actions),
            duration_s=duration_s,
        )
        return wrote
