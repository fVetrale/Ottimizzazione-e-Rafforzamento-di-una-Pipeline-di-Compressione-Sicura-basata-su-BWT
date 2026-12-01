import hashlib
import hmac
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, SRC)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import multiprocessing

import container_format as cf
import pipeline
import secure_keys
from kdf_support import LightScryptMixin
from pipeline import compress_bytes, decompress_bytes

KEY = "chiave-test"
NONCE = bytes(range(cf.NONCE_SIZE))


def round_trip(data, **options):
    processes = options.pop("processes", 1)
    blob = compress_bytes(data, KEY, processes=processes, **options)
    return decompress_bytes(blob, KEY, processes=processes)


class TestRoundTrip(LightScryptMixin, unittest.TestCase):
    def test_edge_cases(self):
        samples = {
            "empty": b"",
            "one byte": b"a",
            "sentinel byte": b"\x03",
            "all byte values": bytes(range(256)),
            "repeated": b"\x00" * 5000,
            "periodic": b"ab" * 3000,
            "text": "La BWT sicura funziona anche con accenti: àèìòù €.\r\n".encode() * 50,
        }
        for name, data in samples.items():
            with self.subTest(name):
                self.assertEqual(round_trip(data), data)

    def test_random_binary(self):
        rng = random.Random(7)
        for size in (1, 17, 1000, 40000):
            data = bytes(rng.randrange(256) for _ in range(size))
            with self.subTest(size=size):
                self.assertEqual(round_trip(data), data)

    def test_corpus_file(self):
        path = os.path.join(SRC, "TestFiles", "Input", "alice29.txt")
        with open(path, "rb") as handle:
            data = handle.read()
        blob = compress_bytes(data, KEY, processes=1)
        self.assertEqual(decompress_bytes(blob, KEY, processes=1), data)
        self.assertLess(len(blob), len(data) * 0.35)

    def test_multiple_blocks_serial_and_parallel(self):
        rng = random.Random(3)
        data = bytes(rng.choice(b"abcde\x00\xff") for _ in range(10_000))
        for processes in (1, 3):
            for block in (1000, 3333, 9999, 10_000):
                with self.subTest(processes=processes, block=block):
                    blob = compress_bytes(data, KEY, bwt_block_size=block,
                                          processes=processes, nonce=NONCE)
                    container = cf.parse(blob)
                    self.assertEqual(len(container.primary_indices),
                                     cf.expected_block_count(len(data), block))
                    self.assertEqual(decompress_bytes(blob, KEY, processes=processes), data)

    def test_parallel_output_matches_serial(self):
        data = os.urandom(5000)
        serial = compress_bytes(data, KEY, bwt_block_size=1000, processes=1, nonce=NONCE)
        parallel = compress_bytes(data, KEY, bwt_block_size=1000, processes=4, nonce=NONCE)
        self.assertEqual(serial, parallel)


class TestBlockPolicy(LightScryptMixin, unittest.TestCase):
    def test_fixed_block_size(self):
        self.assertEqual(pipeline.choose_bwt_block_size(10), pipeline.BWT_BLOCK_SIZE)
        self.assertEqual(pipeline.choose_bwt_block_size(10**9), pipeline.BWT_BLOCK_SIZE)
        blob = compress_bytes(b"x" * 1000, KEY)
        self.assertEqual(cf.parse(blob).bwt_block_size, pipeline.BWT_BLOCK_SIZE)

    def test_parallel_only_above_threshold(self):
        self.assertEqual(pipeline.choose_processes(0), 1)
        self.assertEqual(pipeline.choose_processes(pipeline.PARALLEL_THRESHOLD - 1), 1)
        self.assertEqual(pipeline.choose_processes(pipeline.PARALLEL_THRESHOLD),
                         multiprocessing.cpu_count())


