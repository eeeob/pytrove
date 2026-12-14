"""Reading a tool's declarations into the model.

The only module that knows the file format, and it knows nothing about any
particular tool: discovery is a glob over `devtools/*/sources/sources.toml`, so a
new tool is registered by dropping a file in rather than by editing anything
here. Four files, one section kind each:

    sources/sources.toml    [tool], [[source]], [[derived]]
    ported/citations.toml   [[citation]]
    config/config.toml      [[watch]]
    schedule/schedule.toml  [schedule]

Only the first is required; a tool that reimplements nothing has nothing to
cite, and one nobody has decided how often to watch has no schedule.

**Every unknown key is an error rather than a shrug.** A declaration is the
record of what a tool depends on, and a typo that silently dropped a contract
would leave a source unchecked while every report said it passed. The same
goes for a regex: it is compiled here or not at all, so a bad pattern is exit
code 4 before the first request rather than a traceback out of the middle of a
check that has already touched the network.
"""

from __future__ import annotations as _annotations

import re
import sys
from typing import TYPE_CHECKING, Any, Final, TypeVar

from .enums import ContractKind, FingerprintKind, Policy, StrEnum
from .layout import Layout
from .models import Citation, Contract, Derived, Fingerprint, Registry, Schedule, Source, Watch

if TYPE_CHECKING:
    from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # via the `devtools` dependency group
    try:
        import tomli as tomllib
    except ModuleNotFoundError:  # pragma: no cover
        msg = (
            "reading a tool's .toml declarations needs tomli on Python 3.10:\n"
            "    uv sync --group devtools"
        )
        raise SystemExit(msg) from None


_E = TypeVar("_E", bound=StrEnum)


class RegistryError(SystemExit):
    """A malformed declaration. Fatal: an unchecked source is worse than none.

    One error type for all four files, because to everything upstream of here
    they are one situation with one response -- and the command line already
    turns it into the single exit code that means "the files describing this
    tool are wrong".
    """


# ============================== small validators ==============================


def _require(table: dict[str, Any], key: str, where: str) -> Any:
    """Return a key that has to be there."""
    if key not in table:
        msg = f"{where}: missing required key {key!r}"
        raise RegistryError(msg)
    return table[key]


def _reject_unknown(table: dict[str, Any], known: frozenset[str], where: str) -> None:
    """Refuse a key nothing reads."""
    unknown = sorted(set(table) - known)
    if unknown:
        msg = f"{where}: unknown key(s) {unknown}"
        raise RegistryError(msg)


def _text(table: dict[str, Any], key: str, where: str, default: str = "") -> str:
    """Return a string value, or `default` when the key is absent."""
    value = table.get(key, default)
    if not isinstance(value, str):
        msg = f"{where}: {key} must be a string, not {value!r}"
        raise RegistryError(msg)
    return value


def _count(table: dict[str, Any], key: str, where: str) -> int:
    """Return a whole number, 0 when the key is absent."""
    value = table.get(key, 0)
    # `bool` is an `int`; `true` is not a count.
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        msg = f"{where}: {key} must be a whole number, not {value!r}"
        raise RegistryError(msg)
    return value


