# Fase 5, step 0: riferimento prima dell'hardening

Data: 30/11/2026. Codice di partenza: commit `5b653f7`.
Macchina: AMD Ryzen AI 5 PRO 340 (12 core logici), 27,1 GB di RAM, Linux 6.17.0-1032-oem,
Python 3.13.13, NumPy 2.3.5, OpenSSL 3.5.6.

## In breve

Il riferimento "prima" della fase 5 è `benchmarks/results/fase_4_3_mtf_inversa`
(24/11/2026). **Non è stato eseguito alcun nuovo benchmark**: le misure vengono dalla
macchina usata nelle fasi precedenti e il codice da allora non è cambiato. Sui 25 file
tutte le esecuzioni sono `ok`; sui 17 file di testo la compressione richiede 3,89 s e la
decompressione 3,09 s.

## Perché il riferimento è valido

- **Stesso ambiente.** CPU, RAM, kernel, Python e NumPy in `environment.json` coincidono
  con quelli attuali.
- **Stesso codice.** Tra `2c624b5` (chiusura della fase 4) e `5b653f7` non c'è alcuna
  differenza in `src/`, `tests/`, script di `benchmarks/` e `requirements.txt`.
- **Stessi dati.** I 36 file dei corpus corrispondono al manifest (SHA-256).
- **Stesso protocollo.** 3 ripetizioni misurate più 1 di riscaldamento, Canterbury e
  Calgary: gli stessi parametri da usare nello step 5.

Una riserva: il benchmark è partito alle 12:32 da `1e8e1c8` con modifiche locali a
`fast_mtf.py` e `mtf.py`, committate alle 12:42 in `2c624b5`. I due file sono gli unici
sorgenti di quel commit, ma il contenuto esatto al momento della misura non è stato
registrato.

## Problema

La fase 5 aggiunge lavoro (KDF, MAC, permutazioni). Senza un riferimento sulla stessa
macchina non si distinguerebbe il costo della sicurezza da una regressione o dalla
differenza tra due PC.

## Cosa è cambiato

Nulla nel codice. È stato scritto solo questo documento.

## Verifica

| Controllo | Esito |
|---|---|
| `.venv/bin/python -m unittest discover -s tests` | 97 test superati |
| Esecuzioni sbwt-huffman | 75 misurate e 25 di riscaldamento, tutte `ok` |
| Esecuzioni bzip2 -9 | 75 misurate e 25 di riscaldamento, tutte `ok` |
| Corpus contro `dataset_manifest.csv` | 36 su 36 corrispondenti |

## Risultati

Mediana per file delle 3 ripetizioni, poi somma. "17 testo" sono i file `ok` per
sbwt-huffman in `fase_1_test_prestazioni_suffixarray`.

### Totali

| | sBWT, 25 file | sBWT, 17 testo | bzip2 -9, 25 file | bzip2 -9, 17 testo |
|---|---|---|---|---|
| Byte originali | 5.952.406 | 3.462.669 | 5.952.406 | 3.462.669 |
| Byte compressi | 1.580.116 | 1.062.942 | 1.371.057 | 976.577 |
| Rapporto | 3,767 | 3,258 | 4,341 | 3,546 |
| Compressione, wall | 6,135 s | 3,886 s | 0,495 s | 0,351 s |
| Decompressione, wall | 4,564 s | 3,086 s | 0,419 s | 0,289 s |
| Compressione, interno | 3,947 s | 2,429 s | — | — |
| Decompressione, interno | 2,323 s | 1,541 s | — | — |

Memoria (`maxrss`, massimo tra le esecuzioni misurate sui 25 file): 163.000 KB in
compressione, 62.628 KB in decompressione.

### Stadi

| Stadio | 25 file | 17 testo |
|---|---|---|
| sBWT | 2,366 s | 1,456 s |
| bMTF | 0,916 s | 0,501 s |
| RLE | 0,172 s | 0,115 s |
| PC | 0,466 s | 0,339 s |
| I-PC | 0,989 s | 0,686 s |
| I-RLE | 0,454 s | 0,329 s |
| I-BMTF | 0,597 s | 0,361 s |
| I-BWT | 0,238 s | 0,141 s |
| KDF, MAC, I-KDF, I-MAC | non esistono ancora | non esistono ancora |

### Costo di scrypt

Mediana di 7 chiamate isolate (r=8, dklen=32), misurata durante la preparazione del piano
della fase 5. Non fa parte del benchmark della pipeline.

| N, p | Tempo |
|---|---|
| 2^14, 1 | 0,045 s |
| 2^15, 1 | 0,070 s |
| **2^15, 3 (scelta)** | **0,141 s** |
| 2^17, 1 | 0,204 s |

Stima, da verificare nello step 5: una derivazione per file e per direzione, cioè circa
17 × 0,141 = **+2,4 s** sui 17 file di testo e 25 × 0,141 = **+3,5 s** sui 25, sia in
compressione sia in decompressione.

### Costo atteso del tag

Nel formato v2 il costo fisso è di 70 byte (header 54 + nonce 16). La fase 5 aggiunge 32
byte di tag per file: 800 byte sui 25 file (0,051% del compresso), 544 sui 17 (0,051%).

| File | Compresso oggi (mediana) | +32 byte |
|---|---|---|
| grammar.lsp | 1.663 B | +1,924% |
| alice29.txt | 47.221 B | +0,068% |
| kennedy.xls | 222.267 B | +0,014% |
| book1 | 252.334 B | +0,013% |

Le dimensioni compresse variano leggermente tra le esecuzioni, perché il nonce casuale
cambia le permutazioni: per questo il costo del tag è calcolato e non misurato per
differenza.

## Limiti e cosa resta

- I tempi valgono solo per questa macchina: il benchmark dello step 5 va eseguito qui.
- I corpus large e silesia non fanno parte di questo riferimento: nello step 5 se ne
  verifica solo il round-trip.
- La versione di bzip2 non è registrata in `environment.json` (campo vuoto).
