"""Static checks of `CompiledTemplate`: `make typecheck` runs `ty` on this file.

`ty` must see the class itself, not the `type[Any]` stand-in used without the
`tg` extra; the test also runs under pytest, so every call is valid at runtime too.
"""

from __future__ import annotations as _annotations

import sys

import pytest

from pytrove.models import CompiledTemplate
from pytrove.models.template_models.template import HAS_PYROGRAM

if sys.version_info >= (3, 11):
    from typing import assert_type
else:
    from typing_extensions import assert_type


@pytest.mark.skipif(not HAS_PYROGRAM, reason="needs the tg extra")
def test_compiled_template_is_typed_as_its_class() -> None:
    template: CompiledTemplate = CompiledTemplate.compile({"message": ["x"]})

    assert_type(template, CompiledTemplate)
