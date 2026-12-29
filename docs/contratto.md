# Incastro: accordi fra le parti

Incastro è un'app per computer (Windows prima di tutto, poi Mac) con una pagina per il telefono.
Si dà la figura del puzzle finito, si fotografano i pezzi sul tavolo (anche in tante foto), e l'app:
unisce le foto in una sola immagine ad altissima risoluzione, numera i pezzi, trova dove va ognuno e
guida il montaggio pezzo per pezzo. Claude Code (Opus 5.6, col programma `claude` già installato e
l'abbonamento dell'utente) legge la scatola, controlla i pezzi dubbi, corregge e risponde in chat.

Chi la usa parla italiano, non è un tecnico e ha davanti un tavolo con mille pezzi.

## Regole per chi lavora qui in parallelo

- Cartella: `C:\Users\fra\Documents\incastro`. Python: `.venv/Scripts/python.exe` (3.12), sempre con
  `PYTHONIOENCODING=utf8`. Niente nuove dipendenze senza motivo forte: se serve, `uv add` e dirlo.
- **Tocca solo i file assegnati a te.** Se per il tuo lavoro serve una modifica altrove, falla solo se è
  piccola e ovvia (un baco), e scrivila nel resoconto; se è grossa, chiedila nel resoconto.
- **Prove pesanti a turno.** Tutto ciò che apre foto, lancia processi o usa più di 1 GB passa da
  `.venv/Scripts/python.exe -m prove.turno python -m ...`, anche i server veri che risolvono e gli script di passaggio:
  una prova alla volta su tutto il computer, con un tetto a processore e memoria. Mai più prove insieme, mai fuori da lì:
  il 29/12/2026 così si è bloccato il computer.
  Il computer è quello di lavoro dell'utente: VS Code non deve mai bloccarsi. Mai chiudere processi che
  non hai lanciato tu, mai `taskkill` per nome.
- File temporanei solo in `C:\Users\fra\AppData\Local\Temp\claude\s\377019166603\scratchpad\<tuo nome>\`.
- I dati di prova stanno in `C:\Users\fra\Documents\incastro-prove` (fuori dal repo: mai copiarli dentro).
- Commit piccoli, in italiano, solo dei tuoi file (`git add <file>` e `git commit -m "..." -- <file>`), poi
  `git push`. Se `index.lock` esiste, riprova dopo un secondo. Ultima riga del messaggio:
  `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Mai segreti, mai `git rebase`, mai `--force`.
- Non toccare Kanbo e non pubblicare niente: lo fa chi coordina.
- Codice come quello che c'è: nomi e commenti in italiano, docstring brevi che dicono il perché, righe fino
  a 110, `ruff check` pulito. Niente commenti che raccontano la modifica fatta.
- Testi dell'app: italiano semplice, frasi corte, niente gergo, niente trattini lunghi, niente punti
  esclamativi a raffica. Ogni errore dice che cosa fare.
- Onestà: nel resoconto scrivi che cosa hai provato davvero, con i numeri, e che cosa no.

## Chi fa cosa

| Parte | File |
|---|---|
| server | `server.py`, `difese.py`, `eventi.py`, `rete.py`, `__main__.py`, `lavoro.py` (e i ritocchi necessari a `motore.py`, `progetto.py`, `guida.py`) |
| claude | `strumenti.py`, `aiutante.py`, `viste.py`, `claude.py`, `mcp.py` |
| mappa | `web/mappa.js` |
| ingresso | `web/inizio.js`, `web/fasi/figura.js`, `web/fasi/foto.js` e i CSS accanto |
| soluzione | `web/fasi/soluzione.js`, `web/fasi/montaggio.js`, `web/claude.js` e i CSS accanto |
| telefono | `web/telefono.html`, `web/telefono.js`, `web/telefono.css` |
| ritaglio | `pezzi.py`, la funzione `giudizio` di `motore.py`, `prove/prova_pezzi.py` |
| conti | `forma.py`, `mosaico.py`, `raccolta.py`, `confronto.py`, `riferimento.py`, `solutore.py`, `soluzione.py`, `colore.py` |
| test | `test/` |
| pacchetto | `impacchetta/`, `README.md`, `stampa.py`, icona |
| coordinamento | `web/index.html`, `web/app.js`, `web/ossatura.css`, `web/stile.css`, `web/nucleo.js`, `web/icone.js`, `docs/`, `riconosci.py`, `esempio.py` |

