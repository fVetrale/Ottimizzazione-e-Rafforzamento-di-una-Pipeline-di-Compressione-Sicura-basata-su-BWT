import os
import random
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import bmtf.bmtf as bmtf
import bmtf.fast_mtf as fast_mtf


def _naive_mtf_encode(block: bytes, dictionary: bytes) -> list[int]:
    """Oracolo ingenuo Move-To-Front per singolo blocco."""
    d = list(dictionary)
    ranks = []
    for byte_val in block:
        idx = d.index(byte_val)
        ranks.append(idx)
        d.pop(idx)
        d.insert(0, byte_val)
    return ranks


def _random_permutation(rng: random.Random) -> bytes:
    items = list(range(256))
    rng.shuffle(items)
    return bytes(items)


def _restore_numba_state(saved):
    fast_mtf.NUMBA_THRESHOLD, fast_mtf._symbols_seen = saved


class TestBmtfBlocks(unittest.TestCase):
    def setUp(self):
        saved = (fast_mtf.NUMBA_THRESHOLD, fast_mtf._symbols_seen)
        self.addCleanup(lambda: _restore_numba_state(saved))
        fast_mtf.NUMBA_THRESHOLD = 1 << 40

    def _make_perm_fn(self, seed: int):
        cache = {}

        def perm(index: int) -> bytes:
            if index not in cache:
                cache[index] = _random_permutation(random.Random(seed + index))
            return cache[index]

        return perm

    def test_round_trip_and_matches_naive_oracle(self):
        block_size = 64
        rng = random.Random(20261130)
        perm = self._make_perm_fn(100)
        lengths = (0, 1, block_size - 1, block_size, block_size + 1, 500, 4096)

        for length in lengths:
            data = bytes(rng.randrange(256) for _ in range(length))
            with self.subTest(length=length):
                ranks = bmtf.encode_blocks(data, block_size, perm)
                expected_ranks = []
                for idx, start in enumerate(range(0, len(data), block_size)):
                    expected_ranks.extend(
                        _naive_mtf_encode(data[start:start + block_size], perm(idx))
                    )
                self.assertEqual(ranks, expected_ranks)
                decoded = bmtf.decode_blocks(ranks, block_size, perm)
                self.assertEqual(decoded, data)
                self.assertIsInstance(decoded, bytes)

    def test_empty_input_does_not_call_permutation(self):
        called = []

        def perm(index: int) -> bytes:
            called.append(index)
            return bytes(range(256))

        self.assertEqual(bmtf.encode_blocks(b"", 64, perm), [])
        self.assertEqual(bmtf.decode_blocks([], 64, perm), b"")
        self.assertEqual(called, [])

    def test_permutation_called_with_exact_block_indices(self):
        block_size = 10
        data = bytes(range(35))  # 4 blocchi: 0, 1, 2, 3
        encode_calls = []
        decode_calls = []
        base_perm = self._make_perm_fn(500)

        def perm_enc(index: int) -> bytes:
            encode_calls.append(index)
            return base_perm(index)

        def perm_dec(index: int) -> bytes:
            decode_calls.append(index)
            return base_perm(index)

        ranks = bmtf.encode_blocks(data, block_size, perm_enc)
        decoded = bmtf.decode_blocks(ranks, block_size, perm_dec)
        self.assertEqual(encode_calls, [0, 1, 2, 3])
        self.assertEqual(decode_calls, [0, 1, 2, 3])
        self.assertEqual(decoded, data)

    def test_block_independence_when_block0_data_changes(self):
        block_size = 32
        rng = random.Random(77)
        block0_a = bytes(rng.randrange(256) for _ in range(block_size))
        block0_b = bytes((b ^ 0xFF) for b in block0_a)
        block1 = bytes(rng.randrange(256) for _ in range(block_size))
        block2 = bytes(rng.randrange(256) for _ in range(13))
        perm = self._make_perm_fn(900)

        ranks_a = bmtf.encode_blocks(block0_a + block1 + block2, block_size, perm)
        ranks_b = bmtf.encode_blocks(block0_b + block1 + block2, block_size, perm)

        self.assertNotEqual(ranks_a[:block_size], ranks_b[:block_size])
        self.assertEqual(ranks_a[block_size:], ranks_b[block_size:])

    def test_changing_permutation_1_only_affects_block_1(self):
        block_size = 32
        rng = random.Random(88)
        data = bytes(rng.randrange(256) for _ in range(block_size * 2 + 17))
        perm_a = self._make_perm_fn(1200)

        def perm_b(index: int) -> bytes:
            if index == 1:
                return bytes(reversed(perm_a(1)))
            return perm_a(index)

        ranks_a = bmtf.encode_blocks(data, block_size, perm_a)
        ranks_b = bmtf.encode_blocks(data, block_size, perm_b)

        self.assertEqual(ranks_a[:block_size], ranks_b[:block_size])
        self.assertNotEqual(
            ranks_a[block_size:2 * block_size], ranks_b[block_size:2 * block_size]
        )
        self.assertEqual(ranks_a[2 * block_size:], ranks_b[2 * block_size:])

    def test_numba_and_python_paths_match_and_validate_ranks(self):
        rng = random.Random(321)
        block_size = 700
        data = bytes(rng.randrange(256) for _ in range(5000))
        perm = self._make_perm_fn(2000)

        fast_mtf.NUMBA_THRESHOLD = 1 << 40
        fast_mtf._symbols_seen = 0
        py_ranks = bmtf.encode_blocks(data, block_size, perm)
        py_decoded = bmtf.decode_blocks(py_ranks, block_size, perm)

        fast_mtf.NUMBA_THRESHOLD = 0
        fast_mtf._symbols_seen = 0
        nb_ranks = bmtf.encode_blocks(data, block_size, perm)
        nb_decoded = bmtf.decode_blocks(nb_ranks, block_size, perm)

        self.assertEqual(nb_ranks, py_ranks)
        self.assertEqual(nb_decoded, py_decoded)
        self.assertEqual(nb_decoded, data)

        for threshold in (1 << 40, 0):
            fast_mtf.NUMBA_THRESHOLD = threshold
            for bad_ranks in ([-1], [256], [0, 256], [0, -1]):
                with self.subTest(threshold=threshold, bad_ranks=bad_ranks):
                    with self.assertRaises(ValueError):
                        bmtf.decode_blocks(bad_ranks, 2, perm)

    def test_rejects_invalid_arguments_and_permutations(self):
        valid_perm = self._make_perm_fn(3000)

        for bad_block_size in (0, -1, -100):
            with self.subTest(bad_block_size=bad_block_size):
                with self.assertRaises(ValueError):
                    bmtf.encode_blocks(b"abc", bad_block_size, valid_perm)
                with self.assertRaises(ValueError):
                    bmtf.decode_blocks([0, 1], bad_block_size, valid_perm)
                # Con input vuoto il ciclo non parte: deve bastare la validazione.
                with self.assertRaises(ValueError):
                    bmtf.encode_blocks(b"", bad_block_size, valid_perm)
                with self.assertRaises(ValueError):
                    bmtf.decode_blocks([], bad_block_size, valid_perm)

        for bad_bs_type in (True, False, "10", 1.5, None):
            with self.subTest(bad_bs_type=repr(bad_bs_type)):
                with self.assertRaises(TypeError):
                    bmtf.encode_blocks(b"abc", bad_bs_type, valid_perm)
                with self.assertRaises(TypeError):
                    bmtf.decode_blocks([0, 1], bad_bs_type, valid_perm)

        for not_callable in (bytes(range(256)), None, 42):
            with self.subTest(not_callable=type(not_callable).__name__):
                with self.assertRaises(TypeError):
                    bmtf.encode_blocks(b"", 16, not_callable)
                with self.assertRaises(TypeError):
                    bmtf.decode_blocks([], 16, not_callable)

        for bad_data in ("abc", bytearray(b"abc"), [1, 2, 3]):
            with self.subTest(bad_data=type(bad_data).__name__):
                with self.assertRaises(TypeError):
                    bmtf.encode_blocks(bad_data, 16, valid_perm)

        for bad_ranks_type in ("abc", b"abc", bytearray(b"abc"), 123):
            with self.subTest(bad_ranks_type=type(bad_ranks_type).__name__):
                with self.assertRaises(TypeError):
                    bmtf.decode_blocks(bad_ranks_type, 16, valid_perm)

        for bad_perm_type in (
            "".join(chr(i) for i in range(256)),
            list(range(256)),
            bytearray(range(256)),
            None,
        ):
            with self.subTest(bad_perm_type=type(bad_perm_type).__name__):
                with self.assertRaises(TypeError):
                    bmtf.encode_blocks(b"abc", 16, lambda _idx, p=bad_perm_type: p)
                with self.assertRaises(TypeError):
                    bmtf.decode_blocks([0, 1], 16, lambda _idx, p=bad_perm_type: p)

        for bad_perm_value in (
            b"",
            bytes(range(255)),
            bytes(range(256)) + b"\x00",
            b"\x00" * 256,
            bytes(range(255)) + b"\x00",
        ):
            with self.subTest(bad_perm_len=len(bad_perm_value)):
                with self.assertRaises(ValueError):
                    bmtf.encode_blocks(b"abc", 16, lambda _idx, p=bad_perm_value: p)
                with self.assertRaises(ValueError):
                    bmtf.decode_blocks([0, 1], 16, lambda _idx, p=bad_perm_value: p)

        # La validazione vale anche sui blocchi successivi al primo.
        def bad_on_block_1(index: int) -> bytes:
            return bytes(range(256)) if index == 0 else b"\x00" * 256

        with self.assertRaises(ValueError):
            bmtf.encode_blocks(b"abcd", 2, bad_on_block_1)
        with self.assertRaises(ValueError):
            bmtf.decode_blocks([0, 1, 2, 3], 2, bad_on_block_1)


if __name__ == "__main__":
    unittest.main()
