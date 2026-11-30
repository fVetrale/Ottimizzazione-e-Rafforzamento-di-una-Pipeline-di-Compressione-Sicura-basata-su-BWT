import dataclasses
import hashlib
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import secure_keys as sk


RFC7914_SCRYPT_VECTOR = bytes.fromhex(
    "fdbabe1c9d3472007856e7190d01e9fe7c6ad7cbc8237830e77376634b373162"
    "2eaf30d92e22a3886ff109279d9830dac727afb94a83ee6d8360cbdfa2cc0640"
)
RFC5869_CASE1_VECTOR = bytes.fromhex(
    "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
    "34007208d5b887185865"
)

INTERNAL_PASSWORD = "chiave-test"
INTERNAL_NONCE = bytes(range(16))
INTERNAL_MASTER = bytes.fromhex(
    "7e0fc28e18aef8a2253558fdaa39afbb69da33569e41377f5fdc0007e6e1b9c4"
)
INTERNAL_K_ENC = bytes.fromhex(
    "d725c38c8add1c675826b66e0d5192d9d94d798ffa11f1e86c0d70ca675cf146"
)
INTERNAL_K_MAC = bytes.fromhex(
    "989075b6155deae957222b2f7cfae0854a34491dfc8ecd63cc10bc89fc694b02"
)
INTERNAL_SBWT_KEY_0 = bytes.fromhex(
    "6cb63f6e48638c706bcb99c9c0fdf81612923c3006149f585bc8d8bb027b334b"
)
# Indices above 0 pin the encoding of the index: big endian, on all 8 bytes.
INTERNAL_SBWT_KEY_1 = bytes.fromhex(
    "17a66f09be30c387b1c63910bd0e14dbb76205d8fb4a62fc44f3401ffcf0c9e5"
)
INTERNAL_SBWT_KEY_2_32 = bytes.fromhex(
    "b141fc0b31943b8cc6cfbd2282fe79dc70c4d201a61a94b373b0cdc92b59f42e"
)
INTERNAL_BMTF_KEY_0 = bytes.fromhex(
    "ba9a0ada1cb6d4ae44c05119c755c5c49d20fd176e9def2370fc14809cc9b975"
)
INTERNAL_SBWT_PERM_0_HEAD = bytes([199, 189, 203, 238, 241, 38, 28, 123])
INTERNAL_SBWT_PERM_0_SHA256 = (
    "8453df2fa7d307460c3f67144d5ff78a7eb2489741645509e1005a3983467d5f"
)
INTERNAL_BMTF_PERM_0_HEAD = bytes([210, 64, 208, 72, 15, 116, 80, 29])
INTERNAL_BMTF_PERM_0_SHA256 = (
    "b85295c13fbcab01cfefe9c89929b22086c240674d105e8487694b95df6a39f9"
)
INTERNAL_TAG = bytes.fromhex(
    "ef16da4c2fddb4f5a5d5c82717768e55eb4a9f70c309e1d068ed9bc9dae983e7"
)


class _FakeShake256:
    """Deterministic SHAKE stand-in that returns prefixes of a fixed byte stream."""

    def __init__(self, stream: bytes):
        self._stream = stream
        self.requested_lengths: list[int] = []

    def digest(self, length: int) -> bytes:
        self.requested_lengths.append(length)
        return self._stream[:length]


