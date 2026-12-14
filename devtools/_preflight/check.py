"""Deciding what each source's answer means, against what the lock remembers.

`probe` reaches a source, `contract` says whether it is still valid and
`fingerprint` says what it is now. This module is the one that compares, and
therefore the only one that can conclude `changed` or `new`.

It never writes anything: the caller owns the order, because the janitor has
to run *before* the lock is rewritten. Overwriting the lock first would erase
the comparison the cleaning is based on, and every later run would see
"unchanged" and leave the cache stale forever -- the exact defect this whole
thing exists to remove.

Two things are compared, against two different baselines. A source or a
citation is compared against the lock, which is what the last run saw. A
watch is compared against its own declaration, which is what a human decided
-- so a moved decision keeps being reported until somebody revisits it,
instead of going quiet the moment it is recorded.
"""

from __future__ import annotations as _annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar

from .contract import ContractCheck
from .enums import Health, State
from .fingerprint import FingerprintValue
from .models import Registry, Report, Source, Verdict, Watch
from .probe import Prober

if TYPE_CHECKING:
    from .lock import Lock

# ============================== the checker ==============================


class Checker:
    """Probes every source in a registry and compares it to its baseline."""

    #: Above this share of unreachable sources, blame the network rather than
    #: the sources, and escalate nothing.
    DEGRADED_ABOVE: ClassVar[float] = 0.5
    #: Fewer failures than this never blame the network, whatever their share:
    #: in a tool with three sources, two dead ones are already a majority, and
    #: calling that an outage every run would keep them from ever escalating.
    DEGRADED_AT_LEAST: ClassVar[int] = 4

    def __init__(self, registry: Registry, lock: Lock, *, prober: Prober | None = None) -> None:
        """Compare `registry` against `lock`, reaching out through `prober`."""
        self.registry = registry
        self.lock = lock
        self.prober = prober or Prober()

    # --- one source -------------------------------------------------------

    def check_one(self, source: Source) -> Verdict:
        """Probe one source or ported rule and compare it to what the lock remembers."""
        digest = source.digest

        # A conditional request is an optimisation that assumes the previous
        # verdict still stands, so it is only safe on three conditions: the
        # declaration is the same one that verdict was reached under, that
        # verdict was a pass, and the validator promises the bytes rather
        # than the meaning. Any of them failing makes a 304 a lie -- a
        # tightened contract or a corrected pattern would never take effect,
        # a recorded failure would disappear on the very next run, and a
        # reshaped feed behind a weak validator would never be read again.
        # The third condition is `Lock.validators`' own; the other two are
        # here, because only the lock entry answers them.
        entry = self.lock.entry(source.id)
        trustworthy = (not digest or digest == entry.get("declaration", "")) and entry.get(
            "contract", "ok"
        ) == "ok"
        etag, last_modified = self.lock.validators(source.id) if trustworthy else ("", "")

        verdict = self._replace(
            self.prober.probe(source, etag=etag, last_modified=last_modified),
            declaration=digest,
            recorded_change=entry.get("last_changed", ""),
        )

        if not verdict.is_clear:
            return self._failed(source, verdict)

        # A 304 is the cheapest possible "unchanged": no body came back, so
        # there is nothing to run a contract over and nothing to compare.
        if verdict.body is None:
            return self._replace(
                verdict,
                state=State.OK,
                was=self.lock.fingerprint(source.id),
                now=self.lock.fingerprint(source.id),
            )

        errors = ContractCheck.run(source.contract, verdict.body)
        if errors:
            return self._failed(
                source,
                self._replace(
                    verdict, state=State.CONTRACT_BROKEN, contract_errors=errors, error=errors[0]
                ),
            )

        encoding = source.contract.encoding if source.contract else "utf-8"
        now = FingerprintValue.of(source.fingerprint, verdict.body, encoding=encoding)
        if source.fingerprint is not None and now is None:
            # The shape held and the content is gone: an empty release list,
            # or a renamed field the contract does not name. Compared as a
            # value it would be one `changed` and then `ok` for ever.
            error = f"the declared {source.fingerprint.kind} fingerprint found nothing"
            return self._failed(
                source,
                self._replace(
                    verdict, state=State.CONTRACT_BROKEN, contract_errors=(error,), error=error
                ),
            )
        was = self.lock.fingerprint(source.id)

        # An entry may exist and hold no baseline: a source whose first checks
        # all failed has only a counter.
        if was is None and not self.lock.sha256(source.id):
            state = State.NEW
        elif self._moved(was, now, verdict.sha256, self.lock.sha256(source.id)):
            state = State.CHANGED
        else:
            state = State.OK

        return self._replace(verdict, state=state, was=was, now=now)

    @classmethod
    def _moved(cls, was: Any, now: Any, sha_now: str, sha_was: str) -> bool:
        """Did upstream change?

        The semantic fingerprint decides when there is one, because it is the
        value a human can read. The hash only decides for sources that have
        no natural scalar -- otherwise a reformatted feed with an identical
        newest version would be reported as a change nobody can act on.
        """
        if now is not None or was is not None:
            return was != now
        return bool(sha_was) and sha_was != sha_now

    def _failed(self, source: Source, verdict: Verdict) -> Verdict:
        """Attach the consecutive-failure count, and its first day, a failing source carries."""
        return self._replace(
            verdict,
            consecutive=self.lock.consecutive(source.id) + 1,
            failing_since=self.lock.failing_since(source.id),
        )

    @staticmethod
    def _replace(verdict: Verdict, **changes: Any) -> Verdict:
        """Return `verdict` with `changes` applied."""
        return replace(verdict, **changes)

    # --- a hand-kept value ------------------------------------------------

    def check_watch(self, watch: Watch) -> Verdict:
        """A hand-kept value against what upstream says today.

        No conditional request and no lock entry: the baseline is the value
        declared in config.toml, which is the file a human edits when they
        revisit the decision. So a moved value is reported again every run
        until somebody does, rather than being quietly re-recorded -- which is
        the whole difference between watching a decision and tracking a feed.
        """
        probe = watch.as_source()
        verdict = self.prober.probe(probe)

        if not verdict.is_clear or verdict.body is None:
            return (
                self._failed(probe, verdict)
                if not verdict.is_clear
                else (self._replace(verdict, state=State.OK))
            )

        now = FingerprintValue.of(watch.fingerprint, verdict.body)
        state = State.OK if now == watch.value else State.CHANGED
        return self._replace(verdict, state=state, was=watch.value, now=now)

    # --- the whole declaration --------------------------------------------

    @classmethod
    def network(cls, verdicts: list[Verdict]) -> Health:
        """Whether this run's failures are the runner's fault.

        Eighteen sources do not die in the same minute, so past a point the
        honest answer is that the network went, and nothing is accused.
        """
        if not verdicts:
            return Health.OK
        flaky = sum(1 for v in verdicts if v.is_transient)
        degraded = flaky >= cls.DEGRADED_AT_LEAST and flaky / len(verdicts) > cls.DEGRADED_ABOVE
        return Health.DEGRADED if degraded else Health.OK

    def run(self) -> Report:
        """Check everything the registry declares and judge the run as a whole."""
        verdicts = [self.check_one(probe) for probe in self.registry.probes]
        verdicts += [self.check_watch(w) for w in self.registry.watches]
        network = self.network(verdicts)

        # When the network is the problem, nothing is accused: a flaky verdict
        # keeps its state for the report and the count earlier runs gave it, so
        # one bad morning neither pushes a healthy source towards "dead" nor
        # acquits one that already was.
        if network is Health.DEGRADED:
            verdicts = [
                self._replace(v, consecutive=self.lock.consecutive(v.source_id))
                if v.is_transient
                else v
                for v in verdicts
            ]

        return Report(
            tool=self.registry.tool,
            verdicts=tuple(verdicts),
            network=network,
            first_run=self.lock.is_new,
            watched=frozenset(w.id for w in self.registry.watches),
            optional=frozenset(s.id for s in self.registry.sources if s.optional),
        )
