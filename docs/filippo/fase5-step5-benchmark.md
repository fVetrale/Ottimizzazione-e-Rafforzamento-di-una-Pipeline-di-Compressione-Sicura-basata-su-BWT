# Fase 5, step 5: misure, overhead e chiusura

Data: 02/12/2026. Commit di partenza: `3293c0d` (branch `mattia-sicurezza`, nessuna modifica locale).
Macchina: AMD Ryzen AI 5 PRO 340 (12 core logici), 27,1 GB di RAM, Linux 6.17.0-1032-oem, Python 3.13.13,
NumPy 2.3.5. È la stessa macchina del riferimento (`fase_4_3_mtf_inversa`, step 0).

## In breve

Sui 25 file di Canterbury e Calgary tutte le 75 esecuzioni sono `ok`, e anche gli 11 file di large e silesia
tornano identici. Il costo della fase 5 è quasi tutto scrypt: circa 0,17 s per file e per direzione, 4,3 s in
compressione e 4,3 s in decompressione sui 25 file. Senza la KDF la pipeline è più veloce di prima (compressione
interna 3,95 → 1,77 s), perché i nuovi percorsi sBWT e bMTF con permutazione esplicita sostituiscono `customSort`
e la catena MD5. Il MAC costa meno di 1 ms per file. La fase 5 aggiunge 32 byte per file.

## Problema

Lo step 3 aggiunge KDF, MAC e permutazioni per blocco. Bisognava misurarne il costo sulla stessa macchina del
riferimento, distinguendo il costo voluto di scrypt da eventuali regressioni, e chiudere la documentazione.

## Cosa è cambiato

Nessun file di codice. Sono stati aggiunti o aggiornati solo documenti e risultati:

- `benchmarks/results/fase_5_hardening/` (nuova): Canterbury + Calgary, 3 ripetizioni + 1 di riscaldamento.
- `benchmarks/results/fase_5_hardening_large_silesia/` (nuova): large + silesia, 1 ripetizione, nessun riscaldamento.
- questo report e `docs/filippo/REPORT_FASE5.md`;
- `PIANO_IMPLEMENTATIVO.md`: le tre decisioni della fase 5 diventano "decisa";
- `tests/README.md`: file di test della fase 5 e comandi;
- `docs/filippo/PROMPT_FASE5.md`: step 4 e 5 segnati come completati, base dei test 209.

## Cosa non è cambiato e perché

`src/`, `tests/*.py` e gli script di `benchmarks/` sono invariati: lo step 5 misura e non modifica. I risultati già
presenti in `benchmarks/results/` non sono stati toccati.

## Sicurezza

Nessuna nuova proprietà. Le misure confermano che i parametri di scrypt sono quelli reali (`N=2^15, r=8, p=3`):
una derivazione costa circa 0,17 s su questa macchina, cioè circa 6 tentativi di password al secondo per core con
questa implementazione.

## Verifica

| Comando | Esito |
|---|---|
| `.venv/bin/python -m unittest discover -s tests` (prima delle misure) | 209 test su 209 superati |
| `.venv/bin/python benchmarks/run_baseline.py --corpora canterbury,calgary --reps 3 --warmup 1 --label fase_5_hardening --out benchmarks/results/fase_5_hardening` | 100 esecuzioni sbwt-huffman (75 misurate + 25 di riscaldamento) e 100 bzip2 -9, tutte `ok` |
| `.venv/bin/python benchmarks/run_baseline.py --corpora large,silesia --reps 1 --warmup 0 --label fase_5_hardening_large_silesia --out benchmarks/results/fase_5_hardening_large_silesia` | 11 file su 11 `ok` per entrambi i codificatori |
| `.venv/bin/python -m unittest discover -s tests` (dopo i documenti) | 209 test su 209 superati |
| `.venv/bin/python benchmarks/run_baseline.py --corpora canterbury,calgary,large,silesia --reps 3 --warmup 1 --label fase_5_finale --out benchmarks/results/fase_5_finale` | 36 file su 36 `ok` (108 esecuzioni misurate); confronto con la fase 0 in `docs/filippo/REPORT_FINALE.md` |

`ok` significa che il file decompresso coincide byte per byte con l'originale. `environment.json` registra
`git_modifiche_locali: nessuna`, a differenza del riferimento (`1e8e1c8-dirty`, vedi step 0).

## Risultati

Metodo: mediana per file delle 3 ripetizioni misurate, poi somma sui file. "17 testo" sono i file `ok` per
sbwt-huffman in `fase_1_test_prestazioni_suffixarray`, come nello step 0. "Interno" è il tempo misurato dentro il
processo; "wall" comprende avvio dell'interprete e import. Le righe "senza KDF" sono una stima: totale meno la somma
delle mediane dello stadio KDF (o I-KDF).

