<p align="center"><img src="impacchetta/icona/incastro.png" width="112" alt=""></p>

<h1 align="center">Incastro</h1>

<p align="center"><b>Fotografi i pezzi di un puzzle da mille. Incastro ti dice dove va ognuno, e te li fa mettere uno alla volta.</b></p>

<p align="center">
<a href="https://apps.diluxon.it/incastro/">Scarica per Mac</a>
 · Windows in arrivo · gratis · in italiano · <a href="#in-english">in English</a>
</p>

![Il montaggio: a sinistra il pezzo da prendere, cerchiato in giallo sul tavolo; a destra il punto del puzzle dove va; sotto il suo numero, 363, e di quanto girarlo](docs/immagini/montaggio.webp)

Rovesci la scatola sul tavolo, fotografi i pezzi col telefono e l'app dà un numero a ognuno, capisce in che punto del
disegno va e ti guida: prendi il 363, giralo un po' a sinistra, mettilo lì. Gira tutto sul tuo computer, senza account.

## Come funziona

**1. La figura.** Fotografi il coperchio della scatola e segni i quattro angoli del disegno.

**2. Le foto.** Spargi i pezzi staccati e a faccia in su, e li fotografi dall'alto. Per mille pezzi una foto non basta: ne
scatti una dozzina che si sovrappongono un po', e l'app le unisce in una sola immagine. Qui sotto 12 foto ne sono
diventate una da 77 megapixel, con 1007 pezzi numerati.

![Le foto: tutto il tavolo in una sola immagine, con accanto le singole foto e quanti pezzi si vedono in ognuna](docs/immagini/foto.webp)

**3. La soluzione.** L'app confronta la forma degli incastri, i colori dei pezzi vicini e la figura della scatola. Poi ti
dice di quali pezzi è sicura e quali sono dubbi, e un posto lo lascia vuoto piuttosto che tirare a indovinare.

![La soluzione: il puzzle ricomposto con le foto dei pezzi, e accanto quanti sono sicuri, quasi sicuri, dubbi, vuoti e avanzati](docs/immagini/soluzione.webp)

**4. Il montaggio.** Un pezzo alla volta: dove prenderlo, di quanto girarlo, dove metterlo. Se non entra lo dici, e l'app
ci ripensa. Se un pezzo si è spostato lo fotografi, e lei ti dice qual è. Chi preferisce la carta stampa la guida in PDF.

**Col telefono.** Inquadri un codice sullo schermo e il telefono diventa la macchina fotografica, poi la guida da tenere
accanto al tavolo. Non si installa niente: è una pagina che arriva dal tuo computer, in Wi-Fi.

<p align="center"><img src="docs/immagini/telefono.webp" width="270" alt="La guida sul telefono: il numero del pezzo, di quanto girarlo, dove sta sul tavolo e i tasti Messo, Non entra, Non lo trovo"></p>

**Senza un puzzle sottomano.** Dentro c'è un esempio da 1000 pezzi già fotografato: si preme un tasto e si vede tutto il
giro.

## L'aiuto di Claude, per chi lo vuole

Se sul computer c'è [Claude Code](https://code.claude.com/docs/en/overview), Incastro può usarlo come un secondo paio
d'occhi. Trova gli angoli del disegno e legge il numero dei pezzi sulla scatola, riguarda da vicino i pezzi dubbi e
risponde alle domande sul puzzle.

![Il pannello di Claude accanto alla soluzione: risponde alla domanda «Da dove conviene cominciare?» coi numeri dei pezzi](docs/immagini/claude.webp)

- È facoltativo. Senza Claude l'app fa tutto il resto, e gli angoli della scatola li segni tu.
- Incastro lancia il programma `claude` che hai installato tu, con il tuo accesso: quello che consuma va sul tuo account.
- Le immagini che Claude guarda vanno ad Anthropic. Un interruttore gli impedisce di lavorare senza che glielo chiedi.

Incastro è un progetto indipendente: Anthropic non l'ha fatto, non lo approva e non c'entra.

## Quanto ci azzecca

Le misure sono su tavoli simulati, dove la risposta giusta si conosce. Un programma sparge i pezzi su un tavolo e lo
fotografa con prospettiva, ombre e riflessi.

| Il puzzle | Pezzi al posto giusto | Sbagliati | di cui dati per sicuri |
|---|---|---|---|
| 1008 pezzi veri scansionati, 12 foto | 1007 su 1007 | 0 | 0 |
| 1008 pezzi veri di un altro puzzle, 20 foto | 1006 su 1006 | 0 | 0 |
| Lo stesso, con 50 pezzi persi | 957 su 957 | 0 | 0 |
| 500 pezzi veri di un'altra marca, quasi tutti bianchi e neri | 498 su 500 | 0 | 0 |
| L'esempio dentro l'app, tutto disegnato al computer, 12 foto | 998 su 1007 | 0 | 0 |
| Il secondo, con 200 pezzi di cielo tutto uguale | 809 su 1006 | 178 | 0 |
| Il secondo, con solo 6 pezzi su 10 | 567 su 604 | 25 | 4 |