class TestPassword(unittest.TestCase):
    def test_nfc_equivalence(self):
        composed = "caff\u00e8"
        decomposed = "caffe\u0300"
        self.assertNotEqual(composed, decomposed)
        self.assertEqual(
            sk.normalize_password(composed),
            sk.normalize_password(decomposed),
        )
        self.assertEqual(sk.normalize_password(composed), b"caff\xc3\xa8")

        with (
            mock.patch.object(sk, "SCRYPT_N", 16),
            mock.patch.object(sk, "SCRYPT_R", 1),
            mock.patch.object(sk, "SCRYPT_P", 1),
        ):
            self.assertEqual(
                sk.derive_keys(composed, INTERNAL_NONCE),
                sk.derive_keys(decomposed, INTERNAL_NONCE),
            )

    def test_compatibility_characters_are_preserved(self):
        # NFC keeps the "fi" ligature; NFKC would turn it into two letters.
        self.assertEqual(sk.normalize_password("\ufb01le"), b"\xef\xac\x81le")

    def test_empty_password_rejected(self):
        with self.assertRaises(ValueError):
            sk.normalize_password("")

    def test_non_str_password_rejected(self):
        for bad in (b"chiave", bytearray(b"chiave"), 123, None, ["chiave"]):
            with self.subTest(bad=bad), self.assertRaises(TypeError):
                sk.normalize_password(bad)

    def test_isolated_surrogate_rejected_without_leaking_password(self):
        secret = "segreto-\ud800-privato"
        with self.assertRaises(ValueError) as ctx:
            sk.normalize_password(secret)
        exc = ctx.exception
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertNotIn("segreto", str(exc))
        self.assertNotIn("privato", str(exc))
        self.assertNotIn("\ud800", str(exc))


class TestScrypt(unittest.TestCase):
    def test_constants_match_specification(self):
        self.assertEqual(sk.NONCE_SIZE, 16)
        self.assertEqual(sk.KEY_SIZE, 32)
        self.assertEqual(sk.TAG_SIZE, 32)
        self.assertEqual(sk.SCRYPT_N, 2**15)
        self.assertEqual(sk.SCRYPT_R, 8)
        self.assertEqual(sk.SCRYPT_P, 3)
        self.assertEqual(sk.SCRYPT_MAXMEM, 64 * 1024 * 1024)
        self.assertEqual(sk.DOMAIN_SBWT, b"sbwt")
        self.assertEqual(sk.DOMAIN_BMTF, b"bmtf")

    def test_rfc7914_vector_on_hashlib_scrypt(self):
        derived = hashlib.scrypt(
            b"password",
            salt=b"NaCl",
            n=1024,
            r=8,
            p=16,
            dklen=64,
            maxmem=sk.SCRYPT_MAXMEM,
        )
        self.assertEqual(derived, RFC7914_SCRYPT_VECTOR)

    def test_internal_vector_with_real_parameters(self):
        master = sk.derive_master_key(INTERNAL_PASSWORD, INTERNAL_NONCE)
        self.assertEqual(master, INTERNAL_MASTER)
        keys = sk.derive_keys(INTERNAL_PASSWORD, INTERNAL_NONCE)
        self.assertEqual(keys.enc, INTERNAL_K_ENC)
        self.assertEqual(keys.mac, INTERNAL_K_MAC)

    def test_different_nonces_produce_different_master_keys(self):
        with (
            mock.patch.object(sk, "SCRYPT_N", 16),
            mock.patch.object(sk, "SCRYPT_R", 1),
            mock.patch.object(sk, "SCRYPT_P", 1),
        ):
            m1 = sk.derive_master_key("password", bytes(16))
            m2 = sk.derive_master_key("password", bytes([1]) + bytes(15))
        self.assertNotEqual(m1, m2)

    def test_scrypt_constants_are_read_per_call(self):
        with (
            mock.patch.object(sk, "SCRYPT_N", 16),
            mock.patch.object(sk, "SCRYPT_R", 1),
            mock.patch.object(sk, "SCRYPT_P", 1),
            mock.patch.object(sk.hashlib, "scrypt", wraps=hashlib.scrypt) as spy,
        ):
            sk.derive_master_key("password", INTERNAL_NONCE)
        spy.assert_called_once()
        _, kwargs = spy.call_args
        self.assertEqual(kwargs["n"], 16)
        self.assertEqual(kwargs["r"], 1)
        self.assertEqual(kwargs["p"], 1)


