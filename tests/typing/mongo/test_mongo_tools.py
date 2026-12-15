"""Static checks of `MongoIndex`: `make typecheck` runs `ty` on this file.

`ty` must see the class itself, not the `type[Any]` stand-in used without the
`mongo` extra; the test also runs under pytest, so every call is valid at runtime too.
"""

from __future__ import annotations as _annotations

import sys

import pytest

from pytrove.mongo_tools import MongoIndex, HAS_PYMONGO

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type


@pytest.mark.skipif(not HAS_PYMONGO, reason="needs the mongo extra")
def test_mongo_index_is_typed_as_its_class() -> None:
    index: MongoIndex = MongoIndex.from_dict({"key": {"a": 1}})

    assert_type(index, MongoIndex)
    assert_type(index.key, str)
