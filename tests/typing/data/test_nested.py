"""Static checks of the nested-path helpers: `make typecheck` runs `ty` on this file.

Each call must type-check without an ignore, so a read-only `Mapping` is accepted
wherever a `dict` is; the test also runs under pytest, so every call is valid at
runtime too.
"""

from __future__ import annotations as _annotations

import sys
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from pytrove.data_tools import get_nested_dict_key, get_nested_dict_value

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pytrove.typings import NestedStrKeyDict


def test_get_nested_dict_value_accepts_a_mapping() -> None:
    outer: Mapping[str, Mapping[str, int]] = MappingProxyType({"a": MappingProxyType({"b": 1})})

    # No `assert_type`: `ty` solves `_T` from the recursive alias to the leaf and the inner
    # mapping (`int | MappingProxyType[str, int]`), the limit of astral-sh/ty#1703.
    assert get_nested_dict_value(outer, "a.b") == 1


def test_get_nested_dict_value_still_accepts_a_nested_str_key_dict() -> None:
    dct: NestedStrKeyDict[int] = {"a": {"b": 1}}

    assert get_nested_dict_value(dct, "a.b") == 1


def test_get_nested_dict_key_accepts_a_mapping() -> None:
    path: Mapping[str, Mapping[str, Literal[True]]] = MappingProxyType(
        {"a": MappingProxyType({"b": True})}
    )

    assert assert_type(get_nested_dict_key(path), str) == "a.b"
