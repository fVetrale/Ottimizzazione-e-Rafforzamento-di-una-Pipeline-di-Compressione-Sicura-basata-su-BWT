import unittest
import os
import random
import subprocess
import sys
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from sbwt import customSort, suffix
from sbwt.sbwt import (
    bwt_bytes,
    bwt_bytes_with_order,
    ibwt_bytes,
    ibwt_bytes_with_order,
)


def _reference_ibwt(last_column: bytes, key, primary_index: int) -> bytes:
    """Inversa originale, un passo LF alla volta: oracolo per i test."""
    alphabet = sorted(set(last_column))
    secret_order = customSort.getSecretSort(alphabet, key)
    ordered_alphabet = sorted(alphabet, key=secret_order.__getitem__)
    ranks = [0] * len(last_column)
    counts = {symbol: 0 for symbol in alphabet}
    for position, symbol in enumerate(last_column):
        ranks[position] = counts[symbol]
        counts[symbol] += 1
    starts = {}
    total = 0
    for symbol in ordered_alphabet:
        starts[symbol] = total
        total += counts[symbol]
    result = bytearray(len(last_column))
    row = primary_index
    for position in range(len(last_column) - 1, -1, -1):
        symbol = last_column[row]
        result[position] = symbol
        row = starts[symbol] + ranks[row]
    return bytes(result)


class TestByteBWT(unittest.TestCase):
    def test_round_trip_and_match_dc3(self):
        samples = [
            b"",
            b"a",
            b"banana",
            b"aaaaaa",
            b"abababab",
            bytes([0, 1, 0, 255, 128, 0]),
            bytes(range(256)),
            bytes(range(255, -1, -1)),
        ]

        for data in samples:
            with self.subTest(data=data[:12]):
                transformed, primary_index = bwt_bytes(data, "test-key")
                self.assertEqual(
                    ibwt_bytes(transformed, "test-key", primary_index), data
                )

                if data:
                    doubled = list(data) * 2
                    dc3_suffixes = suffix.buildSuffixArrayDC3(doubled, "test-key")
                    dc3_rotations = [i for i in dc3_suffixes if i < len(data)]
                    expected_primary = dc3_rotations.index(0)
                    expected_transform = bytes(
                        data[(i - 1) % len(data)] for i in dc3_rotations
                    )
                    self.assertEqual(transformed, expected_transform)
                    self.assertEqual(primary_index, expected_primary)

    def test_matches_reference_on_bwt_output(self):
        rng = random.Random(1234)
        samples = [b"ab" * 500, b"abc" * 333, b"\x00" * 1000, bytes([7]) * 2]
        for size in (2, 3, 17, 256, 1000, 4097):
            samples.append(bytes(rng.randrange(256) for _ in range(size)))
            samples.append(bytes(rng.choice(b"acgt") for _ in range(size)))
        for data in samples:
            with self.subTest(size=len(data), head=data[:8]):
                transformed, primary_index = bwt_bytes(data, "test-key")
                result = ibwt_bytes(transformed, "test-key", primary_index)
                self.assertEqual(result, data)
                self.assertEqual(
                    result, _reference_ibwt(transformed, "test-key", primary_index)
                )

    def test_matches_reference_on_arbitrary_input(self):
        # Il decoder riceve anche blocchi non prodotti da bwt_bytes (dati
        # corrotti o manomessi): deve restare deterministico e uguale al
        # vecchio algoritmo, senza eccezioni né output di lunghezza diversa.
        rng = random.Random(99)
        for _ in range(200):
            size = rng.randrange(1, 600)
            block = bytes(rng.randrange(rng.choice((2, 4, 256))) for _ in range(size))
            primary_index = rng.randrange(size)
            key = rng.choice(("test-key", "altra-chiave"))
            with self.subTest(size=size, primary_index=primary_index):
                result = ibwt_bytes(block, key, primary_index)
                self.assertEqual(len(result), size)
                self.assertEqual(result, _reference_ibwt(block, key, primary_index))

    def test_rejects_invalid_primary_index(self):
        for primary_index in (-1, 1):
            with self.subTest(primary_index=primary_index):
                with self.assertRaises(ValueError):
                    ibwt_bytes(b"x", "test-key", primary_index)


