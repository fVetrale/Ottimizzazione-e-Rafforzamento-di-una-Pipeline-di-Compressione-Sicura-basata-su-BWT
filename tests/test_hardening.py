"""Extended hardening test suite for Phase 5 (step 4).

Verifies all security properties promised by Phase 5: wrong password
rejection (including NFC/NFD equivalence and empty files), full single-byte
and multi-byte tampering coverage, verify-first decoding order, downgrade
rejection, fresh nonces, block and domain permutation independence, worker
secret isolation, resource limits before heavy decoding, no pickle code
execution, clean filesystem behavior, secret-free error handling, real scrypt
production parameters, and absence of legacy cryptographic primitives.
"""

import contextlib
import hashlib
import hmac
import io
import logging
import os
import pickle
import random
import sys
import tempfile
import traceback
import unicodedata
import unittest
from dataclasses import replace
from unittest import mock

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, SRC)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bmtf.bmtf as bmtf
import container_format as cf
import decompression
import pipeline
import sbwt.customSort as customSort
import sbwt.sbwt as sbwt
import sbwt_compress
import secure_keys
from kdf_support import LightScryptMixin
from pc.symbol_huffman import huffman_encode_symbols, serialize_code_lengths
from rle.zero_rle import RUNB
from test_decoder_hardening import forge, re_sign

KEY = "chiave-test"
NONCE = bytes(range(cf.NONCE_SIZE))
REAL_K_MAC_HEX = "989075b6155deae957222b2f7cfae0854a34491dfc8ecd63cc10bc89fc694b02"


def _quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as stdout:
        result = func(*args, **kwargs)
    return result, stdout.getvalue()


class TestWrongPassword(LightScryptMixin, unittest.TestCase):
    def test_wrong_passwords_are_rejected_including_empty_file(self):
        base_password = "ChiaveSegreta"
        wrong_passwords = (
            "AltraChiave",
            base_password + " ",
            " " + base_password,
            base_password.lower(),
            base_password.upper(),
        )
        for data in (b"", b"dati riservati " * 20):
            blob = pipeline.compress_bytes(data, base_password, processes=1)
            for wrong in wrong_passwords:
                with self.subTest(size=len(data), wrong=wrong):
                    with self.assertRaisesRegex(
                        cf.AuthenticationError, "^wrong password or tampered file$"
                    ) as caught:
                        pipeline.decompress_bytes(blob, wrong, processes=1)
                    self.assertIs(type(caught.exception), cf.AuthenticationError)

    def test_nfc_and_nfd_passwords_are_equivalent(self):
        nfc = unicodedata.normalize("NFC", "caffè-segreto")
        nfd = unicodedata.normalize("NFD", "caffè-segreto")
        self.assertNotEqual(nfc, nfd)
        data = b"contenuto unicode password" * 15
        for enc_pw, dec_pw in ((nfc, nfd), (nfd, nfc)):
            with self.subTest(enc_len=len(enc_pw), dec_len=len(dec_pw)):
                blob = pipeline.compress_bytes(data, enc_pw, processes=1)
                self.assertEqual(
                    pipeline.decompress_bytes(blob, dec_pw, processes=1), data
                )


