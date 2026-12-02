# Riepilogo del progetto: modifiche e miglioramenti

Ottimizzazione e rafforzamento di una pipeline di compressione sicura basata su BWT.
Gruppo: Filippo, Mattia, Sebastiano. Periodo: 16/11/2026 - 02/12/2026.

Questo documento riassume cosa è stato cambiato e cosa si è ottenuto, come base per la tesina e la presentazione.
I dettagli di ogni fase sono nei report in `docs/` (elenco in fondo).

## 1. Il punto di partenza

La pipeline originale comprime un file in quattro passi: **sBWT** (una BWT in cui l'ordine dei caratteri è segreto e
dipende dalla chiave), **bMTF** (Move-to-Front a blocchi con alfabeto segreto), **RLE** e **codifica entropica**
(Huffman). Funzionava, ma aveva quattro gruppi di problemi:

- **Lentezza.** Il suffix array della sBWT era calcolato con DC3 in Python puro: da solo occupava quasi tutto il
  tempo di compressione.
- **Compressione scarsa.** La RLE trasformava i numeri in testo, e i file restavano il 78% più grandi di quelli di bzip2.
- **Fragilità.** Il file veniva letto come testo UTF-8, quindi falliva su ogni file binario. Inoltre si scrivevano
  nove file intermedi con i dati in chiaro, e c'era una sentinella `\003` che limitava i dati accettati.
- **Sicurezza solo apparente.** C'erano un generatore non crittografico (Mersenne Twister), nessuna derivazione
  della chiave, alfabeti concatenati con MD5, nessun controllo di integrità e `pickle`, che esegue codice quando si
  apre un file manipolato.

## 2. Risultati in sintesi

Stessa macchina, stessi corpus (Canterbury, Calgary, large, silesia), stesso protocollo: 3 ripetizioni dopo 1 di
riscaldamento, mediana per file e poi somma. Dati sui 17 file di testo che la pipeline originale gestiva.

| Misura | Inizio (16/11) | Fine (02/12) | Variazione |
|---|---:|---:|---|
| Compressione | 15,91 s | 5,12 s | **3,1× più veloce** |
| Decompressione | 3,22 s | 5,06 s | +57%, ma **−30% senza la KDF** (lenta di proposito) |
| Dimensione compressa | 1.743.298 B | 1.064.133 B | **−39%** |
| Rapporto di compressione | 1,99 | 3,25 | |
| Scarto da bzip2 -9 | +78% | **+9%** | |
| File supportati | 20 su 36 | **36 su 36** | binari e silesia compresi |
| Test automatici | nessuno (solo script di prova manuali) | **209** | |

Sui 20 file supportati anche all'inizio (testo + large) la compressione è 3,6 volte più veloce, i file sono del 47%
più piccoli (meno del 5% sopra bzip2) e la decompressione è praticamente pari (+4,5%), nonostante la KDF.

## 3. Le modifiche, fase per fase

| Fase | Problema | Cosa è stato fatto | Risultato |
|---|---|---|---|
| **1** Suffix array | DC3 in Python puro, lentissimo | Libreria C **divsufsort**. Siccome conosce solo l'ordine naturale, ogni carattere viene prima sostituito dal suo rango nell'ordine segreto: la libreria ordina i ranghi e così rispetta la chiave senza saperlo | sBWT da 24 a 79 volte più veloce, output identico; compressione da 15,9 a 3,8 s |
| **2** MTF, RLE, Huffman | RLE testuale che spreca spazio, MTF su liste Python | MTF compilata con **Numba**, **Zero-RLE** in stile bzip2, **Huffman canonico** sui simboli interi | i mattoni del guadagno in dimensione (sezione 4) |
| **3** Pipeline a byte | Lettura come testo, sentinella, 9 file intermedi, `pickle` | Tutto su byte e in memoria; indice primario al posto della sentinella; **contenitore binario** validato campo per campo; blocchi BWT fissi da 900 KB; decoder che rifiuta i file malformati. Corretto anche un bug quadratico in Huffman (book1: 13,4 → 0,08 s) | file −39%, tutti i file supportati, un solo file in uscita |
| **4** Decompressione | Decodifica Huffman, BWT inversa e MTF inversa in Python | Decodifica Huffman veloce, BWT inversa con **pointer jumping** in NumPy, MTF inversa compilata | decompressione da 3,87 a 3,09 s, sotto il punto di partenza |
| **5** Hardening | Crittografia solo apparente, nessuna integrità | **scrypt** + **HKDF**, permutazioni **SHAKE-256** diverse per ogni blocco, formato v3 con tag **HMAC-SHA256** verificato prima di tutto, limiti sulle risorse | file autenticati; costo 0,17 s e 32 byte per file; sBWT e bMTF ancora più veloci con il nuovo percorso NumPy |

## 4. Perché i file sono diventati più piccoli

Non si perdono dati: ogni file decompresso è stato confrontato byte per byte con l'originale. I byte risparmiati
sono ridondanza che la pipeline originale non riusciva a togliere.

Dopo BWT e MTF si ottiene una sequenza di numeri da 0 a 255 con moltissimi zeri. La pipeline originale la
trasformava in **testo**: i ranghi `0 0 0 0 5 0 12 1` diventavano la stringa `4-0,5,0,12,1`, e Huffman comprimeva
quella stringa carattere per carattere, con un alfabeto di circa 12 simboli (cifre, virgola, trattino). Tre sprechi:

- **i separatori costano:** ogni numero porta con sé una virgola da codificare;
- **i numeri costano a pezzi:** un rango come 12 sono due caratteri, codificati ciascuno da solo;
- **si perde la struttura:** Huffman vede le frequenze delle cifre, non dei ranghi, quindi non sa che lo 0 è
  frequentissimo e il 200 rarissimo.

La pipeline attuale fa come bzip2. La **Zero-RLE** codifica solo le sequenze di zeri, con due simboli speciali che
ne scrivono la lunghezza in binario. Poi l'**Huffman canonico** lavora direttamente sui circa 258 simboli interi:
lo 0 e i ranghi piccoli costano pochissimi bit, e non servono separatori.

Esempio su `alice29.txt`: i dati codificati passano da 75.794 a 46.428 B. I metadati invece crescono un poco, da
376 a circa 850 B, per header, tabella e tag: tutto il guadagno è nei dati.

## 5. Sicurezza: prima e dopo

| Debolezza iniziale | Contromisura | Come è verificata |
|---|---|---|
| Mersenne Twister inizializzato con la chiave | SHAKE-256 + Fisher-Yates senza bias | vettori di test, uniformità statistica |
| Password usata direttamente | scrypt (lento di proposito) con il nonce come salt, poi HKDF | vettori RFC, test con i parametri reali |
| Stessa permutazione su tutti i blocchi | una permutazione per blocco e per trasformata | permutazioni tutte distinte, anche su oltre 256 blocchi |
| bMTF con IV fisso e catena MD5 | alfabeti indipendenti per blocco | nessuna chiamata al vecchio codice |
| Nessuna integrità | tag HMAC-SHA256 su tutto il file, verificato **prima** di decodificare | modifica di ogni singolo byte, 300 corruzioni multiple, scambi tra file |
| `pickle` nel formato | contenitore binario con campi validati | un pickle ostile non viene mai eseguito |
| Nessun limite sulle risorse | blocchi ≤ 16 MiB, output ≤ 1 GiB, controlli prima della decodifica | file ostili firmati, rifiutati in anticipo |

Password sbagliata e file manomesso danno lo stesso errore, così chi attacca non può distinguere i due casi.

## 6. Come è stato verificato

- **Test automatici:** da nessuno a 209, tutti superati su Linux con Python 3.13. Una versione precedente della suite
  (202 test) è stata eseguita anche su macOS con Python 3.14.
- **Prova per mutazioni:** si introducono errori di proposito nel codice e si controlla che i test li rilevino.
  Nella fase 5: 37 su 39 (step 1), 29 su 29 (step 2), 34 su 34 (step 3), 16 su 16 (step 4).
- **Benchmark ripetibili** con `benchmarks/run_baseline.py`, sempre sulla stessa macchina e con lo stesso
  protocollo. Ogni esecuzione verifica che il file decompresso coincida con l'originale.
- **Margine di errore dichiarato:** bzip2, che non è mai cambiato, oggi è il 7-11% più veloce che il 16/11. Le
  differenze di tempo sotto il 10-15% non vanno attribuite al codice.

## 7. Limiti dichiarati

- Encrypt-then-MAC garantisce integrità e autenticità, ma **non rende sBWT + bMTF un cifrario dimostrabilmente
  sicuro**: la riservatezza non è dimostrata.
- Restano in chiaro le dimensioni, gli indici primari e la tabella di Huffman. La lunghezza del file compresso
  rivela qualcosa sul contenuto.
- La bMTF con blocchi grandi resta debole (oggetto della fase 6, facoltativa).
- Una password debole resta debole: scrypt rallenta i tentativi, non li impedisce.
- La versione MPI non è stata convertita.
- Siamo ancora da 7 a 19 volte più lenti di bzip2: Python con librerie C contro C puro, più il lavoro di sicurezza
  che bzip2 non fa.

## 8. Messaggi chiave per la presentazione

1. **La sicurezza non è stata sacrificata per la velocità:** divsufsort rispetta l'ordine segreto grazie alla
   rinomina dei caratteri.
2. **Il formato conta quanto l'algoritmo:** passare dai numeri scritti come testo ai simboli interi vale il 39%.
3. **Robustezza:** tutti i file supportati, nessun file intermedio, nessun `pickle`, decoder che rifiuta i file
   manomessi.
4. **Sicurezza vera dove prima era apparente:** primitive standard, autenticazione verificata per prima.
   Costa 0,17 s e 32 byte per file.
5. **Ogni affermazione è misurata:** 209 test, prove per mutazioni, benchmark sulla stessa macchina, limiti
   dichiarati.

## Dove trovare i dettagli

| Argomento | Documento |
|---|---|
| Piano di lavoro e decisioni | `PIANO_IMPLEMENTATIVO.md` |
| Fasi 1-4, racconto completo | `docs/filippo/REPORT.md` |
| Fase 5, sicurezza | `docs/filippo/REPORT_FASE5.md` |
| Confronto finale inizio-fine | `docs/filippo/REPORT_FINALE.md` |
| Misure della fase 5 | `docs/filippo/fase5-step5-benchmark.md` |
| Risultati grezzi | `benchmarks/results/` (`baseline_20261116_1218` e `fase_5_finale`) |
| Test | `tests/README.md` |
