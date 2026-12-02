# Fase 5 (hardening): prompt per l'implementazione

Branch: `mattia-sicurezza`, dal commit `5b653f7`. Step 1 (Mattia) e step 2 (Sebastiano) completati e revisionati; step 3 (Filippo) completato; step 4 (Sebastiano) completato e revisionato; step 5 (Filippo) completato il 02/12/2026.
Ogni report va nella cartella di chi esegue lo step (step 4: `docs/sebastiano/`; step 5: `docs/filippo/`).

## Come usare questo file

1. All'inizio di **ogni** sessione con l'agente, incolla la sezione **A (Contesto comune)**.
2. Subito dopo incolla **un solo** prompt della sezione **B**, nell'ordine da 4 a 5.
   Gli step 0 (Filippo), 1 (Mattia), 2 (Sebastiano), 3 (Filippo), 4 (Sebastiano) e 5 (Filippo) sono già completati: resta il controllo finale della sezione C.
3. Passa al prompt successivo solo quando il **cancello** dello step è superato e hai fatto il commit.

| Step | Cosa produce | Dipende da | La pipeline cambia? |
|---|---|---|---|
| 0 | Misure di riferimento (**già fatto** da Filippo) | nessuno | no |
| 1 | `secure_keys.py`: chiavi, permutazioni, tag (**già fatto** da Mattia) | 0 | no |
| 2 | sBWT e bMTF che accettano permutazioni pronte (**già fatto** da Sebastiano) | 1 | no |
| 3 | Formato v3, chiavi per blocco, Encrypt-then-MAC, limiti (**già fatto** da Filippo) | 2 | **sì** |
| 4 | Suite di hardening e prova per mutazioni (**già fatto** da Sebastiano) | 3 | no |
| 5 | Benchmark (sulla macchina di Filippo), overhead, report finale (**già fatto** da Filippo) | 4 | no |

---

# A. Contesto comune (da incollare in ogni sessione)

````markdown
Lavori su una pipeline di compressione sicura in Python:
sBWT -> bMTF -> Zero-RLE -> Huffman canonico -> contenitore binario.
Stiamo realizzando la Fase 5 (hardening), divisa negli step 0-5. Lo step 0 è già completato: il riferimento è
docs/filippo/fase5-step0-riferimento.md. Esegui SOLO lo step
che ti do dopo questo contesto, e non anticipare quelli successivi.

## Prima di scrivere codice
1. Leggi la Fase 5 in PIANO_IMPLEMENTATIVO.md e tutti i file citati nello step.
2. Verifica che gli step precedenti ci siano davvero (codice, test e report).
3. Esegui la suite: .venv/bin/python -m unittest discover -s tests
   Al commit 5b653f7 i test erano 97; dopo lo step 3 erano 183; dopo lo step 4 (con la revisione) sono 209, tutti superati.
4. Se il codice contraddice queste istruzioni, fermati e segnalalo: non improvvisare.
Se sei su Windows, esegui i comandi dentro WSL. pytest non è installato: usa unittest.

## Decisioni già prese (non cambiarle)
| Tema | Scelta |
|---|---|
| Dipendenze | solo libreria standard per la crittografia: hashlib, hmac, secrets |
| Password | str non vuota, normalizzata NFC, poi UTF-8 |
| Nonce | 16 byte da secrets.token_bytes, usato anche come salt |
| KDF | scrypt N=2**15, r=8, p=3, dklen=32, maxmem=64 MiB |
| Parametri KDF | costanti nel codice, legate alla versione: MAI letti dal file |
| HKDF | HKDF-SHA256 (RFC 5869, Extract + Expand), salt=nonce, 32 byte |
| Etichette HKDF | b"sbwt-v3-enc" e b"sbwt-v3-mac" |
| Chiave di blocco | HMAC-SHA256(K_enc, dominio + nonce + indice su 8 byte big endian) |
| Domini | b"sbwt" e b"bmtf" |
| Permutazione | SHAKE-256(chiave di blocco) + Fisher-Yates + rejection sampling |
| Tag | HMAC-SHA256(K_mac, tutto il file tranne gli ultimi 32 byte) |
| Formato | VERSION = 3, header sempre di 54 byte, tag obbligatorio di 32 byte |
| Blocco BWT massimo | 16 MiB |
| Output massimo nei wrapper | 1 GiB, modificabile dal chiamante |