## Numeri

- I **pezzi** per chi usa l'app partono da 1, nell'ordine di lettura sul tavolo. Nel codice Python gli
  indici partono da 0 (`numero = indice + 1`).
- **Il numero vale finché il pezzo resta dov'era nella foto.** Chi usa l'app lo deve sapere prima di fotografare: dopo le foto
  i pezzi non si spostano, se non per metterli nel puzzle. Se il tavolo è piccolo si lavora a vassoi: ogni vassoio fotografato
  per conto suo e lasciato com'è. Se qualcosa si sposta c'è `riconosci`.
- Le **caselle** del puzzle finito partono da 0, per righe, da in alto a sinistra: `casella = riga * colonne + colonna`.
  Nei testi si scrive «riga 3, colonna 12», contando da 1.
- `giro`: quale lato del pezzo sta in alto (0..3). `sicurezza`: 0 vuota, 1 dubbio, 2 probabile, 3 sicuro.

## API

Tutto sulla stessa origine. Ogni richiesta porta la chiave: cookie `incastro`, oppure intestazione
`X-Chiave`, oppure `?k=` (la prima apertura, che mette il cookie). Gli errori sono
`{"errore": "frase per l'utente"}` con stato 4xx/5xx.

| Metodo e percorso | Corpo | Risposta |
|---|---|---|
| `GET /api/stato` | | `{versione, nuova: {versione, pagina} o null, puzzle: [Scheda], claude: {trovato, versione, accesso, piano, errore, comando}, rete: Rete, impostazioni: {claude_da_solo, avvisa_versioni}, telefoni: n, esempio: bool}` |
| `POST /api/impostazioni` | `{claude_da_solo?: bool, avvisa_versioni?: bool, versione_saltata?: "0.2.0"}` | come `/api/stato` |
| `POST /api/telefono` | `{acceso: bool, puzzle?}` | `Rete` (apre la porta sulla rete di casa solo quando serve: è lì che Windows chiede il permesso) |
| `POST /api/puzzle` | `{nome?}` | `Puzzle` |
| `POST /api/esempio` | `{}` | `Puzzle` nuovo con la figura e le foto del puzzle di esempio (404 se l'app non lo contiene: allora `stato.esempio` è no) |
| `GET /api/puzzle/{id}` | | `Puzzle` |
| `PATCH /api/puzzle/{id}` | `{nome}` | `Puzzle` |
| `DELETE /api/puzzle/{id}` | | `{ok: true}` |
| `POST /api/puzzle/{id}/figura` | i byte dell'immagine | `Puzzle` (parte da sola la lettura di Claude) |
| `PUT /api/puzzle/{id}/figura` | `{angoli?, dichiarati?, righe?, colonne?}` | `Puzzle` |
| `GET /api/puzzle/{id}/figura.jpg` | | l'immagine |
| `POST /api/puzzle/{id}/foto` | i byte di una foto, intestazione `X-Nome` (codificata con encodeURIComponent) | `{foto: Foto}`; 409 come sotto |
| `DELETE /api/puzzle/{id}/foto/{foto}` | | `Puzzle`; a montaggio iniziato, come l'aggiunta, risponde 409 `{errore, conferma: true}` finché non si ripete con `?conferma=1` (i pezzi prendono numeri nuovi e il montaggio riparte da capo) |
| `GET /api/puzzle/{id}/foto/{foto}.jpg`, `.mini.jpg` | | la foto, la miniatura |
| `GET /api/puzzle/{id}/foto/{foto}.json` | | `{larghezza, altezza, pezzi: [{p: [x,y,...], tagliato, attaccato}]}` |
| `POST /api/puzzle/{id}/risolvi` | `{}` | `Puzzle` |
| `POST /api/puzzle/{id}/ferma` | `{}` | `Puzzle` |
| `GET /api/puzzle/{id}/tavolo.json` | | `Scena` del tavolo |
| `GET /api/puzzle/{id}/montato.json` | | `Scena` del puzzle finito |
| `GET /api/puzzle/{id}/{strato}/{livello}/{x}_{y}.jpg` | strato: `tavolo`, `montato`, `figura` | una tessera |
| `GET /api/puzzle/{id}/anteprima.jpg` | | la figura in piccolo (900 punti): dopo la soluzione ha i tagli dei pezzi, a colori quelli già messi e spenti gli altri |
| `GET /api/puzzle/{id}/pezzo/{numero}.png` | `?px=300` | il pezzo da solo, sfondo trasparente, girato come sul tavolo |
| `GET /api/puzzle/{id}/tavolo.jpg` | | l'immagine unica intera (scaricamento) |
| `GET /api/puzzle/{id}/mappa.pdf` | | la guida da stampare (scaricamento: il link va senza `target`, che dalla finestra aprirebbe il browser, dove la chiave non c'è) |
| `POST /api/puzzle/{id}/montaggio` | `{azione, casella?, caselle?, modo?}` | `{puzzle: Puzzle, cambiate: [casella]}` |
| `POST /api/puzzle/{id}/riconosci` | i byte di una foto nuova, di uno o più pezzi | `{larghezza, altezza, pezzi: [{p, c, n, s, casella, g}]}` (pochi secondi) |
| `POST /api/puzzle/{id}/claude` | `{testo}` oppure `{compito: "scatola" \| "controllo"}` | `Puzzle` |
| `POST /api/puzzle/{id}/claude/ferma` | `{}` | `Puzzle` |
| `GET /api/eventi` | | flusso SSE |
| `POST /api/finestra` | `{}` | `{finestra: bool}`: porta avanti la finestra. La usa una seconda copia dell'app, che poi si chiude |
| `POST /mcp`, `POST /mcp/{id}` | MCP, `Authorization: Bearer` | strumenti per Claude, solo da questo computer |

`riconosci` risponde a «che pezzo è?»: durante il montaggio i pezzi si spostano, e il numero vale solo per il posto in cui
stavano. Si fotografa quello che si ha in mano (o un mucchietto sparso) e ogni pezzo riprende il suo numero. `p` e `c` sono in
punti di quella foto (già dritta secondo l'EXIF, larga `larghezza`), `n` null se non è fra i pezzi numerati, `s` 3 sicuro o 1
dubbio, `casella` null se quel pezzo non ha un posto, `g` di quanti gradi orari va girato rispetto a come sta in quella foto.
Nel server: `riconosci.in_foto(puzzle, motore, dati) -> dict`.

`azione` del montaggio: `messo`, `tolto`, `non_entra` (vieta quel pezzo lì e ricalcola: qualche secondo),
`salta` (non lo trovo: torna alla fine), `ordine` con `modo: "bordo" | "righe"`, `azzera`.

### Puzzle

```json
{
  "id": "6ca102ec", "nome": "Il cervo magico", "creato": 1798502714.2, "aggiornato": 1798502744.6,
  "figura": null,
  "foto": [], "raccolta": null, "soluzione": null,
  "montaggio": {"ordine": "bordo", "messi": [0, 1], "saltati": [], "prossima": 2, "seguenti": [3, 4], "fatti": 2, "totale": 1008},
  "claude": {"stato": "fermo", "compito": null, "messaggi": []},
  "lavoro": null
}
```

- `figura`: `{url, larghezza, altezza, angoli: [[x,y] x4], da, dichiarati, titolo, marca, righe, colonne}`. Angoli in
  punti dell'immagine: alto-sinistra, alto-destra, basso-destra, basso-sinistra **della figura vista dritta**.
  `da`: `prova` (appena caricata), `claude`, `mano`. `righe` e `colonne` solo se l'utente le ha imposte.
- `foto[]`: `{id, nome, larghezza, altezza, stato, pezzi, tagliati, lato, nitidezza, avviso, mini, url}`.
  `stato`: `attesa`, `analisi`, `pronta`, `errore`. `avviso`: frase da mostrare, o null.
- `raccolta`: `{stato, pezzi, bordo, gruppi, avvisi: {tagliato: 8, attaccato: 51}, larghezza, altezza, casella, versione, errore}`.
  `stato`: `in corso`, `pronta`, `errore`, `fermato`. Parte da sola 2,5 secondi dopo l'ultima foto.
- `soluzione`: `{stato, righe, colonne, messi, sicuri, probabili, dubbi, vuote, avanzati, angoli, figura_riconosciuta,
  versione, errore}`. `figura_riconosciuta` no: la figura non combacia coi pezzi e contano quasi solo gli incastri.
- `montaggio`: `messi` e `saltati` sono caselle; `prossima` è la casella da fare adesso (null = finito);
  `seguenti` le 12 dopo quella.
- `claude`: `stato` `fermo` o `al lavoro`; `compito` `scatola`, `controllo`, `chat` o null;
  `messaggi[]`: `{id, da: "tu" | "claude" | "app", testo, quando, azioni: [frasi brevi], pezzi: [numeri]}`.
- `lavoro`: `{tipo: "foto" | "raccolta" | "soluzione", testo, quota: 0..1, iniziato}` o null.

`Rete`: `{acceso, indirizzo, telefono, qr, avviso}`: `telefono` è l'indirizzo completo da aprire (`http://192.168.1.36:8377/t?k=...`, e in fondo
`#/p/<id>` se si è detto quale puzzle),
`qr` lo stesso come SVG, `avviso` una frase se qualcosa può impedire il collegamento (per esempio una VPN accesa).
`claude.comando`: la riga da incollare in un terminale per dare il puzzle a una sessione qualsiasi di Claude Code;
c'è solo nelle risposte a questo computer, mai al telefono.

`claude_da_solo` (di partenza sì): Claude legge la scatola appena arriva la figura e controlla i pezzi dubbi appena il
puzzle è risolto, senza che nessuno lo chieda. Se è no, lo fa solo a richiesta.

`Scheda` (elenco iniziale): `{id, nome, aggiornato, figura: url | null, pezzi, fatti, totale, fase}` con `fase`:
`figura`, `foto`, `soluzione`, `montaggio`, `finito`.

### Scena

```json
{
  "larghezza": 10317, "altezza": 7187, "livelli": 6, "tessera": 512, "casella": 135,
  "pezzi": [{"n": 1, "c": [626, 326], "p": [561, 208, 567, 206], "avviso": {"tipo": "tagliato", "testo": "..."}}]
}
```

Livello 0 = piena risoluzione, ogni livello dimezza. Le coordinate sono punti del livello 0. `p` è la sagoma
(x, y, x, y...), `c` il centro. La scena del puzzle finito ha `righe`, `colonne`, `avanzati: [numeri]` e, al posto di
`pezzi`, `caselle: [{c, p, n, s, g}]` in ordine di casella: `n` numero del pezzo (manca se vuota), `s` sicurezza,
`g` di quanti gradi va girato in senso orario rispetto a come sta sul tavolo. `montato` (i pezzi fotografati) e
`figura` (la stampa) hanno le stesse coordinate: si può passare dall'uno all'altra senza che niente si muova.

### Eventi

`GET /api/eventi` manda `data: {json}`:

- `{"tipo": "puzzle", "puzzle": id}`: qualcosa è cambiato, rileggi il `Puzzle`.
- `{"tipo": "lavoro", "puzzle": id, "lavoro": {...} | null}`: avanzamento, più volte al secondo.
- `{"tipo": "claude", "puzzle": id, "evento": "avvio" | "testo" | "pensiero" | "azione" | "fine", "testo": "..."}`:
  che cosa sta facendo Claude, in parole semplici («Guarda la zona riga 3, colonna 12»).
- `{"tipo": "elenco"}`: la lista dei puzzle è cambiata.
- `{"tipo": "stato"}`: è cambiato qualcosa in `/api/stato` (Claude, rete, impostazioni).
- `{"tipo": "telefoni", "collegati": n}`.

## Fra i moduli Python

Il server non sa niente di Claude, l'aiutante non sa niente di HTTP. Si parlano così:

```python
# aiutante.py (parte claude)
class Aiutante:
    def __init__(self, archivio: Archivio, motore: Motore, evento: Callable[[str, dict], None]): ...
    indirizzo_mcp: str = ""     # lo mette il server quando conosce la porta: "http://127.0.0.1:8377/mcp"
    chiave: str = ""            # chiave Bearer per /mcp, diversa da quella della pagina: la mette il server
    da_solo: bool = True        # impostazione claude_da_solo: la mette il server
    def stato(self) -> dict: ...        # {trovato, versione, accesso, piano, errore, comando}; risponde subito:
                                        # il controllo vero gira in sottofondo e quando cambia manda evento("stato", {})
    def chiedi(self, puzzle: Puzzle, compito: str, testo: str = "") -> None: ...   # in sottofondo; NonPronto se non si può
    def ferma(self, puzzle: Puzzle) -> None: ...
    def figura_cambiata(self, puzzle: Puzzle) -> None: ...          # il server la chiama dopo una figura nuova
    def lavoro_finito(self, puzzle: Puzzle, tipo: str) -> None: ... # collegata a motore.finito
    def chiudi(self) -> None: ...

# strumenti.py (parte claude)
def crea(archivio: Archivio, motore: Motore, aiutante: Aiutante) -> ServerMCP: ...
# il server controlla chiave e provenienza, poi: await mcp.gestisci(richiesta, puzzle=id_oppure_None)

# stampa.py (parte pacchetto)
def guida(puzzle: Puzzle, uscita: Path) -> None: ...        # scrive il PDF; NonPronto se il puzzle non è risolto

# disegni.py (parte server)
def anteprima(puzzle: Puzzle, lato: int = 900) -> bytes: ...

# motore.py: due ganci. `finito` lo collega il server, `occhio` l'aiutante
motore.finito(puzzle, tipo)                                 # un lavoro è finito bene: "foto", "raccolta", "soluzione"
motore.occhio(puzzle, U) -> U                               # corregge i costi con quello che Claude ha visto

# esempio.py (coordinamento): i file stanno in incastro/esempio/ e vanno anche nel pacchetto
def disponibile() -> bool: ...
def crea(archivio: Archivio) -> Puzzle: ...                 # come un puzzle appena fotografato: poi si analizza come gli altri
```

L'app si accende così (nelle prove la rete finta 127.0.0.2, se no Windows chiede il permesso all'utente):

```python
app = server.crea(cartella, indirizzo_rete="127.0.0.2", aiutante=Finto)     # tutto è in app.state.servizio; per TestClient
with server.Server(app, porta=0) as s: ...                                  # in ascolto davvero: s.indirizzo, s.apertura
# oppure:  INCASTRO_RETE=127.0.0.2 python -m incastro --senza-finestra --porta 8400 --cartella <cartella>
```

`evento(tipo, dati)` si può chiamare da qualsiasi thread: ci pensa il server a portarlo alle pagine aperte.
Le funzioni pesanti (`motore.ricalcola`, `motore.caldo`, `viste.*`, `anteprima`) si chiamano fuori dal ciclo asincrono
(`run_in_threadpool`).

## Pagina

`/` è la pagina del computer (`web/index.html`), `/t` quella del telefono (`web/telefono.html`), `/web/...` i file.
Percorsi della pagina: `#/` elenco, `#/p/<id>/figura`, `/foto`, `/soluzione`, `/montaggio`.

Niente framework e niente passaggi di costruzione: moduli ES, CSS a mano, tutto servito dall'app (nessuna
risorsa da internet: deve andare anche senza rete). Prima di scrivere una schermata leggere per intero `web/stile.css`
(colori, carattere, bottoni, campi, `numero`, `stato`, `nota`, `banco`, `scena`, `pannello`, `attrezzi`, `al-centro`),
`web/nucleo.js` (`h`, `icona`, `bottone`, `numeroPezzo`, `avanzamento`, `api`, `avviso`, `guaio`, `dialogo`, `conferma`,
`conta`, `plurale`, `posto`, `quando`) e `web/app.js` (testata, fasi, pannello di Claude, telefono): si usano quelli, non
se ne inventano altri. Le icone sono in `web/icone.js` (Phosphor, licenza MIT, nomi italiani): se ne manca una si prende
da lì e si aggiunge.

