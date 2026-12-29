# Incastro

Un'app per computer che aiuta a montare i puzzle. Le dai la figura della scatola e le foto dei pezzi sparsi sul
tavolo, anche tante e fatte col telefono. Lei unisce le foto in una sola immagine, dà un numero a ogni pezzo,
cerca dove va e ti guida a metterli uno alla volta. Se vuoi lavorare lontano dallo schermo stampa la guida in PDF.

Gira tutto sul computer e funziona senza internet. L'aiuto di Claude è a parte: se sul computer c'è Claude Code
con un abbonamento, legge la scatola, ricontrolla i pezzi dubbi e risponde in chat. In quel caso, e solo in quello,
le immagini che guarda vanno ad Anthropic.

## A che punto è

Il percorso intero è misurato su tavoli finti: pezzi di puzzle veri, scansionati uno a uno, che un simulatore sparge
su un tavolo e fotografa con prospettiva, ombre e riflessi. Con le foto di un tavolo vero può andare peggio.

Sui tavoli finti da 1000 pezzi ne mette al posto giusto fra 998 e 1007, e quelli incerti li lascia fuori invece di
sbagliarli. Va peggio con le grandi zone tutte dello stesso colore e quando manca una buona parte dei pezzi: lì qualche
pezzo dato per sicuro può essere sbagliato. I pezzi si trovano bene anche in foto vere, ma un puzzle vero intero, dalla
scatola alla fine, non è ancora stato provato.

## Com'è fatto

Python 3.12 per i conti e il server, HTML e JavaScript senza framework per le pagine, una finestra di sistema
(WebView2 su Windows, WebKit su Mac) per mostrarle. Gli accordi fra le parti, l'API e i formati sono in
[docs/contratto.md](docs/contratto.md).

**Dalle foto alla soluzione** (`incastro/`)

| Modulo | Che cosa fa |
|---|---|
| `pezzi.py`, `occhio.onnx` | trova i pezzi in una foto, su qualsiasi tavolo, con una piccola rete neurale allenata su tavoli finti (`prove/allena.py`), e ne segue il bordo sotto il pixel |
| `mosaico.py` | unisce le foto in un solo piano e ricava da dove è stata scattata ognuna |
| `raccolta.py` | l'elenco dei pezzi, ognuno una volta sola, con numero, bordo e ritaglio |
| `forma.py` | angoli e lati di ogni pezzo, e quanto due lati combaciano |
| `colore.py` | quanto continuano i colori fra due pezzi vicini |
| `riferimento.py` | dagli angoli segnati sulla figura alla griglia delle caselle |
| `confronto.py` | quanto ogni pezzo somiglia a ogni casella, in quattro rotazioni |
| `solutore.py` | mette ogni pezzo nella sua casella |
| `soluzione.py` | tiene insieme i passi qui sopra: posto, sicurezza e ordine dei pezzi |
| `riconosci.py` | «che pezzo è?»: ritrova i pezzi già numerati in una foto nuova |

**L'app** (`incastro/`)

| Modulo | Che cosa fa |
|---|---|
| `__main__.py` | l'avvio: server e finestra |
| `server.py` | le pagine e l'API |
| `difese.py` | chi può entrare: chiave, provenienza, solo questo computer dove serve |
| `eventi.py` | le notizie in diretta alle pagine aperte |
| `rete.py` | le porte, l'indirizzo sulla rete di casa e il codice QR per il telefono |
| `motore.py` | il lavoro in sottofondo: guarda le foto appena arrivano, unisce, risolve |
| `lavoro.py` | divide i conti fra più processi a bassa priorità |
| `progetto.py` | un puzzle su disco |
| `esempio.py`, `esempio/` | un puzzle già fotografato, per provare l'app senza avere mille pezzi sul tavolo |
| `guida.py` | il montaggio: che pezzo adesso, e che fare quando non entra |
| `tavolo.py`, `montaggio.py`, `disegni.py` | le immagini del tavolo e del puzzle ricomposto, a tessere |
| `stampa.py` | la guida in PDF: mappa coi numeri, tavolo a riquadri, indice, ordine |
| `claude.py`, `aiutante.py` | lanciano Claude Code e gli danno i compiti |
| `mcp.py`, `strumenti.py`, `viste.py` | gli strumenti e le immagini con cui Claude guarda e corregge |
| `web/` | le pagine: `app.js` e `nucleo.js` la base, `mappa.js` il visore, `fasi/` le schermate, `telefono.*` |

