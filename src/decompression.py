"""Decompressione da file (fase 3): involucro attorno a ``pipeline.decompress_bytes``.

Legge ``TestFiles/Output/compressed.sbwt``, ne verifica il tag, lo valida per
intero prima di decodificarlo e scrive i byte originali in ``TestFiles/Output/decompressed.txt``
(il nome resta quello storico, ma il contenuto è binario). Un file malformato
viene rifiutato con ``container_format.ContainerFormatError``: non c'è più
``pickle``, quindi aprire un file manipolato non esegue codice. Password errata
e file alterato danno ``container_format.AuthenticationError``.
"""

import os
import time

import pipeline
from sbwt_compress import COMPRESSED_PATH, OUTPUT_DIR, check_mode, print_timings, write_atomically

DEFAULT_MAX_OUTPUT_SIZE = 1 << 30   # 1 GiB
DECOMPRESSED_PATH = os.path.join(OUTPUT_DIR, "decompressed.txt")


def decompress_file(input_path: str, output_path: str, secret_key: str,
                    max_output_size: int | None = DEFAULT_MAX_OUTPUT_SIZE) -> int:
    """Decomprime ``input_path`` in ``output_path``; restituisce la dimensione scritta.

    Un file che dichiara più di ``max_output_size`` byte è rifiutato. Chi comprime
    file oltre 1 GiB deve alzare il limite qui; ``None`` lo toglie.
    """
    start = time.perf_counter()
    with open(input_path, "rb") as handle:
        blob = handle.read()
    timings = {}
    data = pipeline.decompress_bytes(blob, secret_key, timings=timings,
                                     max_output_size=max_output_size)
    write_atomically(output_path, data)
    print_timings(timings, "decompression", time.perf_counter() - start)
    return len(data)


def decompressione(secret_key: str, mode: int = 0) -> None:
    """Interfaccia storica usata da tester.py e da benchmarks/_driver.py (limite di 1 GiB)."""
    check_mode(mode)
    decompress_file(COMPRESSED_PATH, DECOMPRESSED_PATH, secret_key)