class TestKeysAndNonce(LightScryptMixin, unittest.TestCase):
    data = b"segreto industriale " * 200

    def test_same_nonce_is_deterministic(self):
        first = compress_bytes(self.data, KEY, processes=1, nonce=NONCE)
        second = compress_bytes(self.data, KEY, processes=1, nonce=NONCE)
        self.assertEqual(first, second)

    def test_fresh_nonce_changes_output(self):
        first = compress_bytes(self.data, KEY, processes=1)
        second = compress_bytes(self.data, KEY, processes=1)
        self.assertNotEqual(cf.parse(first).nonce, cf.parse(second).nonce)
        self.assertNotEqual(first, second)
        self.assertEqual(decompress_bytes(first, KEY, processes=1), self.data)
        self.assertEqual(decompress_bytes(second, KEY, processes=1), self.data)

    def test_wrong_key_is_rejected(self):
        for data in (self.data, b""):
            blob = compress_bytes(data, KEY, processes=1)
            with self.subTest(size=len(data)), self.assertRaisesRegex(
                    cf.AuthenticationError, "^wrong password or tampered file$"):
                decompress_bytes(blob, "chiave-sbagliata", processes=1)

    def test_invalid_password_is_not_an_authentication_error(self):
        blob = compress_bytes(b"abc", KEY, processes=1)
        for password, error in ((b"bytes-key", TypeError), (None, TypeError),
                                ("", ValueError), ("\ud800", ValueError)):
            for call in (lambda: compress_bytes(b"abc", password, processes=1),
                         lambda: decompress_bytes(blob, password, processes=1)):
                with self.subTest(password=password):
                    with self.assertRaises(error) as caught:
                        call()
                    self.assertIs(type(caught.exception), error)

    def test_nonce_comes_from_secure_keys(self):
        with mock.patch.object(secure_keys, "generate_nonce", return_value=NONCE) as generate:
            blob = compress_bytes(b"abc", KEY, processes=1)
        generate.assert_called_once_with()
        self.assertEqual(blob[54:70], NONCE)

    def test_invalid_nonce_is_rejected(self):
        for nonce in (bytes(15), bytes(17), bytearray(16), "x" * 16):
            with self.subTest(nonce=nonce), self.assertRaises(ValueError):
                compress_bytes(b"abc", KEY, processes=1, nonce=nonce)


class TestArguments(LightScryptMixin, unittest.TestCase):
    def test_bwt_block_size_limits(self):
        for size, error in ((0, ValueError), (-1, ValueError), ((16 << 20) + 1, ValueError),
                            (True, TypeError), (1000.0, TypeError), ("1000", TypeError)):
            with self.subTest(size=size), self.assertRaises(error), \
                    mock.patch.object(secure_keys, "derive_keys", side_effect=AssertionError):
                compress_bytes(b"abc", KEY, processes=1, bwt_block_size=size)
        for size in (1, 16 << 20):
            with self.subTest(size=size):
                self.assertEqual(round_trip(b"abc", bwt_block_size=size), b"abc")

    def test_password_is_checked_before_the_kdf(self):
        with mock.patch.object(secure_keys, "derive_keys", side_effect=AssertionError), \
                self.assertRaises(ValueError):
            compress_bytes(b"abc", "", processes=1)


