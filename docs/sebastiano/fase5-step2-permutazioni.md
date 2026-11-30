# Fase 5, step 2: trasformate sBWT e bMTF con permutazioni esplicite

Data: 30/11/2026. Commit di partenza: `6bf2575` (branch `mattia-sicurezza`).
Macchina: Apple M4, 16 GiB di RAM (17.179.869.184 byte), macOS 27.2.1 (build 26B131), Python 3.14.1, NumPy 2.3.5, Numba 0.68.1, OpenSSL 3.6.0.

## In breve

Sono stati aggiunti i percorsi che accettano permutazioni esplicite su `0..255` in `src/sbwt/sbwt.py` (`bwt_bytes_with_order`, `ibwt_bytes_with_order`) e in `src/bmtf/bmtf.py` (`encode_blocks`, `decode_blocks`), mantenendo invariati i percorsi storici e il formato v2 della pipeline. Il pointer jumping della sBWT inversa è stato estratto nell'helper privato `_ibwt_with_rank_table` e condiviso tra `ibwt_bytes` e `ibwt_bytes_with_order`. La suite completa supera 148 test su 148 (134 preesistenti + 14 nuovi) e i percorsi storici producono byte e indici identici al riferimento salvato prima delle modifiche.

## Problema

Fino allo step 1, le trasformate usate dalla pipeline derivavano autonomamente l'ordinamento segreto a partire dalla stringa `key`, impedendo di iniettare le permutazioni crittografiche indipendenti per blocco e dominio generate da `src/secure_keys.py`:

- In `src/sbwt/sbwt.py`, `bwt_bytes` (tramite `suffix.buildSuffixArrayDivsufsort`) e `ibwt_bytes` (direttamente) ricavano l'ordine segreto da `customSort.getSecretSort`, che usa `random.seed(key)` (Mersenne Twister) sull'alfabeto del blocco, senza un'interfaccia che riceva una permutazione esplicita di `0..255`.
- In `src/bmtf/bmtf.py`, `secure_encode` e `secure_decode` concatenano i blocchi tramite `hashlib.md5` a partire da un `initialization_vector` fisso e usano `customSort.getListSecretSort` invece di ricevere una permutazione indipendente per ogni blocco `j`.

## Cosa è cambiato

