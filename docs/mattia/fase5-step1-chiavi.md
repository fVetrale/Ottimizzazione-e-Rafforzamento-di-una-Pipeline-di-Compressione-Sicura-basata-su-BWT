# Fase 5, step 1: modulo delle chiavi (`src/secure_keys.py`)

Data: 30/11/2026. Commit di partenza: `766f3bf` (branch `mattia-sicurezza`, su base codice `5b653f7`).
Macchina: AMD Ryzen 3 5300U with Radeon Graphics (8 CPU logiche), 7,4 GiB di RAM, Linux `6.6.87.2-microsoft-standard-WSL2` (Windows + WSL2), Python 3.12.3, OpenSSL 3.0.13.

## In breve

È stato introdotto il modulo isolato `src/secure_keys.py` con tutte le primitive crittografiche della Fase 5 basate sulla sola libreria standard (`hashlib`, `hmac`, `secrets`, `unicodedata`): generazione del nonce, normalizzazione della password, KDF `scrypt`, HKDF-SHA256, chiavi di blocco con separazione dei domini, permutazioni su `0..255` con Fisher-Yates e rejection sampling, e calcolo/verifica dei tag HMAC-SHA256. La pipeline non è ancora stata modificata. Tutti i vettori RFC e interni coincidono e la suite completa passa con 130 test su 130 (97 preesistenti + 33 nuovi).

## Problema

Nella pipeline attuale (fasi 3–4), le trasformate non usano primitive crittografiche adeguate né controlli di integrità:

- In `src/pipeline.py`, `transform_key(nonce, key)` concatena direttamente `nonce.hex() + key` senza alcuna KDF lenta e passa una stringa derivata direttamente dalla password a tutti i worker (`_bwt_task`) e alla bMTF (`bmtf.secure_encode` / `bmtf.secure_decode`).
- In `src/sbwt/customSort.py`, `getSecretSort` e `getListSecretSort` usano `random.seed(key)` (Mersenne Twister, PRNG non crittografico) e tutti i blocchi sBWT usano la stessa chiave: la permutazione si calcola sui simboli presenti nel blocco, quindi è identica tra blocchi con lo stesso alfabeto.
- In `src/bmtf/bmtf.py`, `secure_encode` e `secure_decode` partono da `initialization_vector = "Vettore di inizializzazione"` fisso e concatenano i blocchi tramite `hashlib.md5` in chiaro sull'output, invece di derivare permutazioni indipendenti per blocco e dominio.
- Non esiste ancora alcuna chiave dedicata all'autenticazione né alcun tag HMAC per rilevare password errate o manomissioni prima della decodifica.

## Cosa è cambiato

Sono stati aggiunti esclusivamente due nuovi file, senza modificare alcun file tracciato:

- **`src/secure_keys.py`**:
  - Costanti del formato e della KDF: `NONCE_SIZE = 16`, `KEY_SIZE = 32`, `TAG_SIZE = 32`, `SCRYPT_N = 2**15`, `SCRYPT_R = 8`, `SCRYPT_P = 3`, `SCRYPT_MAXMEM = 64 * 1024 * 1024`, `DOMAIN_SBWT = b"sbwt"`, `DOMAIN_BMTF = b"bmtf"`.
  - `generate_nonce()`: genera 16 byte casuali tramite `secrets.token_bytes(NONCE_SIZE)`.
  - `normalize_password(password)`: accetta solo `str` non vuote (`TypeError` / `ValueError`), normalizza in forma NFC (`unicodedata.normalize("NFC", password)`) prima di codificare in UTF-8; eventuali surrogati isolati sollevano `ValueError` fuori dal blocco `except`, così la password non compare nel messaggio e non resta raggiungibile da `__cause__` o `__context__` (vedi "Revisione successiva").
  - `derive_master_key(password, nonce)`: invoca `hashlib.scrypt` leggendo `SCRYPT_N`, `SCRYPT_R`, `SCRYPT_P` e `SCRYPT_MAXMEM` dalle variabili globali del modulo a ogni chiamata, così i test possono sostituirle temporaneamente.
  - `hkdf_sha256(ikm, salt, info, length)`: implementa RFC 5869 completo (Extract + Expand su HMAC-SHA256), trattando il salt vuoto `b""` come 32 byte a zero e limitando `length` a `1..255*32`.
  - `DerivedKeys` (dataclass `frozen` con `field(repr=False)` su `enc` e `mac`) e `derive_keys(password, nonce)`: derivano `K_enc` con `info = b"sbwt-v3-enc"` e `K_mac` con `info = b"sbwt-v3-mac"` usando `salt = nonce`.
  - `derive_block_key(k_enc, nonce, domain, index)`: valida `k_enc` (32 byte), `nonce` (16 byte), `domain` (`b"sbwt"` o `b"bmtf"`) e `index` (`int` non `bool` in `0..2**64 - 1`), calcolando `HMAC-SHA256(k_enc, domain + nonce + index.to_bytes(8, "big"))`.
  - `block_permutation(block_key)` e `permutation_for(k_enc, nonce, domain, index)`: mescolano `[0, ..., 255]` con Fisher-Yates alimentato da `hashlib.shake_256(block_key).digest(512)` (raddoppiando la lunghezza richiesta se il flusso termina) e rejection sampling (`limit = 256 - (256 % (i + 1))`).
  - `compute_tag(k_mac, data)` e `verify_tag(k_mac, data, tag)`: calcolano HMAC-SHA256 accettando anche `memoryview` e confrontano il tag con `hmac.compare_digest`.

- **`tests/test_secure_keys.py`**:
  - Aggiunta la suite di 33 test distribuita nelle 10 classi richieste (`TestPassword`, `TestScrypt`, `TestHkdf`, `TestKeySeparation`, `TestPermutation`, `TestUniformity`, `TestTag`, `TestNonce`, `TestArguments`, `TestNoLeak`), comprensiva di tutti i vettori RFC e interni.

## Cosa non è cambiato e perché

- **Tutta la pipeline (`src/pipeline.py`, `src/container_format.py`, `src/sbwt/sbwt.py`, `src/bmtf/bmtf.py`, wrapper CLI) e i file legacy/MPI**: come stabilito dal piano della Fase 5, lo step 1 isola e verifica le primitive crittografiche prima di collegarle alle trasformate (step 2) e al contenitore v3 (step 3).
- **Nessun file preesistente nei test (`tests/`) o nei benchmark (`benchmarks/`)**: i 97 test esistenti restano invariati e superati.

## Sicurezza

### Perché ogni scelta della gerarchia è necessaria

- **KDF lenta (`scrypt` con `N=2**15, r=8, p=3`)**: un attaccante che ottiene un file `.sbwt` può tentare un attacco offline a dizionario o forza bruta sulla password. Una funzione veloce (come `SHA-256(password)`) consente miliardi di tentativi al secondo su GPU/ASIC; `scrypt` richiede tempo e memoria (`32 MiB` con `N=2**15, r=8`), riducendo drasticamente la frequenza dei tentativi per singolo attaccante, a parità di una password di qualità non banale. Il `nonce` casuale da 16 byte funge da salt e impedisce tabelle precalcolate e riutilizzo tra compressioni diverse.
- **Due chiavi separate (`K_enc` e `K_mac`) via HKDF**: riutilizzare la stessa chiave per generare permutazioni e calcolare il MAC esporrebbe a rischi di interferenza tra contesti diversi (cross-protocol / key-reuse). HKDF-SHA256 con etichette distinte (`b"sbwt-v3-enc"` e `b"sbwt-v3-mac"`) separa criptograficamente le due funzioni a partire dalla stessa master key.
- **Separazione per dominio e indice (`b"sbwt"` vs `b"bmtf"`, `index` su 8 byte)**: impedisce che la permutazione sBWT e la permutazione bMTF dello stesso blocco (o di blocchi diversi) coincidano o siano correlate, rendendo ogni blocco indipendente anche in ottica di elaborazione parallela senza condividere `master`, `K_enc` o `K_mac` con i worker.
- **Rejection sampling in Fisher-Yates**: estrarre l'indice `j = v % m` da un byte `v` in `0..255` introduce modulo bias ogni volta che `m = i + 1` non divide `256`. Ad esempio, per `m = 200` si ha `256 % 200 = 56`: i resti `0..55` hanno due preimmagini (`v` e `v + 200`), mentre `56..199` ne hanno una sola, quindi senza scarto i primi 56 valori uscirebbero il doppio delle volte (`2/256` contro `1/256`). Scartando `v >= 256 - (256 % m)` (nel caso `m = 200`, scartando `v >= 200`), ogni resto in `0..m - 1` è equiprobabile, assumendo l'output di SHAKE-256 indistinguibile da byte uniformi.