class TestFormatV3(LightScryptMixin, unittest.TestCase):
    def test_empty_file_is_102_bytes(self):
        blob = compress_bytes(b"", KEY, processes=1)
        self.assertEqual(len(blob), 54 + 16 + 32)
        self.assertEqual(blob[4], 3)

    def test_tag_is_hmac_of_the_rest_with_the_mac_key(self):
        # The oracle uses hashlib and hmac directly, with the RFC 5869 formulas.
        for data in (b"", b"segreto" * 100):
            blob = compress_bytes(data, KEY, processes=1, nonce=NONCE)
            master = hashlib.scrypt(KEY.encode(), salt=NONCE, n=16, r=1, p=1, dklen=32)
            prk = hmac.new(NONCE, master, "sha256").digest()
            k_mac = hmac.new(prk, b"sbwt-v3-mac\x01", "sha256").digest()
            with self.subTest(size=len(data)):
                self.assertEqual(blob[-32:], hmac.new(k_mac, blob[:-32], "sha256").digest())

    def test_mutable_buffers_are_accepted(self):
        blob = compress_bytes(b"abc" * 50, KEY, processes=1)
        for kind in (bytearray, memoryview):
            with self.subTest(kind=kind.__name__):
                self.assertEqual(decompress_bytes(kind(blob), KEY, processes=1), b"abc" * 50)

    def test_each_block_gets_its_own_permutation(self):
        calls = []
        original = secure_keys.permutation_for

        def spy(k_enc, nonce, domain, index):
            calls.append((domain, index))
            return original(k_enc, nonce, domain, index)

        data = random.Random(1).randbytes(25_000)
        expected = [(b"sbwt", i) for i in range(3)] + [(b"bmtf", i) for i in range(3)]
        with mock.patch.object(secure_keys, "permutation_for", spy):
            blob = compress_bytes(data, KEY, processes=1, bwt_block_size=10_000)
            self.assertEqual(calls, expected)
            calls.clear()
            self.assertEqual(decompress_bytes(blob, KEY, processes=1), data)
        self.assertEqual(sorted(calls), sorted(expected))

    def test_workers_receive_only_block_order_and_index(self):
        tasks_seen = []
        original = pipeline._map_blocks

        def spy(function, tasks, processes):
            tasks_seen.append(tasks)
            return original(function, tasks, processes)

        with mock.patch.object(pipeline, "_map_blocks", spy):
            blob = compress_bytes(b"abcdef", KEY, processes=1, bwt_block_size=3, nonce=NONCE)
            decompress_bytes(blob, KEY, processes=1)
        keys = secure_keys.derive_keys(KEY, NONCE)
        orders = [secure_keys.permutation_for(keys.enc, NONCE, b"sbwt", i) for i in range(2)]
        self.assertEqual(tasks_seen[0], [(b"abc", orders[0]), (b"def", orders[1])])
        self.assertEqual([task[1:] for task in tasks_seen[1]],
                         list(zip(orders, cf.parse(blob).primary_indices)))

    def test_nothing_is_parsed_or_decoded_before_the_tag_matches(self):
        blob = bytearray(compress_bytes(b"abc" * 50, KEY, processes=1))
        blob[-1] ^= 1
        with mock.patch.object(cf, "parse") as parse, mock.patch.object(pipeline, "_decode") as decode:
            with self.assertRaises(cf.AuthenticationError):
                decompress_bytes(bytes(blob), KEY, processes=1)
        parse.assert_not_called()
        decode.assert_not_called()

    def test_stage_names(self):
        timings = {}
        blob = compress_bytes(b"abc", KEY, processes=1, timings=timings)
        self.assertEqual(list(timings), ["KDF", "sBWT", "bMTF", "RLE", "PC", "MAC"])
        timings = {}
        decompress_bytes(blob, KEY, processes=1, timings=timings)
        self.assertEqual(list(timings), ["I-KDF", "I-MAC", "I-PC", "I-RLE", "I-BMTF", "I-BWT"])


class TestProductionParameters(unittest.TestCase):
    def test_round_trip_and_rejection_with_real_scrypt(self):
        blob = compress_bytes(b"dati reali" * 20, KEY, processes=1, nonce=NONCE)
        self.assertEqual(decompress_bytes(blob, KEY, processes=1), b"dati reali" * 20)
        # K_mac of the step 1 reference vector: same password, nonce and real cost.
        k_mac = bytes.fromhex("989075b6155deae957222b2f7cfae0854a34491dfc8ecd63cc10bc89fc694b02")
        self.assertEqual(blob[-32:], hmac.new(k_mac, blob[:-32], "sha256").digest())
        with self.assertRaises(cf.AuthenticationError):
            decompress_bytes(blob, KEY + " ", processes=1)


class TestMalformedInput(LightScryptMixin, unittest.TestCase):
    def setUp(self):
        self.blob = compress_bytes(b"dati di prova " * 100, KEY, processes=1, nonce=NONCE)

    def test_truncated_or_extended(self):
        for blob in (self.blob[:10], self.blob[:-1], self.blob + b"\x00", b""):
            with self.subTest(size=len(blob)), self.assertRaises(cf.ContainerFormatError):
                decompress_bytes(blob, KEY, processes=1)

    def test_not_a_container(self):
        with self.assertRaises(cf.ContainerFormatError):
            decompress_bytes(b"\x80\x04\x95" + bytes(200), KEY, processes=1)  # pickle-like bytes

    def test_compress_rejects_text(self):
        with self.assertRaises(TypeError):
            compress_bytes("testo", KEY)


class TestNoFilesWritten(LightScryptMixin, unittest.TestCase):
    def test_pipeline_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            os.chdir(directory)
            try:
                blob = compress_bytes(b"nessun file intermedio" * 50, KEY, processes=1)
                decompress_bytes(blob, KEY, processes=1)
                self.assertEqual(os.listdir(directory), [])
            finally:
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
