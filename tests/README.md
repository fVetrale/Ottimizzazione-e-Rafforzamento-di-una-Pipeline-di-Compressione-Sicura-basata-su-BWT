# Test

Test e misure del progetto. I file di input si leggono da `src/TestFiles/Input/` (in sola lettura);
nessuno script di questa cartella scrive in `src/TestFiles/Output/`.

| File | Contenuto |
|---|---|
| `conftest.py` | Aggiunge `src/` al path, così i moduli si importano come nella pipeline (`import sbwt.sbwt`) |
| `bench_sbwt.py` | Fase 1: velocità della sBWT con DC3 (Python) e divsufsort (C) |
| `kdf_support.py` | Fase 5: `LightScryptMixin`, scrypt leggero per i test che non riguardano la KDF, con ripristino garantito dei parametri reali |
| `test_secure_keys.py` | Fase 5, step 1: password NFC, scrypt, HKDF (vettori RFC), chiavi di blocco, permutazioni, tag (37 test) |
| `test_sbwt_bytes.py` | sBWT su byte e indice primario; dalla fase 5 anche il percorso con ordine esplicito (11 test) |
| `test_bmtf_blocks.py` | Fase 5, step 2: bMTF a blocchi con una permutazione indipendente per blocco (7 test) |
| `test_fast_mtf.py`, `test_zero_rle.py`, `test_symbol_huffman.py` | MTF veloce, Zero-RLE, Huffman canonico (16, 7 e 18 test) |
| `test_container_format.py` | Contenitore v3: header, tag obbligatorio, rifiuto di v1/v2, `read_prelude` (26 test) |
| `test_pipeline.py` | Pipeline in memoria: round-trip, password errata, limiti, compiti dei worker (27 test) |
| `test_decoder_hardening.py` | Decoder su file ostili firmati (`forge`, `re_sign`) e non firmati (25 test) |
| `test_file_wrappers.py` | Involucri su file: stadi, errori, nessun file a metà, limite di output (9 test) |
| `test_hardening.py` | Fase 5, step 4: suite estesa di hardening (manomissioni, verify-first, downgrade, nonce, segreti, risorse; 26 test) |

## Suite di unità

Dalla radice del progetto (pytest non è installato, si usa `unittest`):

- tutta la suite: `.venv/bin/python -m unittest discover -s tests` (209 test al 02/12/2026, pochi secondi)
- un solo file: `.venv/bin/python -m unittest -v tests/test_hardening.py`
- una sola classe: `.venv/bin/python -m unittest -v tests.test_hardening.TestTampering`

La maggior parte dei test usa lo scrypt leggero di `kdf_support.py`. `TestProductionParameters` in
`test_hardening.py` e alcuni test di `test_secure_keys.py` e `test_pipeline.py` usano i parametri reali
(`N=2**15, r=8, p=3`, circa 0,17 s per chiamata).

I benchmark della pipeline completa sono in `benchmarks/run_baseline.py` (vedi `docs/filippo/fase5-step5-benchmark.md`).

## `bench_sbwt.py` — velocità della sBWT

Misura **solo la sBWT** su un file intero, senza multiprocessing, bMTF, RLE e codifica, e la divide in tre parti:

- `rename_s`: rinomina segreta dei caratteri nei loro ranghi (`suffix.secretRanks`);
- `sa_s`: costruzione del suffix array, l'unica parte che cambia tra gli algoritmi;
- `bwt_join_s`: costruzione della stringa BWT a partire dal suffix array.

Algoritmi confrontati (`--algos`):

| Nome | Cosa è |
|---|---|
| `dc3` | DC3 in Python puro, introdotto da Sasso Giella |
| `divsufsort` | `pydivsufsort` (libreria C) sui ranghi segreti, il default attuale |
| `doubling` | prefix doubling O(n log² n) del primo progetto; facoltativo, molto lento |

Ogni misura gira in un processo separato, così `maxrss_kb` è la memoria del singolo algoritmo.
Per ogni file lo script confronta lo SHA-256 della BWT di tutti gli algoritmi: se non coincide, lo segnala ed esce con errore.

I file vengono letti in `latin-1`, cioè un carattere per ogni byte, quindi la sBWT si misura anche sui file binari
(la pipeline completa oggi su quei file fallisce perché li legge in UTF-8; lo risolve la fase 3).

### Esecuzione

Dalla radice del progetto:

- completo: `.venv/bin/python tests/bench_sbwt.py`
- prova veloce: `.venv/bin/python tests/bench_sbwt.py --corpora canterbury --reps 1 --warmup 0`
- anche il prefix doubling: `--algos dc3,divsufsort,doubling`
- tutte le opzioni: `.venv/bin/python tests/bench_sbwt.py --help`

Valori predefiniti: stessi corpus della fase 0, 1 esecuzione di riscaldamento scartata + 3 misurate, mediana.
DC3 viene saltato sui file oltre 5 MB (`--dc3-max-mb`), perché richiede minuti e diversi GB di memoria;
il prefix doubling oltre 200 KB (`--doubling-max-kb`).

### Risultati

In `benchmarks/results/fase1_sbwt_<data>/`, accanto a quelli della fase 0:

| File | Contenuto |
|---|---|
| `environment.json` | Commit git, versioni di Python e librerie, CPU, chiave, parametri |
| `results.csv` | Una riga per esecuzione (riscaldamento compreso) |
| `summary.csv` | Mediana per file e algoritmo, MB/s, memoria, `speedup_vs_dc3`, `sa_speedup_vs_dc3`, `bwt_identical` |