### Tempi, 25 file

| | Prima (fase 4.3) | Dopo (fase 5) | Differenza |
|---|---:|---:|---:|
| Compressione, interno, totale | 3,947 s | 6,045 s | +2,098 s |
| Compressione, interno, senza KDF | 3,947 s | 1,765 s | −2,182 s |
| Compressione, KDF da sola | — | 4,280 s | |
| Decompressione, interno, totale | 2,323 s | 5,883 s | +3,560 s |
| Decompressione, interno, senza KDF | 2,323 s | 1,577 s | −0,746 s |
| Decompressione, I-KDF da sola | — | 4,306 s | |
| Compressione, wall | 6,135 s | 8,174 s | +2,039 s |
| Decompressione, wall | 4,564 s | 7,875 s | +3,311 s |

### Tempi, 17 file di testo

| | Prima (fase 4.3) | Dopo (fase 5) | Differenza |
|---|---:|---:|---:|
| Compressione, interno, totale | 2,429 s | 3,996 s | +1,567 s |
| Compressione, interno, senza KDF | 2,429 s | 1,091 s | −1,338 s |
| Compressione, KDF da sola | — | 2,905 s | |
| Decompressione, interno, totale | 1,541 s | 4,013 s | +2,472 s |
| Decompressione, interno, senza KDF | 1,541 s | 1,078 s | −0,463 s |
| Decompressione, I-KDF da sola | — | 2,935 s | |
| Compressione, wall | 3,886 s | 5,433 s | +1,547 s |
| Decompressione, wall | 3,086 s | 5,382 s | +2,296 s |

### Stadi (somma delle mediane)

| Stadio | 25 file, prima | 25 file, dopo | 17 testo, prima | 17 testo, dopo | Codice cambiato nella fase 5 |
|---|---:|---:|---:|---:|---|
| KDF | — | 4,280 s | — | 2,905 s | nuovo |
| sBWT | 2,366 s | 0,479 s | 1,456 s | 0,306 s | sì (`bwt_bytes_with_order`) |
| bMTF | 0,916 s | 0,628 s | 0,501 s | 0,323 s | sì (`encode_blocks`) |
| RLE | 0,172 s | 0,163 s | 0,115 s | 0,108 s | no |
| PC | 0,466 s | 0,453 s | 0,339 s | 0,322 s | no |
| MAC | — | 0,003 s | — | 0,002 s | nuovo |
| I-KDF | — | 4,306 s | — | 2,935 s | nuovo |
| I-MAC | — | 0,001 s | — | 0,001 s | nuovo |
| I-PC | 0,989 s | 0,674 s | 0,686 s | 0,481 s | no |
| I-RLE | 0,454 s | 0,378 s | 0,329 s | 0,280 s | no |
| I-BMTF | 0,597 s | 0,294 s | 0,361 s | 0,182 s | sì (`decode_blocks`) |
| I-BWT | 0,238 s | 0,204 s | 0,141 s | 0,119 s | sì (`ibwt_bytes_with_order`) |

Costo per chiamata (75 misure per direzione sui 25 file): KDF mediana 0,170 s (minimo 0,159, massimo 0,272),
I-KDF mediana 0,170 s (0,159-0,221). Lo step 0 aveva stimato 0,141 s per chiamata, cioè +3,5 s sui 25 file: il
valore misurato è più alto del 20% circa. MAC e I-MAC restano sotto 0,3 ms per file sui 25 file e sotto 5 ms sul
file più grande misurato (sao, 7,25 MB).

**Attenzione al confronto per stadio.** I-PC e I-RLE hanno lo stesso codice di prima ma risultano più veloci del
32% e del 17%, in proporzione alla dimensione dei file. bzip2 -9, misurato nello stesso benchmark, resta entro il
2% (compressione 0,495 → 0,506 s, decompressione 0,419 → 0,413 s). La causa non è stata individuata. Quindi solo
le differenze grandi (sBWT −80%, I-BMTF −51%) si possono attribuire con fiducia al codice nuovo. Per bMTF (−31%)
e I-BWT (−14%) il codice conta, ma la quota non si separa dal resto.

### Memoria (`maxrss`, massimo tra le esecuzioni misurate)

| | 25 file, prima | 25 file, dopo | 17 testo, prima | 17 testo, dopo |
|---|---:|---:|---:|---:|
| Compressione | 163.000 KB | 68.172 KB | 141.032 KB | 68.004 KB |
| Decompressione | 62.628 KB | 67.564 KB | 58.432 KB | 67.564 KB |