def _random_order(rng: random.Random) -> bytes:
    items = list(range(256))
    rng.shuffle(items)
    return bytes(items)


def _naive_bwt_with_order(data: bytes, order: bytes) -> tuple[bytes, int]:
    """Oracolo quadratico: ordina i suffissi della sequenza raddoppiata di ranghi."""
    if not data:
        return b"", 0
    rank_of = {byte_val: rank for rank, byte_val in enumerate(order)}
    ranks = [rank_of[b] for b in data]
    doubled = ranks + ranks
    n = len(data)
    rotations = [
        idx
        for idx in sorted(range(len(doubled)), key=lambda i: doubled[i:])
        if idx < n
    ]
    primary_index = rotations.index(0)
    transformed = bytes(data[(idx - 1) % n] for idx in rotations)
    return transformed, primary_index


def _reference_ibwt_with_order(
    last_column: bytes, order: bytes, primary_index: int
) -> bytes:
    """Inversa LF passo-passo di riferimento con permutazione esplicita."""
    if not last_column:
        return b""
    rank_of = {byte_val: rank for rank, byte_val in enumerate(order)}
    alphabet = sorted(set(last_column))
    ordered_alphabet = sorted(alphabet, key=rank_of.__getitem__)
    ranks = [0] * len(last_column)
    counts = {symbol: 0 for symbol in alphabet}
    for position, symbol in enumerate(last_column):
        ranks[position] = counts[symbol]
        counts[symbol] += 1
    starts = {}
    total = 0
    for symbol in ordered_alphabet:
        starts[symbol] = total
        total += counts[symbol]
    result = bytearray(len(last_column))
    row = primary_index
    for position in range(len(last_column) - 1, -1, -1):
        symbol = last_column[row]
        result[position] = symbol
        row = starts[symbol] + ranks[row]
    return bytes(result)