Il senso dei colori: il blu della penna è ciò che si preme; il giallo del segnale sta solo sulle foto e indica una cosa
alla volta, quella da guardare adesso; attorno alle foto il fondo è scuro e neutro; il resto è il cartone grigio
azzurro del dorso dei pezzi. I numeri dei pezzi si scrivono sempre con `numeroPezzo`.

Ogni schermata è un modulo con `export function monta(radice, ctx)` che riempie `radice` e restituisce
`{aggiorna(puzzle), smonta()}`. `aggiorna` arriva subito dopo `monta` e poi a ogni cambiamento: non deve ricostruire tutto
né far perdere la posizione o quello che si sta scrivendo. Il suo CSS sta nel file accanto (stesso nome, già collegato in
`index.html`) e ogni regola comincia con la classe della schermata: `.s-inizio`, `.s-figura`, `.s-foto`, `.s-soluzione`,
`.s-montaggio`, `.pannello-claude`.

`ctx` ha: `puzzle` e `stato` (sempre gli ultimi), `base`, `get/post/put/del/carica` relative al puzzle (se la risposta è un
`Puzzle` la pagina si aggiorna da sola), `scena('tavolo' | 'montato')`, `strato(nome, scena)` pronto per la mappa,
`pezzo(n, px)` l'indirizzo del ritaglio, `vai(fase)`, `su('lavoro' | 'claude' | 'evidenzia', fn)` che si toglie da solo,
`evidenzia([numeri])`, `chiedi(testo)`, `telefono()`. Gli avanzamenti arrivano solo con `su('lavoro')`; `aggiorna` arriva
quando un lavoro comincia o finisce. L'elenco iniziale riceve invece `{stato, api, telefono}` e `aggiorna(stato)`.