La compressione usa meno memoria, verosimilmente perché `bwt_bytes_with_order` lavora su array NumPy, mentre
`bwt_bytes` costruiva liste Python dell'input raddoppiato (non misurato per stadio).
La decompressione usa circa 5-9 MB in più: la causa non è stata misurata separatamente. Il candidato è scrypt,
che con questi parametri usa 32 MiB (128 · r · N byte).

### Byte e rapporto

| | 25 file, prima | 25 file, dopo | 17 testo, prima | 17 testo, dopo |
|---|---:|---:|---:|---:|
| Byte originali | 5.952.406 | 5.952.406 | 3.462.669 | 3.462.669 |
| sbwt-huffman, compressi | 1.580.116 | 1.582.664 | 1.062.942 | 1.063.873 |
| sbwt-huffman, rapporto | 3,767 | 3,761 | 3,258 | 3,255 |
| bzip2 -9, compressi | 1.371.057 | 1.371.057 | 976.577 | 976.577 |
| bzip2 -9, rapporto | 4,341 | 4,341 | 3,546 | 3,546 |

La differenza misurata (+2.548 byte sui 25 file) è più grande dei 32 × 25 = 800 byte del tag. Il resto è rumore:
le permutazioni sono diverse a ogni compressione (nonce casuale, e da questa fase anche permutazioni nuove per
blocco), quindi cambiano leggermente i ranghi della bMTF. Per questo l'overhead è calcolato analiticamente.

### Overhead del contenitore (calcolato dai campi)

- Fisso: header 54 + nonce 16 + tag 32 = 102 byte; padding 0.
- Variabile: 4 byte per blocco BWT + tabella di Huffman.
- Introdotto dalla fase 5: solo il tag, 32 byte.

Numero di blocchi e dimensione della tabella sono stati letti con `container_format.parse` da una compressione
supplementare di ciascun file. La percentuale è calcolata sulla mediana del compresso nel benchmark.

| File | Compresso (mediana) | Blocchi BWT | Tabella Huffman | Overhead totale | % del compresso | Solo tag fase 5 |
|---|---:|---:|---:|---:|---:|---:|
| grammar.lsp | 1.688 B | 1 | 359 B | 465 B | 27,55% | 1,896% |
| alice29.txt | 47.186 B | 1 | 743 B | 849 B | 1,799% | 0,068% |
| book1 | 252.584 B | 1 | 773 B | 879 B | 0,348% | 0,013% |
| kennedy.xls | 222.872 B | 2 | 773 B | 883 B | 0,396% | 0,014% |

Sui 25 file il tag aggiunge 800 byte (0,051% del compresso), sui 17 file di testo 544 byte (0,051%).

### Large e silesia (round-trip, 1 ripetizione)

| | sbwt-huffman | bzip2 -9 |
|---|---:|---:|
| File | 11 (3 large + 8 silesia), tutti `ok` | 11, tutti `ok` |
| Byte originali | 75.259.034 | 75.259.034 |
| Byte compressi | 26.820.332 | 24.171.392 |
| Rapporto | 2,806 | 3,114 |
| Compressione, wall | 28,30 s | 3,50 s |
| Decompressione, wall | 26,79 s | 1,91 s |
| `maxrss` massimo | 336.720 KB (dickens) | 27.088 KB |

Tutti questi file superano i 2,4 MB e sono stati compressi a blocchi (`bwt_mode = block`). La KDF costa
0,16-0,24 s per file anche qui, quindi pesa poco sui file grandi. Per questi corpus non esiste un riferimento
della fase 4, quindi non c'è un confronto prima/dopo.

## Scelte e alternative scartate

- **Report in `docs/filippo/`.** Il prompt dello step 5 indicava `docs/mattia/`, ma la regola generale (intestazione
  e sezione C di `PROMPT_FASE5.md`) è "nella cartella di chi esegue lo step", e lo step è stato eseguito da Filippo.
- **Overhead analitico e non per differenza**, come richiesto dal prompt: la differenza tra due compressi include
  il rumore delle permutazioni.
- **"Senza KDF" come differenza delle somme di mediane:** il benchmark non misura una pipeline senza KDF, e
  introdurne una avrebbe richiesto di modificare il codice.

## Limiti e cosa resta

- Le misure valgono per questa macchina. Il confronto per stadio ha un'incertezza non spiegata del 17-32% sugli
  stadi non modificati (vedi sopra).
- Non verificato: decompressione incrociata tra le tre macchine (Python 3.12, 3.13, 3.14), richiesta dalla
  sezione C prima del merge.
- Non fatta: revisione del diff da parte di un altro membro del gruppo (sezione C).
- Silesia è incompleto: nella cartella ci sono 8 dei 12 file del corpus.
- Restano due mutazioni non rilevate dalla suite (limite RLE allentato a 16 MiB, `pickle.loads` sui metadati),
  documentate nella revisione dello step 4.