class TestTampering(LightScryptMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = b"hardening-tamper-check-" * 10
        cls.blob = pipeline.compress_bytes(cls.data, KEY, processes=1, nonce=NONCE)

    def test_every_single_byte_flip_matches_expected_error_and_returns_nothing(self):
        for pos in range(len(self.blob)):
            for mask in (0xFF, 0x01):
                mutated = bytearray(self.blob)
                mutated[pos] ^= mask
                before_tag = pos <= 4 or pos in (52, 53)
                expected = (
                    cf.ContainerFormatError if before_tag else cf.AuthenticationError
                )
                with self.subTest(pos=pos, mask=hex(mask)):
                    with self.assertRaises(expected) as caught:
                        pipeline.decompress_bytes(bytes(mutated), KEY, processes=1)
                    self.assertIs(type(caught.exception), expected)

        # Verifica su file che nessun output venga scritto in caso di errore.
        with tempfile.TemporaryDirectory() as directory:
            for pos in (0, 4, 20, 52, 60, len(self.blob) - 1):
                mutated = bytearray(self.blob)
                mutated[pos] ^= 0x01
                in_path = os.path.join(directory, f"bad_{pos}.sbwt")
                out_path = os.path.join(directory, f"out_{pos}.bin")
                with open(in_path, "wb") as handle:
                    handle.write(mutated)
                with self.assertRaises(cf.ContainerFormatError):
                    _quiet(decompression.decompress_file, in_path, out_path, KEY)
                self.assertFalse(os.path.exists(out_path))
                self.assertFalse(os.path.exists(out_path + ".tmp"))

    def test_300_multi_byte_corruptions_fixed_seed(self):
        rng = random.Random(20261201)
        trials = 0
        while trials < 300:
            mutated = bytearray(self.blob)
            for _ in range(rng.randrange(2, 10)):
                mutated[rng.randrange(len(mutated))] = rng.randrange(256)
            if mutated == self.blob:
                continue  # salta esplicitamente le alterazioni che lasciano il file identico
            trials += 1
            prelude_altered = any(
                mutated[i] != self.blob[i] for i in (0, 1, 2, 3, 4, 52, 53)
            )
            expected = (
                cf.ContainerFormatError if prelude_altered else cf.AuthenticationError
            )
            with self.subTest(trial=trials):
                with self.assertRaises(expected) as caught:
                    pipeline.decompress_bytes(bytes(mutated), KEY, processes=1)
                self.assertIs(type(caught.exception), expected)

    def test_truncations_and_extensions(self):
        for size in range(len(self.blob)):
            expected = (
                cf.ContainerFormatError
                if size < cf.MIN_CONTAINER_SIZE
                else cf.AuthenticationError
            )
            with self.subTest(truncated_size=size):
                with self.assertRaises(expected) as caught:
                    pipeline.decompress_bytes(self.blob[:size], KEY, processes=1)
                self.assertIs(type(caught.exception), expected)

        for suffix in (b"\x00", b"\xff" * 16, b"extra-bytes" * 4):
            with self.subTest(extra=len(suffix)):
                with self.assertRaises(cf.AuthenticationError) as caught:
                    pipeline.decompress_bytes(self.blob + suffix, KEY, processes=1)
                self.assertIs(type(caught.exception), cf.AuthenticationError)

    def test_swapping_sections_between_valid_files_with_same_password(self):
        blob_a = pipeline.compress_bytes(b"primo blocco segreto " * 30, KEY, processes=1)
        blob_b = pipeline.compress_bytes(b"secondo blocco diverso" * 30, KEY, processes=1)
        ca = cf.parse(blob_a)
        cb = cf.parse(blob_b)

        # Scambio di nonce, tag e tabella/payload tra due file validi con la stessa password.
        swapped_nonce = blob_a[:54] + blob_b[54:70] + blob_a[70:]
        swapped_tag = blob_a[:-32] + blob_b[-32:]
        swapped_body_with_a_tag = blob_b[:-32] + blob_a[-32:]
        swapped_payload = cf.serialize(
            replace(
                ca,
                payload=cb.payload,
                huffman_table=cb.huffman_table,
                symbol_count=cb.symbol_count,
                original_size=cb.original_size,
                primary_indices=cb.primary_indices,
            )
        )

        for name, tampered in (
            ("nonce", swapped_nonce),
            ("tag", swapped_tag),
            ("body_with_other_tag", swapped_body_with_a_tag),
            ("payload_with_old_tag", swapped_payload),
        ):
            with self.subTest(swap=name):
                with self.assertRaises(cf.AuthenticationError) as caught:
                    pipeline.decompress_bytes(tampered, KEY, processes=1)
                self.assertIs(type(caught.exception), cf.AuthenticationError)

    def test_signed_incoherent_container_raises_container_format_error(self):
        bad_signed = forge(10, [2] * 5)  # decoded length (5) != original_size (10)
        with self.assertRaises(cf.ContainerFormatError) as caught:
            pipeline.decompress_bytes(bad_signed, KEY, processes=1)
        self.assertIs(type(caught.exception), cf.ContainerFormatError)


class TestLargeFileAuthentication(LightScryptMixin, unittest.TestCase):
    """The tag must cover the whole file, not only its first part."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Random bytes do not compress: the container is larger than 1 MiB.
        data = random.Random(64).randbytes((1 << 20) + 5000)
        cls.blob = pipeline.compress_bytes(data, KEY, processes=1, nonce=NONCE)

    def test_tag_covers_every_byte_of_a_large_file(self):
        self.assertGreater(len(self.blob), 1 << 20)
        # Oracle: scrypt, HKDF and HMAC computed without secure_keys.
        master = hashlib.scrypt(KEY.encode(), salt=NONCE, n=2**4, r=1, p=1, dklen=32)
        prk = hmac.new(NONCE, master, hashlib.sha256).digest()
        k_mac = hmac.new(prk, b"sbwt-v3-mac\x01", hashlib.sha256).digest()
        self.assertEqual(
            self.blob[-32:], hmac.new(k_mac, self.blob[:-32], hashlib.sha256).digest()
        )

    def test_alterations_far_from_the_start_are_rejected(self):
        body_end = len(self.blob) - cf.TAG_SIZE
        positions = [2**k for k in range(12, 21)]
        positions += [2**k - 1 for k in range(12, 21)] + [body_end - 1]
        for pos in positions:
            mutated = bytearray(self.blob)
            mutated[pos] ^= 0x01
            with self.subTest(pos=pos):
                with self.assertRaises(cf.AuthenticationError) as caught:
                    pipeline.decompress_bytes(bytes(mutated), KEY, processes=1)
                self.assertIs(type(caught.exception), cf.AuthenticationError)


class TestVerifyFirst(LightScryptMixin, unittest.TestCase):
    def test_nothing_runs_before_tag_verification_and_all_run_when_valid(self):
        data = b"verifica ordine di decodifica " * 25
        blob = pipeline.compress_bytes(data, KEY, processes=1)
        tampered = bytearray(blob)
        tampered[-1] ^= 0x01

        targets = (
            (pipeline.cf, "parse"),
            (pipeline, "huffman_decode_symbols"),
            (pipeline, "zero_rle_decode"),
            (pipeline.bmtf, "decode_blocks"),
            (pipeline, "ibwt_bytes_with_order"),
        )
        with contextlib.ExitStack() as stack:
            mocks = [
                stack.enter_context(mock.patch.object(obj, name, wraps=getattr(obj, name)))
                for obj, name in targets
            ]
            with self.assertRaises(cf.AuthenticationError):
                pipeline.decompress_bytes(bytes(tampered), KEY, processes=1)
            for mocked in mocks:
                mocked.assert_not_called()

            # Controllo positivo: su file valido tutti gli stadi mockati vengono invocati.
            restored = pipeline.decompress_bytes(blob, KEY, processes=1)
            self.assertEqual(restored, data)
            for mocked in mocks:
                self.assertGreaterEqual(mocked.call_count, 1)


class TestDowngrade(LightScryptMixin, unittest.TestCase):
    def test_rejects_old_versions_zero_tag_size_and_stripped_tag(self):
        blob = pipeline.compress_bytes(b"downgrade test" * 10, KEY, processes=1)

        for version in (1, 2):
            mutated = bytearray(blob)
            mutated[4] = version
            with self.subTest(version=version):
                with self.assertRaises(cf.ContainerFormatError) as caught:
                    pipeline.decompress_bytes(bytes(mutated), KEY, processes=1)
                self.assertIs(type(caught.exception), cf.ContainerFormatError)

        zero_tag_size = bytearray(blob)
        zero_tag_size[52:54] = b"\x00\x00"
        with self.assertRaises(cf.ContainerFormatError) as caught:
            pipeline.decompress_bytes(bytes(zero_tag_size), KEY, processes=1)
        self.assertIs(type(caught.exception), cf.ContainerFormatError)

        stripped_zero = bytearray(blob[:-32])
        stripped_zero[52:54] = b"\x00\x00"
        with self.assertRaises(cf.ContainerFormatError) as caught:
            pipeline.decompress_bytes(bytes(stripped_zero), KEY, processes=1)
        self.assertIs(type(caught.exception), cf.ContainerFormatError)

        # Togliere il tag lasciando tag_size=32 sul file compresso (> 102 byte) fallisce sul tag.
        with self.assertRaises(cf.AuthenticationError) as caught:
            pipeline.decompress_bytes(blob[:-32], KEY, processes=1)
        self.assertIs(type(caught.exception), cf.AuthenticationError)


class TestNonce(LightScryptMixin, unittest.TestCase):
    def test_fifty_compressions_produce_distinct_nonces_and_outputs(self):
        data = b"stesso contenuto per cinquanta nonce" * 10
        nonces = set()
        blobs = set()
        for _ in range(50):
            blob = pipeline.compress_bytes(data, KEY, processes=1)
            nonces.add(blob[54:70])
            blobs.add(blob)
        self.assertEqual(len(nonces), 50)
        self.assertEqual(len(blobs), 50)


class TestBlockIndependence(LightScryptMixin, unittest.TestCase):
    def test_permutations_are_distinct_across_blocks_and_domains(self):
        recorded = []
        original = secure_keys.permutation_for

        def spy(k_enc, nonce, domain, index):
            perm = original(k_enc, nonce, domain, index)
            recorded.append((domain, index, perm))
            return perm

        data = random.Random(101).randbytes(35_000)
        with mock.patch.object(secure_keys, "permutation_for", side_effect=spy):
            blob = pipeline.compress_bytes(
                data, KEY, bwt_block_size=10_000, processes=1
            )
        self.assertEqual(pipeline.decompress_bytes(blob, KEY, processes=1), data)

        sbwt_perms = [perm for domain, _idx, perm in recorded if domain == secure_keys.DOMAIN_SBWT]
        bmtf_perms = [perm for domain, _idx, perm in recorded if domain == secure_keys.DOMAIN_BMTF]
        self.assertEqual(len(sbwt_perms), 4)
        self.assertEqual(len(bmtf_perms), 4)
        all_perms = [perm for _domain, _idx, perm in recorded]
        self.assertEqual(len(set(all_perms)), len(all_perms))

    def test_permutations_never_repeat_over_more_than_256_blocks(self):
        original = secure_keys.permutation_for
        recorded = []

        def spy(k_enc, nonce, domain, index):
            perm = original(k_enc, nonce, domain, index)
            recorded.append((domain, perm))
            return perm

        data = random.Random(102).randbytes(30_000)
        # The bMTF minimum is lowered only to get many blocks from a small input.
        with mock.patch.object(pipeline, "MIN_BMTF_BLOCK", 100), mock.patch.object(
            secure_keys, "permutation_for", side_effect=spy
        ):
            blob = pipeline.compress_bytes(data, KEY, bwt_block_size=100, processes=1)
            encoding = list(recorded)
            recorded.clear()
            self.assertEqual(pipeline.decompress_bytes(blob, KEY, processes=1), data)

        for phase, calls in (("compress", encoding), ("decompress", recorded)):
            with self.subTest(phase=phase):
                for domain in (secure_keys.DOMAIN_SBWT, secure_keys.DOMAIN_BMTF):
                    self.assertGreater(sum(d == domain for d, _ in calls), 256)
                self.assertEqual(len({perm for _, perm in calls}), len(calls))

    def test_identical_sbwt_blocks_give_different_transforms(self):
        block = b"abracadabra-blocco-identico-" * 20
        data = block + block
        transforms = []
        original_bwt = pipeline.bwt_bytes_with_order

        def spy_bwt(blk, order):
            transformed, primary = original_bwt(blk, order)
            transforms.append((transformed, primary))
            return transformed, primary

        with mock.patch.object(pipeline, "bwt_bytes_with_order", side_effect=spy_bwt):
            blob = pipeline.compress_bytes(
                data, KEY, bwt_block_size=len(block), processes=1, nonce=NONCE
            )
        self.assertEqual(len(transforms), 2)
        self.assertNotEqual(transforms[0][0], transforms[1][0])
        self.assertEqual(pipeline.decompress_bytes(blob, KEY, processes=1), data)


class TestWorkerSecrets(LightScryptMixin, unittest.TestCase):
    def test_worker_tasks_contain_no_password_or_derived_keys(self):
        password = "PasswordSegretissimaWorker42!"
        data = b"contenuto multi-blocco per worker " * 30
        master = secure_keys.derive_master_key(password, NONCE)
        keys = secure_keys.derive_keys(password, NONCE)
        secrets_bytes = (
            password.encode("utf-8"),
            master,
            keys.enc,
            keys.mac,
        )
        secrets_text = (
            password,
            master.hex(),
            keys.enc.hex(),
            keys.mac.hex(),
        )

        seen_tasks = []
        original_map = pipeline._map_blocks

        def spy_map(function, tasks, processes):
            seen_tasks.extend(tasks)
            return original_map(function, tasks, processes)

        with mock.patch.object(pipeline, "_map_blocks", side_effect=spy_map):
            blob = pipeline.compress_bytes(
                data, password, bwt_block_size=120, processes=1, nonce=NONCE
            )
            pipeline.decompress_bytes(blob, password, processes=1)

        self.assertGreater(len(seen_tasks), 2)
        for task in seen_tasks:
            serialized = pickle.dumps(task)
            task_repr = repr(task)
            for secret in secrets_bytes:
                self.assertNotIn(secret, serialized)
            for secret_str in secrets_text:
                self.assertNotIn(secret_str, task_repr)


    def test_worker_functions_are_the_plain_module_functions(self):
        # A functools.partial or a closure could carry a key outside the tasks.
        functions = []
        original_map = pipeline._map_blocks

        def spy_map(function, tasks, processes):
            functions.append(function)
            return original_map(function, tasks, processes)

        with mock.patch.object(pipeline, "_map_blocks", side_effect=spy_map):
            blob = pipeline.compress_bytes(b"abcdef" * 50, KEY, bwt_block_size=100, processes=1)
            pipeline.decompress_bytes(blob, KEY, processes=1)
        self.assertEqual(len(functions), 2)
        self.assertIs(functions[0], pipeline._bwt_task)
        self.assertIs(functions[1], pipeline._ibwt_task)
        for function in functions:
            with self.subTest(function=function.__name__):
                self.assertIsNone(function.__closure__)
                self.assertIsNone(function.__defaults__)


class TestResourceLimits(LightScryptMixin, unittest.TestCase):
    def _assert_rejected_before_heavy_stages(self, blob, *, limit=None, rle_runs=False):
        with mock.patch.object(
            pipeline, "huffman_decode_symbols", wraps=pipeline.huffman_decode_symbols
        ) as huff_mock, mock.patch.object(
            pipeline, "zero_rle_decode", wraps=pipeline.zero_rle_decode
        ) as rle_mock, mock.patch.object(
            pipeline.bmtf, "decode_blocks", side_effect=AssertionError("decode_blocks called")
        ), mock.patch.object(
            pipeline, "ibwt_bytes_with_order", side_effect=AssertionError("ibwt called")
        ):
            with self.assertRaises(cf.ContainerFormatError) as caught:
                pipeline.decompress_bytes(
                    blob, KEY, processes=1, max_output_size=limit
                )
            self.assertIs(type(caught.exception), cf.ContainerFormatError)
            if not rle_runs:
                huff_mock.assert_not_called()
                rle_mock.assert_not_called()

    def test_signed_hostile_limits_stop_before_heavy_decoding(self):
        # Blocco BWT > 16 MiB
        self._assert_rejected_before_heavy_stages(
            forge(10, [2] * 10, bwt_block_size=(16 << 20) + 1)
        )
        # Dimensione dichiarata enorme oltre max_output_size (e oltre il default 1 GiB)
        self._assert_rejected_before_heavy_stages(
            forge(10**9, [2] * 10), limit=10**6
        )
        self._assert_rejected_before_heavy_stages(
            forge(
                2 * 10**9,
                [2] * 10,
                bwt_block_size=pipeline.MAX_BWT_BLOCK,
                primary_indices=tuple(
                    0 for _ in range(cf.expected_block_count(2 * 10**9, pipeline.MAX_BWT_BLOCK))
                ),
            ),
            limit=decompression.DEFAULT_MAX_OUTPUT_SIZE,
        )
        # Limite esatto max_output_size
        self._assert_rejected_before_heavy_stages(
            forge(100, [2] * 10), limit=99
        )
        # Blocco bMTF troppo piccolo o troppo grande
        self._assert_rejected_before_heavy_stages(
            forge(10, [2] * 10, bmtf_block_size=pipeline.MIN_BMTF_BLOCK - 1)
        )
        self._assert_rejected_before_heavy_stages(
            forge(10, [2] * 10, bmtf_block_size=pipeline.MAX_BMTF_BLOCK + 1)
        )
        # Bomba RLE (60 RUNB fermati da zero_rle_decode prima di bMTF e IBWT)
        self._assert_rejected_before_heavy_stages(
            forge(1000, [RUNB] * 60 + [2]), rle_runs=True
        )


class _HostilePickle:
    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (
            exec,
            (f"open({self.path!r}, 'w').write('pwned')",),
        )


class TestNoCodeExecution(LightScryptMixin, unittest.TestCase):
    def test_hostile_pickle_never_executes(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = os.path.join(directory, "pwned.txt")
            evil = pickle.dumps(_HostilePickle(sentinel))

            # 1. Pickle diretto al posto di un contenitore
            with self.assertRaises(cf.ContainerFormatError):
                pipeline.decompress_bytes(evil, KEY, processes=1)
            self.assertFalse(os.path.exists(sentinel))

            # 2. Pickle dentro un contenitore firmato con la chiave valida
            bits, lengths, count = huffman_encode_symbols([2] * 10)
            signed_evil_payload = re_sign(
                cf.serialize(
                    cf.Container(
                        original_size=10,
                        bwt_block_size=pipeline.BWT_BLOCK_SIZE,
                        bmtf_block_size=pipeline.MIN_BMTF_BLOCK,
                        primary_indices=(0,),
                        symbol_count=count,
                        payload=evil,
                        nonce=NONCE,
                        huffman_table=serialize_code_lengths(lengths),
                        tag=bytes(cf.TAG_SIZE),
                    )
                )
            )
            with self.assertRaises(cf.ContainerFormatError):
                pipeline.decompress_bytes(signed_evil_payload, KEY, processes=1)
            self.assertFalse(os.path.exists(sentinel))


class TestFilesystem(LightScryptMixin, unittest.TestCase):
    def test_only_sbwt_written_and_no_tmp_after_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            src_path = os.path.join(directory, "plain.bin")
            sbwt_path = os.path.join(directory, "archive.sbwt")
            out_path = os.path.join(directory, "restored.bin")
            with open(src_path, "wb") as handle:
                handle.write(b"filesystem test " * 40)

            _quiet(sbwt_compress.compress_file, src_path, sbwt_path, KEY)
            self.assertEqual(
                sorted(os.listdir(directory)), ["archive.sbwt", "plain.bin"]
            )

            # Password errata: nessun file di output e nessun .tmp
            with self.assertRaises(cf.AuthenticationError):
                _quiet(decompression.decompress_file, sbwt_path, out_path, "sbagliata")
            self.assertEqual(
                sorted(os.listdir(directory)), ["archive.sbwt", "plain.bin"]
            )

            # Errore di formato: nessun file di output e nessun .tmp
            bad_path = os.path.join(directory, "broken.sbwt")
            with open(bad_path, "wb") as handle:
                handle.write(b"SBWT" + bytes(120))
            with self.assertRaises(cf.ContainerFormatError):
                _quiet(decompression.decompress_file, bad_path, out_path, KEY)
            self.assertEqual(
                sorted(os.listdir(directory)),
                ["archive.sbwt", "broken.sbwt", "plain.bin"],
            )


class TestSecretsInErrors(LightScryptMixin, unittest.TestCase):
    def test_password_and_keys_never_leak_in_exceptions_tracebacks_or_stdout(self):
        password = "SuperSecretPasswordXYZ123!"
        bad_surrogate = "SuperSecretSurrogate\ud800"
        master = secure_keys.derive_master_key(password, NONCE)
        keys = secure_keys.derive_keys(password, NONCE)
        blob = pipeline.compress_bytes(b"dati segreti" * 20, password, processes=1, nonce=NONCE)

        forbidden = (
            password,
            "SuperSecretSurrogate",
            master.hex(),
            keys.enc.hex(),
            keys.mac.hex(),
            repr(master),
            repr(keys.enc),
            repr(keys.mac),
        )

        actions = (
            lambda: pipeline.decompress_bytes(blob, password + "-wrong", processes=1),
            lambda: pipeline.compress_bytes(b"x", bad_surrogate, processes=1),
            lambda: pipeline.decompress_bytes(blob, bad_surrogate, processes=1),
            lambda: pipeline.compress_bytes(
                b"x", password, bwt_block_size=0, processes=1
            ),
            lambda: pipeline.decompress_bytes(
                blob[:-1] + bytes([blob[-1] ^ 1]), password, processes=1
            ),
            lambda: pipeline.decompress_bytes(
                blob, password, processes=1, max_output_size=1
            ),
        )

        for action in actions:
            stdout_buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(stdout_buf):
                    action()
            except BaseException as exc:
                tb = traceback.format_exc()
                surfaces = [
                    str(exc),
                    repr(exc),
                    tb,
                    stdout_buf.getvalue(),
                    repr(exc.__cause__),
                    repr(exc.__context__),
                ]
                for surface in surfaces:
                    for secret in forbidden:
                        self.assertNotIn(secret, surface)
            else:
                self.fail("expected an exception")


class TestSecretsInOutput(LightScryptMixin, unittest.TestCase):
    """Password and keys never reach stdout, stderr or the logging module."""

    PASSWORD = "SuperSecretPasswordXYZ123!"

    @staticmethod
    @contextlib.contextmanager
    def captured():
        """Collect stdout, stderr and every log record from DEBUG upwards."""
        buffer = io.StringIO()
        handler = logging.StreamHandler(buffer)
        root = logging.getLogger()
        level, disabled = root.level, logging.root.manager.disable
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        logging.disable(logging.NOTSET)
        try:
            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                yield buffer
        finally:
            logging.disable(disabled)
            root.setLevel(level)
            root.removeHandler(handler)

    def assert_no_secrets(self, text):
        master = secure_keys.derive_master_key(self.PASSWORD, NONCE)
        keys = secure_keys.derive_keys(self.PASSWORD, NONCE)
        forbidden = [self.PASSWORD]
        for secret in (master, keys.enc, keys.mac):
            forbidden += [secret.hex(), repr(secret)]
        for secret in forbidden:
            self.assertNotIn(secret, text)

    def test_capture_sees_every_channel(self):
        # Positive control: without it the other tests could pass for nothing.
        with self.captured() as buffer:
            print("su-stdout")
            print("su-stderr", file=sys.stderr)
            logging.getLogger("un.modulo").debug("nel-log")
        for text in ("su-stdout", "su-stderr", "nel-log"):
            with self.subTest(channel=text):
                self.assertIn(text, buffer.getvalue())

    def test_successful_round_trip_reveals_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            plain, packed, restored = (
                os.path.join(directory, name) for name in ("plain", "packed", "restored")
            )
            with open(plain, "wb") as handle:
                handle.write(b"dati riservati " * 30)
            with mock.patch.object(
                secure_keys, "generate_nonce", return_value=NONCE
            ), self.captured() as buffer:
                sbwt_compress.compress_file(plain, packed, self.PASSWORD)
                decompression.decompress_file(packed, restored, self.PASSWORD)
        self.assertIn("elapsed time of I-KDF", buffer.getvalue())
        self.assert_no_secrets(buffer.getvalue())

    def test_rejections_reveal_nothing(self):
        blob = pipeline.compress_bytes(b"dati" * 30, self.PASSWORD, processes=1, nonce=NONCE)
        tampered = blob[:-1] + bytes([blob[-1] ^ 1])
        cases = (
            ("tampered", cf.AuthenticationError, tampered, self.PASSWORD, None),
            ("wrong password", cf.AuthenticationError, blob, self.PASSWORD + "-no", None),
            ("output limit", cf.ContainerFormatError, blob, self.PASSWORD, 1),
            ("truncated", cf.ContainerFormatError, blob[:50], self.PASSWORD, None),
            ("bad password", ValueError, blob, self.PASSWORD + "\ud800", None),
        )
        for name, expected, data, password, limit in cases:
            with self.subTest(name):
                with self.captured() as buffer, self.assertRaises(expected) as caught:
                    pipeline.decompress_bytes(
                        data, password, processes=1, max_output_size=limit
                    )
                self.assertIs(type(caught.exception), expected)
                self.assert_no_secrets(buffer.getvalue())


class TestProductionParameters(unittest.TestCase):
    def test_real_scrypt_round_trip_mac_and_rejection(self):
        self.assertEqual(secure_keys.SCRYPT_N, 2**15)
        self.assertEqual(secure_keys.SCRYPT_R, 8)
        self.assertEqual(secure_keys.SCRYPT_P, 3)

        data = b"parametri reali scrypt " * 25
        blob = pipeline.compress_bytes(data, KEY, processes=1, nonce=NONCE)
        self.assertEqual(
            pipeline.decompress_bytes(blob, KEY, processes=1), data
        )

        expected_k_mac = bytes.fromhex(REAL_K_MAC_HEX)
        self.assertEqual(
            blob[-32:], hmac.new(expected_k_mac, blob[:-32], hashlib.sha256).digest()
        )

        with self.assertRaises(cf.AuthenticationError):
            pipeline.decompress_bytes(blob, KEY + "!", processes=1)

        tampered = bytearray(blob)
        tampered[75] ^= 0x01
        with self.assertRaises(cf.AuthenticationError):
            pipeline.decompress_bytes(bytes(tampered), KEY, processes=1)


class TestNoLegacyCrypto(LightScryptMixin, unittest.TestCase):
    def test_random_md5_and_custom_sort_are_not_called(self):
        data = random.Random(7).randbytes(25_000)
        with mock.patch.object(
            random, "seed", side_effect=AssertionError("random.seed called")
        ), mock.patch.object(
            hashlib, "md5", side_effect=AssertionError("hashlib.md5 called")
        ), mock.patch.object(
            customSort,
            "getSecretSort",
            side_effect=AssertionError("getSecretSort called"),
        ), mock.patch.object(
            customSort,
            "getListSecretSort",
            side_effect=AssertionError("getListSecretSort called"),
        ), mock.patch.object(
            sbwt, "bwt_bytes", side_effect=AssertionError("legacy bwt_bytes called")
        ), mock.patch.object(
            sbwt, "ibwt_bytes", side_effect=AssertionError("legacy ibwt_bytes called")
        ), mock.patch.object(
            bmtf,
            "secure_encode",
            side_effect=AssertionError("legacy secure_encode called"),
        ), mock.patch.object(
            bmtf,
            "secure_decode",
            side_effect=AssertionError("legacy secure_decode called"),
        ):
            blob = pipeline.compress_bytes(
                data, KEY, bwt_block_size=10_000, processes=1
            )
            self.assertEqual(pipeline.decompress_bytes(blob, KEY, processes=1), data)


if __name__ == "__main__":
    unittest.main()
