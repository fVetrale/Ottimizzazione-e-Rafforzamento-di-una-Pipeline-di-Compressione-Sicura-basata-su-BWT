# Fase 5: hardening della pipeline di compressione sicura

Periodo: 30/11/2026 - 02/12/2026, branch `mattia-sicurezza` (dal commit `5b653f7` al commit `3293c0d`, più i
documenti dello step 5). Gruppo: Filippo (step 0, 3, 5 e revisioni), Mattia (step 1), Sebastiano (step 2 e 4).
Le misure di questo report vengono tutte dalla macchina di Filippo (AMD Ryzen AI 5 PRO 340, 27,1 GB di RAM,
Linux, Python 3.13.13), la stessa usata nelle fasi precedenti.

## 1. Punto di partenza e debolezze

Alla fine della fase 4 la pipeline (sBWT, bMTF, Zero-RLE, Huffman canonico, contenitore binario) era corretta e
veloce, ma la sua parte "segreta" aveva solo l'aspetto della crittografia. Il piano aveva elencato sei debolezze,
tutte confermate nel codice:

- **Generatore non crittografico.** L'ordine segreto dei simboli, nella sBWT e nella bMTF, veniva da un generatore
  pseudocasuale di uso generale (Mersenne Twister) inizializzato con la chiave. Il suo stato si ricostruisce
  osservandone una parte dell'output.
- **Nessuna derivazione della chiave.** La password, concatenata al nonce, era usata direttamente: provare una
  password costava quanto una compressione, senza nessun rallentamento voluto.
- **Stessa permutazione per tutti i blocchi.** La permutazione della sBWT dipendeva solo dalla chiave e dai simboli
  presenti, quindi due blocchi con lo stesso alfabeto venivano trasformati nello stesso modo.
- **bMTF concatenata con MD5.** Gli alfabeti dei blocchi della bMTF partivano da un vettore di inizializzazione
  fisso e si concatenavano con MD5. Ogni blocco dipendeva dal precedente.
- **Nessun controllo di integrità.** Un file modificato, o letto con la password sbagliata, poteva essere
  decompresso in dati diversi senza alcun errore.
- **Limiti deboli sulle risorse.** Il decoder accettava blocchi fino a 4 GiB, e l'involucro su file non limitava la
  dimensione dell'output.

Il valore casuale `r` salvato in chiaro nella versione originale era già stato sostituito nella fase 3 da un nonce
memorizzato nel contenitore. Restava invece nella versione MPI, che questa fase non ha convertito.

## 2. Modello di attaccante

Si considerano tre attaccanti.

- **Chi legge il file compresso** senza conoscere la password. Vede tutto il contenitore: dimensioni, nonce,
  indici primari, tabella di Huffman e payload.
- **Chi modifica il file**, per esempio durante una trasmissione, senza conoscere la password. Può cambiare,
  troncare, estendere o ricombinare byte di file diversi, e far aprire il risultato alla vittima.
- **Chi prova a indovinare la password** avendo un file. Ha tempo e potenza di calcolo, ma non conosce la password.

Fuori dal modello, e quindi non coperti:

- una macchina compromessa (chi legge la memoria o la tastiera vede la password);
- i canali laterali: tempi, consumo, cache; solo il confronto del tag è a tempo costante;
- la cancellazione delle chiavi dalla memoria, che Python non garantisce;
- chi conosce la password e costruisce un file ostile: il tag non lo ferma, e contro di lui restano solo i
  controlli dei decoder e i limiti sulle risorse (sezione 6).

## 3. Gerarchia delle chiavi

Ogni file ha un nonce di 16 byte, estratto dal generatore crittografico del sistema operativo e salvato in chiaro.
La password, normalizzata in forma Unicode NFC (così due modi di scrivere la stessa lettera accentata danno la
stessa chiave), viene combinata con il nonce da scrypt, una funzione resa lenta di proposito: su questa macchina
costa circa 0,17 secondi e 32 MiB di memoria. Il nonce fa da salt: la stessa password dà una chiave diversa per
ogni file, quindi una tabella precalcolata non serve a niente.

Da scrypt si ottiene una chiave master, da cui HKDF ricava due chiavi indipendenti con etichette diverse:
`K_enc` per le trasformate e `K_mac` per l'autenticazione. Usare la stessa chiave per due scopi diversi è una
classica fonte di errori, e la separazione la evita.