## Gerarchia delle chiavi
password + nonce --scrypt--> master (32 byte)
master --HKDF "sbwt-v3-enc"--> K_enc
master --HKDF "sbwt-v3-mac"--> K_mac
K_enc + dominio + nonce + indice --HMAC--> chiave di blocco
chiave di blocco --SHAKE-256 + Fisher-Yates--> permutazione di 256 byte

## Regole
- NON modificare: src/sbwt/customSort.py, src/sbwt/suffix.py, src/compression_mpi.py,
  src/decompression_mpi.py, src/phase2_driver.py, src/tester_mpi.py,
  tests/bench_sbwt.py, i risultati già presenti in benchmarks/results/.
  Servono a riprodurre e confrontare le fasi precedenti; MPI è escluso di proposito.
- Nessun ripiego silenzioso: le nuove funzioni non accettano una password dove si
  aspettano una chiave o una permutazione. Non derivare mai chiavi con SHA256(password).
- Niente random, MD5 o IV fisso nel nuovo percorso (random va bene solo nei test).
- Confronto dei tag solo con hmac.compare_digest.
- Password, chiavi e permutazioni non vanno mai in log, eccezioni, repr o file.
- Non eseguire benchmarks/run_baseline.py: i benchmark ufficiali girano solo sulla macchina
  di Filippo, la stessa delle fasi precedenti. Le misure locali sono solo indicative.
- Nessun modulo C nostro, nessuna nuova dipendenza.
- Non indebolire, cancellare o saltare un test per farlo passare. Se il comportamento
  cambia per progetto, aggiorna il test e motivalo nel report.
- Modifica solo i file dello step. Niente refactoring estranei.
- Non fare commit né push: alla fine proponi il messaggio di commit.

## Come strutturare i test
- unittest, un file per argomento in tests/, import di src/ come nei test esistenti.
- Nomi che descrivono il comportamento: test_tampered_nonce_is_rejected.
- Un comportamento per test; subTest per le tabelle di casi.
- Random con seed fisso; test indipendenti tra loro e dall'ordine.
- Risultati attesi espliciti o da un oracolo indipendente. Vietato calcolare l'atteso
  con la stessa funzione sotto test.
- Per ogni funzione copri: caso normale, casi limite, input non validi, proprietà di
  sicurezza.
- Verifica il tipo PRECISO dell'eccezione, non Exception.
- Niente soglie di tempo strette: la macchina può essere lenta.
- Nei test che non riguardano la KDF usa uno scrypt leggero (vedi step 3), con ripristino
  garantito. Almeno un test deve usare i parametri reali.
- Codice che usa il Pool "spawn": mai da stdin (python -), i worker si bloccano. Nei file
  serve la guardia if __name__ == "__main__".

## Report di fine step
Crea il file indicato nello step, in italiano e con questa struttura:

# Fase 5, step N: <titolo>
Data, commit di partenza, macchina (CPU, RAM, OS/WSL, versione di Python).
## In breve            3-5 righe: cosa cambia e il risultato principale
## Problema            la debolezza, con file e funzione
## Cosa è cambiato     per file: cosa, come e perché (al più brevi frammenti di codice)
## Cosa non è cambiato e perché
## Sicurezza           proprietà ottenuta, attacco impedito, ipotesi necessarie
## Verifica            comandi esatti, numero di test, esito, casi coperti
## Risultati           misure con unità e numero di ripetizioni ("non applicabile" se assenti)
## Scelte e alternative scartate
## Limiti e cosa resta

Regole: solo numeri misurati davvero in questo step; distingui misura e stima; riporta
anche i fallimenti e ciò che non hai verificato. Non scrivere "sicuro", "dimostrato" o
"inattaccabile": descrivi la proprietà verificata.

## Risposta finale
1) file modificati, 2) test eseguiti con esito, 3) scostamenti dalle istruzioni,
4) dubbi aperti, 5) messaggio di commit proposto. Poi fermati.
````

---

# B. Prompt dei singoli step

## Step 0: misure di riferimento (già completato)

Non c'è nulla da eseguire. Il riferimento è `benchmarks/results/fase_4_3_mtf_inversa`,
misurato sulla macchina delle fasi precedenti; il codice da allora non è cambiato. Totali,
stadi e verifiche sono in `docs/filippo/fase5-step0-riferimento.md`.

## Step 1: modulo delle chiavi (già completato)

````markdown
# STEP 1: src/secure_keys.py