I pezzi che mancano al conto l'app li lascia fuori. L'esempio, dalle foto alla soluzione, chiede poco più di un minuto sia su
un PC con un Ryzen 7 7700 sia su un MacBook Pro con M2 Pro: apposta usa solo una parte del processore, così intanto il
computer resta libero.

Va peggio dove il disegno è tutto dello stesso colore, e lì lo dice: quei pezzi restano fra i dubbi. E va peggio quando ne
mancano tanti: in quel caso anche qualcuno dato per sicuro può essere sbagliato.

**Che cosa manca da provare:** un puzzle vero intero, dalla scatola all'ultimo pezzo. Con foto di tavoli veri abbiamo
controllato solo che i pezzi si trovino. Se ci provi, [racconta com'è andata](https://github.com/frank9615/incastro/issues).

## Che cosa esce dal computer

- **Foto e puzzle** restano in una cartella del tuo computer. Non c'è un account e non si raccolgono statistiche.
- **Il telefono** parla solo col computer, sulla rete di casa, e la pagina si apre solo con la chiave che sta nel codice.
- **Claude**, se lo usi, manda ad Anthropic le immagini che guarda e quello che gli scrivi.
- **Le versioni nuove:** una volta al giorno l'app chiede al sito qual è l'ultima, senza mandare niente di tuo. Si spegne
  in fondo alla prima pagina.

## Installarla

- **Mac** con chip Apple e macOS 15 o successivo.
- **Windows** 10 o 11, a 64 bit: l'installatore è in arrivo. Intanto si costruisce da qui, vedi «Gli installatori».
- Meglio con 16 GB di memoria: mentre guarda mille pezzi l'app ne usa circa 5.

Si scarica da [apps.diluxon.it/incastro](https://apps.diluxon.it/incastro/), oppure dalle
[Release](https://github.com/frank9615/incastro/releases) di questa pagina. Alla prima apertura macOS la
blocca, perché Apple non l'ha ancora controllata: nella pagina di download c'è come andare avanti.

## In English

Incastro (Italian for "interlock") helps you put together jigsaw puzzles of about a thousand pieces. You photograph the box
and the loose pieces on the table, in as many shots as you need. The app stitches the photos into one image, finds and
numbers every piece, works out where each one goes from its shape, its colours and the picture on the box, and then guides
you piece by piece, on the computer or on your phone. Everything runs on your computer. The table above comes from simulated
photos, most of them of scanned real pieces: a whole real puzzle, from the box to the last piece, has not been tried yet.

If you have Claude Code installed, it can read the box and look again at the doubtful pieces, with your own account. This is
optional, and Incastro is not affiliated with Anthropic. The app, its code and these pages are in Italian only.

## Per chi ci mette le mani

Python 3.12 per i conti e il server, HTML e JavaScript senza framework per le pagine, una finestra di sistema (WebView2 su
Windows, WebKit su Mac) per mostrarle. Gli accordi fra le parti, l'API e i formati sono in
[docs/contratto.md](docs/contratto.md).

Serve [uv](https://docs.astral.sh/uv).

```
uv sync
uv run python -m incastro                                # con la sua finestra
uv run python -m incastro --senza-finestra --porta 0     # solo il server: scrive l'indirizzo da aprire
uv run pytest                                            # i controlli; quelli lenti sono a parte, con -m lento
```

I puzzle stanno in `%LOCALAPPDATA%\Incastro` (su Mac in `~/Library/Application Support/Incastro`), insieme a
`incastro.log`. Con `--cartella` se ne usa un'altra.

<details>
<summary><b>I moduli</b></summary>

Dalle foto alla soluzione, in `incastro/`:

| Modulo | Che cosa fa |
|---|---|
| `heic.py` | apre le foto dell'iPhone con quello che c'è già in Windows e in macOS |
| `pezzi.py`, `occhio.onnx` | trova i pezzi in una foto, su qualsiasi tavolo, con una piccola rete neurale, e ne segue il bordo sotto il pixel |
| `mosaico.py` | unisce le foto in un solo piano e ricava da dove è stata scattata ognuna |
| `raccolta.py` | l'elenco dei pezzi, ognuno una volta sola, con numero, bordo e ritaglio |
| `forma.py` | angoli e lati di ogni pezzo, e quanto due lati combaciano |
| `colore.py` | quanto continuano i colori fra due pezzi vicini |
| `riferimento.py` | dagli angoli segnati sulla figura alla griglia delle caselle |
| `confronto.py` | quanto ogni pezzo somiglia a ogni casella, in quattro rotazioni |
| `solutore.py` | mette ogni pezzo nella sua casella |
| `soluzione.py` | tiene insieme i passi qui sopra: posto, sicurezza e ordine dei pezzi |
| `riconosci.py` | «che pezzo è?»: ritrova i pezzi già numerati in una foto nuova |

L'app, in `incastro/`:

| Modulo | Che cosa fa |
|---|---|
| `__main__.py` | l'avvio: server e finestra |
| `server.py` | le pagine e l'API |
| `difese.py` | chi può entrare: chiave, provenienza, solo questo computer dove serve |
| `eventi.py` | le notizie in diretta alle pagine aperte |
| `rete.py` | le porte, l'indirizzo sulla rete di casa e il codice QR per il telefono |
| `uscite.py` | se è uscita una versione nuova |
| `motore.py` | il lavoro in sottofondo: guarda le foto appena arrivano, unisce, risolve |
| `lavoro.py` | divide i conti fra più processi a bassa priorità |
| `progetto.py` | un puzzle su disco |
| `esempio.py`, `esempio/` | il puzzle già fotografato |
| `guida.py` | il montaggio: che pezzo adesso, e che fare quando non entra |
| `tavolo.py`, `montaggio.py`, `disegni.py` | le immagini del tavolo e del puzzle ricomposto, a tessere |
| `stampa.py` | la guida in PDF: mappa coi numeri, tavolo a riquadri, indice, ordine |
| `claude.py`, `aiutante.py` | lanciano Claude Code e gli danno i compiti |
| `mcp.py`, `strumenti.py`, `viste.py` | gli strumenti e le immagini con cui Claude guarda e corregge |
| `web/` | le pagine: `app.js` e `nucleo.js` la base, `mappa.js` il visore, `fasi/` le schermate, `telefono.*` |

</details>

<details>
<summary><b>Le prove contro la risposta giusta</b></summary>

I programmi in `prove/` misurano un passo alla volta: `prova_pezzi`, `prova_mosaico`, `prova_raccolta`, `prova_lati`,
`prova_soluzione`, `prova_casi`, `prova_riconosci`, `prova_motore`, `prova_esempio`. In cima a ogni file c'è come si lancia.

Sono pesanti. Su Windows si lanciano con `prove.turno`, che ne fa girare una sola alla volta, aspetta che il computer sia
libero e non le lascia usare più di un quarto del processore e 10 GB di memoria:

```
uv run python -m prove.turno python -m prove.prova_soluzione cervo12
```

I dati stanno fuori dal progetto, nella cartella `incastro-prove` accanto a questa. I pezzi scansionati e le loro soluzioni
vengono da [byWulf/jigsawlutioner-cli](https://github.com/byWulf/jigsawlutioner-cli) di Michael Wolf: con quelli
`prove/tavolo.py` disegna i tavoli e li fotografa. Le poche foto di un tavolo vero vengono da
[bminaiev/jigsaw-puzzle-solver](https://github.com/bminaiev/jigsaw-puzzle-solver): servono solo a provare, e qui non ci sono.

</details>

<details>
<summary><b>Gli installatori</b></summary>

**Windows:** `powershell -ExecutionPolicy Bypass -File impacchetta\windows.ps1`

Fa tutto da zero in un ambiente suo: il programma con PyInstaller, un controllo del programma appena fatto e
l'installatore con Inno Setup, in `dist/`. Si installa senza diritti di amministratore. Quando si toglie, chiede se
cancellare anche i puzzle.

**Mac:** `zsh impacchetta/mac.sh`, poi `zsh impacchetta/mac/firma.sh`

Il primo costruisce `Incastro.app` per i Mac con chip Apple e la controlla, il secondo la firma e ne fa un `.dmg`. Senza
un certificato di Apple la firma vale solo per provare.

L'icona la disegna `impacchetta/icona.py`, i caratteri del PDF li ricava `impacchetta/caratteri.py`.

</details>

## Di altri

Il carattere è [Rubik](https://github.com/googlefonts/rubik) (SIL Open Font 1.1), le icone sono di
[Phosphor](https://phosphoricons.com) (MIT). La rete che trova i pezzi ha imparato da tavoli disegnati con le forme di
[jigsawlutioner-cli](https://github.com/byWulf/jigsawlutioner-cli) (MIT) e le superfici di
[Poly Haven](https://polyhaven.com) (CC0). La figura dell'esempio è inventata, disegnata al computer con Stable Diffusion XL.
I testi delle licenze sono in [incastro/DI-ALTRI.txt](incastro/DI-ALTRI.txt), quelli delle librerie dentro il programma,
nella cartella `licenze`.

Claude e Claude Code sono marchi di Anthropic.

## Licenza

Il codice è pubblico per essere letto e provato. Una licenza per riusarlo altrove non c'è ancora: se ti serve,
[chiedi](https://github.com/frank9615/incastro/issues).
