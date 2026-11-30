"""Cryptographic key derivation, domain-separated block permutations, and MACs.

This module isolates all standard-library cryptographic primitives for phase 5:
scrypt password KDF, RFC 5869 HKDF-SHA256, HMAC-SHA256 domain-separated block
keys, unbiased Fisher-Yates permutations over 0..255 from SHAKE-256 with
rejection sampling, and constant-time HMAC-SHA256 tag verification.
"""

from dataclasses import dataclass, field
import hashlib
import hmac
import secrets
import unicodedata


NONCE_SIZE = 16
KEY_SIZE = 32
TAG_SIZE = 32

SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 3
SCRYPT_MAXMEM = 64 * 1024 * 1024

DOMAIN_SBWT = b"sbwt"
DOMAIN_BMTF = b"bmtf"

_HASH_LEN = 32
_MAX_HKDF_LENGTH = 255 * _HASH_LEN
_U64_MAX = (1 << 64) - 1
_HKDF_INFO_ENC = b"sbwt-v3-enc"
_HKDF_INFO_MAC = b"sbwt-v3-mac"
_VALID_DOMAINS = frozenset((DOMAIN_SBWT, DOMAIN_BMTF))


@dataclass(frozen=True)
class DerivedKeys:
    """Encryption and authentication keys derived from a password and nonce."""

    enc: bytes = field(repr=False)
    mac: bytes = field(repr=False)


def _require_bytes(name: str, value: object, expected_length: int | None = None) -> bytes:
    if not isinstance(value, bytes):
        raise TypeError(f"{name} must be bytes")
    if expected_length is not None and len(value) != expected_length:
        raise ValueError(f"{name} must be {expected_length} bytes")
    return value


def _require_bytes_like(
    name: str, value: object
) -> bytes | bytearray | memoryview:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError(f"{name} must be a bytes-like object")
    return value