Se per arrivare a una fase manca qualcosa la schermata si apre lo stesso e dice che cosa manca e dove farlo.

### Mappa

`web/mappa.js`, il visore di immagini enormi usato da tutte le schermate:

```js
import { Mappa } from '/web/mappa.js';
const m = new Mappa(elemento, {
  larghezza, altezza,                       // punti del livello 0: sono le coordinate di tutto
  strati: [{ id: 'tavolo', url: (liv, x, y) => '...', livelli, tessera, opacita: 1 }],
  etichetta: 'I pezzi sul tavolo',          // che cosa si vede, per chi usa un lettore di schermo
  massimo: 4,                               // quanti punti di pagina può valere un punto dell'immagine
});
m.forme([{ id, p, c, testo }]);             // sagome cliccabili con etichetta (il numero) che appare quando c'è spazio
m.aspetto(f => ({ bordo, spessore, riempi, testo, coloreTesto, sopra }));  // null = niente
m.ridisegna();                              // quando cambia quello da cui dipende `aspetto`
m.opacita('figura', 0.4);                   // passa piano al valore nuovo; con `false` come terzo, subito
m.maschera('montato', insiemeDiId | null);  // quello strato si vede solo dentro queste sagome (al massimo tre strati)
m.velo(insiemeDiId | null, forza = 0.55);   // scurisce tutto tranne queste sagome
m.inquadra({ ids: [12], margine: 1.5, anima: true });   // margine in "larghezze della sagoma"; { tutto: true } per tutto
m.avvicina(1.6);                            // per i bottoni + e -: sotto 1 allontana
m.bordi({ sopra, destra, sotto, sinistra });            // punti coperti da pannelli: si centra in quello che resta
m.aggiorna({ id: 'montato', url });         // immagini nuove: le vecchie restano finché arrivano
m.vista;                                    // { x, y, scala, larghezza, altezza }: dove si sta guardando
m.schermo(x, y); m.punto(sx, sy);           // dal punto dell'immagine a quello della tela, e ritorno
const smetti = m.su('tocca', ({ id, x, y, sx, sy }) => {});  // id null se si tocca il vuoto; anche 'sopra' e 'vista'
m.distruggi();
```

