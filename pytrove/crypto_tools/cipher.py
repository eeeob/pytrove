"""Password-based encryption: random (AES-GCM) and deterministic (AES-SIV)."""

from __future__ import annotations as _annotations

import functools
import os
from typing import TYPE_CHECKING, Any, ClassVar, overload

try:
    from cryptography.exceptions import InvalidTag  # type: ignore[import-not-found]  # Optional: the `crypto` extra.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM, AESSIV  # type: ignore[import-not-found]  # Optional: the `crypto` extra.
except ImportError:
    pass

from .._internal import _optional_import
from ..errors import ValidationError
from ._internal import _derive_deterministic_key, _derive_key, _NONCE_LEN, _SALT_LEN, _TAG_LEN

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..typings import _T


class DeterministicKeyCache:
    """The process-wide cache of the keys `d_encrypt` and `d_decrypt` derive.

    Off by default: every call then re-runs the 200,000-round PBKDF2. Once
    enabled with `resize`, the last derived keys are kept, one per
    `password` and `context` pair, so repeated calls skip the derivation.
    The class itself is the cache; it is used through its class methods and
    never instantiated.

    The cache keeps each password and its key in memory, and a fast call
    reveals that the pair was used recently. Enable it for application
    secrets, not for passwords typed by users, whose wrong guesses would be
    kept too.

    Example:
        >>> DeterministicKeyCache.resize(8)
        >>> DeterministicKeyCache.size()
        8
        >>> DeterministicKeyCache.resize(0)
    """

    # The one source of the cache's state, so `size()` can never disagree with it.
    _derive: ClassVar[Callable[[str, bytes], bytes]] = _derive_deterministic_key

    @classmethod
    def resize(cls, size: int) -> None:
        """Set how many keys the cache keeps.

        A new size drops every cached key; the current size keeps them (use
        `clear` to drop them).

        Args:
            size: The number of keys; 0 turns the cache off.

        Raises:
            TypeError: If `size` is not an `int`.
            ValueError: If `size` is negative.
        """
        if isinstance(size, bool) or not isinstance(size, int):
            msg = f"size must be an int, not {type(size).__name__}"
            raise TypeError(msg)
        if size < 0:
            msg = f"size must not be negative, got {size}"
            raise ValueError(msg)
        if size == cls.size():
            return

        cls.clear()
        cls._derive = (
            functools.lru_cache(maxsize=size)(_derive_deterministic_key)
            if size
            else _derive_deterministic_key
        )

    @classmethod
    def size(cls) -> int:
        """Return how many keys the cache keeps; 0 when it is off."""
        cache_parameters = getattr(cls._derive, "cache_parameters", None)
        return 0 if cache_parameters is None else cache_parameters()["maxsize"]

    @classmethod
    def clear(cls) -> None:
        """Drop every cached key, keeping the size."""
        cache_clear = getattr(cls._derive, "cache_clear", None)
        if cache_clear is not None:
            cache_clear()


@_optional_import("crypto")
def encrypt(data: bytes | bytearray | memoryview | str, password: str) -> bytes:
    """Encrypt with AES-GCM under a fresh random salt and nonce.

    The same input encrypts differently every time, so ciphertexts reveal
    nothing about equal plaintexts; use `d_encrypt` only when equality must
    stay checkable.

    Each call runs a 200,000-round PBKDF2 (tens of milliseconds) and blocks
    the calling thread; from async code, run it in a thread.

    Args:
        data: The plaintext; text is UTF-8 encoded.
        password: The password.

    Returns:
        `salt + nonce + ciphertext`, as `decrypt` expects.
    """
    if isinstance(data, str):
        data = data.encode()

    salt = os.urandom(_SALT_LEN)
    nonce = os.urandom(_NONCE_LEN)
    return salt + nonce + AESGCM(_derive_key(password, salt)).encrypt(nonce, data, None)


