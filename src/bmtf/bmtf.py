import sbwt.customSort as customSort
import bmtf.mtf as mtf
import hashlib
from typing import List

initialization_vector = "Vettore di inizializzazione"

def secure_encode(input: str | bytes, alphabeth, key, block_size) -> List[int]:
    if not isinstance(input, (str, bytes)):
        raise TypeError("input must be str or bytes")
    if not isinstance(block_size, int) or isinstance(block_size, bool) or block_size <= 0:
        raise ValueError("block_size must be a positive integer")
    # Divido in blocchi
    block_list = []
    if len(input) > block_size:
        for i in range(0, len(input), block_size):
            block_list.append(input[i:i+block_size])
    else:
        block_list.append(input)

    hash = hashlib.md5(initialization_vector.encode()).hexdigest()
    # Computo la MTF su ogni blocco permutando l'alfabeto
    output_list = []
    for block in block_list:
        block_alphabeth = customSort.getListSecretSort(alphabeth, key + hash)
        block_output = mtf.encode(block, block_alphabeth)
        output_list.extend(block_output)
        hash = hashlib.md5(str(block_output).encode()).hexdigest()

    return output_list

def secure_decode(input: List[int], alphabeth, key, block_size, output_bytes=False) -> str | bytes:
    if not isinstance(block_size, int) or isinstance(block_size, bool) or block_size <= 0:
        raise ValueError("block_size must be a positive integer")
    
    hash = hashlib.md5(initialization_vector.encode()).hexdigest()
    # Computo la MTF su ogni blocco permutando l'alfabeto
    output_string = []
    for i in range(0, len(input), block_size):
        block_alphabeth = customSort.getListSecretSort(alphabeth, key + hash)
        output_block = mtf.decode(input[i:i+block_size], block_alphabeth)
        output_string.append(output_block)
        hash = hashlib.md5(str(input[i:i+block_size]).encode()).hexdigest() # Bisogna calcolare l'hash sul blocco decodificato (dobbiamo invertire anche questo)

    if output_bytes or (alphabeth and isinstance(alphabeth[0], int)):
        return b"".join(output_string)
    return "".join(output_string)


def _validate_permutation(perm: bytes) -> bytes:
    """Validate that a block permutation is a 256-byte permutation of 0..255."""
    if not isinstance(perm, bytes):
        raise TypeError("permutation must return bytes")
    if len(perm) != 256 or len(set(perm)) != 256:
        raise ValueError("permutation must be a permutation of 0..255")
    return perm


def _validate_block_args(block_size: int, permutation) -> None:
    if not isinstance(block_size, int) or isinstance(block_size, bool):
        raise TypeError("block_size must be an integer")
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    if not callable(permutation):
        raise TypeError("permutation must be callable")


def encode_blocks(data: bytes, block_size: int, permutation) -> List[int]:
    """Encode ``data`` block by block with independent MTF permutations."""
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes")
    _validate_block_args(block_size, permutation)
    if not data:
        return []

    output: List[int] = []
    for block_index, start in enumerate(range(0, len(data), block_size)):
        perm = _validate_permutation(permutation(block_index))
        output.extend(mtf.encode(data[start:start + block_size], perm))
    return output


def decode_blocks(ranks, block_size: int, permutation) -> bytes:
    """Decode MTF ``ranks`` block by block with independent permutations."""
    if isinstance(ranks, (str, bytes, bytearray)) or not hasattr(ranks, "__len__") or not hasattr(ranks, "__getitem__"):
        raise TypeError("ranks must be a sequence of integers")
    _validate_block_args(block_size, permutation)
    if len(ranks) == 0:
        return b""

    chunks: List[bytes] = []
    for block_index, start in enumerate(range(0, len(ranks), block_size)):
        perm = _validate_permutation(permutation(block_index))
        chunks.append(mtf.decode(ranks[start:start + block_size], perm))
    return b"".join(chunks)

if __name__ == "__main__":

    input = "banana" + "\003"
    block_size = 3
    alphabeth = sorted(set(input))
    key = "Chiave"
    enc = secure_encode(input, alphabeth, key, block_size)
    print("CODIFICA:", enc)
    output = secure_decode(enc, alphabeth, key, block_size)
    print("DECODIFICA:", output)
