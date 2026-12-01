# Fase 5, step 3: formato v3 ed Encrypt-then-MAC

Data: 01/12/2026. Commit di partenza: `556e921` (branch `mattia-sicurezza`).
Macchina: AMD Ryzen AI 5 PRO 340, 27 GiB di RAM visibili, Ubuntu 26.04.1 LTS (kernel 6.17.0-1032-oem), Python 3.13.13, NumPy 2.3.5, Numba 0.68.1, OpenSSL 3.5.6.

## In breve

La pipeline usa ora le chiavi dello step 1 e le permutazioni esplicite dello step 2, e ogni file porta un tag HMAC-SHA256 verificato prima di interpretare il contenuto. Password errata e file alterato producono lo stesso errore. La suite passa da 148 a 183 test, tutti superati; le 34 mutazioni provate sono state tutte rilevate.

## Problema

- `pipeline.transform_key` usava `nonce.hex() + password` e `customSort` la passava a `random.seed`: nessuna KDF lenta e generatore non crittografico.
- `pipeline.decompress_bytes` non autenticava il file: una password errata o un byte alterato potevano restituire dati diversi senza errore.
- `pipeline._bwt_task` e `_ibwt_task` ricevevano nei worker il segreto completo, e tutti i blocchi sBWT usavano lo stesso segreto.
- `decompress_bytes` accettava blocchi BWT fino a 4 GiB; i wrapper non limitavano l'output.
- `sbwt_compress.write_atomically` poteva lasciare il `.tmp` se la scrittura falliva.

## Cosa è cambiato