class TestBwtWithOrder(unittest.TestCase):
    def _fixed_samples(self, rng: random.Random) -> list[bytes]:
        samples = [
            b"",
            b"a",
            b"banana",
            b"aaaa",
            b"abababab",
            bytes(range(256)),
            bytes(range(255, -1, -1)),
        ]
        for size in (2, 17, 128, 400, 1024, 4096):
            samples.append(bytes(rng.randrange(256) for _ in range(size)))
        return samples

    def test_round_trip_with_random_orders(self):
        rng = random.Random(20261130)
        for data in self._fixed_samples(rng):
            order = _random_order(rng)
            with self.subTest(size=len(data), head=data[:8]):
                transformed, primary_index = bwt_bytes_with_order(data, order)
                self.assertEqual(type(primary_index), int)
                self.assertEqual(
                    ibwt_bytes_with_order(transformed, order, primary_index), data
                )

    def test_matches_naive_oracle_up_to_400_bytes(self):
        rng = random.Random(1337)
        cases = [
            b"",
            b"a",
            b"banana",
            b"aaaa",
            b"abababab",
            bytes(range(256)),
            bytes(rng.randrange(256) for _ in range(400)),
        ]
        for data in cases:
            order = _random_order(rng)
            with self.subTest(size=len(data), head=data[:8]):
                expected_transform, expected_primary = _naive_bwt_with_order(
                    data, order
                )
                transformed, primary_index = bwt_bytes_with_order(data, order)
                self.assertEqual(transformed, expected_transform)
                self.assertEqual(primary_index, expected_primary)

    def test_matches_dc3_oracle(self):
        rng = random.Random(4242)
        cases = [
            b"a",
            b"banana",
            b"aaaa",
            b"abababab",
            bytes(range(256)),
            bytes(rng.randrange(256) for _ in range(300)),
        ]
        for data in cases:
            order = _random_order(rng)
            rank_of = {byte_val: rank for rank, byte_val in enumerate(order)}

            def fake_secret_sort(alphabet, _key):
                return {symbol: rank_of[symbol] for symbol in alphabet}

            with self.subTest(size=len(data), head=data[:8]):
                transformed, primary_index = bwt_bytes_with_order(data, order)
                with mock.patch.object(
                    customSort, "getSecretSort", side_effect=fake_secret_sort
                ):
                    doubled = list(data) * 2
                    dc3_suffixes = suffix.buildSuffixArrayDC3(doubled, "ignored")
                dc3_rotations = [i for i in dc3_suffixes if i < len(data)]
                expected_primary = dc3_rotations.index(0)
                expected_transform = bytes(
                    data[(i - 1) % len(data)] for i in dc3_rotations
                )
                self.assertEqual(transformed, expected_transform)
                self.assertEqual(primary_index, expected_primary)

    def test_different_orders_produce_different_transforms(self):
        data = b"banana"
        order_asc = bytes(range(256))
        order_desc = bytes(range(255, -1, -1))
        t_asc, p_asc = bwt_bytes_with_order(data, order_asc)
        t_desc, p_desc = bwt_bytes_with_order(data, order_desc)
        self.assertNotEqual((t_asc, p_asc), (t_desc, p_desc))
        self.assertNotEqual(t_asc, t_desc)

    def test_matches_reference_ibwt_on_arbitrary_blocks(self):
        rng = random.Random(999)
        for _ in range(200):
            size = rng.randrange(1, 500)
            block = bytes(rng.randrange(rng.choice((2, 4, 256))) for _ in range(size))
            order = _random_order(rng)
            primary_index = rng.randrange(size)
            with self.subTest(size=size, primary_index=primary_index):
                result = ibwt_bytes_with_order(block, order, primary_index)
                self.assertEqual(len(result), size)
                self.assertEqual(
                    result, _reference_ibwt_with_order(block, order, primary_index)
                )

    def test_rejects_invalid_order_and_arguments(self):
        valid_order = bytes(range(256))
        bad_types = [
            "".join(chr(i) for i in range(256)),
            list(range(256)),
            bytearray(range(256)),
            None,
            123,
        ]
        for bad_order in bad_types:
            with self.subTest(bad_type=type(bad_order).__name__):
                with self.assertRaises(TypeError):
                    bwt_bytes_with_order(b"abc", bad_order)
                with self.assertRaises(TypeError):
                    bwt_bytes_with_order(b"", bad_order)
                with self.assertRaises(TypeError):
                    ibwt_bytes_with_order(b"abc", bad_order, 0)
                with self.assertRaises(TypeError):
                    ibwt_bytes_with_order(b"", bad_order, 0)

        bad_values = [
            b"",
            bytes(range(255)),
            bytes(range(256)) + b"\x00",
            b"\x00" * 256,
            bytes(range(255)) + b"\x00",
        ]
        for bad_order in bad_values:
            with self.subTest(bad_len=len(bad_order)):
                with self.assertRaises(ValueError):
                    bwt_bytes_with_order(b"abc", bad_order)
                with self.assertRaises(ValueError):
                    bwt_bytes_with_order(b"", bad_order)
                with self.assertRaises(ValueError):
                    ibwt_bytes_with_order(b"abc", bad_order, 0)
                with self.assertRaises(ValueError):
                    ibwt_bytes_with_order(b"", bad_order, 0)

        for bad_data in ("abc", bytearray(b"abc"), [1, 2]):
            with self.subTest(bad_data=type(bad_data).__name__):
                with self.assertRaises(TypeError):
                    bwt_bytes_with_order(bad_data, valid_order)
                with self.assertRaises(TypeError):
                    ibwt_bytes_with_order(bad_data, valid_order, 0)

        for bad_idx in (-1, 1, 2):
            with self.subTest(bad_idx=bad_idx):
                with self.assertRaises(ValueError):
                    ibwt_bytes_with_order(b"x", valid_order, bad_idx)
        with self.assertRaises(ValueError):
            ibwt_bytes_with_order(b"", valid_order, 1)

        for bad_idx_type in (True, False, "0", 0.0, None):
            with self.subTest(bad_idx_type=repr(bad_idx_type)):
                with self.assertRaises(TypeError):
                    ibwt_bytes_with_order(b"x", valid_order, bad_idx_type)
                with self.assertRaises(TypeError):
                    ibwt_bytes_with_order(b"", valid_order, bad_idx_type)

    def test_import_does_not_load_numpy_or_pydivsufsort(self):
        src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
        code = (
            "import sys, sbwt.sbwt; "
            "sys.exit('numpy' in sys.modules or 'pydivsufsort' in sys.modules)"
        )
        done = subprocess.run([sys.executable, "-c", code], cwd=src)
        self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