class TestHkdf(unittest.TestCase):
    def test_rfc5869_case1(self):
        ikm = bytes.fromhex("0b" * 22)
        salt = bytes(range(0x00, 0x0D))
        info = bytes(range(0xF0, 0xFA))
        okm = sk.hkdf_sha256(ikm, salt, info, 42)
        self.assertEqual(okm, RFC5869_CASE1_VECTOR)

    def test_empty_salt_equivalent_to_32_zero_bytes(self):
        ikm = b"input-key-material"
        info = b"context-info"
        self.assertEqual(
            sk.hkdf_sha256(ikm, b"", info, 32),
            sk.hkdf_sha256(ikm, b"\x00" * 32, info, 32),
        )

    def test_invalid_lengths_rejected(self):
        for bad_len in (0, -1, 255 * 32 + 1):
            with self.subTest(length=bad_len), self.assertRaises(ValueError):
                sk.hkdf_sha256(b"ikm", b"salt", b"info", bad_len)

    def test_maximum_length_accepted(self):
        out = sk.hkdf_sha256(b"ikm", b"salt", b"info", 255 * 32)
        self.assertEqual(len(out), 255 * 32)


class TestKeySeparation(unittest.TestCase):
    def test_enc_and_mac_keys_are_distinct(self):
        with (
            mock.patch.object(sk, "SCRYPT_N", 16),
            mock.patch.object(sk, "SCRYPT_R", 1),
            mock.patch.object(sk, "SCRYPT_P", 1),
        ):
            keys = sk.derive_keys("password", INTERNAL_NONCE)
        self.assertEqual(len(keys.enc), sk.KEY_SIZE)
        self.assertEqual(len(keys.mac), sk.KEY_SIZE)
        self.assertNotEqual(keys.enc, keys.mac)

    def test_block_keys_distinct_across_domains_nonces_and_indices(self):
        nonces = [bytes([i]) * sk.NONCE_SIZE for i in range(3)]
        derived = set()
        for nonce in nonces:
            for domain in (sk.DOMAIN_SBWT, sk.DOMAIN_BMTF):
                for index in range(100):
                    derived.add(sk.derive_block_key(INTERNAL_K_ENC, nonce, domain, index))
        self.assertEqual(len(derived), 3 * 2 * 100)

    def test_block_key_vectors_for_larger_indices(self):
        for index, expected in ((1, INTERNAL_SBWT_KEY_1), (2**32, INTERNAL_SBWT_KEY_2_32)):
            with self.subTest(index=index):
                self.assertEqual(
                    sk.derive_block_key(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, index),
                    expected,
                )


