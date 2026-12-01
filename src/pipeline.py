"""Byte pipeline of the secure compressor (phase 3).

    compress:   sBWT per block -> bMTF -> Zero-RLE -> canonical Huffman -> container
    decompress: container -> Huffman -> Zero-RLE -> bMTF -> inverse sBWT per block

Everything works on ``bytes`` and in memory: there is no sentinel, no
intermediate file and no ``pickle`` of untrusted data. The only output is the
container defined in ``container_format``.

Keys (phase 5). A random nonce is drawn for every compression and stored in
clear in the container. ``secure_keys`` turns password and nonce into K_enc,
from which every sBWT and bMTF block gets its own permutation, and K_mac, which
authenticates the whole file (Encrypt-then-MAC). Worker processes receive
blocks and permutations, never the password or the keys. Decompression verifies
the tag before interpreting the rest of the file.

Alphabet. The bMTF always starts from the full byte alphabet 0..255 permuted by
the key, so the decoder needs no alphabet and the container does not reveal
which byte values occur in the input.
"""

import multiprocessing
import time
from contextlib import contextmanager

import container_format as cf
import bmtf.bmtf as bmtf
import secure_keys
from pc.symbol_huffman import (
    deserialize_code_lengths,
    huffman_decode_symbols,
    huffman_encode_symbols,
    serialize_code_lengths,
)
from rle.zero_rle import zero_rle_decode, zero_rle_encode
from sbwt.sbwt import bwt_bytes_with_order, ibwt_bytes_with_order


# BWT blocks. The original pipeline split the file into one block per core
# (256 KB - 2 MB) because DC3 was slow and parallelism paid off. With
# divsufsort a 256 KB block takes about 0.1 s, less than starting a "spawn"
# pool (about 0.15 s), and small blocks also compress text worse. So blocks
# have a fixed size, like bzip2 -9 (900 KB), and the pool is used only for
# inputs large enough to amortize its start-up cost.
BWT_BLOCK_SIZE = 900 * 1024
MAX_BWT_BLOCK = 16 * 1024 * 1024       # limit on the memory one block can require
PARALLEL_THRESHOLD = 4 * 1024 * 1024   # about 5 blocks

MIN_BMTF_BLOCK = 10 * 1024        # smaller blocks weaken the bMTF permutation
MAX_BMTF_BLOCK = 8 * 1024 * 1024

BYTE_ALPHABET = list(range(256))


def choose_bwt_block_size(size: int) -> int:
    """BWT block size: fixed, so the ratio does not depend on the machine."""
    return BWT_BLOCK_SIZE


def choose_processes(size: int) -> int:
    """Worker processes for an input of ``size`` bytes: 1 below the threshold."""
    if size < PARALLEL_THRESHOLD:
        return 1
    return multiprocessing.cpu_count()


