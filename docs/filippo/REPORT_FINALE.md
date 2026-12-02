# Report finale: la pipeline dalla fase 0 alla fase 5

Data: 02/12/2026. Confronto tra la pipeline originale (fase 0, misurata il 16/11/2026, commit `fac319e`) e la
pipeline finale (dopo la fase 5, commit `3293c0d`, nessuna modifica locale al codice).

## 1. Cosa si confronta

| | Inizio | Fine |
|---|---|---|
| Risultati | `benchmarks/results/baseline_20261116_1218` | `benchmarks/results/fase_5_finale` |
| Data | 16/11/2026 | 02/12/2026 |
| Codice | `fac319e` (pipeline originale) | `3293c0d` (fasi 1-5) |
| Corpus | Canterbury, Calgary, large, silesia | gli stessi |
| Protocollo | 3 ripetizioni misurate + 1 di riscaldamento, modalità 0 | lo stesso |
| Macchina | AMD Ryzen AI 5 PRO 340, 27,1 GB, Linux 6.17, Python 3.13.13 | la stessa |

Per ogni file si prende la mediana delle 3 ripetizioni e poi si somma sui file. "Wall" è il tempo dall'esterno,
avvio dell'interprete e import compresi; "interno" è il tempo misurato dentro il processo. Ogni esecuzione `ok`
ha restituito un file identico all'originale.

La pipeline originale funzionava solo su **20 dei 36 file**. Gli altri 16 erano `unsupported`, perché il file veniva
letto come testo UTF-8: binari, pagine con caratteri non UTF-8 e tutto silesia, `dickens` compreso. Il confronto di
tempi e dimensioni si fa quindi su quei 20 file, e in particolare sui 17 file di testo di Canterbury e Calgary
usati come riferimento in tutte le fasi. La copertura è un risultato a parte (sezione 4). Nella fase 0, `book1` e
`book2` giravano solo in modalità a blocchi e sono contati così.

I valori della fase 0 coincidono con quelli già riportati in `REPORT.md` (15,91 s, 3,22 s, 1.743.298 B), quindi il
metodo di calcolo è lo stesso.

## 2. In breve

- **Compressione 3,1 volte più veloce** sui 17 file di testo (wall 15,91 → 5,12 s) e 3,6 volte sui 20 file (31,96 → 8,98 s).
- **File più piccoli del 39%** sui 17 file (1.743.298 → 1.064.133 B) e del 47% sui 20 file. Lo scarto da bzip2 -9
  passa dal +78% al +9% sui 17 file, e dal +97% al +5% sui 20.
- **Decompressione:** senza la KDF è più veloce del 30-32% (wall). Con la KDF, che costa circa 0,17 s per file di
  proposito, è più lenta del 57% sui 17 file piccoli e praticamente pari (+4,5%) sui 20 file.
- **Copertura:** da 20 a 36 file su 36, binari e silesia compresi.
- **Sicurezza:** al posto di Mersenne Twister, MD5 e del valore `r` in chiaro ci sono una KDF lenta, permutazioni
  crittografiche per blocco e un tag HMAC verificato prima di qualunque decodifica (vedi `REPORT_FASE5.md`).

## 3. Tempi, dimensioni e memoria

### 17 file di testo (Canterbury + Calgary, 3.462.669 B)

| Misura | Fase 0 | Fase 5 | Variazione |
|---|---:|---:|---:|
| **Compressione, wall** | 15,912 s | **5,117 s** | **3,11× più veloce (−67,8%)** |
| Compressione, interno | 14,214 s | 3,919 s | 3,63× più veloce |
| Compressione, interno senza KDF (stima) | 14,214 s | 1,097 s | 13,0× più veloce |
| KDF in compressione | — | 2,822 s | |
| **Decompressione, wall** | 3,220 s | **5,059 s** | **+57,1%** |
| Decompressione, wall senza KDF (stima) | 3,220 s | 2,257 s | −29,9% |
| Decompressione, interno | 2,444 s | 3,858 s | +57,9% |
| Decompressione, interno senza KDF (stima) | 2,444 s | 1,056 s | −56,8% |
| KDF in decompressione | — | 2,802 s | |
| **Byte compressi** | 1.743.298 | **1.064.133** | **−39,0%** |
| Rapporto di compressione | 1,986 | **3,254** | |
| Memoria in compressione, somma dei picchi\* | 2.633.988 KB | 1.144.924 KB | −56,5% |
| Memoria in decompressione, somma dei picchi\* | 764.980 KB | 1.143.664 KB | +49,5% |
| Memoria in compressione, picco massimo | 156.184 KB | 67.980 KB | −56,5% |
| Memoria in decompressione, picco massimo | 64.256 KB | 67.460 KB | +5,0% |