### Proprietà verificate e ipotesi necessarie

- **Determinismo e corrispondenza dei vettori**: `derive_master_key`, `hkdf_sha256`, `derive_keys`, `derive_block_key`, `block_permutation` e `compute_tag` riproducono i vettori RFC 7914, RFC 5869 e i vettori interni indipendenti.
- **Separazione empirica e uniformità**: verificate 600 chiavi di blocco tutte distinte su 3 nonce × 2 domini × 100 indici, biiezione su 1.000 chiavi e test chi-quadro su 20.000 permutazioni (`chi^2 < 350` con 255 g.d.l.).
- **Confronto costante e assenza di leak nei `repr`/errori**: `verify_tag` usa `hmac.compare_digest` e `DerivedKeys` nasconde `enc` e `mac` da `repr`; `normalize_password` non include la password nelle eccezioni.
- **Ipotesi necessarie**: si assume la robustezza standard di `scrypt`, HMAC-SHA256 e SHAKE-256 forniti da OpenSSL/Python, la qualità del generatore `secrets.token_bytes` del sistema operativo e una password scelta dall'utente con entropia sufficiente; Python non garantisce la cancellazione delle chiavi dalla memoria dopo l'uso.

## Verifica

Tutti i comandi sono stati eseguiti dentro WSL con il virtualenv del progetto (`.venv/bin/python`, Python 3.12.3). Non è stato eseguito alcun benchmark.

| Comando | Esito | Dettagli |
|---|---|---|
| `.venv/bin/python -m unittest -v tests/test_secure_keys.py` | Superato (`OK`, 33 test in 2,885 s) | Tutti i test nuovi superati |
| `.venv/bin/python -m unittest discover -s tests` | Superato (`OK`, 130 test in 32,647 s) | 97 test preesistenti + 33 nuovi, 0 fallimenti, 0 saltati |
| `git diff` | Vuoto | Nessun file preesistente modificato |
| `git status` | Solo file nuovi | `src/secure_keys.py`, `tests/test_secure_keys.py`, `docs/mattia/fase5-step1-chiavi.md` |

Casi coperti in `tests/test_secure_keys.py`:
- Normalizzazione NFC equivalente (`"caff\u00e8"` vs `"caffe\u0300"`), rifiuto stringa vuota, tipi non `str`, surrogati isolati senza leak nel messaggio o `__cause__`.
- Vettore RFC 7914 su `hashlib.scrypt`, vettore interno con parametri reali (`N=2**15, r=8, p=3`), lettura dinamica delle costanti, dipendenza dal nonce.
- Vettore RFC 5869 caso 1, salt vuoto equivalente a 32 byte zero, lunghezza massima (`255*32`) e lunghezze non valide (`0`, `-1`, `255*32 + 1`).
- Separazione tra `K_enc` e `K_mac`, unicità delle chiavi di blocco su 2 domini × 3 nonce × 100 indici, indice limite `2**64 - 1`.
- Vettori interni `sbwt`/`bmtf` blocco 0, biiezione su 1.000 chiavi, determinismo, rejection sampling calcolato a mano su flusso fittizio, estensione oltre 512 byte (`512` → `1024`), chi-quadro `< 350` su 20.000 permutazioni (seed fisso `20261130`).
- Tag: vettore interno, alterazione di ogni singolo bit dei 32 byte del tag (256 casi), dati alterati, chiave errata, tag vuoto/corto/lungo, supporto `memoryview`.
- Nonce: 1.000 valori da 16 byte tutti distinti, chiamata a `secrets.token_bytes(16)` verificata con mock.
- Validazione argomenti (`TypeError` per tipo errato incluso `bool` come indice o lunghezza, `ValueError` per lunghezza/intervallo/dominio non validi) e assenza dei segreti da `repr(DerivedKeys)`.