## Prerequisito
Leggi docs/filippo/fase5-step0-riferimento.md (step 0, già completato).

## Obiettivo
Tutte le primitive in un modulo isolato, non ancora usato dalla pipeline.
File da creare: src/secure_keys.py, tests/test_secure_keys.py.

## Interfaccia
NONCE_SIZE = 16; KEY_SIZE = 32; TAG_SIZE = 32
SCRYPT_N = 2**15; SCRYPT_R = 8; SCRYPT_P = 3; SCRYPT_MAXMEM = 64 * 1024 * 1024
DOMAIN_SBWT = b"sbwt"; DOMAIN_BMTF = b"bmtf"

- generate_nonce() -> bytes
- normalize_password(password: str) -> bytes
  TypeError se non è str; ValueError se vuota o non codificabile in UTF-8 (surrogati
  isolati), senza riportare la password nel messaggio né nella catena delle eccezioni
  (solleva FUORI dall'except: from None lascia la password in __context__). NFC prima
  della codifica.
- derive_master_key(password, nonce) -> bytes
  Legge le costanti SCRYPT_* del modulo A OGNI CHIAMATA, non come default dei parametri:
  così i test possono sostituirle.
- hkdf_sha256(ikm, salt, info, length) -> bytes
  RFC 5869 completo. Salt vuoto = 32 byte zero; length in 1..255*32, altrimenti ValueError.
- derive_keys(password, nonce) -> DerivedKeys
  Dataclass frozen con enc e mac, entrambi con field(repr=False).
- derive_block_key(k_enc, nonce, domain, index) -> bytes
  index: int non bool in 0..2**64-1; domain solo tra i due previsti.
- block_permutation(block_key) -> bytes    (permutazione di 0..255)
- permutation_for(k_enc, nonce, domain, index) -> bytes    (combina le due precedenti)
- compute_tag(k_mac, data) -> bytes
- verify_tag(k_mac, data, tag) -> bool     (compare_digest)

Valida tipi e lunghezze ovunque: TypeError per il tipo, ValueError per il valore.

## Algoritmo esatto della permutazione (tutti devono ottenere gli stessi byte)
1. flusso = shake_256(block_key).digest(512)
2. a = [0, 1, ..., 255]
3. per i da 255 a 1: m = i + 1; limite = 256 - (256 % m); leggi un byte v;
   se v >= limite scartalo e leggi il successivo; j = v % m; scambia a[i] e a[j].
4. Se il flusso finisce, raddoppia la lunghezza richiesta e continua dalla stessa
   posizione: l'output di SHAKE è un prefisso di quello più lungo.

## Vettori attesi (da scrivere come costanti nei test)
RFC 7914, scrypt: password="password", salt="NaCl", N=1024, r=8, p=16, dklen=64
  fdbabe1c9d3472007856e7190d01e9fe7c6ad7cbc8237830e77376634b373162
  2eaf30d92e22a3886ff109279d9830dac727afb94a83ee6d8360cbdfa2cc0640
RFC 5869, caso 1: ikm=0b*22, salt=00..0c, info=f0..f9, L=42
  3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865
Interni: password="chiave-test", nonce=bytes(range(16)), parametri scrypt reali
  master  7e0fc28e18aef8a2253558fdaa39afbb69da33569e41377f5fdc0007e6e1b9c4
  K_enc   d725c38c8add1c675826b66e0d5192d9d94d798ffa11f1e86c0d70ca675cf146
  K_mac   989075b6155deae957222b2f7cfae0854a34491dfc8ecd63cc10bc89fc694b02
  chiave sbwt 0  6cb63f6e48638c706bcb99c9c0fdf81612923c3006149f585bc8d8bb027b334b
  chiave sbwt 1      17a66f09be30c387b1c63910bd0e14dbb76205d8fb4a62fc44f3401ffcf0c9e5
  chiave sbwt 2**32  b141fc0b31943b8cc6cfbd2282fe79dc70c4d201a61a94b373b0cdc92b59f42e
  chiave bmtf 0  ba9a0ada1cb6d4ae44c05119c755c5c49d20fd176e9def2370fc14809cc9b975
  permutazione sbwt 0: primi 8 = 199 189 203 238 241 38 28 123
    SHA-256 = 8453df2fa7d307460c3f67144d5ff78a7eb2489741645509e1005a3983467d5f
  permutazione bmtf 0: primi 8 = 210 64 208 72 15 116 80 29
    SHA-256 = b85295c13fbcab01cfefe9c89929b22086c240674d105e8487694b95df6a39f9
  tag di b"dati di prova" con K_mac
    ef16da4c2fddb4f5a5d5c82717768e55eb4a9f70c309e1d068ed9bc9dae983e7
I vettori interni vengono da un'implementazione di riferimento separata. Se non
coincidono, NON aggiornarli con i tuoi valori: cerca la differenza o fermati e segnalala.

## Test: classi in tests/test_secure_keys.py
- TestPassword: NFC ("caffè" e "caffè" uguali), vuota, bytes, surrogato isolato,
  password assente dal messaggio d'errore
- TestScrypt: vettore RFC (direttamente su hashlib.scrypt), vettore interno con parametri
  reali, valori delle costanti, nonce diverso -> master diversa
- TestHkdf: vettore RFC, salt vuoto, lunghezze 0 e 255*32+1 rifiutate
- TestKeySeparation: K_enc diversa da K_mac; chiavi di blocco tutte distinte su due domini,
  più nonce e indici 0..99
- TestPermutation: vettori; bigezione su 1000 chiavi; determinismo; rejection (sostituisci
  la sorgente SHAKE con un flusso che inizia con byte da scartare e calcola a mano
  l'esito); estensione oltre 512 byte (con un flusso finto: con SHAKE reale è rara)
- TestUniformity: 20.000 permutazioni con seed fisso, posizione del simbolo 0,
  chi-quadro con 255 gradi di libertà < 350. È un controllo di errori, non una prova
- TestTag: vettore; ogni bit del tag alterato -> False; dati alterati; chiave diversa;
  tag corto o vuoto; memoryview accettata
- TestNonce: 16 byte, 1000 valori distinti, usa secrets.token_bytes (mock)
- TestArguments: tipi, lunghezze, domini e indici non validi; bool rifiutato come indice
- TestNoLeak: repr(DerivedKeys) non contiene le chiavi

## Report
docs/mattia/fase5-step1-chiavi.md. Spiega perché servono KDF lenta, due chiavi separate,
domini e rejection sampling (esempio: 256 % 200 = 56, quindi senza scarto 56 valori
uscirebbero il doppio delle volte).

## Cancello
- [ ] Tutti i vettori coincidono
- [ ] I 97 test esistenti passano senza modifiche
- [ ] git diff mostra solo file nuovi
````

## Step 2: trasformate con permutazioni esplicite (già completato)

````markdown
# STEP 2: sBWT e bMTF ricevono la permutazione

## Prerequisito
Step 1 completato: leggi docs/mattia/fase5-step1-chiavi.md, compresa la revisione finale.

## Obiettivo
Aggiungere percorsi che ricevono una permutazione già pronta, accanto a quelli storici.
La pipeline non cambia ancora e il formato resta v2.
File: src/sbwt/sbwt.py, src/bmtf/bmtf.py, tests/test_sbwt_bytes.py, tests/test_bmtf_blocks.py.

## sBWT (src/sbwt/sbwt.py)
- bwt_bytes_with_order(data: bytes, order: bytes) -> tuple[bytes, int]
- ibwt_bytes_with_order(last_column: bytes, order: bytes, primary_index: int) -> bytes
order è una permutazione di 0..255: order[k] è il byte di rango k. Se non lo è: TypeError
(tipo, incluso str) o ValueError (contenuto).
- Andata: mappa i byte ai ranghi, poi divsufsort sulla sequenza raddoppiata, con lo stesso
  filtro sulle posizioni < n di bwt_bytes. NumPy e pydivsufsort si importano DENTRO la
  funzione: in cima al file rallenterebbero ogni processo.
- Inversa: estrai il pointer jumping da ibwt_bytes in un helper privato che riceve la
  tabella dei ranghi e usalo nei due percorsi. Non duplicarlo e non modificarlo: output
  ed errori di ibwt_bytes devono restare identici.
- bwt_bytes e ibwt_bytes mantengono firma e risultati.

## bMTF (src/bmtf/bmtf.py)
- encode_blocks(data: bytes, block_size: int, permutation) -> list[int]
- decode_blocks(ranks, block_size: int, permutation) -> bytes
permutation è una funzione indice -> bytes (256 valori), chiamata una volta per blocco, in
ordine 0, 1, 2, ... Ogni permutazione va validata. Usa mtf.encode e mtf.decode.
Nessun hash concatenato: il blocco j dipende solo da permutation(j) e dai suoi dati.
Input vuoto -> [] e b"" senza chiamare permutation.
secure_encode e secure_decode (MPI, phase2_driver) NON si toccano.

## Test
In tests/test_sbwt_bytes.py aggiungi TestBwtWithOrder. Casi: b"", b"a", banana, aaaa,
abababab, tutti i 256 byte, casuali fino a 4 KB (seed fisso).
- round-trip con ordini casuali
- oracolo ingenuo: ordina i suffissi della sequenza raddoppiata di ranghi, tieni gli inizi
  < n (solo fino a 400 byte, è quadratico). Confronta trasformata e indice primario
- oracolo DC3: mock.patch.object(customSort, "getSecretSort", ...) che restituisce
  {byte: rango}; la sBWT deve coincidere con buildSuffixArrayDC3
- ordini diversi -> trasformate diverse (caso fissato)
- blocchi arbitrari non prodotti dall'andata, uguali a una inversa LF di riferimento
- ordine str, corto, con duplicati; primary_index non valido
Nuovo tests/test_bmtf_blocks.py:
- round-trip con 0, 1, block_size-1, block_size, block_size+1 e molti byte
- oracolo MTF ingenuo scritto nel test
- permutation chiamata esattamente con 0..k-1
- INDIPENDENZA: cambiando i dati del blocco 0, i ranghi del blocco 1 NON cambiano
- cambiando permutation(1), cambia solo il blocco 1
- rango fuori da [0, 255], permutazione non valida, block_size <= 0 rifiutati
- sotto e sopra la soglia di Numba (salva e ripristina lo stato, come test_fast_mtf.py)
COMPATIBILITÀ: prima di modificare, salva fuori dal repo l'output di bwt_bytes e
secure_encode su casi fissi; dopo, devono essere identici.

## Report
docs/sebastiano/fase5-step2-permutazioni.md. Spiega perché il codice storico resta (DC3 e
riproducibilità), con le misure locali e indicative di andata e inversa rispetto a prima su book1
(non con run_baseline.py).

## Cancello
- [ ] Output dei percorsi storici identico
- [ ] Nessun file vietato modificato
- [ ] Suite completa superata
````

## Step 3: formato v3 ed Encrypt-then-MAC (già completato)

````markdown
# STEP 3: integrazione nella pipeline

## Prerequisito
Step 2 completato: leggi docs/sebastiano/fase5-step2-permutazioni.md, compresa la revisione finale.

## Obiettivo
Collegare chiavi, permutazioni e tag. Codice e test esistenti si aggiornano INSIEME:
alla fine dello step la suite deve passare.
File: src/container_format.py, src/pipeline.py, src/sbwt_compress.py, src/decompression.py,
tests/ esistenti coinvolti, nuovo tests/kdf_support.py.

## Contenitore (src/container_format.py)
- VERSION = 3. Header di 54 byte e ordine dei campi invariati.
- class AuthenticationError(ContainerFormatError).
- validate accetta solo tag di 32 byte; anche parse rifiuta ogni altro tag_size.
- serialize_authenticated(container, sign) -> bytes:
  ATTENZIONE: tag_size è DENTRO l'header (byte 52-53) ed è autenticato. Serializza con un
  segnaposto di 32 byte, calcola sign(raw[:-32]), verifica che sia lungo 32, restituisci
  raw[:-32] + tag. Firmare con tag vuoto produrrebbe un header diverso da quello finale.
- read_prelude(blob) -> (nonce, corpo come memoryview, tag):
  controlla SOLO tipo, lunghezza minima (54+16+32), magic, versione e tag_size == 32.
  Non legge altri campi e non alloca in base a valori del file.

## Pipeline, compressione
1. Valida input, password e bwt_block_size (1..16 MiB) prima di lavori costosi.
2. Nonce da secure_keys.generate_nonce(); il parametro nonce resta solo per i test.
   Elimina transform_key.
3. derive_keys.
4. sBWT: nel processo padre calcola permutation_for(K_enc, nonce, b"sbwt", i). Ai worker
   passano SOLO blocco e permutazione, mai password, master, K_enc o K_mac.
5. bMTF: encode_blocks con permutation_for(..., b"bmtf", j).
6. RLE, Huffman, serialize_authenticated. Anche il file vuoto è autenticato.

## Pipeline, decompressione: ordine OBBLIGATORIO
1. read_prelude
2. derive_keys
3. verify_tag -> se fallisce AuthenticationError, sempre con lo stesso messaggio
   ("wrong password or tampered file")
4. solo ora cf.parse (validazione completa)
5. max_output_size, blocco BWT <= 16 MiB, blocco bMTF tra MIN e MAX
6. file vuoto -> b""
7. decodifica

Password non valida (tipo o vuota) resta TypeError/ValueError, non AuthenticationError.
Password errata e file manomesso sono indistinguibili. Dopo l'autenticazione un payload
incoerente resta ContainerFormatError.
Stadi in timings: "KDF" e "MAC" in compressione, "I-KDF" e "I-MAC" in decompressione.
Il resto dei nomi non cambia: run_baseline.py li legge dalla stampa.
Aggiorna le docstring che rimandano "alla fase 5".

## Wrapper
- decompress_file(..., max_output_size=DEFAULT_MAX_OUTPUT_SIZE), 1 GiB, inoltrato alla
  pipeline. Il chiamante può alzarlo; chi comprime file più grandi deve saperlo (docstring).
- In caso di errore non restano output né .tmp, e un output precedente non viene toccato.
- compressione() e decompressione() mantengono la firma.

## Test da aggiornare
- tests/kdf_support.py: context manager o mixin che abbassa SCRYPT_N a 2**4, r=1, p=1
  (solo nei test, ripristino garantito). Usalo in TUTTI i test che comprimono o
  decomprimono, tranne quelli sui parametri reali. I worker spawn non eseguono scrypt,
  quindi basta modificare il padre.
- test_container_format.py: tag da 32 byte nei campioni, versioni 1 e 2 rifiutate,
  tag_size 0 rifiutato, read_prelude (troncamenti a ogni lunghezza), tag_size giusto
  nell'header prodotto da serialize_authenticated, sign che restituisce 31 byte.
- test_pipeline.py: chiave errata -> AuthenticationError anche sul file vuoto; seriale
  uguale a parallelo; file vuoto di 102 byte.
- test_decoder_hardening.py: forge() deve FIRMARE. Senza firma i test si fermerebbero al
  tag e non proverebbero più il decoder. Aggiungi forge(sign=False), che deve dare
  AuthenticationError. Per ogni caso firmato controlla che l'errore NON sia
  AuthenticationError: dimostra che il decoder è stato davvero raggiunto.
- test_file_wrappers.py: stadi KDF e MAC, password errata, file manomesso, output
  precedente conservato, limite di output.

## Report
docs/filippo/fase5-step3-autenticazione.md. Includi il diagramma dell'ordine di
decompressione, la tabella dei byte (54 + 16 + 32 + 4 per blocco), perché v3, perché i
parametri scrypt non stanno nel file, e l'elenco dei test cambiati col motivo.

## Cancello
- [ ] grep: nessun uso di transform_key, secure_encode, secure_decode, customSort in pipeline.py
- [ ] Round-trip su vuoto, 1 byte, testo, binario, più blocchi, seriale e parallelo
- [ ] Da src/: ../.venv/bin/python tester.py alice29.txt chiave 0 termina con
      "decompression was successful"; poi git status non mostra file inattesi
- [ ] Suite completa superata
````

## Step 4: suite di hardening (già completato)

````markdown
# STEP 4: tests/test_hardening.py e prova per mutazioni

## Prerequisito
Step 3 completato: leggi docs/filippo/fase5-step3-autenticazione.md.
Alcuni casi sono già coperti dai test dello step 3 (test_pipeline.py, test_decoder_hardening.py,
test_file_wrappers.py): non cancellarli. Per comprimere e decomprimere nei test usa
tests/kdf_support.py; per i file ostili firmati riusa forge() e re_sign().

## Obiettivo
Dimostrare con test ogni proprietà promessa dalla Fase 5 e dimostrare che i test
sanno accorgersi degli errori. Se emerge un difetto: test che fallisce, correzione
minima, descrizione nel report.

## Errori attesi quando si altera un file valido
| Cosa si altera | Errore esatto |
|---|---|
| magic (byte 0-3), versione (4), tag_size (52-53), file troppo corto | ContainerFormatError, non la sottoclasse |
| ogni altro byte di header, nonce, indici, tabella, payload, tag | AuthenticationError |
| coda troncata (restano almeno 102 byte) o byte aggiunti in fondo | AuthenticationError |
| file firmato con la chiave giusta ma incoerente | ContainerFormatError, non la sottoclasse |

## Struttura
- TestWrongPassword: diversa, spazio finale, maiuscole, anche sul file vuoto; NFC/NFD
  equivalenti
- TestTampering: OGNI byte di un file piccolo (xor 0xFF e xor 0x01), errore secondo la
  tabella, zero output restituiti; 300 alterazioni multiple con seed fisso (salta
  esplicitamente quelle che lasciano il file identico); scambio di due sezioni tra file
  validi con la stessa password; troncamenti ed estensioni
- TestVerifyFirst: mock su cf.parse, decodifica Huffman, RLE, decode_blocks e IBWT (patch
  dove il nome è usato, cioè in pipeline). Con tag errato NESSUNO deve essere chiamato.
  Con file valido devono esserlo tutti: serve a provare che i mock sono al posto giusto
- TestDowngrade: versioni 1 e 2, tag_size 0, tag rimosso
- TestNonce: 50 compressioni con 50 nonce distinti; stesso input -> output diverso
- TestBlockIndependence: permutazioni registrate durante la compressione, tutte distinte
  tra blocchi e tra domini. Usa bwt_block_size piccolo: sotto 900 KB c'è un solo blocco.
  Due blocchi sBWT di contenuto identico devono dare trasformate diverse (caso fissato)
- TestWorkerSecrets: intercetta _map_blocks; i task non contengono password, master,
  K_enc, K_mac
- TestResourceLimits: file FIRMATI con blocco BWT oltre 16 MiB, dimensione dichiarata
  enorme, bomba RLE, blocchi bMTF troppo piccoli o grandi, oltre max_output_size: tutti
  rifiutati prima della decodifica pesante (controlla con mock, non a tempo)
- TestNoCodeExecution: un pickle ostile che creerebbe un file sentinella viene rifiutato
  e il file non esiste
- TestFilesystem: solo il .sbwt nella cartella; nessun .tmp dopo un errore
- TestSecretsInErrors: password e chiavi assenti da str(exc), dal traceback e dallo stdout
- TestProductionParameters: un round-trip e un rifiuto con i parametri scrypt REALI
- TestNoLegacyCrypto: durante compressione e decompressione, random.seed, hashlib.md5 e
  customSort.getSecretSort non vengono chiamati (mock)

## Prova per mutazioni (su una COPIA del progetto, mai nel repo)
Applica una modifica alla volta: almeno un test deve fallire.
1. verify_tag restituisce sempre True
2. tag verificato dopo cf.parse
3. tag calcolato con K_enc al posto di K_mac
4. header escluso dal MAC
5. nonce escluso dal MAC
6. nonce costante
7. indice di blocco ignorato
8. dominio ignorato
9. rejection sampling rimosso
10. versione 2 accettata
11. tag_size 0 accettato
12. normalizzazione NFC rimossa
13. limite del blocco BWT rimosso
14. file vuoto restituito prima della verifica
15. ai worker passa anche K_enc
16. p di scrypt portato a 1
Aggiungi una mutazione NEUTRA (per esempio un commento): non deve far fallire nulla.
Se una mutazione sopravvive, aggiungi il test mancante e ripeti.

## Report
docs/sebastiano/fase5-step4-test-hardening.md, con: matrice requisito del piano -> test;
tabella mutazione -> test che la rileva; mutazioni inizialmente sopravvissute.

## Cancello
- [ ] Ogni requisito "Test di hardening" del PIANO ha almeno un test
- [ ] 16 mutazioni su 16 rilevate, la neutra no
- [ ] Suite eseguita 2 volte di seguito con lo stesso esito
````

## Step 5: benchmark e report finale (già completato)

````markdown
# STEP 5: misure, overhead e chiusura

## Prerequisito
Step 4 completato.

## Obiettivo
Misurare il costo della sicurezza e chiudere la documentazione. Niente modifiche al
codice della pipeline.

## Misure
I benchmark li esegue FILIPPO sulla sua macchina. Se sei su un'altra, non lanciarli: prepara
i comandi, fermati e chiedi le cartelle dei risultati. Poi riprendi dal punto 3.
1. Stessa macchina e stessi parametri del riferimento (step 0):
   .venv/bin/python benchmarks/run_baseline.py --corpora canterbury,calgary \
     --reps 3 --warmup 1 --label fase_5_hardening --out benchmarks/results/fase_5_hardening
2. Round-trip sui corpus large e silesia (--reps 1 --warmup 0), in un'altra cartella.
3. Confronta con fase_4_3_mtf_inversa e con docs/filippo/fase5-step0-riferimento.md: somma delle mediane per stadio, wall, memoria, rapporto,
   bzip2. Tabelle separate per 25 file e 17 file di testo (quelli ok nella fase 1).
4. Presenta i tempi in TRE righe: totale, totale senza KDF, KDF da sola. scrypt è lento di
   proposito: non va confuso con una regressione.
5. Overhead: calcolalo ANALITICAMENTE dai campi del contenitore. Il confronto tra due
   dimensioni compresse include il rumore del nonce casuale, che cambia le permutazioni.
   - fissi: 54 header + 16 nonce + 32 tag = 102 byte; padding 0
   - variabili: 4 byte per blocco BWT + tabella di Huffman
   - introdotto dalla fase 5: solo il tag, +32 byte
   Riporta la percentuale sul file compresso per grammar.lsp, alice29.txt, book1, kennedy.xls.

## Documenti
- docs/mattia/fase5-step5-benchmark.md
- PIANO_IMPLEMENTATIVO.md: le tre decisioni della fase 5 diventano "decisa (data): ..."
- tests/README.md: nuovi file di test e comandi
- docs/mattia/REPORT_FASE5.md, discorsivo, adatto alla tesina e senza codice:
  1. Punto di partenza e debolezze
  2. Modello di attaccante: chi legge il file, chi lo modifica, chi indovina password; cosa
     NON è coperto (macchina compromessa, canali laterali, cancellazione dalla memoria)
  3. Gerarchia delle chiavi, con diagramma Mermaid
  4. Permutazioni
  5. Formato v3 ed Encrypt-then-MAC, con tabella dei byte
  6. Limiti sulle risorse
  7. Verifica: matrice requisiti -> test e mutazioni
  8. Costo: tempi, memoria, byte
  9. Tabella prima/dopo: debolezza -> contromisura -> test
  10. Limiti dichiarati
  11. Conclusioni e collegamento alla fase 6

## Limiti da dichiarare (tutti, senza attenuarli)
- Encrypt-then-MAC dà integrità e autenticità. Non rende sBWT + bMTF un cifrario
  dimostrabilmente sicuro: la resistenza a testo in chiaro scelto non è dimostrata.
- La bMTF a blocchi grandi resta debole: pochi ranghi dipendono dalla chiave (misura
  nella fase 6).
- Restano in chiaro dimensioni, indici primari e tabella di Huffman, che rivela la
  distribuzione dei simboli. Il tag li autentica, non li nasconde.
- Comprimere prima di proteggere fa trapelare informazioni dalla lunghezza.
- Sotto 900 KB c'è un solo blocco sBWT: la chiave per blocco non aggiunge permutazioni.
- La sicurezza dipende dalla qualità della password: scrypt rallenta i tentativi, non
  salva una password debole.
- Il MAC non protegge da un file ostile creato da chi conosce la password: per questo
  esistono i limiti sulle risorse.
- Python non garantisce la cancellazione delle chiavi dalla memoria.
- La versione MPI non è stata convertita: lì r in chiaro e Mersenne Twister restano.

## Cancello
- [ ] 25 su 25 ok, zero mismatch, anche su large e silesia
- [ ] Ogni numero del report si ritrova nei CSV
- [ ] Nessun dato di macchine diverse nella stessa tabella dei tempi
- [ ] Suite completa superata, git status senza file inattesi
````

---

# C. Controllo finale prima del merge

- [ ] Report dello step 0 in `docs/filippo/`, dello step 1 in `docs/mattia/`, dello step 2 in `docs/sebastiano/`,
  dello step 3 in `docs/filippo/`, dello step 4 in `docs/sebastiano/`, dello step 5 nella cartella di chi lo esegue, più `REPORT_FASE5.md`
- [ ] Un commit per step, ognuno con la suite superata
- [ ] `git diff 5b653f7 --stat` non contiene i file vietati della sezione A
- [ ] Un file compresso su ciascuna macchina (Filippo, Mattia, Sebastiano) si decomprime sulle
  altre due: oggi usano Python 3.13, 3.12 e 3.14
- [ ] Decisioni aggiornate in `PIANO_IMPLEMENTATIVO.md`
- [ ] Revisione del diff da parte di un altro membro del gruppo