### 20 file supportati in fase 0 (i 17 + world192.txt, bible.txt, E.coli; 14.622.151 B)

| Misura | Fase 0 | Fase 5 | Variazione |
|---|---:|---:|---:|
| **Compressione, wall** | 31,964 s | **8,975 s** | **3,56× più veloce (−71,9%)** |
| Compressione, interno | 29,979 s | 7,559 s | 3,97× più veloce |
| Compressione, interno senza KDF (stima) | 29,979 s | 4,248 s | 7,06× più veloce |
| **Decompressione, wall** | 8,923 s | **9,321 s** | **+4,5%** |
| Decompressione, wall senza KDF (stima) | 8,923 s | 6,033 s | −32,4% |
| Decompressione, interno | 8,010 s | 7,859 s | −1,9% |
| Decompressione, interno senza KDF (stima) | 8,010 s | 4,571 s | −42,9% |
| KDF (compressione / decompressione) | — | 3,311 s / 3,288 s | |
| **Byte compressi** | 7.032.653 | **3.732.589** | **−46,9%** |
| Rapporto di compressione | 2,079 | **3,917** | |
| Memoria in compressione, somma dei picchi\* | 6.640.708 KB | 1.692.444 KB | −74,5% |
| Memoria in decompressione, somma dei picchi\* | 4.709.420 KB | 1.775.908 KB | −62,3% |
| Memoria in compressione, picco massimo | 160.196 KB | 130.292 KB | −18,7% |
| Memoria in decompressione, picco massimo | 145.052 KB | 129.760 KB | −10,5% |

\* Somma dei picchi dei singoli file, come in `REPORT.md`: serve a confrontare le colonne, non è un consumo
contemporaneo.

Le righe "senza KDF" sono stime: il totale meno la somma delle mediane dello stadio KDF. La KDF (scrypt) è lenta di
proposito, perché rallenta allo stesso modo chi prova a indovinare la password. Va letta come il prezzo di una
proprietà di sicurezza, non come una regressione. Il suo costo è fisso per file (circa 0,17 s): pesa molto sui file
piccoli e poco su quelli grandi. Per lo stesso motivo la decompressione dei 17 file piccoli risulta più lenta,
mentre su E.coli (4,6 MB) passa da 2,77 a 2,19 s nonostante la KDF.

In decompressione la memoria per processo sale di qualche MB: con questi parametri scrypt usa 32 MiB. Sui file
piccoli il picco è quindi dominato da un costo fisso, e la somma dei picchi sui 17 file aumenta. Sui file grandi
domina il lavoro vero, e il picco si riduce.

### Stadi, 17 file di testo (indicativo)

| Stadio | Fase 0 | Fase 5 |
|---|---:|---:|
| sBWT | 12,985 s | 0,314 s |
| bMTF | 0,334 s | 0,324 s |
| RLE | 0,377 s | 0,106 s |
| PC (codifica) | 0,396 s | 0,320 s |
| KDF + MAC | — | 2,824 s |
| I-KDF + I-MAC | — | 2,803 s |
| I-PC (decodifica) | 1,136 s | 0,479 s |
| I-RLE | 0,253 s | 0,277 s |
| I-BMTF | 0,394 s | 0,177 s |
| I-BWT | 0,657 s | 0,107 s |

Molti stadi hanno lo stesso nome ma un algoritmo diverso: la fase 3 ha sostituito RLE e codifica con Zero-RLE e
Huffman canonico su byte. La tabella mostra dove va il tempo, ma non è un confronto stadio per stadio dello stesso
codice. Il dato netto è la sBWT, 41 volte più veloce.

## 4. Copertura

| | Fase 0 | Fase 5 |
|---|---:|---:|
| File `ok` su 36 | 20 | **36** |
| Canterbury + Calgary | 17 su 25 | 25 su 25 |
| large | 3 su 3 | 3 su 3 |
| silesia (8 file presenti) | 0 su 8 | 8 su 8 |
| Byte trattati | 14.622.151 | 81.211.440 |

Sui 36 file la pipeline finale comprime 81.211.440 B in 28.404.307 B (rapporto 2,859, contro 3,180 di bzip2 -9), in
34,80 s di compressione e 34,26 s di decompressione (wall).

| File nuovo (silesia) | Dimensione | Compresso | bzip2 -9 | Compressione | Decompressione |
|---|---:|---:|---:|---:|---:|
| xml.tar | 5.345.280 | 501.652 | 441.186 | 1,32 s | 1,17 s |
| ooffice | 6.152.192 | 3.091.866 | 2.862.526 | 2,45 s | 2,59 s |
| reymont.pdf | 6.627.202 | 1.384.111 | 1.246.230 | 1,91 s | 2,06 s |
| sao | 7.251.944 | 5.333.469 | 4.940.524 | 4,05 s | 3,03 s |
| x-ray | 8.474.240 | 4.756.543 | 4.051.112 | 3,99 s | 3,34 s |
| mr | 9.970.564 | 2.929.128 | 2.441.280 | 3,01 s | 3,09 s |
| osdb | 10.085.684 | 3.143.245 | 2.802.792 | 3,25 s | 3,33 s |
| dickens | 10.192.446 | 3.014.753 | 2.799.520 | 3,29 s | 3,93 s |