class TestPermutation(unittest.TestCase):
    def test_internal_block_keys_and_permutations(self):
        sbwt_key = sk.derive_block_key(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, 0)
        bmtf_key = sk.derive_block_key(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_BMTF, 0)
        self.assertEqual(sbwt_key, INTERNAL_SBWT_KEY_0)
        self.assertEqual(bmtf_key, INTERNAL_BMTF_KEY_0)

        sbwt_perm = sk.block_permutation(sbwt_key)
        bmtf_perm = sk.block_permutation(bmtf_key)
        self.assertEqual(sbwt_perm[:8], INTERNAL_SBWT_PERM_0_HEAD)
        self.assertEqual(hashlib.sha256(sbwt_perm).hexdigest(), INTERNAL_SBWT_PERM_0_SHA256)
        self.assertEqual(bmtf_perm[:8], INTERNAL_BMTF_PERM_0_HEAD)
        self.assertEqual(hashlib.sha256(bmtf_perm).hexdigest(), INTERNAL_BMTF_PERM_0_SHA256)

        self.assertEqual(
            sk.permutation_for(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, 0),
            sbwt_perm,
        )
        self.assertEqual(
            sk.permutation_for(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_BMTF, 0),
            bmtf_perm,
        )

    def test_bijection_over_1000_keys(self):
        expected_set = set(range(256))
        for i in range(1000):
            key = i.to_bytes(sk.KEY_SIZE, "big")
            perm = sk.block_permutation(key)
            self.assertEqual(len(perm), 256)
            self.assertEqual(set(perm), expected_set)

    def test_deterministic(self):
        self.assertEqual(
            sk.block_permutation(INTERNAL_SBWT_KEY_0),
            sk.block_permutation(INTERNAL_SBWT_KEY_0),
        )

    def test_rejection_sampling_discards_biased_bytes(self):
        # i=255 (m=256, limit=256): v=0 -> swap a[255], a[0]
        # i=254 (m=255, limit=255): 255, 255 rejected; v=1 -> swap a[254], a[1]
        # i=253..1: v=i (< limit, j=i -> no-op)
        stream = bytes([0, 255, 255, 1]) + bytes(range(253, 0, -1))
        fake = _FakeShake256(stream)
        with mock.patch.object(sk.hashlib, "shake_256", return_value=fake):
            perm = sk.block_permutation(INTERNAL_SBWT_KEY_0)

        expected = list(range(256))
        expected[0], expected[255] = expected[255], expected[0]
        expected[1], expected[254] = expected[254], expected[1]
        self.assertEqual(perm, bytes(expected))
        self.assertEqual(fake.requested_lengths, [512])

    def test_stream_extension_beyond_512_bytes(self):
        # i=255 (limit=256): v=255 accepted (j=255, no-op)
        # i=254 (limit=255): 300 bytes of 255 rejected, then v=254 accepted (no-op)
        # i=253..1: v=i accepted (no-op); total consumed = 555 > 512
        stream = bytes([255]) + bytes([255] * 300) + bytes(range(254, 0, -1))
        self.assertEqual(len(stream), 555)
        fake = _FakeShake256(stream)
        with mock.patch.object(sk.hashlib, "shake_256", return_value=fake):
            perm = sk.block_permutation(INTERNAL_SBWT_KEY_0)

        self.assertEqual(perm, bytes(range(256)))
        self.assertEqual(fake.requested_lengths, [512, 1024])


class TestUniformity(unittest.TestCase):
    def test_position_of_symbol_zero_is_uniform_chi_squared(self):
        rng = random.Random(20261130)
        counts = [0] * 256
        trials = 20_000
        for _ in range(trials):
            perm = sk.block_permutation(rng.randbytes(sk.KEY_SIZE))
            counts[perm.index(0)] += 1
        expected = trials / 256
        chi_sq = sum((c - expected) ** 2 / expected for c in counts)
        self.assertLess(chi_sq, 350.0)