@overload
def decrypt(
    encrypted_data: bytes | bytearray | memoryview, password: str, data_resolver: None = None
) -> bytes: ...
@overload
def decrypt(
    encrypted_data: bytes | bytearray | memoryview,
    password: str,
    data_resolver: Callable[[bytes], _T],
) -> _T: ...
@_optional_import("crypto")
def decrypt(
    encrypted_data: bytes | bytearray | memoryview,
    password: str,
    data_resolver: Callable[[bytes], Any] | None = None,
) -> Any:
    """Decrypt what `encrypt` produced.

    Costs and blocks like `encrypt`.

    Args:
        encrypted_data: `salt + nonce + ciphertext`.
        password: The password.
        data_resolver: Converts the plaintext bytes, such as `bytes.decode`.

    Returns:
        The plaintext, converted when `data_resolver` is given.

    Raises:
        ValidationError: If the data is too short, the password is wrong or the data was altered.
    """
    if len(encrypted_data) < _SALT_LEN + _NONCE_LEN + _TAG_LEN:
        msg = "Data length is too short"
        raise ValidationError(msg)

    salt = encrypted_data[:_SALT_LEN]
    nonce = encrypted_data[_SALT_LEN : _SALT_LEN + _NONCE_LEN]
    ciphertext = encrypted_data[_SALT_LEN + _NONCE_LEN :]

    try:
        data_bytes = AESGCM(_derive_key(password, salt)).decrypt(nonce, ciphertext, None)
    except InvalidTag as e:
        msg = "Decryption failed. Wrong password or corrupted data."
        raise ValidationError(msg) from e

    return data_bytes if data_resolver is None else data_resolver(data_bytes)


@_optional_import("crypto")
def d_encrypt(
    data: bytes | bytearray | memoryview | str, password: str, *, context: bytes = b""
) -> bytes:
    """Encrypt deterministically with AES-SIV: the same input always gives the same output.

    That lets equal plaintexts be matched (as a lookup key, say) and also
    reveals that they are equal; use `encrypt` for everything else.

    The key depends only on `password` and `context`, yet each call re-derives
    it with a 200,000-round PBKDF2 (tens of milliseconds) and blocks the
    calling thread, unless `DeterministicKeyCache` holds it; from async code,
    run it in a thread.

    Args:
        data: The plaintext; text is UTF-8 encoded.
        password: The password.
        context: Application-specific bytes (an app, field or tenant name) mixed
            into the key, so the same password in another context gives an
            unrelated ciphertext; empty keeps the password-only key.

    Returns:
        The ciphertext.
    """
    if isinstance(data, str):
        data = data.encode()

    return AESSIV(DeterministicKeyCache._derive(password, context)).encrypt(data, [])


@overload
def d_decrypt(
    encrypted_data: bytes | bytearray | memoryview,
    password: str,
    data_resolver: None = None,
    *,
    context: bytes = b"",
) -> bytes: ...
@overload
def d_decrypt(
    encrypted_data: bytes | bytearray | memoryview,
    password: str,
    data_resolver: Callable[[bytes], _T],
    *,
    context: bytes = b"",
) -> _T: ...
@_optional_import("crypto")
def d_decrypt(
    encrypted_data: bytes | bytearray | memoryview,
    password: str,
    data_resolver: Callable[[bytes], Any] | None = None,
    *,
    context: bytes = b"",
) -> Any:
    """Decrypt what `d_encrypt` produced.

    Costs and blocks like `d_encrypt`, and shares its `DeterministicKeyCache`.

    Args:
        encrypted_data: The ciphertext.
        password: The password.
        data_resolver: Converts the plaintext bytes.
        context: The `context` given to `d_encrypt`.

    Returns:
        The plaintext, converted when `data_resolver` is given.

    Raises:
        ValidationError: If the password or context is wrong or the data was altered.
    """
    try:
        decrypted_data = AESSIV(DeterministicKeyCache._derive(password, context)).decrypt(
            encrypted_data, []
        )
    except InvalidTag as e:
        msg = "Decryption failed. Check your password or data integrity."
        raise ValidationError(msg) from e

    return decrypted_data if data_resolver is None else data_resolver(decrypted_data)


__all__ = (
    "DeterministicKeyCache",
    "encrypt",
    "decrypt",
    "d_encrypt",
    "d_decrypt",
)
