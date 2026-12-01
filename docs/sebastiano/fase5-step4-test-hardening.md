# Fase 5, step 4: suite di hardening e prova per mutazioni

Data: 01/12/2026. Commit di partenza: `2c8ae9f` (branch `mattia-sicurezza`).
Macchina: Apple M4, 16 GiB di RAM (17.179.869.184 byte), macOS 27.2.1 (build 26B131), Python 3.14.1, NumPy 2.3.5, Numba 0.68.1, OpenSSL 3.6.0.

## In breve

È stata creata la suite estesa di hardening in `tests/test_hardening.py` (13 classi di test, 19 metodi di test) per verificare tutte le proprietà previste dalla Fase 5 senza modificare il codice della pipeline. L'intera suite supera due esecuzioni consecutive da 202 test su 202 (183 preesistenti + 19 nuovi) e la prova per mutazioni eseguita su una copia isolata rileva tutte le 16 mutazioni previste, lasciando passare la mutazione neutra.

## Problema

Dopo l'integrazione del formato v3 ed Encrypt-then-MAC nello step 3, mancava una suite unica e dedicata in `tests/test_hardening.py` che verificasse in modo sistematico tutti i requisiti di hardening elencati in `PIANO_IMPLEMENTATIVO.md` e nello step 4 di `PROMPT_FASE5.md` (copertura completa per singolo byte secondo la tabella degli errori, 300 corruzioni multiple, scambio di sezioni, ordine verify-first tramite mock, downgrade v1/v2/`tag_size=0`, 50 nonce distinti, indipendenza tra blocchi e domini, isolamento dei segreti dai worker, limiti sulle risorse prima della decodifica pesante, assenza di esecuzione codice da `pickle`, pulizia del filesystem, assenza di segreti negli errori, parametri reali `scrypt`, assenza di primitive legacy), né era stata eseguita la prova dedicata sulle 16 mutazioni specificate nello step 4.

## Cosa è cambiato

È stato aggiunto il solo file di test **`tests/test_hardening.py`** (riutilizzando `LightScryptMixin` da `tests/kdf_support.py` e `forge`/`re_sign` da `tests/test_decoder_hardening.py`):

- `TestWrongPassword`: rifiuto con `AuthenticationError` per password errata, spazio finale/iniziale, cambio di maiuscole/minuscole, anche su file vuoto `b""`; equivalenza NFC/NFD in entrambe le direzioni.
- `TestTampering`: alterazione di ogni byte di un file piccolo con `xor 0xFF` e `xor 0x01` verificando l'esatto tipo di errore atteso (`ContainerFormatError` sui byte `0..4`, `52..53` e lunghezza `< 102`, `AuthenticationError` sul resto, con verifica di assenza di output su file); 300 corruzioni multi-byte con seed fisso `20261201` saltando le alterazioni identiche; tutti i troncamenti e le estensioni; scambio di `nonce`, `tag` e payload tra due file validi con la stessa password; contenitore incoerente firmato che produce esattamente `ContainerFormatError`.
- `TestVerifyFirst`: spy/mock in `pipeline` su `cf.parse`, `huffman_decode_symbols`, `zero_rle_decode`, `bmtf.decode_blocks` e `ibwt_bytes_with_order`: con tag alterato nessuno viene chiamato, con file valido vengono chiamati tutti.
- `TestDowngrade`: rifiuto con `ContainerFormatError` di versioni `1` e `2`, `tag_size = 0` e file privo di tag (`AuthenticationError` se resta `tag_size = 32` sopra i 102 byte).
- `TestNonce`: 50 compressioni sullo stesso input con 50 nonce e 50 output distinti.
- `TestBlockIndependence`: intercettazione di `secure_keys.permutation_for` su più blocchi sBWT e bMTF (tutte le permutazioni distinte tra blocchi e domini) e verifica che due blocchi sBWT di contenuto identico producano trasformate diverse.
- `TestWorkerSecrets`: intercettazione di `pipeline._map_blocks` in compressione e decompressione verificando l'assenza di password, `master`, `K_enc` e `K_mac` dai task (sia su `pickle.dumps` sia su `repr`).
- `TestResourceLimits`: file firmati ostili (blocco BWT `> 16 MiB`, `original_size` enorme / oltre `max_output_size` e oltre `1 GiB`, blocchi bMTF fuori da `[10 KiB, 8 MiB]`, bomba RLE `[RUNB]*60 + [2]`) rifiutati prima delle fasi pesanti verificate con mock.
- `TestNoCodeExecution`: payload `pickle` ostile con `__reduce__` che scriverebbe un file sentinella rifiutato sia da solo sia dentro un contenitore firmato, senza creare il file.
- `TestFilesystem`: solo il file `.sbwt` prodotto in compressione, nessun file di output né `.tmp` residuo dopo errori.
- `TestSecretsInErrors`: password, `master`, `K_enc` e `K_mac` assenti da `str(exc)`, `repr(exc)`, traceback, `stdout`, `__cause__` e `__context__`.
- `TestProductionParameters`: round-trip, verifica indipendente del MAC con il vettore `K_mac` reale (`N=2**15, r=8, p=3`), e rifiuto di password errata e manomissione senza `LightScryptMixin`.
- `TestNoLegacyCrypto`: mock che falliscono su `random.seed`, `hashlib.md5`, `customSort.getSecretSort`, `customSort.getListSecretSort`, `sbwt.bwt_bytes`, `sbwt.ibwt_bytes`, `bmtf.secure_encode` e `bmtf.secure_decode` durante compressione e decompressione.