```mermaid
flowchart TD
    P[password, normalizzata NFC] --> S[scrypt N=2^15, r=8, p=3]
    N[nonce di 16 byte, in chiaro] --> S
    S --> M[chiave master, 32 byte]
    M -->|HKDF, etichetta enc| E[K_enc]
    M -->|HKDF, etichetta mac| A[K_mac]
    E -->|HMAC con dominio sbwt + nonce + indice| B1[chiave del blocco sBWT i]
    E -->|HMAC con dominio bmtf + nonce + indice| B2[chiave del blocco bMTF j]
    B1 -->|SHAKE-256 + Fisher-Yates| P1[ordine segreto dei 256 byte]
    B2 -->|SHAKE-256 + Fisher-Yates| P2[alfabeto iniziale della bMTF]
    A --> T[tag HMAC-SHA256 dell'intero file]
```

I parametri di scrypt non sono scritti nel file ma sono costanti legate alla versione del formato. Se fossero nel
file, verrebbero letti prima di poter verificare il tag: un attaccante potrebbe alzarli e costringere chi apre il
file a consumare memoria e tempo enormi.

## 4. Permutazioni

Da `K_enc`, dal nonce, dall'indice del blocco e da un'etichetta di dominio ("sbwt" o "bmtf") si ricava con HMAC una
chiave per ogni singolo blocco. Questa alimenta SHAKE-256, che produce un flusso di byte pseudocasuali, e il
flusso mescola l'alfabeto di 256 byte con l'algoritmo di Fisher-Yates. I valori che introdurrebbero uno
sbilanciamento verso alcune posizioni vengono scartati (rejection sampling), così ogni permutazione ha la stessa
probabilità.

Ne seguono tre proprietà, tutte verificate dai test:

- ogni blocco ha una permutazione propria, e due blocchi con contenuto identico vengono trasformati in modo diverso;
- la permutazione della sBWT e quella della bMTF dello stesso blocco sono indipendenti, grazie ai domini;
- non c'è più una catena tra i blocchi: ognuno si decodifica da solo, e i processi paralleli ricevono solo il
  blocco e la sua permutazione, mai la password o le chiavi.

Il nuovo percorso ha anche migliorato le prestazioni: le nuove funzioni di sBWT e bMTF lavorano su array NumPy, e
la sBWT è passata da 2,37 a 0,48 secondi sui 25 file di riferimento (sezione 8).

## 5. Formato v3 ed Encrypt-then-MAC

Il contenitore passa alla versione 3. Struttura e ordine dei campi restano quelli della versione 2, ma il tag di
32 byte in fondo al file diventa obbligatorio.

| Campo | Byte | Autenticato |
|---|---:|---|
| Header (magic, versione, dimensioni, codificatore, `tag_size`) | 54 | sì |
| Nonce | 16 | sì |
| Indici primari | 4 per blocco BWT | sì |
| Metadati | 0 (riservati) | sì |
| Tabella di Huffman | variabile | sì |
| Payload | variabile | sì |
| Tag HMAC-SHA256 | 32 | è il tag |

Il tag copre tutto ciò che lo precede, header e nonce compresi. Anche il campo `tag_size` è autenticato, quindi
il file viene firmato quando quel campo ha già il valore finale.

In decompressione l'ordine è obbligatorio. Si leggono solo magic, versione e `tag_size`, si derivano le chiavi,
si verifica il tag con un confronto a tempo costante, e solo se il tag è corretto si interpreta il resto del file.
Una password sbagliata e un file manomesso producono lo stesso errore con lo stesso messaggio, così chi attacca
non distingue i due casi. Le versioni 1 e 2 sono rifiutate, come i file senza tag, così nessuno può far accettare
un file privo di autenticazione presentandolo come vecchia versione. Lo schema è Encrypt-then-MAC: si autentica
il risultato della trasformazione, e chi non conosce la password non può far eseguire nessun decoder.

## 6. Limiti sulle risorse

Il tag ferma chi non conosce la password, ma non chi la conosce. Per questo i decoder restano difensivi anche
dopo la verifica, e i limiti si controllano prima di qualunque decodifica pesante:

- un blocco BWT può essere al massimo di 16 MiB (prima erano accettati 4 GiB);
- i blocchi della bMTF devono stare tra 10 KiB e 8 MiB, i valori che il codificatore usa davvero;
- la dimensione dichiarata dell'output è limitata a 1 GiB nell'involucro su file, e il chiamante può cambiarla;
- la Zero-RLE non produce più valori della dimensione dichiarata, e la tabella di Huffman viene controllata;
- il formato non usa `pickle`, quindi aprire un file non può eseguire codice;
- l'output si scrive in un file temporaneo e si rinomina solo alla fine: in caso di errore non resta un file a metà.

## 7. Verifica

La fase 5 ha portato la suite da 97 a 209 test, tutti superati su Linux con Python 3.13. Prima del commit
`3293c0d` la suite è stata eseguita anche su macOS con Python 3.14 (202 test, tutti superati). Ogni requisito del
piano ha test dedicati:

| Requisito del piano | Dove è verificato |
|---|---|
| Una chiave sbagliata viene rifiutata | test sulla password errata, anche su file vuoto e con parametri scrypt reali; equivalenza NFC/NFD |
| Un byte modificato nell'header, in un blocco o nel tag viene rifiutato | modifica di ogni singolo byte, 300 corruzioni multiple, troncamenti, estensioni, scambio di nonce, tag e payload tra file; file oltre 1 MiB |
| Il nonce cambia a ogni esecuzione | 50 compressioni dello stesso input: 50 nonce e 50 output diversi |
| Le permutazioni cambiano da blocco a blocco e tra sBWT e bMTF | permutazioni tutte distinte tra blocchi e domini, anche su più di 256 blocchi; blocchi identici trasformati in modo diverso |
| Un file malformato viene rifiutato senza eseguire codice | `pickle` ostile, verifica del tag prima di qualunque decoder (controllata sostituendo i decoder), limiti sulle risorse |
| Nella cartella di output c'è solo il file compresso | nessun file di output né temporaneo dopo un errore |
| Proprietà aggiuntive | nessun segreto nei processi paralleli, negli errori, su stdout e stderr; vettori RFC di scrypt e HKDF; nessuna primitiva vecchia nel nuovo percorso |

La qualità dei test è stata misurata con la prova per mutazioni: si introduce di proposito un errore nel codice e
si controlla che almeno un test fallisca.

| Step | Mutazioni rilevate | Note |
|---|---|---|
| 1, modulo delle chiavi | 37 su 39 | le 2 superstiti sono equivalenti all'originale |
| 2, permutazioni esplicite | 29 su 29 | dopo un test aggiunto in revisione |
| 3, formato v3 | 34 su 34 | |
| 4, suite di hardening | 16 su 16 | la revisione ha trovato altre 4 lacune, chiuse con 7 test |

Restano due mutazioni che nessun test rileva: un limite della Zero-RLE allentato a 16 MiB e una lettura dei
metadati con `pickle`. Nessuna delle due è nel codice attuale, ma un errore di quel tipo non verrebbe segnalato.

## 8. Costo: tempi, memoria, byte

Benchmark su Canterbury e Calgary (25 file, 5,95 MB): 3 ripetizioni misurate dopo una di riscaldamento, mediana
per file e poi somma, confrontata con il riferimento della fase 4 sulla stessa macchina.

| 25 file | Prima | Dopo |
|---|---:|---:|
| Compressione, totale | 3,95 s | 6,05 s |
| Compressione, senza KDF (stima) | 3,95 s | 1,77 s |
| Compressione, KDF da sola | — | 4,28 s |
| Decompressione, totale | 2,32 s | 5,88 s |
| Decompressione, senza KDF (stima) | 2,32 s | 1,58 s |
| Decompressione, KDF da sola | — | 4,31 s |

Il costo della fase 5 è quasi tutto scrypt, circa 0,17 secondi per file in ciascuna direzione. È lento di
proposito: è lo stesso tempo che un attaccante paga per ogni password provata, e per questo non è una
regressione. Il MAC costa meno di un millisecondo per file. Senza la KDF la pipeline è più veloce di prima, grazie
alle nuove sBWT e bMTF. Il confronto per stadio va però letto con cautela: due stadi rimasti identici risultano
anch'essi più veloci del 17-32%, per una causa non individuata, mentre bzip2 nello stesso benchmark resta entro il
2%.

La memoria massima in compressione scende da 163 a 68 MB. In decompressione sale da 63 a 68 MB.