def _require_uint(name: str, value: object, minimum: int, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be in [{minimum}, {maximum}]")
    return value


def generate_nonce() -> bytes:
    """Generate a random ``NONCE_SIZE``-byte nonce using ``secrets``."""
    return secrets.token_bytes(NONCE_SIZE)


def normalize_password(password: str) -> bytes:
    """Validate, NFC-normalize, and UTF-8 encode a non-empty password.

    Never includes the password text in exception messages or causes.
    """
    if not isinstance(password, str):
        raise TypeError("password must be str")
    if not password:
        raise ValueError("password must not be empty")
    normalized = unicodedata.normalize("NFC", password)
    if not normalized:
        raise ValueError("password must not be empty")
    try:
        encoded = normalized.encode("utf-8")
    except UnicodeEncodeError:
        encoded = None
    # Raised outside the except block: "from None" would only hide the original
    # error, whose ``object`` attribute holds the whole password, and leave it
    # reachable through ``__context__``.
    if encoded is None:
        raise ValueError("password cannot be encoded as UTF-8")
    return encoded


def derive_master_key(password: str, nonce: bytes) -> bytes:
    """Derive a ``KEY_SIZE``-byte master key via scrypt.

    Reads ``SCRYPT_N``, ``SCRYPT_R``, ``SCRYPT_P``, and ``SCRYPT_MAXMEM`` from
    module globals on every call so tests can substitute lighter parameters.
    """
    password_bytes = normalize_password(password)
    nonce_bytes = _require_bytes("nonce", nonce, NONCE_SIZE)
    return hashlib.scrypt(
        password_bytes,
        salt=nonce_bytes,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=KEY_SIZE,
    )


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    """Derive key material using RFC 5869 HKDF with HMAC-SHA256."""
    ikm_bytes = _require_bytes("ikm", ikm)
    salt_bytes = _require_bytes("salt", salt)
    info_bytes = _require_bytes("info", info)
    out_len = _require_uint("length", length, 1, _MAX_HKDF_LENGTH)

    actual_salt = salt_bytes if salt_bytes else b"\x00" * _HASH_LEN
    prk = hmac.new(actual_salt, ikm_bytes, hashlib.sha256).digest()

    blocks_needed = (out_len + _HASH_LEN - 1) // _HASH_LEN
    okm = bytearray()
    prev = b""
    for counter in range(1, blocks_needed + 1):
        prev = hmac.new(
            prk,
            prev + info_bytes + bytes((counter,)),
            hashlib.sha256,
        ).digest()
        okm.extend(prev)
    return bytes(okm[:out_len])


def derive_keys(password: str, nonce: bytes) -> DerivedKeys:
    """Derive independent encryption and MAC keys from password and nonce."""
    master = derive_master_key(password, nonce)
    enc = hkdf_sha256(master, nonce, _HKDF_INFO_ENC, KEY_SIZE)
    mac = hkdf_sha256(master, nonce, _HKDF_INFO_MAC, KEY_SIZE)
    return DerivedKeys(enc=enc, mac=mac)


def derive_block_key(
    k_enc: bytes, nonce: bytes, domain: bytes, index: int
) -> bytes:
    """Derive a domain- and index-separated block key via HMAC-SHA256."""
    key_bytes = _require_bytes("k_enc", k_enc, KEY_SIZE)
    nonce_bytes = _require_bytes("nonce", nonce, NONCE_SIZE)
    domain_bytes = _require_bytes("domain", domain)
    if domain_bytes not in _VALID_DOMAINS:
        raise ValueError("domain must be DOMAIN_SBWT or DOMAIN_BMTF")
    block_index = _require_uint("index", index, 0, _U64_MAX)

    msg = domain_bytes + nonce_bytes + block_index.to_bytes(8, "big")
    return hmac.new(key_bytes, msg, hashlib.sha256).digest()


def block_permutation(block_key: bytes) -> bytes:
    """Generate a uniform permutation of 0..255 from ``block_key``.

    Uses SHAKE-256 and Fisher-Yates with rejection sampling to avoid modulo
    bias, doubling the requested SHAKE output length if the initial 512-byte
    stream is exhausted.
    """
    key_bytes = _require_bytes("block_key", block_key, KEY_SIZE)
    xof = hashlib.shake_256(key_bytes)
    stream_len = 512
    stream = xof.digest(stream_len)
    pos = 0

    perm = list(range(256))
    for i in range(255, 0, -1):
        m = i + 1
        limit = 256 - (256 % m)
        while True:
            if pos >= len(stream):
                stream_len *= 2
                stream = xof.digest(stream_len)
                if pos >= len(stream):
                    raise ValueError("SHAKE stream exhausted before completing permutation")
            v = stream[pos]
            pos += 1
            if v < limit:
                break
        j = v % m
        perm[i], perm[j] = perm[j], perm[i]
    return bytes(perm)


def permutation_for(
    k_enc: bytes, nonce: bytes, domain: bytes, index: int
) -> bytes:
    """Derive a block key for ``(domain, index)`` and return its permutation."""
    return block_permutation(derive_block_key(k_enc, nonce, domain, index))


def compute_tag(k_mac: bytes, data: bytes | bytearray | memoryview) -> bytes:
    """Compute a ``TAG_SIZE``-byte HMAC-SHA256 tag over ``data``."""
    key_bytes = _require_bytes("k_mac", k_mac, KEY_SIZE)
    buf = _require_bytes_like("data", data)
    return hmac.new(key_bytes, buf, hashlib.sha256).digest()


def verify_tag(
    k_mac: bytes,
    data: bytes | bytearray | memoryview,
    tag: bytes | bytearray | memoryview,
) -> bool:
    """Verify ``tag`` against ``compute_tag(k_mac, data)`` in constant time."""
    key_bytes = _require_bytes("k_mac", k_mac, KEY_SIZE)
    buf = _require_bytes_like("data", data)
    tag_buf = _require_bytes_like("tag", tag)
    expected = hmac.new(key_bytes, buf, hashlib.sha256).digest()
    return hmac.compare_digest(expected, tag_buf)