## 5. Confronto con bzip2 -9

| | 17 file, fase 0 | 17 file, fase 5 | 20 file, fase 0 | 20 file, fase 5 |
|---|---:|---:|---:|---:|
| Dimensione rispetto a bzip2 | +78,5% | **+9,0%** | +97,4% | **+4,8%** |
| Compressione rispetto a bzip2 (wall) | 43,8× più lenta | 15,8× (7,1× senza KDF) | 34,4× | 10,4× (6,6× senza KDF) |
| Decompressione rispetto a bzip2 (wall) | 10,6× più lenta | 18,8× (8,4× senza KDF) | 15,4× | 17,7× (11,5× senza KDF) |

Sulla dimensione siamo vicini a bzip2: sui 20 file la differenza è sotto il 5%. Sui tempi restiamo da 7 a 19 volte
più lenti: bzip2 è scritto in C, mentre noi siamo in Python con librerie C. Facciamo inoltre lavoro che bzip2 non
fa: ordinamento segreto, derivazione della chiave, autenticazione e controlli contro i file manomessi.

## 6. Da dove vengono i miglioramenti

| Fase | Cosa ha cambiato | Effetto principale sulle misure |
|---|---|---|
| 1 | Suffix array con divsufsort (libreria C) al posto di DC3 in Python | compressione da 15,9 a 3,8 s sui 17 file |
| 2 | Codifica di Huffman nostra, canonica | base per il formato a byte |
| 3 | Pipeline a byte, Zero-RLE, contenitore binario, validazione del decoder | file −39%, tutti i file supportati, nessun `pickle` |
| 4 | Decodifica Huffman, BWT inversa (pointer jumping) e MTF inversa veloci | decompressione riportata sotto il punto di partenza |
| 5 | scrypt, HKDF, permutazioni SHAKE-256 per blocco, HMAC, limiti sulle risorse | +0,17 s per file e direzione e +32 B per file; sBWT e bMTF più veloci grazie al nuovo percorso NumPy |

## 7. Quanto è affidabile il confronto

- **Stato della macchina.** bzip2 -9, il cui codice non è mai cambiato, oggi risulta più veloce del 7-11% rispetto
  al 16/11 (sui 17 file: compressione 0,363 → 0,323 s, decompressione 0,303 → 0,269 s). Una parte dei miglioramenti,
  dell'ordine del 10%, può quindi dipendere dalla macchina. I miglioramenti principali (3-4 volte in compressione,
  −39% e −47% in byte) sono molto più grandi di questo margine. La dimensione compressa non dipende dalla macchina.
- **Variabilità nello stesso giorno.** Sui 25 file di Canterbury e Calgary, il benchmark dello step 5 e questo,
  eseguiti oggi a poche ore di distanza, differiscono del 5-6% sulla pipeline (compressione 8,17 → 7,67 s) e
  dell'11% su bzip2. Differenze sotto il 10-15% non vanno interpretate come effetti del codice.
- **Rumore nelle dimensioni.** Il nonce casuale cambia le permutazioni a ogni compressione, quindi la dimensione
  compressa varia di poco tra le esecuzioni (sui 17 file 1.063.873 B nello step 5 e 1.064.133 B qui).
- **Il codice iniziale non è stato rieseguito oggi.** Avrebbe eliminato l'effetto della macchina, ma l'indicatore
  bzip2 mostra che l'effetto è piccolo rispetto ai risultati.

## 8. Cosa resta

- Decompressione incrociata di un file tra le tre macchine del gruppo (Python 3.12, 3.13 e 3.14), prima del merge.
- Revisione del diff della fase 5 da parte di un altro membro del gruppo.
- Due mutazioni ancora non rilevate dai test (limite della Zero-RLE allentato a 16 MiB, `pickle` sui metadati).
- Silesia è incompleto: mancano 4 dei 12 file del corpus.
- Fase 6 (facoltativa): misurare quanto rendere la bMTF più dipendente dalla chiave costi in rapporto di compressione.
- I limiti di sicurezza dichiarati restano validi (vedi `REPORT_FASE5.md`, sezione 10): Encrypt-then-MAC dà
  integrità e autenticità, ma non rende sBWT + bMTF un cifrario dimostrabilmente sicuro.