In byte la fase 5 aggiunge solo il tag, 32 byte per file: lo 0,051% del compresso sui 25 file, l'1,9% su
grammar.lsp (3,7 KB) e lo 0,013% su book1 (769 KB). Il rapporto di compressione passa da 3,767 a 3,761, una
differenza dovuta soprattutto alle permutazioni casuali, che cambiano leggermente i ranghi. bzip2 -9 resta a
4,341. Sui corpus large e silesia (11 file, 75 MB) tutti i file tornano identici dopo la decompressione, con
rapporto 2,81 contro 3,11 di bzip2.

## 9. Prima e dopo

| Debolezza | Contromisura | Verificata da |
|---|---|---|
| Mersenne Twister inizializzato con la chiave | SHAKE-256 + Fisher-Yates con rejection sampling | vettori interni, test di uniformità, mutazioni dello step 1; nessuna chiamata al vecchio generatore nella pipeline |
| Nessuna KDF | scrypt (N=2^15, r=8, p=3) con il nonce come salt, poi HKDF | vettori RFC; test con i parametri reali; il tempo misurato per chiamata |
| Stessa permutazione per tutti i blocchi | chiave per blocco e per dominio | permutazioni distinte su più di 256 blocchi; blocchi identici trasformati in modo diverso |
| bMTF con IV fisso e catena MD5 | un alfabeto indipendente per ogni blocco | nessuna chiamata a MD5 o al vecchio codice; test dei blocchi bMTF |
| Nessuna integrità | HMAC-SHA256 su tutto il file, verificato per primo | modifica di ogni byte, corruzioni multiple, scambi di sezioni, ordine di verifica, rifiuto delle vecchie versioni |
| Segreto completo nei processi paralleli | ai worker passano solo blocco e permutazione | ispezione dei compiti inviati e delle funzioni usate |
| Blocchi fino a 4 GiB, output illimitato | limiti di 16 MiB, 10 KiB-8 MiB e 1 GiB, prima della decodifica | file ostili firmati, rifiutati prima degli stadi pesanti |

## 10. Limiti dichiarati

- Encrypt-then-MAC dà integrità e autenticità. Non rende sBWT + bMTF un cifrario dimostrabilmente sicuro: la
  resistenza a un attacco a testo in chiaro scelto non è dimostrata.
- La bMTF con blocchi grandi resta debole: pochi ranghi dipendono dalla chiave. La misura è rimandata alla fase 6.
- Restano in chiaro le dimensioni, gli indici primari e la tabella di Huffman, che rivela la distribuzione dei
  simboli. Il tag li autentica, non li nasconde.
- Comprimere prima di proteggere fa trapelare informazioni attraverso la lunghezza del file.
- Sotto 900 KB c'è un solo blocco sBWT: la chiave per blocco non aggiunge permutazioni.
- La sicurezza dipende dalla qualità della password: scrypt rallenta i tentativi, non salva una password debole.
- Il MAC non protegge da un file ostile creato da chi conosce la password: per questo esistono i limiti sulle risorse.
- Python non garantisce la cancellazione delle chiavi dalla memoria.
- La versione MPI non è stata convertita: lì restano `r` in chiaro e Mersenne Twister.
- I file della versione 2 non sono più leggibili.
- La compressione accetta file oltre 1 GiB, ma l'involucro di decompressione li rifiuta se non si alza il limite.
- Non ancora verificati: la decompressione incrociata tra le tre macchine del gruppo (Python 3.12, 3.13 e 3.14) e
  la revisione del diff da parte di un altro membro, previste prima del merge.

## 11. Conclusioni e collegamento alla fase 6

La fase 5 sostituisce primitive improvvisate con primitive standard della libreria di Python: scrypt, HKDF,
HMAC-SHA256, SHAKE-256 e il generatore del sistema operativo. Aggiunge un controllo di integrità che si esegue
prima di qualunque decodifica. Chi non conosce la password non può più modificare un file senza che la
modifica venga rifiutata, né far lavorare i decoder su dati scelti da lui. Il costo è di circa 0,17 secondi per
file e per direzione, dovuti a una scelta voluta, e di 32 byte per file. La riservatezza invece resta quella delle
trasformate segrete, che non è dimostrata. La fase 6, facoltativa, ne misura un aspetto: quanto rendere la bMTF
più dipendente dalla chiave, con blocchi più piccoli, costi in rapporto di compressione. Sarà un indicatore, non
una prova di sicurezza.