class TestTag(unittest.TestCase):
    def test_internal_vector(self):
        data = b"dati di prova"
        tag = sk.compute_tag(INTERNAL_K_MAC, data)
        self.assertEqual(tag, INTERNAL_TAG)
        self.assertTrue(sk.verify_tag(INTERNAL_K_MAC, data, tag))

    def test_every_bit_flipped_in_tag_returns_false(self):
        data = b"dati di prova"
        for byte_idx in range(sk.TAG_SIZE):
            for bit_idx in range(8):
                tampered = bytearray(INTERNAL_TAG)
                tampered[byte_idx] ^= 1 << bit_idx
                with self.subTest(byte=byte_idx, bit=bit_idx):
                    self.assertFalse(sk.verify_tag(INTERNAL_K_MAC, data, bytes(tampered)))

    def test_tampered_data_returns_false(self):
        self.assertFalse(sk.verify_tag(INTERNAL_K_MAC, b"dati di provb", INTERNAL_TAG))
        self.assertFalse(sk.verify_tag(INTERNAL_K_MAC, b"dati di prova ", INTERNAL_TAG))
        self.assertFalse(sk.verify_tag(INTERNAL_K_MAC, b"", INTERNAL_TAG))

    def test_wrong_key_returns_false(self):
        other_key = bytes([INTERNAL_K_MAC[0] ^ 1]) + INTERNAL_K_MAC[1:]
        self.assertFalse(sk.verify_tag(other_key, b"dati di prova", INTERNAL_TAG))

    def test_short_empty_or_long_tag_returns_false(self):
        for bad_tag in (b"", INTERNAL_TAG[:16], INTERNAL_TAG[:-1], INTERNAL_TAG + b"\x00"):
            with self.subTest(length=len(bad_tag)):
                self.assertFalse(sk.verify_tag(INTERNAL_K_MAC, b"dati di prova", bad_tag))

    def test_tag_comparison_uses_compare_digest(self):
        for outcome in (True, False):
            with (
                self.subTest(outcome=outcome),
                mock.patch.object(sk.hmac, "compare_digest", return_value=outcome) as compare,
            ):
                self.assertIs(
                    sk.verify_tag(INTERNAL_K_MAC, b"dati di prova", INTERNAL_TAG), outcome
                )
                compare.assert_called_once_with(INTERNAL_TAG, INTERNAL_TAG)

    def test_memoryview_accepted(self):
        raw = b"prefix-dati di prova-suffix"
        mv_data = memoryview(raw)[7:-7]
        self.assertEqual(sk.compute_tag(INTERNAL_K_MAC, mv_data), INTERNAL_TAG)
        self.assertTrue(sk.verify_tag(INTERNAL_K_MAC, mv_data, INTERNAL_TAG))
        self.assertTrue(sk.verify_tag(INTERNAL_K_MAC, mv_data, memoryview(INTERNAL_TAG)))


class TestNonce(unittest.TestCase):
    def test_length_and_distinctness(self):
        nonces = [sk.generate_nonce() for _ in range(1000)]
        for nonce in nonces:
            self.assertIsInstance(nonce, bytes)
            self.assertEqual(len(nonce), sk.NONCE_SIZE)
        self.assertEqual(len(set(nonces)), 1000)

    def test_uses_secrets_token_bytes(self):
        expected = b"\x5a" * sk.NONCE_SIZE
        with mock.patch.object(sk.secrets, "token_bytes", return_value=expected) as m:
            nonce = sk.generate_nonce()
        self.assertEqual(nonce, expected)
        m.assert_called_once_with(sk.NONCE_SIZE)