def choose_bmtf_block_size(size: int) -> int:
    """bMTF block size, same formula as the original pipeline."""
    return max(MIN_BMTF_BLOCK, min(size // len(BYTE_ALPHABET), MAX_BMTF_BLOCK))


def _bwt_task(args):
    block, order = args
    return bwt_bytes_with_order(block, order)


def _ibwt_task(args):
    block, order, primary_index = args
    return ibwt_bytes_with_order(block, order, primary_index)


def _block_order(k_enc: bytes, nonce: bytes, index: int) -> bytes:
    """Secret byte order of sBWT block ``index``."""
    return secure_keys.permutation_for(k_enc, nonce, secure_keys.DOMAIN_SBWT, index)


def _bmtf_permutation(k_enc: bytes, nonce: bytes):
    """Function index -> initial alphabet of that bMTF block."""
    return lambda index: secure_keys.permutation_for(k_enc, nonce, secure_keys.DOMAIN_BMTF, index)


def _map_blocks(function, tasks, processes):
    """Run ``function`` on every task, in parallel only when it pays off.

    Workers are started with "spawn", not "fork": the native libraries
    (numpy, pydivsufsort) may already have started threads in this process,
    and forking a multi-threaded process can leave a child deadlocked on a
    lock held by a thread that does not exist in the child. "spawn" is also
    the only method on Windows, so every platform behaves the same way.
    Callers must keep the usual ``if __name__ == "__main__":`` guard.
    """
    if processes <= 1 or len(tasks) <= 1:
        return [function(task) for task in tasks]
    context = multiprocessing.get_context("spawn")
    with context.Pool(min(processes, len(tasks))) as pool:
        return pool.map(function, tasks)  # map keeps the block order


@contextmanager
def _stage(timings, name):
    """Record the duration of one stage in ``timings`` (if a dict is given).

    Stage names match the ones printed by the original pipeline, so the
    benchmark can compare stage times with the phase-0 baseline.
    """
    start = time.perf_counter()
    try:
        yield
    finally:
        if timings is not None:
            timings[name] = time.perf_counter() - start


def _split(data: bytes, block_size: int) -> list[bytes]:
    return [data[start:start + block_size] for start in range(0, len(data), block_size)]


def compress_bytes(data: bytes, key: str, *, bwt_block_size: int | None = None,
                   processes: int | None = None, nonce: bytes | None = None,
                   timings: dict | None = None) -> bytes:
    """Compress ``data`` and return one serialized container.

    ``bwt_block_size``, ``processes`` and ``nonce`` exist for tests and
    benchmarks; by default the block size is BWT_BLOCK_SIZE, the number of
    processes follows ``choose_processes`` and a fresh random nonce is used.
    Never pass ``nonce`` outside tests: reusing one with the same password
    repeats every key and permutation.
    If ``timings`` is a dict, the duration of every stage is stored in it.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes")
    data = bytes(data)
    secure_keys.normalize_password(key)  # reject a bad password before any work
    if bwt_block_size is None:
        bwt_block_size = choose_bwt_block_size(len(data))
    if not isinstance(bwt_block_size, int) or isinstance(bwt_block_size, bool):
        raise TypeError("bwt_block_size must be an integer")
    if not 1 <= bwt_block_size <= MAX_BWT_BLOCK:
        raise ValueError(f"bwt_block_size must be in [1, {MAX_BWT_BLOCK}]")
    bmtf_block_size = choose_bmtf_block_size(len(data))
    processes = processes or choose_processes(len(data))
    nonce = secure_keys.generate_nonce() if nonce is None else nonce
    if not isinstance(nonce, bytes) or len(nonce) != cf.NONCE_SIZE:
        raise ValueError(f"nonce must contain exactly {cf.NONCE_SIZE} bytes")

    with _stage(timings, "KDF"):
        keys = secure_keys.derive_keys(key, nonce)

    if data:
        container = _encode(data, keys.enc, nonce, bwt_block_size, bmtf_block_size,
                            processes, timings)
    else:
        container = cf.Container(
            original_size=0, bwt_block_size=bwt_block_size, bmtf_block_size=bmtf_block_size,
            primary_indices=(), symbol_count=0, payload=b"", nonce=nonce,
        )
    with _stage(timings, "MAC"):
        return cf.serialize_authenticated(
            container, lambda body: secure_keys.compute_tag(keys.mac, body))


def _encode(data: bytes, k_enc: bytes, nonce: bytes, bwt_block_size: int,
            bmtf_block_size: int, processes: int, timings) -> cf.Container:
    """Encoding stages of ``compress_bytes``; the container is not signed yet."""
    # 1. sBWT, one primary index per block instead of a sentinel.
    with _stage(timings, "sBWT"):
        tasks = [(block, _block_order(k_enc, nonce, index))
                 for index, block in enumerate(_split(data, bwt_block_size))]
        results = _map_blocks(_bwt_task, tasks, processes)
        transformed = b"".join(block for block, _ in results)
        primary_indices = tuple(index for _, index in results)

    # 2. bMTF on the whole BWT output, 3. Zero-RLE, 4. canonical Huffman.
    with _stage(timings, "bMTF"):
        ranks = bmtf.encode_blocks(transformed, bmtf_block_size, _bmtf_permutation(k_enc, nonce))
    with _stage(timings, "RLE"):
        symbols = zero_rle_encode(ranks)
    with _stage(timings, "PC"):
        bitstream, code_lengths, symbol_count = huffman_encode_symbols(symbols)

    return cf.Container(
        original_size=len(data),
        bwt_block_size=bwt_block_size,
        bmtf_block_size=bmtf_block_size,
        primary_indices=primary_indices,
        symbol_count=symbol_count,
        payload=bitstream,
        nonce=nonce,
        huffman_table=serialize_code_lengths(code_lengths),
    )


# Zero-RLE symbols: RUNA=0, RUNB=1, MTF rank r -> r + 1, and ranks are < 256.
MAX_RLE_SYMBOL = len(BYTE_ALPHABET)


def decompress_bytes(blob: bytes, key: str, *, processes: int | None = None,
                     timings: dict | None = None,
                     max_output_size: int | None = None) -> bytes:
    """Authenticate and validate a container and return the original bytes.

    The order is mandatory: prelude, keys, tag, and only then parsing and
    decoding. Nothing but the prelude is interpreted before the tag matches,
    and a wrong password cannot be told apart from a tampered file: both raise
    ``container_format.AuthenticationError`` with the same message. A password
    of the wrong type or empty is a TypeError or ValueError instead.

    The tag does not protect from a hostile file made by someone who knows the
    password, so every stage still checks its input: an inconsistent payload
    raises ``ContainerFormatError``, never reads outside an array and never
    makes the decoder allocate more than ``original_size`` values.
    ``max_output_size`` lets a caller put an upper bound on that size.
    If ``timings`` is a dict, the duration of every stage is stored in it.
    """
    if isinstance(blob, (bytearray, memoryview)):
        blob = bytes(blob)  # what is verified must be what is decoded
    nonce, body, tag = cf.read_prelude(blob)
    with _stage(timings, "I-KDF"):
        keys = secure_keys.derive_keys(key, nonce)
    with _stage(timings, "I-MAC"):
        authentic = secure_keys.verify_tag(keys.mac, body, tag)
    if not authentic:
        raise cf.AuthenticationError("wrong password or tampered file")

    container = cf.parse(blob)
    if max_output_size is not None and container.original_size > max_output_size:
        raise cf.ContainerFormatError("declared size exceeds the allowed maximum")
    if not 1 <= container.bwt_block_size <= MAX_BWT_BLOCK:
        raise cf.ContainerFormatError("BWT block size outside the supported range")
    # The encoder never uses smaller bMTF blocks; tiny blocks would only make
    # decoding very slow (one secret permutation of the alphabet per block).
    if not MIN_BMTF_BLOCK <= container.bmtf_block_size <= MAX_BMTF_BLOCK:
        raise cf.ContainerFormatError("bMTF block size outside the range used by the encoder")
    if container.original_size == 0:
        return b""
    processes = processes or choose_processes(container.original_size)

    try:
        return _decode(container, keys.enc, processes, timings)
    except cf.ContainerFormatError:
        raise
    except ValueError as exc:
        raise cf.ContainerFormatError(f"corrupted payload: {exc}") from exc


def _decode(container: cf.Container, k_enc: bytes, processes: int, timings) -> bytes:
    """Decoding stages of ``decompress_bytes``; they raise ValueError on bad input."""
    with _stage(timings, "I-PC"):
        code_lengths, table_size = deserialize_code_lengths(container.huffman_table)
        if table_size != len(container.huffman_table):
            raise cf.ContainerFormatError("Huffman table length does not match its contents")
        symbols = huffman_decode_symbols(container.payload, code_lengths,
                                         container.symbol_count, max_symbol=MAX_RLE_SYMBOL)
    with _stage(timings, "I-RLE"):
        ranks = zero_rle_decode(symbols, max_output=container.original_size,
                                max_symbol=MAX_RLE_SYMBOL)
    if len(ranks) != container.original_size:
        raise cf.ContainerFormatError("decoded length does not match original_size")

    with _stage(timings, "I-BMTF"):
        transformed = bmtf.decode_blocks(ranks, container.bmtf_block_size,
                                         _bmtf_permutation(k_enc, container.nonce))
    with _stage(timings, "I-BWT"):
        blocks = _split(transformed, container.bwt_block_size)
        tasks = [(block, _block_order(k_enc, container.nonce, index), primary)
                 for index, (block, primary) in enumerate(zip(blocks, container.primary_indices))]
        return b"".join(_map_blocks(_ibwt_task, tasks, processes))
