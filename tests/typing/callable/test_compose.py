"""Static checks of `as_method` and of the `call_all`, `juxt` and `return_constant` overloads.

`make typecheck` runs `ty` on this file. Each `assert_type` fails `ty` when an
overload resolves to another type; the tests also run under pytest, so every call
is valid at runtime too.
"""

from __future__ import annotations as _annotations

import asyncio
import sys

import pytest

from pytrove.callable_tools import (
    as_method,
    asyncify,
    call_all,
    juxt,
    middleware,
    raise_if,
    return_constant,
    to_coroutine,
)

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type


def _one(x: int) -> int:
    """Return `x`."""
    return x


async def _aone(x: int) -> int:
    """Return `x`, asynchronously."""
    return x


def _int() -> int:
    """Return an `int`."""
    return 1


def _text() -> str:
    """Return a `str`."""
    return "x"


def test_call_all_and_its_lazy_chain() -> None:
    assert_type(call_all(_int, _int), tuple[int, ...])
    lazy = call_all(_int, lazy=True)
    assert_type(lazy(_text), tuple[int | str, ...])
    assert_type(lazy(_text, lazy=True)(_int), tuple[int | str, ...])


def test_juxt_takes_functions_with_different_signatures() -> None:
    assert_type(juxt(str.upper, len)("ab"), tuple[str | int, ...])


def test_return_constant_overloads() -> None:
    assert_type(return_constant(_one)(1), None)
    assert_type(return_constant(_one, value=_text())(1), str)
    assert_type(asyncio.run(return_constant(_aone)(1)), None)
    assert_type(asyncio.run(return_constant(_aone, value=_text())(1)), str)
    assert_type(return_constant()(_one)(1), None)
    assert_type(return_constant(value=_text())(_one)(1), str)
    assert_type(asyncio.run(return_constant(value=_text())(_aone)(1)), str)


def _scale(self: _Owner, x: int, *, by: int = 2) -> int:
    """Multiply `x`."""
    return x * by


def _before(self: _Owner, x: int, *, by: int = 2) -> None:
    """Accept the arguments and do nothing."""


class _Owner:
    """Holds functions assigned in its body."""

    plain = as_method(_scale)
    in_thread = as_method(asyncify(_scale))
    coroutine = as_method(to_coroutine(_scale))
    hooked = as_method(middleware(_scale))
    hooked_by_decorator = as_method(middleware(before=_before)(_scale))
    checked = as_method(raise_if(ValueError(), values=-1)(asyncify(_scale)))
    constant = as_method(return_constant(_scale, value=_text()))


def test_as_method_binds_self_and_keeps_the_signature() -> None:
    owner = _Owner()
    assert_type(owner.plain(1, by=3), int)
    assert_type(asyncio.run(owner.in_thread(1, by=3)), int)
    assert_type(asyncio.run(owner.coroutine(1, by=3)), int)
    assert_type(owner.hooked(1, by=3), int)
    assert_type(owner.hooked_by_decorator(1, by=3), int)
    assert_type(asyncio.run(owner.checked(1, by=3)), int)
    assert_type(owner.constant(1, by=3), str)
    assert_type(_Owner.plain(owner, 1), int)


def test_as_method_works_outside_a_class() -> None:
    assert_type(as_method(_one)(1), int)


def test_as_method_rejects_wrong_arguments() -> None:
    # Each call below must fail `ty`; an ignore that suppresses nothing is itself reported.
    with pytest.raises(TypeError):
        _Owner().plain()  # ty: ignore[missing-argument]  # `x` is required.

    with pytest.raises(TypeError):
        _Owner().plain(1, 2)  # ty: ignore[too-many-positional-arguments]  # `by` is keyword-only.