- **`src/sbwt/sbwt.py`**:
  - Aggiunti gli helper privati `_validate_order` (verifica `bytes` di lunghezza 256 con tutti i valori `0..255` distinti, sollevando `TypeError` o `ValueError`), `_rank_table_from_order` (costruisce la tabella `uint8` da 256 byte `byte -> rango`) e `_ibwt_with_rank_table` (contiene l'inversione LF con pointer jumping estratta senza modifiche funzionali da `ibwt_bytes`).
  - Aggiunta `bwt_bytes_with_order(data: bytes, order: bytes) -> tuple[bytes, int]`: valida `data` e `order`, importa `numpy` e `pydivsufsort.divsufsort` dentro la funzione per non rallentare l'avvio dei processi che non calcolano suffix array, mappa i byte ai ranghi `0..255`, raddoppia l'array dei ranghi ed esegue `divsufsort` filtrando gli inizi `< n`.
  - Aggiunta `ibwt_bytes_with_order(last_column: bytes, order: bytes, primary_index: int) -> bytes`: valida gli argomenti e richiama `_ibwt_with_rank_table`.
  - `ibwt_bytes` mantiene firma, controlli e risultati originali, delegando il pointer jumping a `_ibwt_with_rank_table`.
- **`src/bmtf/bmtf.py`**:
  - Aggiunti `_validate_permutation`, `_validate_block_args`, `encode_blocks(data: bytes, block_size: int, permutation) -> list[int]` e `decode_blocks(ranks, block_size: int, permutation) -> bytes`.
  - Per input vuoti (`b""` o sequenza vuota) vengono restituiti `[]` e `b""` dopo la validazione dei parametri e senza invocare `permutation`.
  - Per input non vuoti, `permutation(block_index)` viene chiamata esattamente una volta per blocco in ordine `0, 1, ...`, validata come permutazione `bytes` di `0..255`, e passata a `mtf.encode` / `mtf.decode` senza alcuna dipendenza tra blocchi (nessun IV né catena MD5).
- **`tests/test_sbwt_bytes.py`**:
  - Aggiunta la classe `TestBwtWithOrder` (7 test): round-trip con ordini casuali fino a 4 KiB, confronto con oracolo quadratico ingenuo fino a 400 byte, confronto con oracolo DC3 tramite `mock.patch.object(customSort, "getSecretSort", ...)`, trasformate distinte per ordini diversi, inversione su 200 blocchi arbitrari confrontata con l'inversa LF di riferimento, rifiuto di `order`/`data`/`primary_index` non validi e verifica che l'import di `sbwt.sbwt` non carichi `numpy` né `pydivsufsort`.
- **`tests/test_bmtf_blocks.py`**:
  - Nuovo file di test (`TestBmtfBlocks`, 7 test): round-trip su lunghezze `0, 1, block_size-1, block_size, block_size+1, 500, 4096` con confronto contro un oracolo MTF ingenuo, verifica che `permutation` non venga chiamata su input vuoto e venga chiamata esattamente con `0..k-1`, ranghi degli altri blocchi invariati quando cambiano i dati del blocco 0, e ranghi del solo blocco 1 modificati quando cambia `permutation(1)`, equivalenza e rifiuto dei ranghi fuori da `[0, 255]` sia sotto sia sopra `NUMBA_THRESHOLD` (ripristinando lo stato di `fast_mtf`), e validazione dei tipi/valori degli argomenti e delle permutazioni anche oltre il primo blocco.

## Cosa non è cambiato e perché

- **Codice storico (`bwt_bytes`, `bwt_from_suffix`, `ibwt_from_suffix`, `secure_encode`, `secure_decode`, `src/sbwt/customSort.py`, `src/sbwt/suffix.py`, moduli MPI e `phase2_driver.py`)**: resta intatto perché la pipeline è ancora al formato v2 fino allo step 3, perché il confronto con DC3 e con le fasi precedenti (0–4) richiede i percorsi originali per la riproducibilità e perché l'MPI è escluso dal refactoring della Fase 5.
- **`src/pipeline.py`, `src/container_format.py`, wrapper CLI e `benchmarks/`**: non modificati come previsto dallo step 2; l'integrazione con `secure_keys.py` e il formato v3 avverrà nello step 3.

## Sicurezza

- **Proprietà ottenuta**: `bwt_bytes_with_order` / `ibwt_bytes_with_order` e `encode_blocks` / `decode_blocks` separano completamente le trasformate dalla derivazione della chiave: accettano solo permutazioni `bytes` di `0..255` validate strettamente (senza ripiego silenzioso verso password, `random` o `md5`), e in `bmtf` ogni blocco dipende esclusivamente dai propri dati e da `permutation(j)`, eliminando il concatenamento tramite hash dell'output di blocco e l'IV fisso.
- **Attacco/difetto impedito**: l'uso accidentale di stringhe, permutazioni incomplete o con duplicati, indici primari o `block_size` non validi viene bloccato subito con `TypeError`/`ValueError`, senza includere il contenuto delle permutazioni nei messaggi di errore; i ranghi MTF fuori da `[0, 255]` restano bloccati prima dei kernel Numba.
- **Ipotesi necessarie**: la robustezza crittografica delle permutazioni fornite dipende dal chiamante (nello step 3 sarà `secure_keys.permutation_for`); in questo step la pipeline usa ancora i percorsi legacy finché non verrà aggiornata nello step 3.

## Verifica

Nota sull'ambiente: all'inizio della sessione `.venv` conteneva il solo interprete Python 3.14.1 senza i pacchetti di `requirements.txt`; questi sono stati installati in `.venv` con `uv pip install --python .venv/bin/python -r requirements.txt` (usando `.venv`, esclusa dal tracciamento via `.gitignore`).

| Comando | Esito | Dettagli |
|---|---|---|
| `.venv/bin/python -m unittest discover -s tests` (prima delle modifiche) | Superato (`OK`, 134 test in 8,540 s) | Baseline preesistente |
| `.venv/bin/python -m unittest -v tests/test_sbwt_bytes.py tests/test_bmtf_blocks.py` | Superato (`OK`, 18 test in 0,552 s) | 4 test `TestByteBWT` + 7 `TestBwtWithOrder` + 7 `TestBmtfBlocks` |
| `.venv/bin/python -m unittest discover -s tests` (dopo le modifiche) | Superato (`OK`, 148 test in 2,822 s) | 134 preesistenti + 14 nuovi, 0 fallimenti, 0 saltati |
| Controllo di compatibilità su casi fissi (salvato fuori repo prima delle modifiche) | Superato (`COMPATIBILITY_OK`) | `bwt_bytes`, `ibwt_bytes`, `secure_encode` e `secure_decode` identici prima/dopo |

## Risultati

Non applicabile: su esplicita indicazione dell'utente ("Non eseguire benchmark, effettua solo test"), in questo step non è stato eseguito né `benchmarks/run_baseline.py` né alcun benchmark locale o misura di prestazione su `book1`.

## Scelte e alternative scartate

- **`order` strettamente `bytes` di 256 byte distinti (no `bytearray`, `list` o alfabeti parziali)**: uniforme con `src/secure_keys.py` (`block_permutation -> bytes`) e garantisce che `table[byte_val]` copra tutti i 256 byte possibili senza dipendere dal sottoinsieme di simboli presenti nel blocco.
- **`divsufsort` diretto su array `uint8` di ranghi `0..255`**: evita il cast a `int32` e la traslazione `+1` usata per DC3 (necessaria solo per via del padding `0` di DC3); verificato equivalente a `bwt_bytes` e agli oracoli ingenuo e DC3 sui casi di test.
- **Validazione locale in `sbwt.py` e `bmtf.py` invece di un modulo condiviso o import di `secure_keys.py`**: evita accoppiamenti prematuri e mantiene le modifiche confinate ai soli file previsti dallo step 2.

## Limiti e cosa resta

- **Misure locali su `book1` non eseguite**: restano assenti per richiesta esplicita dell'utente di non eseguire benchmark; le misure ufficiali della Fase 5 si svolgeranno nello step 5 sulla macchina di riferimento.
- **Pipeline ancora su v2**: `src/pipeline.py` continua a chiamare `bwt_bytes`, `ibwt_bytes`, `secure_encode` e `secure_decode` fino all'integrazione dello step 3.

## Revisione successiva (30/11/2026)

Revisione di Filippo sul commit `9283eec`, con Linux e Python 3.13.13. Il codice di `src/`
non è stato modificato.

- **Compatibilità:** 1.500 casi casuali, 10 casi limite e un file compresso intero danno lo
  stesso hash prima e dopo lo step.
- **File reali:** round-trip corretto su 26 file (Canterbury, Calgary, E.coli) con le
  permutazioni di `secure_keys.py`.
- **Mutazioni:** rilevate 28 su 29. La superstite (`block_size < 0` al posto di `<= 0`)
  passava solo con input vuoto: aggiunti i casi a
  `test_rejects_invalid_arguments_and_permutations`, ora è rilevata.
- **Esito:** 148 test superati (i casi nuovi sono in un test esistente).
- **Comportamento ereditato:** `decode_blocks([1.5], ...)` tronca a 1 invece di dare errore.
  La pipeline non produce ranghi non interi.
- Corrette due frasi di questo report (ruolo di `ibwt_bytes`, test di indipendenza).