## Avviarla in sviluppo

Serve [uv](https://docs.astral.sh/uv).

```
uv sync
uv run python -m incastro                                           # con la sua finestra
uv run python -m incastro --senza-finestra --porta 0                # solo il server: scrive l'indirizzo da aprire
```

I puzzle stanno in `%LOCALAPPDATA%\Incastro` (su Mac in `~/Library/Application Support/Incastro`), insieme a
`incastro.log`, dove resta scritto quello che va storto. Con `--cartella`, o con la variabile `INCASTRO_CASA`, si usa
un'altra cartella.

## Provare le parti

```
uv run pytest                                                       # i controlli automatici
uv run python -m prove.turno python -m prove.prova_soluzione cervo12   # dalle foto finte alla soluzione, con i voti
uv run python -m prove.finto_server --porta 8520 --cartella <cartella con dentro puzzle/>   # solo le pagine
```

Le prove in `prove/` misurano un passo alla volta contro la risposta giusta (`prova_pezzi`, `prova_mosaico`,
`prova_raccolta`, `prova_lati`, `prova_soluzione`, `prova_riconosci`, `prova_motore`, `prova_esempio`); in cima a ogni
file c'è come si lancia. Sono pesanti: `prove.turno` ne fa girare una sola alla volta, aspetta che il
computer sia libero e non le lascia usare più di un quarto del processore e 10 GB di memoria.

I dati di `prove/` stanno fuori dal progetto, nella cartella `incastro-prove` accanto a questa:

- i pezzi scansionati e le loro soluzioni vengono da
  [byWulf/jigsawlutioner-cli](https://github.com/byWulf/jigsawlutioner-cli) (Michael Wolf, licenza MIT); con quei pezzi
  `prove/tavolo.py` disegna i tavoli e li fotografa;
- le poche foto di un tavolo vero, senza la soluzione, vengono da
  [bminaiev/jigsaw-puzzle-solver](https://github.com/bminaiev/jigsaw-puzzle-solver), che non ha una licenza scritta:
  servono a provare e non si danno ad altri.

Il puzzle di esempio dentro l'app è inventato: la figura è generata sul computer con Stable Diffusion XL, i pezzi e le
foto li disegna `test/finto.py`.

## Impacchettarla

**Windows**

```
powershell -ExecutionPolicy Bypass -File impacchetta\windows.ps1
```

Fa tutto da zero in un ambiente suo: il programma con PyInstaller, un controllo del programma appena fatto (processi
figli, foto, PDF, pagine, ricerca dei pezzi) e lo zip con l'installatore, in `dist/`. Ci vogliono da uno a tre minuti e
circa 900 MB, che poi si possono cancellare.

Chi lo riceve estrae lo zip e apre «Installa Incastro»: il programma va in `%LOCALAPPDATA%\Programs\Incastro`, senza
diritti di amministratore, e si toglie da «App installate», dove chiede se cancellare anche i puzzle. Su questo computer
basta, senza domande:

```
powershell -ExecutionPolicy Bypass -File dist\Incastro-0.1.0-windows\installa.ps1 -Zitto
```

Quando si collega il telefono, Windows chiede se Incastro può usare la rete: va premuto «Consenti». Chi chiude la domanda
senza permetterlo non viene più interrogato, e l'app gli dice dove rimediare. Il programma non tocca mai le regole da
solo.

**Mac**

```
zsh impacchetta/mac.sh
```

Stessa ricetta, `Incastro.app` senza firma di Apple. Non è ancora stata provata.

L'icona la disegna `impacchetta/icona.py`; i caratteri del PDF li ricava `impacchetta/caratteri.py`.

## Di altri

- Carattere [Rubik](https://github.com/googlefonts/rubik), licenza SIL Open Font 1.1.
- Icone [Phosphor](https://phosphoricons.com), licenza MIT.
- Le licenze delle librerie finiscono nel pacchetto, in `_internal/licenze`. `pillow-heif`, che apre le foto
  dell'iPhone, contiene x265 (GPL 2): chi distribuisce il pacchetto deve tenerne conto.
