"""`python -m devtools._preflight`: check and clean, and nothing else.

Arguments in, an exit code out. The work is `flight.Preflight`; the decisions
are `Report.exit_code`; this module only reads a command line and prints what
came back, so the one thing to look for here is that nothing judges anything.

Naming a tool is required. Running over everything is a decision, not a
default: one of these caches is 20 MB and 5,700 requests to rebuild, and it
should not be touched because somebody typed the command bare.
"""

from __future__ import annotations as _annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, ClassVar

from .enums import Exit
from .flight import Preflight
from .layout import Layout
from .registry import RegistryError
from .report import JsonReport, TextReport

if TYPE_CHECKING:
    from collections.abc import Sequence

# ============================== the command ==============================


class Cli:
    """Argument parsing and the top-level flow."""

    PROG: ClassVar[str] = "python -m devtools._preflight"

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        """Build the argument parser."""
        parser = argparse.ArgumentParser(
            prog=cls.PROG, description="Check a tool's sources and clean its stale cache."
        )

        which = parser.add_mutually_exclusive_group()
        which.add_argument(
            "--tool", metavar="NAME", help="the tool directory under devtools/ to work on"
        )
        which.add_argument("--all", action="store_true", help="every tool that declares sources")
        which.add_argument(
            "--list", action="store_true", help="list the tools that declare sources, and exit"
        )

        stage = parser.add_mutually_exclusive_group()
        stage.add_argument("--check", action="store_true", help="check only; touch no cache")
        stage.add_argument("--janitor", action="store_true", help="check and clean, the default")

        parser.add_argument(
            "--due",
            action="store_true",
            help="skip a tool its schedule says is not due today; what the daily workflow runs",
        )
        parser.add_argument(
            "--allow-flaky", action="store_true", help="treat an unreachable source as passable"
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="report what would be cleaned, change nothing"
        )
        parser.add_argument("--json", action="store_true", help="machine-readable output")
        parser.add_argument(
            "--quiet", action="store_true", help="print nothing; the exit code is the answer"
        )
        return parser

    # --- one tool ---------------------------------------------------------

    @classmethod
    def one(cls, tool: str, args: argparse.Namespace, documents: list[dict[str, Any]]) -> int:
        """Check one tool and return its exit code.

        Under `--json` the report goes to `documents` instead of the terminal,
        because `--all` has to print one document and not one per tool.
        """
        started = time.monotonic()
        flight = Preflight(tool, dry_run=args.dry_run or args.check)

        # Judged before any request: a tool that is not due costs the daily run nothing.
        if args.due and (reason := flight.skip_reason(datetime.now(timezone.utc).date())):
            documents.append({"tool": tool, "skipped": reason})
            if not (args.quiet or args.json):
                print(f"  {reason}")
            return Exit.OK

        report = flight.check()
        actions = [] if args.check else flight.clean(report, allow_flaky=args.allow_flaky)
        wrote = flight.record(report, actions, time.monotonic() - started)

        documents.append(
            JsonReport.build(
                report,
                flight.registry,
                actions,
                schedule=flight.schedule,
                allow_flaky=args.allow_flaky,
            )
        )
        if not (args.quiet or args.json):
            print(
                TextReport.render(
                    report,
                    flight.registry,
                    actions,
                    dry_run=flight.dry_run,
                    allow_flaky=args.allow_flaky,
                )
            )
            if wrote:
                print(
                    f"  lock updated: {Layout.lock_path(tool).relative_to(Layout.TOOLS_DIR.parent)}"
                )

        return report.exit_code(allow_flaky=args.allow_flaky)

    # --- entry point ------------------------------------------------------

    @classmethod
    def main(cls, argv: Sequence[str] | None = None) -> int:
        """Run the tools the command line names and return the worst exit code."""
        args = cls.parser().parse_args(argv)

        if args.list:
            for tool in Layout.tools():
                print(tool)
            return Exit.OK

        if args.all:
            tools = Layout.tools()
            if not tools:
                print("no tool under devtools/ declares sources", file=sys.stderr)
                return Exit.REGISTRY
        elif args.tool:
            tools = [args.tool]
        else:
            cls.parser().error("name a tool with --tool, or pass --all")
            return Exit.REGISTRY  # unreachable; parser exits

        worst: int = Exit.OK
        documents: list[dict[str, Any]] = []
        for index, tool in enumerate(tools):
            if len(tools) > 1 and not args.quiet and not args.json:
                print(f"{'' if index == 0 else chr(10)}== {tool}")
            try:
                code = cls.one(tool, args, documents)
            except RegistryError as exc:
                print(f"{tool}: {exc}", file=sys.stderr)
                code = Exit.REGISTRY
                documents.append({"tool": tool, "error": str(exc)})
            worst = Exit.worse(worst, code)

        if args.json and not args.quiet:
            # One tool is an object and `--all` a list, however many there are.
            print(json.dumps(documents if args.all else documents[0], indent=1))
        return worst


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    return Cli.main(argv)