Trascinare sposta, rotella e pizzico ingrandiscono, doppio tocco avvicina, frecce e +/- da tastiera, 0 per
vedere tutto, Invio per scegliere la sagoma al centro. Deve restare fluida con mille sagome, anche su un telefono
di qualche anno fa.

- `aspetto` si chiede per tutte le sagome dopo `forme`, `aspetto` e `ridisegna`, mai mentre ci si muove. I colori
  sono quelli del CSS, anche `var(--segno)`. `testo` prende il posto di quello della sagoma, `false` lo toglie.
  `sopra` disegna quella sagoma dopo le altre; i numeri restano sopra a tutto.
- `spessore` è in punti di pagina e non cambia ingrandendo. Solo quando i pezzi sono molto piccoli (meno di 22 punti
  di lato) i contorni si assottigliano, perché li coprirebbero: quelli con `sopra` restano interi.
- `inquadra`, `velo` e `maschera` si possono chiamare anche prima di `forme`. L'inquadratura chiesta resta vera se la
  finestra cambia misura, finché qualcuno non sposta la mappa.
- Una foto intera, senza tessere: `{ id, url: () => '...', livelli: 1, tessera: Math.max(larghezza, altezza) }`.
- `m.tetto` è quanta memoria si tengono le tessere, in byte: 220 MB sul computer, 100 dove si usa il dito.
