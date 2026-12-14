"""Retail phone identity read out of stock firmware dumps."""

from __future__ import annotations as _annotations

import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.client import HTTPException
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar
from urllib.error import HTTPError

from .shared import TODAY

if TYPE_CHECKING:
    from collections.abc import Callable

    from .cache import Cache

_In = TypeVar("_In")
_Out = TypeVar("_Out")

# ------------------- firmware harvest (Chinese OEM phones) -------------------


class FirmwareHarvest:
    """Retail device names and newest Android releases from stock firmware.

    Reads `Build.MANUFACTURER`/`Build.MODEL` and the newest Android release
    shipped out of stock firmware on dumps.tadiphone.dev.

    Needed because endoflife.date tracks no Chinese phone brand -- of its 483
    products the only phone families are pixel, samsung-mobile, oneplus,
    motorola-mobility and nokia -- and Google's catalog carries no dates. The
    firmware itself carries both, so these brands are evidenced the same way
    Xiaomi is: a measured ceiling, and a floor derived from it.

    Two layouts exist and both are handled:

      * vivo writes the real values straight into each partition's build.prop.
      * oplus (OPPO and realme) writes placeholders there -- `manufacturer` is
        literally "oplus" and `model` is an internal codename -- and defers the
        retail values to `/odm/etc/${ro.boot.prjname}/build.${ro.boot.flag}.prop`,
        a file the bootloader picks per project and region. Since the boot
        variables cannot be known from a static dump, the numbered project
        directory is listed and every `build.*.prop` in it is read; the regional
        files are what give a phone its several model codes.

    The harvest is cumulative, which no other cache here is: see `merge`.

    Honor and Huawei are deliberately absent. Huawei has no Android 13+ dump at
    all because it moved to HarmonyOS, and the Honor dumps are GSI or enterprise
    images that report `manufacturer=unknown` with `model=magic`, so neither
    yields a retail string.
    """

    #: Served by cgit: one repository per device codename, one branch per dump.
    WEB: ClassVar[str] = "https://dumps.tadiphone.dev/dumps"
    RECORDS_FILE: ClassVar[str] = "firmware_records.json"
    #: What `devtools/_preflight`'s janitor renames RECORDS_FILE to when a source
    #: it derives from moves -- `on_change = "merge"` on the firmware_records
    #: entry in sources/sources.toml. This filename is the entire interface
    #: between the two: nothing here imports the checker, and the janitor
    #: knows only how to rename a file, never what is inside one. When no
    #: `.prev` file exists the harvest behaves exactly as it did before.
    PREV_FILE: ClassVar[str] = "firmware_records.prev.json"
    #: How long a device survives without a dump proving it again. Must stay
    #: in step with `record_max_age_days` on that same registry entry.
    RECORD_MAX_AGE_DAYS: ClassVar[int] = 730

    #: Brand subgroup under /dumps -> the Play "Retail Branding" it maps to.
    #: Only brands whose dumps were checked to carry retail props are here.
    BRANDS: ClassVar[dict[str, str]] = {
        "oppo": "oppo",
        "realme": "realme",
        "vivo": "vivo",
    }

    #: Dumps older than this are ignored: the catalog only carries current
    #: hardware, and `AndroidBuilder.MIN_SDK` would drop them anyway.
    MIN_ANDROID: ClassVar[int] = 13
    #: The host answers about two requests a second and a 429 past that:
    #: measured, two workers lost none of 30 requests and four lost 13.
    WORKERS: ClassVar[int] = 2
    #: Seconds to wait before each retry of a request the host turned away.
    BACKOFF: ClassVar[tuple[int, ...]] = (2, 5, 15, 30)
    #: The share of the dumps that must be read. A dump that cannot be is a
    #: phone missing from the catalog, so past this the harvest is not one.
    MIN_READ: ClassVar[float] = 0.90

    #: A repository on a brand's page, a branch in a ref advertisement, and an
    #: entry of a directory served raw; a directory's link ends in a slash.
    REPO_LINK: ClassVar[re.Pattern[str]] = re.compile(
        r"class='sublevel-repo'><a href='/dumps/([^'?]+)/'"
    )
    BRANCH_REF: ClassVar[re.Pattern[str]] = re.compile(r"[0-9a-f]{40} refs/heads/(\S+)")
    TREE_LINK: ClassVar[re.Pattern[str]] = re.compile(r"<li><a href='([^'?]+)[^']*'>([^<]+)</a>")

    #: The Android release and the build timestamp both sit in the branch name,
    #: e.g. "qssi_64-user-16-BP2A.250605.015-1775558843758-release-keys--IN".
    BRANCH_RELEASE: ClassVar[re.Pattern[str]] = re.compile(r"-user-(\d+)-")
    BRANCH_STAMP: ClassVar[re.Pattern[str]] = re.compile(r"-(\d{13})-")

    #: AOSP's default `ro.product.property_source_order`; a device may override
    #: it, and the resolved value is whichever partition in this order names the
    #: property first (property_service.cpp).
    SOURCE_ORDER: ClassVar[tuple[str, ...]] = ("product", "odm", "vendor", "system_ext", "system")
    SOURCE_ORDER_PROP: ClassVar[str] = "ro.product.property_source_order"

    #: Where each partition keeps its build.prop inside a dump.
    PROP_PATH: ClassVar[dict[str, str]] = {
        "product": "product/etc/build.prop",
        "odm": "odm/etc/build.prop",
        "vendor": "vendor/build.prop",
        "system_ext": "system_ext/etc/build.prop",
        "system": "system/system/build.prop",
    }
    #: Where the bootloader-selected overlay lives, and what its files look like.
    OVERLAY_DIR: ClassVar[str] = "odm/etc"
    OVERLAY_PREFIX: ClassVar[str] = "build."
    OVERLAY_SUFFIX: ClassVar[str] = ".prop"

    #: Build-system placeholders that are not retail values. A model or
    #: manufacturer matching one of these means the real value is elsewhere.
    #: "qualcomm" is in here because some dumps carry a partition whose props
    #: are still the chip vendor's defaults, which resolve to
    #: manufacturer=QUALCOMM with the SoC codename as the model ("Kona for
    #: arm64", "Lahaina for arm64"). Treating it as a placeholder sends the
    #: resolver on to the overlay, where the retail values are.
    PLACEHOLDER: ClassVar[frozenset[str]] = frozenset(
        {
            "unknown",
            "alps",
            "oplus",
            "magic",
            "qssi",
            "mssi",
            "generic",
            "android",
            "aosp",
            "gsi",
            "sys",
            "none",
            "qualcomm",
            "qti",
            "",
        }
    )
    #: What a retail Build.MODEL looks like, so a leftover codename is dropped.
    MODEL_SHAPE: ClassVar[re.Pattern[str]] = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{2,31}")
    #: A generic-system-image model, which is never what a handset reports.
    MODEL_REJECT: ClassVar[re.Pattern[str]] = re.compile(r"\bfor\s+arm", re.I)

    PROP_LINE: ClassVar[re.Pattern[str]] = re.compile(
        r"^(ro\.product(?:\.[a-z_]+)?\.(?:model|manufacturer))=(.*)$", re.M
    )

    def __init__(self, cache: Cache) -> None:
        """Keep the cache the harvest reads and writes through."""
        self.cache = cache

    # --- the host ---------------------------------------------------------

    def answer(self, path: str) -> str | None:
        """What the host serves at `path`, or None when it says there is nothing.

        Only a 404 says that. Anything else that is not a body says nothing at
        all: it is retried, and then raised for the caller to count as a loss.
        """
        for wait in (*self.BACKOFF, None):
            try:
                return self.cache.download(f"{self.WEB}/{path}", timeout=90).decode(
                    "utf-8", "replace"
                )
            except HTTPError as exc:
                if exc.code == 404:
                    return None
                if wait is None:
                    raise
            except (OSError, HTTPException):
                if wait is None:
                    raise
            time.sleep(wait)
        return None  # unreachable: the last attempt returns or raises

    def file(self, repo: str, path: str, ref: str) -> str:
        """One file out of a dump, or "" when the dump does not carry it."""
        # `h` is never left out: without it cgit serves the first branch by
        # name, which is the oldest dump rather than the newest.
        ref = urllib.parse.quote(ref, safe="")
        return self.answer(f"{repo}/plain/{urllib.parse.quote(path)}?h={ref}") or ""

    def tree(self, repo: str, path: str, ref: str) -> tuple[list[str], list[str]]:
        """The directories and the files under `path` in a dump."""
        entries = self.TREE_LINK.findall(self.file(repo, f"{path}/", ref))
        directories = [name for href, name in entries if href.endswith("/")]
        return directories, [name for href, name in entries if not href.endswith("/")]

    # --- step 1: which dumps are worth reading ---------------------------

    def repos(self, brand: str) -> list[str]:
        """Every device repository of `brand`, as `<brand>/<codename>`.

        A brand's page that names none raises: the host answers 404 for a brand
        it does not have, so an empty page is one this pattern cannot read.
        """
        found: list[str] = []
        while True:
            page = self.answer(f"{brand}/?ofs={len(found)}") or ""
            fresh = [repo for repo in self.REPO_LINK.findall(page) if repo not in found]
            if not fresh:
                break
            found += fresh
        if not found:
            msg = f"{self.WEB}/{brand}/ lists no repository"
            raise ValueError(msg)
        return found

    def dumps(self, repo: str) -> list[tuple[str, str, int, str]]:
        """(repository, branch, android release, build date) per fresh dump.

        Every branch counts, not the default one alone: a branch is one region's
        firmware, and each region has its own model code.
        """
        found: list[tuple[str, str, int, str]] = []
        refs = self.answer(f"{repo}/info/refs?service=git-upload-pack") or ""
        for branch in self.BRANCH_REF.findall(refs):
            release = self.BRANCH_RELEASE.search(branch)
            if not release or int(release.group(1)) < self.MIN_ANDROID:
                continue
            stamp = self.BRANCH_STAMP.search(branch)
            day = date.fromtimestamp(int(stamp.group(1)) / 1000).isoformat() if stamp else ""
            found.append((repo, branch, int(release.group(1)), day))
        return found

    # --- step 2: resolve the retail strings ------------------------------

    @classmethod
    def props(cls, text: str) -> dict[str, str]:
        """Parse a `build.prop` text into a key-to-value mapping."""
        return {key: value.strip() for key, value in cls.PROP_LINE.findall(text)}

    @classmethod
    def pick(cls, props: dict[str, str], partition: str, field: str) -> str:
        """The value `partition` contributes for `field`, placeholders aside."""
        for key in (f"ro.product.{partition}.{field}", f"ro.product.{field}"):
            value = props.get(key, "").strip()
            if value and value.lower() not in cls.PLACEHOLDER:
                return value
        return ""

    def resolve(self, repo: str, ref: str) -> list[tuple[str, str]]:
        """Every (manufacturer, model) pair this dump can report.

        A list rather than one pair because the regional overlay files give a
        phone one model code per market, exactly as Google's catalog does.
        """
        files = {
            partition: self.file(repo, path, ref) for partition, path in self.PROP_PATH.items()
        }

        # The first partition that declares the order wins. The inner `break`
        # this replaces only left the line loop, so every later partition
        # overwrote the value and the *last* declaration won instead -- the
        # same answer whenever the partitions agree, which is why it went
        # unnoticed, and the wrong one the moment they do not.
        order = self.SOURCE_ORDER
        for text in files.values():
            declared = next(
                (
                    line
                    for line in text.splitlines()
                    if line.startswith(self.SOURCE_ORDER_PROP + "=")
                ),
                None,
            )
            if declared is not None:
                parts = tuple(p.strip() for p in declared.split("=", 1)[1].split(","))
                order = tuple(p for p in parts if p in self.PROP_PATH) or order
                break

        for partition in order:
            props = self.props(files.get(partition, ""))
            model = self.pick(props, partition, "model")
            manufacturer = self.pick(props, partition, "manufacturer")
            if model and manufacturer:
                return [(manufacturer, model)]

        # Nothing retail in the partitions themselves: oplus defers to the
        # numbered project directory the bootloader selects.
        pairs: list[tuple[str, str]] = []
        for project in self.tree(repo, self.OVERLAY_DIR, ref)[0]:
            if not project.isdigit():
                continue
            overlay = f"{self.OVERLAY_DIR}/{project}"
            for name in self.tree(repo, overlay, ref)[1]:
                if not (
                    name.startswith(self.OVERLAY_PREFIX) and name.endswith(self.OVERLAY_SUFFIX)
                ):
                    continue
                props = self.props(self.file(repo, f"{overlay}/{name}", ref))
                model = self.pick(props, "odm", "model")
                manufacturer = self.pick(props, "odm", "manufacturer")
                if model and manufacturer:
                    pairs.append((manufacturer, model))

        return pairs

    # --- step 3: the harvest ---------------------------------------------

    def read_dump(self, dump: tuple[str, str, int, str]) -> list[dict[str, Any]]:
        """Return one record per retail model a dump proves."""
        repo, ref, release, day = dump
        return [
            {
                "brand": self.BRANDS[repo.split("/")[0]],
                "manufacturer": manufacturer,
                "code": code,
                "android": release,
                "date": day,
                "project": repo,
                "last_seen": TODAY,
            }
            for manufacturer, code in self.resolve(repo, ref)
            if self.MODEL_SHAPE.fullmatch(code) and not self.MODEL_REJECT.search(code)
        ]

    def read_all(self, read: Callable[[_In], list[_Out]], items: list[_In]) -> list[_Out]:
        """Apply `read` to every item and join the results; raise when too many are lost."""

        def attempt(item: _In) -> list[_Out] | None:
            """Read one item, or None when the host does not let it be read."""
            try:
                return read(item)
            except (OSError, HTTPException):
                return None

        with ThreadPoolExecutor(max_workers=self.WORKERS) as pool:
            results = list(pool.map(attempt, items))
        lost = results.count(None)
        if lost:
            print(f"  {lost} of {len(items)} could not be read")
        if lost > len(items) * (1 - self.MIN_READ):
            msg = f"{lost} of {len(items)} requests for dumps failed"
            raise OSError(msg)
        return [record for result in results for record in result or ()]

    def records(self) -> list[dict[str, Any]]:
        """One record per (brand, model code) a retail dump has ever proved."""
        # An empty file counts as no file. Before an unanswered request was
        # told apart from an empty listing, an outage wrote exactly this, and
        # building from it takes every OPPO, realme and vivo phone out of the
        # catalog; harvesting again costs three listings when it is genuine.
        if self.cache.has(self.RECORDS_FILE) and (
            cached := self.cache.read_json(self.RECORDS_FILE)
        ):
            return cached
        if self.cache.offline:
            # The janitor sets the file aside rather than deleting it, so an
            # offline rebuild right after a clean still has every device the
            # last harvest proved. It gains no new ones, which is the honest
            # outcome of having no network.
            if not (kept := self.merge([])):
                self.cache.missing(
                    f"no {self.RECORDS_FILE} in the cache; run once with network access"
                )
            return self.store(kept)

        try:
            repos = [repo for brand in self.BRANDS for repo in self.repos(brand)]
            dumps = self.read_all(self.dumps, repos)
            print(f"  {len(repos)} devices, {len(dumps)} dumps on Android {self.MIN_ANDROID}+")
            records = self.read_all(self.read_dump, dumps)
        except (OSError, ValueError, HTTPException) as exc:
            return self.unanswered(exc)

        # Keep the newest Android release per (brand, code); several dumps of
        # one phone differ only by firmware age.
        best: dict[tuple[str, str], dict[str, Any]] = {}
        for record in records:
            key = (record["brand"], record["code"])
            current = best.get(key)
            if current is None or record["android"] > current["android"]:
                best[key] = record

        print(f"  resolved {len(best)} retail model codes")
        if not best:
            return self.unanswered(ValueError("no dump holds a retail model any more"))
        return self.store(self.merge(list(best.values())))

    def unanswered(self, exc: Exception) -> list[dict[str, Any]]:
        """Build from the previous harvest when the host gives no usable answer.

        That is a failure and never an empty harvest: every brand here has
        dumps, so a host that answers with none has changed, not run out. It is
        treated like `--offline`: what an earlier harvest proved is carried with
        its sightings unchanged, and RECORD_MAX_AGE_DAYS expires it on the
        schedule it always had.
        """
        print(f"  the dumps host did not answer: {type(exc).__name__} {exc}")
        # Nothing to carry covers a set-aside file that is empty, too: an outage
        # once wrote `[]`, and carrying it takes three brands off the catalog.
        if not (kept := self.merge([])):
            msg = (
                f"the dumps host did not answer ({type(exc).__name__}: {exc}) and no "
                f"earlier harvest is cached to carry.\nthe cache was left as it was; "
                f"retry once {self.WEB} answers again."
            )
            raise SystemExit(msg)
        return self.store(kept)

    # --- step 4: accumulate ----------------------------------------------

    def carried(self) -> list[dict[str, Any]]:
        """Whatever the previous harvest wrote, set aside under PREV_FILE."""
        if not self.cache.has(self.PREV_FILE):
            return []
        old = self.cache.read_json(self.PREV_FILE)
        # A file written before the harvest accumulated carries no sighting
        # date, and the only honest one available is when it was written.
        written = date.fromtimestamp(self.cache.path(self.PREV_FILE).stat().st_mtime).isoformat()
        print(f"  carrying {len(old)} records from the previous harvest")
        return [{**record, "last_seen": record.get("last_seen") or written} for record in old]

    def merge(self, fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge `fresh` with what an earlier harvest proved.

        The result is `fresh` plus every device an earlier harvest proved and
        this run did not see again.

        A dump is taken down or cannot be read now and then, and one harvest
        in which a phone was not seen is no evidence that it stopped existing.
        A sighting therefore expires on its own schedule, after
        RECORD_MAX_AGE_DAYS, rather than at the end of the run that missed it.
        """
        kept = {(r["brand"], r["code"]): r for r in self.carried()}
        for record in fresh:
            key = (record["brand"], record["code"])
            was = kept.get(key)
            # `android` is a ceiling -- the newest release a dump ever proved
            # this phone runs -- so it never moves back down because this run
            # happened to see only an older regional dump of the same device.
            if was is not None and was["android"] > record["android"]:
                kept[key] = {**was, "last_seen": record["last_seen"]}
            else:
                kept[key] = record

        floor = (date.today() - timedelta(days=self.RECORD_MAX_AGE_DAYS)).isoformat()
        current = [r for r in kept.values() if r["last_seen"] >= floor]
        if len(current) != len(kept):
            print(f"  dropping {len(kept) - len(current)} unseen since {floor}")
        if len(current) > len(fresh):
            print(f"  carried {len(current) - len(fresh)} no dump in this harvest reached")
        return current

    def store(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Write the accumulation, and retire the file it was merged from."""
        out = sorted(records, key=lambda r: (r["brand"], r["code"]))
        self.cache.write_json(self.RECORDS_FILE, out)
        self.cache.path(self.PREV_FILE).unlink(missing_ok=True)
        return out
