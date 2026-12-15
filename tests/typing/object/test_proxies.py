"""Static checks of the restricted proxies: `make typecheck` runs `ty` on this file.

`ty` must see the classes themselves, not the `type[Any]` stand-ins used without
the `proxy` extra; the test also runs under pytest, so every call is valid at runtime too.
"""

from __future__ import annotations as _annotations

import sys

import pytest

from pytrove.object_tools import RestrictedProxy, WeakRestrictedProxy
from pytrove.object_tools.proxies import HAS_WRAPT

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type


class _Box:
    """A target that `weakref.proxy` accepts."""


@pytest.mark.skipif(not HAS_WRAPT, reason="needs the proxy extra")
def test_restricted_proxies_are_typed_as_their_classes() -> None:
    target = _Box()

    proxy: RestrictedProxy = RestrictedProxy(target, blocked="n")
    weak: WeakRestrictedProxy = WeakRestrictedProxy(target, allowed="n")

    assert_type(proxy, RestrictedProxy)
    assert_type(weak, WeakRestrictedProxy)