def _tuple(table: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    """Return a list of strings, empty when the key is absent."""
    value = table.get(key, [])
    # A bare string is the likely slip, and dropping it would leave a contract
    # that asserts nothing.
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        msg = f"{where}: {key} must be a list of strings, not {value!r}"
        raise RegistryError(msg)
    return tuple(value)


def _block(table: dict[str, Any], key: str, where: str) -> dict[str, Any] | None:
    """Return a nested table, None when the key is absent."""
    value = table.get(key)
    if value is not None and not isinstance(value, dict):
        msg = f"{where}: {key} must be a table, not {value!r}"
        raise RegistryError(msg)
    return value


def _tables(data: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    """Return an array of tables, empty when the key is absent."""
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        msg = f"{path}: {key} must be written as [[{key}]]"
        raise RegistryError(msg)
    return value


def _regex(table: dict[str, Any], key: str, where: str) -> str:
    """Return a pattern that compiles, "" when the key is absent."""
    pattern = _text(table, key, where)
    try:
        re.compile(pattern)
    except re.error as exc:
        msg = f"{where}: {key} is not a valid regex: {exc}"
        raise RegistryError(msg) from None
    return pattern


def _member(enum: type[_E], value: Any, key: str, where: str) -> _E:
    """One of a closed set of values, by name of the thing it describes."""
    try:
        return enum(value)
    except ValueError:
        known = sorted(member.value for member in enum)
        msg = f"{where}: {key} {value!r}; known: {known}"
        raise RegistryError(msg) from None


def _toml(path: Path) -> dict[str, Any]:
    """Parse one declaration file."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        msg = f"{path}: {exc}"
        raise RegistryError(msg) from None


def _only_tables(data: dict[str, Any], known: frozenset[str], path: Path) -> None:
    """Refuse a top-level table nothing reads."""
    unknown = sorted(set(data) - known)
    if unknown:
        msg = f"{path}: unknown top-level table(s) {unknown}"
        raise RegistryError(msg)


def _duplicates(ids: list[str]) -> list[str]:
    """Return the ids that appear more than once."""
    return sorted({i for i in ids if ids.count(i) > 1})


# ============================== how a body is judged ==============================

CONTRACT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "kind",
        "encoding",
        "must_have_columns",
        "min_rows",
        "min_items",
        "item_keys",
        "object_keys",
        "must_contain",
        "must_match",
        "min_matches",
    }
)

FINGERPRINT_KEYS: Final[frozenset[str]] = frozenset({"kind", "pattern"})


def _contract(table: dict[str, Any] | None, where: str) -> Contract | None:
    """Parse a `[source.contract]` block."""
    if table is None:
        return None
    _reject_unknown(table, CONTRACT_KEYS, where)

    return Contract(
        kind=_member(ContractKind, _require(table, "kind", where), "contract kind", where),
        encoding=_text(table, "encoding", where, "utf-8"),
        must_have_columns=_tuple(table, "must_have_columns", where),
        min_rows=_count(table, "min_rows", where),
        min_items=_count(table, "min_items", where),
        item_keys=_tuple(table, "item_keys", where),
        object_keys=_tuple(table, "object_keys", where),
        must_contain=_tuple(table, "must_contain", where),
        must_match=_regex(table, "must_match", where),
        min_matches=_count(table, "min_matches", where),
    )


def _fingerprint(table: dict[str, Any], where: str) -> Fingerprint:
    """Parse a fingerprint block."""
    _reject_unknown(table, FINGERPRINT_KEYS, where)

    kind = _member(FingerprintKind, _require(table, "kind", where), "fingerprint kind", where)
    if kind.needs_pattern and not table.get("pattern"):
        msg = f"{where}: fingerprint kind {kind} needs a pattern"
        raise RegistryError(msg)

    return Fingerprint(kind=kind, pattern=_regex(table, "pattern", where))


# ============================== sources/sources.toml ==============================

TOOL_KEYS: Final[frozenset[str]] = frozenset({"name", "scratch", "notes"})

SOURCE_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "url",
        "probe_url",
        "cache",
        "on_change",
        "optional",
        "contract",
        "fingerprint",
        "consumed_by",
        "on_removal",
        "notes",
    }
)

DERIVED_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "cache",
        "derives_from",
        "on_change",
        "max_age_days",
        "record_max_age_days",
        "cost",
        "consumed_by",
        "notes",
    }
)


def _source(table: dict[str, Any], index: int) -> Source:
    """Parse one `[[source]]`."""
    where = f"[[source]] #{index} ({table.get('id', '?')})"
    _reject_unknown(table, SOURCE_KEYS, where)
    _require(table, "id", where)
    fingerprint = _block(table, "fingerprint", where)
    optional = table.get("optional", False)
    if not isinstance(optional, bool):
        msg = f"{where}: optional must be true or false, not {optional!r}"
        raise RegistryError(msg)

    source = Source(
        id=_text(table, "id", where),
        url=_text(table, "url", where),
        probe_url=_text(table, "probe_url", where),
        cache=_text(table, "cache", where),
        on_change=_member(Policy, table.get("on_change", Policy.DELETE), "on_change", where),
        contract=_contract(_block(table, "contract", where), where),
        fingerprint=None if fingerprint is None else _fingerprint(fingerprint, where),
        optional=optional,
        consumed_by=_text(table, "consumed_by", where),
        on_removal=_text(table, "on_removal", where),
        notes=_text(table, "notes", where),
    )

    if not source.target:
        msg = f"{where}: needs either url or probe_url"
        raise RegistryError(msg)
    if source.url and source.probe_url:
        msg = f"{where}: url and probe_url are mutually exclusive"
        raise RegistryError(msg)
    if source.url and not source.cache:
        msg = f"{where}: a fetched url needs a cache name"
        raise RegistryError(msg)
    if source.probe_url and source.cache:
        msg = f"{where}: a probe_url caches nothing; declare its cache as [[derived]]"
        raise RegistryError(msg)
    for key in ("consumed_by", "on_removal"):
        if not getattr(source, key):
            msg = (
                f"{where}: {key} is required -- a failure report has to tell a "
                f"developer where this source is read and what its loss costs"
            )
            raise RegistryError(msg)
    return source


def _derived(table: dict[str, Any], index: int, source_ids: set[str]) -> Derived:
    """Parse one `[[derived]]`, whose inputs are among `source_ids`."""
    where = f"[[derived]] #{index} ({table.get('id', '?')})"
    _reject_unknown(table, DERIVED_KEYS, where)
    for key in ("id", "cache"):
        _require(table, key, where)

    derived = Derived(
        id=_text(table, "id", where),
        cache=_text(table, "cache", where),
        derives_from=_tuple(table, "derives_from", where),
        on_change=_member(Policy, table.get("on_change", Policy.DELETE), "on_change", where),
        max_age_days=_count(table, "max_age_days", where),
        record_max_age_days=_count(table, "record_max_age_days", where),
        cost=_text(table, "cost", where),
        consumed_by=_text(table, "consumed_by", where),
        notes=_text(table, "notes", where),
    )

    if not derived.derives_from:
        msg = (
            f"{where}: derives_from is required -- a produced cache has no URL "
            f"to revalidate, so a source it was built from is the only signal"
        )
        raise RegistryError(msg)
    unknown = sorted(set(derived.derives_from) - source_ids)
    if unknown:
        msg = f"{where}: derives_from names no such source: {unknown}"
        raise RegistryError(msg)
    if derived.on_change is Policy.MERGE and not derived.record_max_age_days:
        msg = (
            f"{where}: on_change = 'merge' needs record_max_age_days, or the "
            f"file grows forever and keeps devices no dump has shown in years"
        )
        raise RegistryError(msg)
    return derived


# ============================== ported/citations.toml ==============================

CITATION_KEYS: Final[frozenset[str]] = frozenset(
    {"id", "url", "anchors", "ported_to", "on_drift", "notes"}
)


def _citation(table: dict[str, Any], index: int) -> Citation:
    """Parse one `[[citation]]`."""
    where = f"[[citation]] #{index} ({table.get('id', '?')})"
    _reject_unknown(table, CITATION_KEYS, where)

    for key in ("id", "url", "ported_to", "on_drift"):
        _require(table, key, where)

    anchors = _tuple(table, "anchors", where)
    if not anchors:
        msg = (
            f"{where}: anchors is required -- a citation with nothing to look "
            f"for would pass while the rule it quotes was rewritten"
        )
        raise RegistryError(msg)

    return Citation(
        id=_text(table, "id", where),
        url=_text(table, "url", where),
        anchors=anchors,
        ported_to=_text(table, "ported_to", where),
        on_drift=_text(table, "on_drift", where).strip(),
        notes=_text(table, "notes", where).strip(),
    )


def _citations(tool: str) -> tuple[Citation, ...]:
    """Parse a tool's ported rules; a tool may have none."""
    path = Layout.citations_path(tool)
    if not path.is_file():
        return ()

    data = _toml(path)
    _only_tables(data, frozenset({"citation"}), path)
    found = tuple(
        _citation(table, index) for index, table in enumerate(_tables(data, "citation", path), 1)
    )

    duplicate = _duplicates([c.id for c in found])
    if duplicate:
        msg = f"{path}: duplicate citation id(s) {duplicate}"
        raise RegistryError(msg)
    return found


# ============================== config/config.toml ==============================

WATCH_KEYS: Final[frozenset[str]] = frozenset(
    {"id", "url", "value", "fingerprint", "used_by", "decision", "notes"}
)


def _watch(table: dict[str, Any], index: int) -> Watch:
    """Parse one `[[watch]]`."""
    where = f"[[watch]] #{index} ({table.get('id', '?')})"
    _reject_unknown(table, WATCH_KEYS, where)

    for key in ("id", "url", "value", "used_by", "decision"):
        _require(table, key, where)

    block = _block(table, "fingerprint", where)
    if block is None:
        msg = (
            f"{where}: needs a [watch.fingerprint] block -- without one there "
            f"is no number to compare the declared value against"
        )
        raise RegistryError(msg)

    return Watch(
        id=_text(table, "id", where),
        url=_text(table, "url", where),
        value=table["value"],
        fingerprint=_fingerprint(block, where),
        used_by=_text(table, "used_by", where),
        decision=_text(table, "decision", where).strip(),
        notes=_text(table, "notes", where).strip(),
    )


def _watches(tool: str) -> tuple[Watch, ...]:
    """Parse a tool's watched values; a tool may have none."""
    path = Layout.config_path(tool)
    if not path.is_file():
        return ()

    data = _toml(path)
    _only_tables(data, frozenset({"watch"}), path)
    found = tuple(
        _watch(table, index) for index, table in enumerate(_tables(data, "watch", path), 1)
    )

    duplicate = _duplicates([w.id for w in found])
    if duplicate:
        msg = f"{path}: duplicate watch id(s) {duplicate}"
        raise RegistryError(msg)
    return found


# ============================== schedule/schedule.toml ==============================

SCHEDULE_SECTION: Final[str] = "schedule"
SCHEDULE_KEYS: Final[frozenset[str]] = frozenset({"every_days", "notes"})


def load_schedule(tool: str) -> Schedule:
    """Parse one tool's cadence. Raises `RegistryError` on anything odd.

    Kept out of `Registry` because it is not something the checker compares
    against anything: it decides whether a scheduled run checks this tool
    today, and tells the report how long three runs take.
    """
    path = Layout.schedule_path(tool)
    where = f"{path.parent.name}/{path.name}"

    if not path.is_file():
        msg = f"{where}: {tool} declares no schedule"
        raise RegistryError(msg)

    data = _toml(path)
    _only_tables(data, frozenset({SCHEDULE_SECTION}), path)
    table = data.get(SCHEDULE_SECTION)
    if not isinstance(table, dict):
        msg = f"{where}: missing the [{SCHEDULE_SECTION}] table"
        raise RegistryError(msg)
    _reject_unknown(table, SCHEDULE_KEYS, where)

    every = table.get("every_days")
    # `bool` is an `int`; `true` is not a number of days.
    if not isinstance(every, int) or isinstance(every, bool) or every < 1:
        msg = (
            f"{where}: [{SCHEDULE_SECTION}] needs every_days, a whole number of "
            f"days of at least 1, not {every!r}"
        )
        raise RegistryError(msg)

    return Schedule(tool=tool, every_days=every, notes=_text(table, "notes", where).strip())


def find_schedule(tool: str) -> Schedule | None:
    """The tool's cadence, or None when it declares none.

    Soft on purpose. A check run by hand needs no cadence at all, and a tool
    is allowed to exist before anyone has decided how often to watch it; the
    place a missing schedule matters is the workflow, and a test is what
    notices it there.
    """
    return load_schedule(tool) if Layout.schedule_path(tool).is_file() else None


# ============================== the whole declaration ==============================


def load(tool: str) -> Registry:
    """Parse one tool's declarations. Raises `RegistryError` on anything odd."""
    path = Layout.registry_path(tool)
    if not path.is_file():
        msg = (
            f"no registry for {tool!r}: {path} is missing.\n"
            f"tools with one: {', '.join(Layout.tools()) or '(none)'}"
        )
        raise RegistryError(msg)

    data = _toml(path)
    _only_tables(data, frozenset({"tool", "source", "derived"}), path)
    meta = _block(data, "tool", str(path)) or {}
    _reject_unknown(meta, TOOL_KEYS, "[tool]")

    declared = meta.get("name", tool)
    if declared != tool:
        msg = f"{path}: [tool] name is {declared!r} but it sits in {tool!r}/"
        raise RegistryError(msg)

    sources = tuple(_source(t, i) for i, t in enumerate(_tables(data, "source", path), 1))
    ids = [s.id for s in sources]
    duplicate = _duplicates(ids)
    if duplicate:
        msg = f"{path}: duplicate source id(s) {duplicate}"
        raise RegistryError(msg)

    derived = tuple(
        _derived(t, i, set(ids)) for i, t in enumerate(_tables(data, "derived", path), 1)
    )

    citations = _citations(tool)
    watches = _watches(tool)

    declared_ids = [*ids, *(c.id for c in citations), *(w.id for w in watches)]
    clash = _duplicates(declared_ids)
    if clash:
        msg = (
            f"{path}: {clash} is declared more than once across sources, "
            f"citations and watches; each id is one kind of promise"
        )
        raise RegistryError(msg)

    caches = [s.cache for s in sources if s.cache] + [d.cache for d in derived]
    clashing = _duplicates(caches)
    if clashing:
        msg = f"{path}: two entries claim the same cache file {clashing}"
        raise RegistryError(msg)

    return Registry(
        tool=tool,
        tool_dir=Layout.tool_dir(tool),
        cache_dir=Layout.cache_dir(tool),
        scratch=_tuple(meta, "scratch", "[tool]"),
        sources=sources,
        derived=derived,
        citations=citations,
        watches=watches,
    )