- **`src/container_format.py`**: `VERSION = 3`; tag di 32 byte obbligatorio in scrittura e lettura; `AuthenticationError`; `serialize_authenticated` (serializza con un segnaposto di 32 byte, così `tag_size`, che è nell'header firmato, ha già il valore finale); `read_prelude` (controlla solo tipo, lunghezza minima, magic, versione e `tag_size`).
- **`src/pipeline.py`**: eliminata `transform_key`; nonce da `secure_keys`; permutazioni calcolate nel processo padre; ai worker passano solo blocco e permutazione (nell'inversa anche l'indice primario); blocco BWT limitato a 1 byte-16 MiB e blocco bMTF a 10 KiB-8 MiB; password e parametri controllati prima della KDF; stadi `KDF`, `MAC`, `I-KDF`, `I-MAC`. I buffer modificabili sono copiati all'inizio: ciò che si verifica è ciò che si decodifica.
- **`src/decompression.py`**: `max_output_size`, 1 GiB se non indicato, inoltrato alla pipeline.
- **`src/sbwt_compress.py`**: il `.tmp` viene rimosso se la scrittura fallisce.

Ordine di decompressione:

```mermaid
flowchart TD
    A[read_prelude] --> B[derive_keys]
    B --> C{verify_tag}
    C -- no --> X[AuthenticationError]
    C -- sì --> D[parse: validazione completa]
    D --> E[limiti: output, blocco BWT, blocco bMTF]
    E --> F{file vuoto?}
    F -- sì --> G[byte vuoti]
    F -- no --> H[Huffman, RLE, bMTF, sBWT inverse]
```

| Campo | Byte | Autenticato |
|---|---:|---|
| Header | 54 | sì |
| Nonce | 16 | sì |
| Indici primari | 4 per blocco BWT | sì |
| Tabella di Huffman e payload | variabili | sì |
| Tag | 32 | è il tag |

La parte fissa è di 102 byte (un file vuoto compresso ne occupa 102). La fase 5 aggiunge 32 byte: header e nonce c'erano già.

Test cambiati:

| File | Test | Motivo |
|---|---|---|
| `kdf_support.py` (nuovo) | supporto | scrypt leggero con ripristino garantito |
| `test_container_format.py` | 15 → 26 | tag nei campioni, versioni 1 e 2 e altri `tag_size` rifiutati, `read_prelude`, `serialize_authenticated` |
| `test_pipeline.py` | 15 → 27 | `test_wrong_key_does_not_restore` diventa un rifiuto esplicito, anche sul file vuoto; formato, limiti, task dei worker, ordine di verifica, parametri reali |
| `test_decoder_hardening.py` | 19 → 25 | `forge()` firma; controllo positivo che raggiunga il decoder; alterazioni non firmate (tutte rifiutate) e rifirmate (il decoder resta esercitato) |
| `test_file_wrappers.py` | 3 → 9 | stadi nuovi, password errata, manomissione, output precedente, limite, errore di scrittura |

## Cosa non è cambiato e perché

Header, ordine dei campi, RLE, Huffman e firme di `compressione()` e `decompressione()` sono invariati. `customSort`, `suffix`, MPI e `phase2_driver` non sono stati toccati (sono vietati dalla sezione A): servono a riprodurre le fasi precedenti.

## Sicurezza

- **Proprietà:** integrità e autenticità dell'intero file rispetto a chi non conosce la password. **Attacco impedito:** modifica di header, nonce, indici, tabella, payload o tag, e uso dei decoder come bersaglio prima della verifica. **Ipotesi:** HMAC-SHA256 non falsificabile, password non indovinabile, nonce non ripetuto.
- **Perché v3:** chiavi, permutazioni e tag cambiano il significato del file. Una versione distinta e nessun ripiego impediscono di far accettare un file senza tag presentandolo come v2.
- **Perché i parametri scrypt non sono nel file:** sarebbero letti prima della verifica. Un attaccante potrebbe alzarli per consumare memoria e tempo; come costanti sono legati alla versione.
- **File ostile creato da chi conosce la password:** il tag non lo ferma; per questo restano i controlli dei decoder e i limiti sulle risorse.
- Il nonce è fissabile solo in `compress_bytes`, per i test; i wrapper non lo espongono.

## Verifica

- `.venv/bin/python -m unittest discover -s tests`: 183 su 183, anche rieseguita una seconda volta.
- Da `src/`, `../.venv/bin/python tester.py alice29.txt chiave 0`: `decompression was successful`. I due file creati in `TestFiles/Output` sono stati rimossi.
- Script fuori dal repo: round-trip di 17 input distinti (vuoto, 1 byte, binario casuale, 6 MiB e i 13 file direttamente in `TestFiles/Input`, fino a 102 MB), con 1 e con 4 processi: output compresso identico e originale restituito in tutti i casi.
- Mutazioni su una copia del progetto, con i quattro file di test modificati: 34 su 34 rilevate, 2 varianti neutre su 2 senza errori. Nella prima esecuzione una variante "neutra" conteneva un errore di sintassi dello script; corretta, è stata rieseguita.
- Un file v2 di 50 ripetizioni di "ciao", prodotto dal codice precedente, è rifiutato con `ContainerFormatError` (è più corto di 102 byte, quindi per la lunghezza); il rifiuto per versione è coperto dai test con versione 1 e 2.
- `grep` su `pipeline.py`: nessun uso di `transform_key`, `secure_encode`, `secure_decode`, `customSort`. I file vietati non risultano modificati rispetto a `5b653f7`.

## Risultati

Misure locali e indicative, non ufficiali: `alice29.txt` (152.062 byte), un processo, mediana di 7 ripetizioni dopo una di riscaldamento, millisecondi.

| | Prima (`556e921`) | Dopo |
|---|---:|---:|
| Compressione, totale | 82,0 | 190,3 |
| di cui KDF / MAC | - | 144,5 / 0,15 |
| Decompressione, totale | 57,2 | 194,7 |
| di cui KDF / MAC | - | 146,2 / 0,03 |

Il tempo della KDF varia molto con lo stato della macchina: nello stesso giorno, in un'altra esecuzione, tre chiamate hanno richiesto circa 0,33 s ciascuna. Le differenze degli altri stadi non vanno lette come miglioramenti: i confronti ufficiali sono dello step 5.

## Scelte e alternative scartate

Aggiunte rispetto al prompt:
- `TestTampering` rifirma anche i file alterati. Senza, il tag avrebbe fermato tutto e i decoder non sarebbero più stati provati.
- Il `.tmp` viene rimosso in caso di errore di scrittura, come il prompt richiede per i wrapper.
- I limiti sui blocchi si applicano anche al file vuoto, che prima usciva senza controlli.

Scartati: firmare con tag vuoto (autenticherebbe un header diverso da quello scritto) e AEAD (il piano la prevede solo come estensione).

## Limiti e cosa resta

- I file v2 non sono più leggibili.
- `compressione()` accetta file oltre 1 GiB, ma `decompressione()` li rifiuta: la firma è invariata e il limite si alza solo con `decompress_file`.
- Restano in chiaro dimensioni, indici primari e tabella di Huffman. Encrypt-then-MAC non rende sBWT + bMTF un cifrario dimostrabilmente sicuro.
- Sotto 900 KB c'è un solo blocco sBWT.
- Non verificato: decompressione incrociata tra le tre macchine (Python 3.12, 3.13, 3.14), Windows e macOS, corpus completi con `run_baseline.py` (step 5).
- Restano la suite di hardening estesa (step 4) e i benchmark (step 5).