class TestArguments(unittest.TestCase):
    def test_invalid_types_raise_type_error(self):
        cases = [
            ("derive_master_key bad password", sk.derive_master_key, (b"pw", INTERNAL_NONCE)),
            ("derive_master_key bad nonce", sk.derive_master_key, ("pw", "0" * 16)),
            ("derive_master_key bytearray nonce", sk.derive_master_key, ("pw", bytearray(16))),
            ("hkdf bad ikm", sk.hkdf_sha256, ("ikm", b"salt", b"info", 32)),
            ("hkdf bad salt", sk.hkdf_sha256, (b"ikm", "salt", b"info", 32)),
            ("hkdf bad info", sk.hkdf_sha256, (b"ikm", b"salt", "info", 32)),
            ("hkdf bool length", sk.hkdf_sha256, (b"ikm", b"salt", b"info", True)),
            ("hkdf str length", sk.hkdf_sha256, (b"ikm", b"salt", b"info", "32")),
            ("derive_keys bad nonce", sk.derive_keys, ("pw", None)),
            ("derive_block_key bad k_enc", sk.derive_block_key, ("k", INTERNAL_NONCE, sk.DOMAIN_SBWT, 0)),
            ("derive_block_key bad nonce", sk.derive_block_key, (INTERNAL_K_ENC, 123, sk.DOMAIN_SBWT, 0)),
            ("derive_block_key str domain", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, "sbwt", 0)),
            ("derive_block_key bool index", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, True)),
            ("derive_block_key false index", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, False)),
            ("derive_block_key float index", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, 1.0)),
            ("block_permutation bad type", sk.block_permutation, ("not-bytes",)),
            ("permutation_for bool index", sk.permutation_for, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_BMTF, True)),
            ("compute_tag bad k_mac", sk.compute_tag, ("not-bytes", b"data")),
            ("compute_tag bad data", sk.compute_tag, (INTERNAL_K_MAC, "not-bytes")),
            ("verify_tag bad k_mac", sk.verify_tag, (None, b"data", INTERNAL_TAG)),
            ("verify_tag bad data", sk.verify_tag, (INTERNAL_K_MAC, 123, INTERNAL_TAG)),
            ("verify_tag bad tag", sk.verify_tag, (INTERNAL_K_MAC, b"data", "not-bytes")),
        ]
        for label, fn, args in cases:
            with self.subTest(label), self.assertRaises(TypeError):
                fn(*args)

    def test_invalid_values_raise_value_error(self):
        cases = [
            ("derive_master_key empty password", sk.derive_master_key, ("", INTERNAL_NONCE)),
            ("derive_master_key short nonce", sk.derive_master_key, ("pw", b"\x00" * 15)),
            ("derive_master_key long nonce", sk.derive_master_key, ("pw", b"\x00" * 17)),
            ("derive_keys short nonce", sk.derive_keys, ("pw", b"\x00" * 8)),
            ("derive_block_key short k_enc", sk.derive_block_key, (b"\x00" * 31, INTERNAL_NONCE, sk.DOMAIN_SBWT, 0)),
            ("derive_block_key long k_enc", sk.derive_block_key, (b"\x00" * 33, INTERNAL_NONCE, sk.DOMAIN_SBWT, 0)),
            ("derive_block_key short nonce", sk.derive_block_key, (INTERNAL_K_ENC, b"\x00" * 15, sk.DOMAIN_SBWT, 0)),
            ("derive_block_key invalid domain", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, b"other", 0)),
            ("derive_block_key empty domain", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, b"", 0)),
            ("derive_block_key negative index", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, -1)),
            ("derive_block_key overflow index", sk.derive_block_key, (INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, 2**64)),
            ("block_permutation short key", sk.block_permutation, (b"\x00" * 31,)),
            ("block_permutation long key", sk.block_permutation, (b"\x00" * 33,)),
            ("compute_tag short k_mac", sk.compute_tag, (b"\x00" * 31, b"data")),
            ("verify_tag short k_mac", sk.verify_tag, (b"\x00" * 31, b"data", INTERNAL_TAG)),
        ]
        for label, fn, args in cases:
            with self.subTest(label), self.assertRaises(ValueError):
                fn(*args)

    def test_u64_max_index_accepted(self):
        key = sk.derive_block_key(INTERNAL_K_ENC, INTERNAL_NONCE, sk.DOMAIN_SBWT, 2**64 - 1)
        self.assertEqual(len(key), sk.KEY_SIZE)


class TestNoLeak(unittest.TestCase):
    def test_derived_keys_repr_does_not_contain_keys(self):
        enc = bytes(range(10, 42))
        mac = bytes(range(50, 82))
        keys = sk.DerivedKeys(enc=enc, mac=mac)
        rendered = repr(keys)
        self.assertNotIn(enc.hex(), rendered)
        self.assertNotIn(mac.hex(), rendered)
        self.assertNotIn(repr(enc), rendered)
        self.assertNotIn(repr(mac), rendered)

    def test_derived_keys_cannot_be_reassigned(self):
        keys = sk.DerivedKeys(enc=bytes(32), mac=bytes(32))
        for name in ("enc", "mac"):
            with self.subTest(name), self.assertRaises(dataclasses.FrozenInstanceError):
                setattr(keys, name, b"x" * 32)


if __name__ == "__main__":
    unittest.main()