## Cosa non è cambiato e perché

- **Codice sorgente della pipeline (`src/`)**: dai test eseguiti non sono emersi difetti nei moduli esistenti (`src/secure_keys.py`, `src/container_format.py`, `src/pipeline.py`, `src/sbwt_compress.py`, `src/decompression.py`), quindi non è stata necessaria alcuna modifica al codice di produzione.
- **Test esistenti dello step 3 (`tests/test_pipeline.py`, `tests/test_decoder_hardening.py`, `tests/test_file_wrappers.py`, `tests/test_container_format.py`) e file vietati/MPI**: lasciati intatti come previsto.

## Sicurezza

### Matrice requisito del piano (`PIANO_IMPLEMENTATIVO.md`) -> test

| Requisito "Test di hardening" del piano | Test in `tests/test_hardening.py` (e supporto) |
|---|---|
| Una chiave sbagliata viene rifiutata | `TestWrongPassword` (anche file vuoto ed equivalenza NFC/NFD), `TestProductionParameters` |
| Un byte modificato nell'header, in un blocco o nel tag viene rifiutato | `TestTampering` (ogni byte `xor 0xFF` e `0x01`, 300 multi-byte, troncamenti/estensioni, scambio sezioni), `TestVerifyFirst`, `TestDowngrade` |
| Il nonce cambia a ogni esecuzione | `TestNonce` (50 compressioni con 50 nonce e 50 output distinti) |
| Le permutazioni cambiano da blocco a blocco e tra sBWT e bMTF | `TestBlockIndependence` (permutazioni tutte distinte e trasformate sBWT diverse su blocchi identici) |
| Un file malformato viene rifiutato senza eseguire codice | `TestNoCodeExecution`, `TestResourceLimits`, `TestVerifyFirst`, `TestTampering` |
| Nella cartella di output c'è solo il file compresso | `TestFilesystem` (solo `.sbwt` creato; nessun output o `.tmp` dopo errori) |
| Proprietà complementari di Fase 5 (worker, errori, parametri reali, assenza legacy) | `TestWorkerSecrets`, `TestSecretsInErrors`, `TestProductionParameters`, `TestNoLegacyCrypto` |

### Proprietà verificate e ipotesi necessarie

- **Proprietà verificate**: autenticazione Encrypt-then-MAC prima del parsing completo e di qualunque decodifica pesante; indistinguibilità tra password errata e manomissione su byte non di preludio (`AuthenticationError`); rifiuto dei downgrade a v1/v2/`tag_size=0`; isolamento delle chiavi dai worker e dai messaggi d'errore; limiti su blocchi e output verificati prima della decodifica pesante; uso esclusivo delle primitive crittografiche della Fase 5 con `scrypt(N=2**15, r=8, p=3)`.
- **Ipotesi necessarie**: robustezza di `scrypt`, HMAC-SHA256 e SHAKE-256 in OpenSSL, imprevedibilità di `secrets.token_bytes`, password non banale; restano i limiti dichiarati dal progetto (in chiaro dimensioni, indici primari e tabella di Huffman; Python non azzera i buffer in memoria).