## Risultati

Non applicabile (in questo step non sono stati eseguiti benchmark; il solo tempo complessivo osservato dei test unitari è 2,885 s per `tests/test_secure_keys.py` e 32,647 s per l'intera suite di 130 test).

## Scelte e alternative scartate

- **`_require_bytes` stretto vs accettazione ampia di buffer**: per chiavi (`k_enc`, `k_mac`, `block_key`), `nonce`, `domain`, `ikm`, `salt`, `info` è stato richiesto strettamente `bytes` (come in `src/container_format.py`), mentre `compute_tag` e `verify_tag` accettano `bytes | bytearray | memoryview` su `data` e `tag` per supportare senza copie le slice `memoryview` previste dallo step 3 (`read_prelude`).
- **`verify_tag` con tag di lunghezza errata**: restituisce `False` tramite `hmac.compare_digest` invece di sollevare `ValueError`, così i chiamanti trattano qualsiasi tag non valido (vuoto, troncato o alterato) in modo uniforme. La validazione della lunghezza esatta di 32 byte nel formato file spetterà al parser/prelude nello step 3.
- **Flusso SHAKE-256 con raddoppio progressivo**: l'oggetto restituito da `hashlib.shake_256(block_key)` viene conservato e interrogato a `512` byte, poi `1024`, `2048`, ..., avanzando dallo stesso indice `pos` grazie alla proprietà XOF per cui ogni prefisso è invariante; un controllo `pos >= len(stream)` protegge da eventuali flussi fittizi nei test che non estendessero l'output.

## Limiti e cosa resta

- **Non integrato nella pipeline**: `src/secure_keys.py` non è ancora richiamato da `src/pipeline.py`, `src/sbwt/sbwt.py` o `src/bmtf/bmtf.py`; la pipeline continua quindi a usare `transform_key`, `customSort` e `md5` fino agli step 2 e 3.
- **Nessuna misura di prestazioni**: il costo di `scrypt` su questa macchina WSL non è stato misurato isolatamente (il riferimento ufficiale resta `docs/filippo/fase5-step0-riferimento.md` sulla macchina di Filippo).
- **Cancellazione dalla memoria**: Python non garantisce l'azzeramento immediato dei buffer `bytes` contenenti password o chiavi derivate.

## Revisione successiva (30/11/2026)

Revisione di Filippo sul commit `9ea8a08`, eseguita con Python 3.13.13 e OpenSSL 3.5.6. I
conteggi nelle sezioni precedenti (33 e 130 test) si riferiscono a quel commit. Vettori,
formato e interfaccia non cambiano.

- **Password recuperabile dall'eccezione.** `raise ... from None` nasconde il contesto ma
  non lo elimina: con un surrogato isolato la password intera restava in
  `exc.__context__.object`. Ora il `ValueError` si solleva fuori dal blocco `except` e il
  test controlla anche `__context__`. Resta un limite: uno strumento che cattura le
  variabili locali dei frame vede comunque la password.
- **Quattro test aggiunti**, per cinque errori che la suite non rilevava: indice little
  endian e indice troncato a 32 bit (vettori con indici 1 e 2^32), NFKC al posto di NFC,
  `==` al posto di `compare_digest`, `DerivedKeys` modificabile.
- **Mutazioni:** rilevate 37 su 39 (prima 32). Le due superstiti sono equivalenti
  all'originale, perché un secondo controllo blocca comunque l'errore.
- **Confronto con un'implementazione separata:** 5.000 chiavi di blocco e permutazioni
  casuali e 199 lunghezze HKDF, nessuna differenza.
- **Esito:** 37 test in `tests/test_secure_keys.py`, 134 nell'intera suite, tutti superati.

Nota per lo step 3: `repr=False` protegge solo la stampa. `dataclasses.asdict(DerivedKeys)`
espone le chiavi, quindi l'oggetto non va serializzato, registrato o passato ai worker.