## Verifica

| Comando | Esito | Dettagli |
|---|---|---|
| `.venv/bin/python -m unittest -v tests/test_hardening.py` | Superato (`OK`, 19 test in 0,728 s) | Tutte le 13 classi della nuova suite |
| `.venv/bin/python -m unittest discover -s tests` (esecuzione 1) | Superato (`OK`, 202 test in 4,361 s) | 183 preesistenti + 19 nuovi, 0 fallimenti, 0 saltati |
| `.venv/bin/python -m unittest discover -s tests` (esecuzione 2) | Superato (`OK`, 202 test in 4,295 s) | Esito identico su due esecuzioni consecutive |
| Prova per mutazioni su copia isolata (16 mutazioni + 1 neutra) | 16/16 rilevate, 0/1 neutra fallita | Dettaglio nella tabella seguente |

### Prova per mutazioni (su copia isolata fuori dal repository)

| # | Mutazione | Esito | Test principali che la rilevano |
|---:|---|---|---|
| 1 | `verify_tag` restituisce sempre `True` | Rilevata (2224 fail suite / 773 hardening) | `TestWrongPassword`, `TestTampering`, `TestVerifyFirst`, `TestDowngrade` |
| 2 | Tag verificato dopo `cf.parse` | Rilevata (425 / 349) | `TestVerifyFirst`, `TestTampering`, `TestDowngrade` |
| 3 | Tag calcolato con `K_enc` al posto di `K_mac` (compress + decompress) | Rilevata (1402 / 3) | `TestProductionParameters.test_real_scrypt_round_trip_mac_and_rejection`, `TestResourceLimits`, `TestTampering` (in `test_decoder_hardening.forge`/`re_sign`) |
| 4 | Header escluso dal MAC (compress + decompress) | Rilevata (1597 / 100) | `TestTampering` (byte dell'header `5..51` e corruzioni multi-byte), `TestProductionParameters` |
| 5 | Nonce escluso dal MAC (compress + decompress) | Rilevata (1406 / 3) | `TestProductionParameters.test_real_scrypt_round_trip_mac_and_rejection`, `TestFormatV3` |
| 6 | Nonce costante (`b"\x00" * 16`) | Rilevata (5 / 2) | `TestNonce.test_fifty_compressions_produce_distinct_nonces_and_outputs`, `TestTampering` (`swap='nonce'`) |
| 7 | Indice di blocco ignorato in `derive_block_key` | Rilevata (5 / 2) | `TestBlockIndependence` (entrambi i test), `TestKeySeparation` |
| 8 | Dominio ignorato in `derive_block_key` | Rilevata (3 / 1) | `TestBlockIndependence.test_permutations_are_distinct_across_blocks_and_domains` |
| 9 | Rejection sampling rimosso in `block_permutation` | Rilevata (4 / 0 in `test_hardening.py`) | `tests/test_secure_keys.py` (`TestPermutation`: vettori interni, `test_rejection_sampling_discards_biased_bytes`, `test_stream_extension_beyond_512_bytes`) |
| 10 | Versione 2 accettata in `read_prelude` e `parse` | Rilevata (5 / 2) | `TestDowngrade`, `TestTampering` (flip byte 4) |
| 11 | `tag_size = 0` accettato in `read_prelude` e `parse` | Rilevata (3 / 1) | `TestDowngrade` |
| 12 | Normalizzazione NFC rimossa in `normalize_password` | Rilevata (3 / 2) | `TestWrongPassword.test_nfc_and_nfd_passwords_are_equivalent`, `TestPassword` |
| 13 | Limite `MAX_BWT_BLOCK` rimosso in `decompress_bytes` | Rilevata (4 / 1) | `TestResourceLimits.test_signed_hostile_limits_stop_before_heavy_decoding` |
| 14 | File vuoto restituito prima di `verify_tag` | Rilevata (7 / 5) | `TestWrongPassword.test_wrong_passwords_are_rejected_including_empty_file` |
| 15 | `K_enc` passato ai worker in `_bwt_task` | Rilevata (2 / 1) | `TestWorkerSecrets.test_worker_tasks_contain_no_password_or_derived_keys` |
| 16 | `SCRYPT_P` portato da `3` a `1` | Rilevata (4 / 1) | `TestProductionParameters.test_real_scrypt_round_trip_mac_and_rejection` |
| 17 | Mutazione neutra (commento in `src/pipeline.py`) | Nessun fallimento (0 / 0) | Tutta la suite supera 202/202 |

**Mutazioni inizialmente sopravvissute**: nessuna delle 16 mutazioni è sopravvissuta alla suite completa. La mutazione 9 è coperta da `tests/test_secure_keys.py` (vettori indipendenti e test dedicato sul rejection sampling) e non da `tests/test_hardening.py`, poiché la suite di pipeline opera sulle trasformate complete e non espone lo stream XOF intermedio. Nella prima scrittura dello script di mutazione, la patch della mutazione 4 accorciava accidentalmente il contenitore emesso da `serialize_authenticated` oltre a escludere l'header dal MAC; la patch è stata corretta per emettere il contenitore completo escludendo l'header dal solo calcolo e verifica del MAC, confermando comunque il rilevamento (1597 fallimenti totali, 100 in `test_hardening.py`).

## Risultati

Non applicabile: su esplicita richiesta dell'utente ("Non eseguire benchmark, effettua solo test"), in questo step non è stato eseguito alcun benchmark.

## Scelte e alternative scartate

- **Riuso di `tests/kdf_support.py`, `forge()` e `re_sign()` invece di duplicarli**: mantiene un solo punto di manutenzione per i parametri `scrypt` leggeri nei test e per la costruzione di contenitori ostili firmati.
- **Test di indipendenza BWT con `bwt_block_size` ridotto (`10_000` byte e `len(block)`)**: necessario perché il valore predefinito `BWT_BLOCK_SIZE = 900 KiB` produce un solo blocco sui file piccoli.
- **Controllo positivo in `TestVerifyFirst` e controllo su `K_mac` reale in `TestProductionParameters`**: garantisce che i mock siano applicati ai simboli effettivamente usati da `pipeline.py` e che sia il parametro `SCRYPT_P = 3` sia il calcolo del MAC con `K_mac` su tutto il contenitore (header e nonce inclusi) siano verificati anche contro l'oracolo indipendente.

## Limiti e cosa resta

- **Mutazione 9 non coperta direttamente in `test_hardening.py`**: resta affidata ai test dedicati in `tests/test_secure_keys.py` (sempre parte della suite).
- **Nessun benchmark eseguito in questo step**: le misure ufficiali sulle prestazioni e sull'overhead rispetto a `fase_4_3_mtf_inversa` restano demandate allo step 5 sulla macchina di riferimento.

## Revisione finale (Filippo, 01/12/2026)

Le 16 mutazioni, riscritte in modo indipendente su una copia di `67c0a41`, sono state tutte rilevate dalla suite completa; le 2 varianti neutre non hanno causato fallimenti. Ulteriori mutazioni hanno mostrato quattro lacune nei test, non difetti della pipeline: `src/` non è stato modificato. Sono stati aggiunti 7 test a `tests/test_hardening.py`:

| Lacuna (mutazioni che sopravvivevano) | Test aggiunti |
|---|---|
| Tag calcolato solo sui primi 64 KiB | `TestLargeFileAuthentication` (2 test, file oltre 1 MiB) |
| Permutazioni ripetute: `indice % 4` per sBWT o bMTF, `% 16` per sBWT | `TestBlockIndependence.test_permutations_never_repeat_over_more_than_256_blocks` |
| `K_enc` passata ai worker nella funzione (`functools.partial`) | `TestWorkerSecrets.test_worker_functions_are_the_plain_module_functions` |
| Password su stderr o nei log | `TestSecretsInOutput` (3 test, uno è il controllo positivo della cattura) |

Dopo l'aggiunta, `test_hardening.py` contiene 26 test in 15 classi e la suite completa ne supera 209 su 209, in due esecuzioni consecutive (Python 3.13.13). Le 7 mutazioni della tabella e 7 varianti aggiuntive sono rilevate. Delle 16 mutazioni originali, dopo l'aggiunta sono state rieseguite solo la 1 e la 2.

Limiti: la cattura copre l'output Python, non le scritture dirette sui descrittori; il test sulle permutazioni abbassa `MIN_BMTF_BLOCK` a 100 per ottenere molti blocchi da un input piccolo. Sopravvivono ancora due mutazioni: limite RLE allentato a 16 MiB e `pickle.loads` sui metadati.
