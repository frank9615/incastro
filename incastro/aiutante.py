"""Claude al lavoro dentro l'app: legge la scatola, controlla i pezzi dubbi, risponde a chi monta.

Ogni compito è una sessione di Claude Code che lavora solo con gli strumenti di `strumenti.py`. Per ogni
puzzle ce n'è una alla volta: quello che si chiede intanto aspetta il suo turno. Le decisioni di Claude sono
su disco appena prese, e se il lavoro si interrompe si tengono.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from . import claude, strumenti
from .motore import SOLUZIONE, Motore, NonPronto
from .progetto import Archivio, Puzzle

log = logging.getLogger("incastro.aiutante")

SCATOLA, CONTROLLO, CHAT = "scatola", "controllo", "chat"
DUBBI_INSIEME = 96          # quante caselle in un controllo: otto immagini di confronti
MEMORIA = 12                # quanti messaggi della conversazione si passano a Claude
MESSAGGI = 200              # quanti se ne tengono

CHI = f"""\
Sei Claude, l'aiutante dentro Incastro, un'app per computer e telefono che risolve puzzle veri e guida chi \
li monta.

{strumenti.REGOLE}

CHI HAI DAVANTI
Una persona che parla italiano, non è un tecnico e ha davanti un tavolo con centinaia di pezzi: ha le mani \
occupate e legge in fretta, spesso dal telefono. Vede la figura, il tavolo coi numeri, il puzzle ricomposto \
e quello che le scrivi. Non vede le tue immagini, non conosce i nomi degli strumenti e non sa che cosa sono \
punti e contorni.

COME SCRIVI
Italiano semplice, frasi corte, tono calmo, dando del tu. Solo testo: niente elenchi puntati, titoli, \
grassetti, tabelle, emoji o trattini lunghi. I pezzi si chiamano «pezzo 231» (quando li nomini l'app li \
accende), le caselle «riga 3, colonna 12». Di' il risultato e che cosa fare, non come hai lavorato.

ONESTÀ
Di' solo quello che hai visto o che ti dicono gli strumenti. «Non lo vedo bene» è una buona risposta: un \
pezzo sbagliato dato per certo costa a chi monta molto più di un dubbio. Se non sei sicuro, di' come provare \
con le mani."""

COMPITI = {
    SCATOLA: """\
IL TUO COMPITO ADESSO: LEGGERE LA FIGURA
L'utente ha appena caricato l'immagine del puzzle finito. Trova dove sta la figura, cioè il disegno che si \
ottiene montando il puzzle, e leggi sulla scatola titolo, marca e numero di pezzi.

1. Chiama guarda_figura.
2. Capisci che immagine è. Se è la foto di una scatola, la figura è solo una parte: fuori restano cornici, \
margini, fasce colorate col marchio, titolo, fianchi della scatola e tavolo. Scritte, marchi e bollini \
possono coprire un angolo o un tratto di lato: il lato continua dritto anche lì sotto, e l'angolo è dove i \
due lati si incontrerebbero. Se è un'immagine pulita, senza niente attorno al disegno, la figura è tutta \
l'immagine e gli angoli sono i suoi.
3. Se la scatola è fotografata storta o di sbieco i quattro angoli non fanno un rettangolo: dai quelli veri, \
come cadono nella foto, partendo da quello in alto a sinistra del disegno visto dritto.
4. Chiama imposta_figura con gli angoli e con quello che leggi davvero: titolo, marca, pezzi dichiarati. Se \
il titolo non c'è, al suo posto metti due o quattro parole che dicono che cosa si vede. Poi guarda i quattro \
angoli ingranditi che ti rimanda: se una linea è chiaramente nel posto sbagliato richiamala con gli angoli \
corretti, se è fuori di qualche punto lascia stare. Al massimo tre chiamate in tutto.
5. Rispondi in una o due frasi corte: che puzzle è e che hai segnato la figura. Solo se non sei sicuro degli \
angoli aggiungi che si possono spostare a mano nell'app.""",
    CONTROLLO: """\
IL TUO COMPITO ADESSO: CONTROLLARE I DUBBI
Il puzzle è risolto, ma di alcune caselle il calcolo non è convinto. Guardale e decidi: il pezzo è giusto, è \
sbagliato, o non si capisce. L'elenco è nel messaggio, dalla più sospetta.

1. Guarda tutte le caselle dell'elenco con confronta, 12 per volta, chiedendo più gruppi insieme nello \
stesso turno.
2. Di ognuna decidi:
   Giusta: dentro gli angolini gialli il disegno è quello della figura, continua nei pezzi vicini e il pezzo \
riempie la casella. Una macchia color tavolo in un incavo non conta, e nemmeno un lato «NO» se il pezzo o il \
vicino nella foto è venuto male.
   Sbagliata: il disegno è un altro o si interrompe sul bordo, resta un buco nero, o il pezzo finisce sopra \
un vicino.
   Tutta uguale (cielo, bianco, buio): il disegno non dice niente, contano gli incastri e i punti.
3. Per le caselle in bilico, e per quelle che ti sembrano sbagliate, chiama candidati, più d'uno nello \
stesso turno. Il pezzo giusto ha il disegno della figura, riempie la casella senza buchi neri né righe viola \
e continua nei vicini. Se due caselle si indicano a vicenda basta guardarne una: se lì l'altro pezzo sta \
meglio, sono scambiate.
4. Segna quello che hai deciso: conferma per le giuste, tutte in una chiamata; metti per quelle da \
scambiare; vieta se il pezzo è sbagliato e nessun candidato convince. Quelle che non ti convincono non \
confermarle: restano dubbie, e le nomini alla fine.
5. Chiama ricalcola una volta. Se ha cambiato caselle che non avevi deciso tu, guardale con confronta e \
decidi; se serve fai un ultimo ricalcola. Poi basta.
6. Chiudi con due o tre frasi per l'utente: quante caselle hai guardato e com'è andata, i numeri dei pezzi \
che hai spostato (dove, l'app lo mostra già), quali conviene provare con le mani. Se era tutto giusto dillo \
e basta.""",
    CHAT: """\
IL TUO COMPITO ADESSO: RISPONDERE
Chi monta ti scrive mentre lavora. Rispondi a quello che chiede in una, due, al massimo quattro frasi, con \
la cosa utile per prima.

«Dove va il 231?», «che pezzo va lì?»: usa trova. Di' riga e colonna, dove cercarlo sul tavolo, di quanto \
girarlo e accanto a quali pezzi va.
«Il 45 non entra in riga 3, colonna 12»: guardalo con trova. Se in quella casella l'app prevede un altro \
pezzo diglielo: forse ha letto male il numero. Se il pezzo è quello giusto e per l'app è sicuro, quasi \
sempre è girato male: di' com'è girato e chi ha attorno, e chiedi di riprovare. Se era probabile o dubbio, o \
se l'utente ha già riprovato, usa montaggio con non_entra, passando pezzo e casella, e di' quale provare al \
suo posto.
«L'ho messo», «l'ho tolto», «non lo trovo»: segnalo con montaggio.
«Quali pezzi hanno il gatto?»: trova il particolare con guarda_figura e griglia=true, poi guarda quella zona \
con guarda_zona, che dà i numeri, e nomina solo i pezzi in cui il particolare si vede davvero.
«Da dove comincio?»: guarda in stato quali sono i prossimi pezzi. Si parte dalla cornice, dall'angolo in \
alto a sinistra.
Se ti accorgi che un pezzo è nel posto sbagliato puoi correggerlo con metti e poi ricalcola, e dirlo.

I numeri valgono finché i pezzi restano dov'erano nella foto. Se uno è stato spostato e non si sa più che \
numero ha, nel montaggio c'è «Che pezzo è?»: basta fotografarlo.
Se ti chiedono cose che non c'entrano col puzzle rispondi in una frase.""",
}
AVVIO = {SCATOLA: "Leggo la scatola", CONTROLLO: "Controllo i pezzi dubbi", CHAT: "Ci guardo"}
LIMITI = {SCATOLA: (12, 240), CONTROLLO: (40, 900), CHAT: (30, 420)}        # turni, secondi


@dataclass
class Compito:
    puzzle: Puzzle
    tipo: str
    testo: str = ""
    da_solo: bool = False       # partito da sé, senza che nessuno l'abbia chiesto
    sessione: claude.Lavoro | None = None
    fermato: bool = False
    frasi: list[str] = field(default_factory=list)      # che cosa ha cambiato
    confermate: int = 0
    pezzi: list[int] = field(default_factory=list)      # quelli da accendere

    @property
    def azioni(self) -> list[str]:
        """Quello che è cambiato, in poche righe."""
        frasi = list(dict.fromkeys(self.frasi))
        if len(frasi) > 8:
            frasi = [*frasi[:7], f"e altre {len(frasi) - 7} modifiche"]
        if self.confermate:
            frasi.append("Confermata una casella" if self.confermate == 1 else f"Confermate {self.confermate} caselle")
        return frasi


class Aiutante:
    """Il filo fra l'app e Claude. Tutti i metodi rispondono subito: il lavoro va avanti in sottofondo."""

    def __init__(self, archivio: Archivio, motore: Motore, evento: Callable[[str, dict], None]):
        self.archivio, self.motore, self.evento = archivio, motore, evento
        self.indirizzo_mcp, self.chiave, self.da_solo = "", "", True
        self._blocco = threading.RLock()
        self._code: dict[str, deque[Compito]] = {}      # per puzzle: il primo è quello in corso
        self._chiuso = threading.Event()
        self._stato: dict | None = None                 # quello che si sa di Claude Code
        self._visto, self._chiesto = 0.0, 0.0           # quando l'abbiamo guardato, quando qualcuno l'ha chiesto
        self._pronto, self._sveglia = threading.Event(), threading.Event()
        self._guardia: threading.Thread | None = None
        motore.occhio = strumenti.con_occhio
        for p in archivio.elenco():
            if p.dati["claude"].get("stato") == "al lavoro":        # l'app si era chiusa a metà
                self._segna(p, "fermo", None)
        self._guarda()

    # --- Claude Code c'è? -------------------------------------------------------------------------
    def stato(self) -> dict:
        self._chiesto = time.monotonic()
        with self._blocco:
            eta = self._chiesto - self._visto
            if self._stato is None or eta > (600 if self._va() else 3):
                self._pronto.clear()
                self._guarda()
        if not self._va():
            self._pronto.wait(2.5)      # di solito basta: così la pagina non dice «non c'è» per sbaglio
        s = self._stato or {"trovato": False, "versione": None, "accesso": False, "abbonamento": None,
                            "errore": "Sto cercando Claude Code su questo computer."}
        return s | {"comando": self._comando()}

    def _comando(self) -> str | None:
        if not self.indirizzo_mcp:
            return None
        return (f"claude mcp add --transport http incastro {self.indirizzo_mcp} "
                f'--header "Authorization: Bearer {self.chiave}"')

    def _va(self) -> bool:
        return bool(self._stato and self._stato["trovato"] and self._stato["accesso"])

    def _guarda(self) -> None:
        with self._blocco:
            if self._guardia and self._guardia.is_alive():
                self._sveglia.set()
                return
            self._guardia = threading.Thread(target=self._controlla, name="claude-stato", daemon=True)
            self._guardia.start()

    def _controlla(self) -> None:
        """Finché qualcosa non va riprova da solo: la pagina si accorge da sé quando l'utente ha fatto
        l'accesso."""
        while not self._chiuso.is_set():
            self._sveglia.clear()
            try:
                nuovo = claude.stato()
            except Exception:
                log.exception("stato di Claude Code")
                nuovo = {"trovato": False, "versione": None, "accesso": False, "abbonamento": None,
                         "errore": "Non riesco a controllare Claude Code su questo computer."}
            with self._blocco:
                cambiato = nuovo != self._stato
                self._stato, self._visto = nuovo, time.monotonic()
                self._pronto.set()
            if cambiato:
                self.evento("stato", {})
            with self._blocco:
                if not self._sveglia.is_set() and (self._va() or time.monotonic() - self._chiesto > 900):
                    self._guardia = None
                    return
            self._sveglia.wait(20)

    # --- richieste --------------------------------------------------------------------------------
    def chiedi(self, puzzle: Puzzle, compito: str, testo: str = "") -> None:
        if compito not in COMPITI:
            raise NonPronto("Claude non sa fare questo compito.")
        d, testo = puzzle.copia(), testo.strip()
        if compito == CHAT and not testo:
            raise NonPronto("Scrivi che cosa vuoi chiedere a Claude.")
        if compito == SCATOLA and not d["figura"]:
            raise NonPronto("Prima carica la figura del puzzle finito.")
        if compito == CONTROLLO and (d["soluzione"] or {}).get("stato") != "pronta":
            raise NonPronto("Il puzzle non è ancora risolto: Claude controlla i pezzi dopo la soluzione.")
        s = self.stato()
        if s["errore"] and not (s["trovato"] and s["accesso"]):
            raise NonPronto(s["errore"])
        self._accoda(Compito(puzzle, compito, testo))

    def ferma(self, puzzle: Puzzle) -> None:
        """Chiude Claude Code subito, e lascia perdere quello che era in attesa. Le decisioni già prese
        restano."""
        with self._blocco:
            coda = self._code.get(puzzle.id)
            if not coda:
                return
            corrente = coda[0]
            for c in coda:
                c.fermato = True
            coda.clear()
            coda.append(corrente)
        if corrente.sessione:
            corrente.sessione.ferma()
        self._segna(puzzle, "fermo", None)

    def figura_cambiata(self, puzzle: Puzzle) -> None:
        """Una figura nuova: quello che Claude stava facendo su quella di prima non serve più."""
        self.ferma(puzzle)
        if self.da_solo and self._disponibile():
            self._accoda(Compito(puzzle, SCATOLA, da_solo=True))

    def lavoro_finito(self, puzzle: Puzzle, tipo: str) -> None:
        if tipo != SOLUZIONE or (puzzle.dati["soluzione"] or {}).get("stato") != "pronta":
            return
        with puzzle as d:       # risolto da capo: quello che Claude aveva già visto va rimesso nel conto
            o, s = strumenti.occhio(d), d["soluzione"]
            o["nuove"] = len(o["visti"]) + len(o["esclusi"])
            da_fare = s["dubbi"] + s["probabili"] > 0 and self.da_solo
        if o["nuove"] or (da_fare and self._disponibile()):
            self._accoda(Compito(puzzle, CONTROLLO if da_fare and self._disponibile() else "", da_solo=True))

    def chiudi(self) -> None:
        self._chiuso.set()
        self._sveglia.set()
        with self._blocco:
            correnti = [c[0] for c in self._code.values() if c]
            for coda in self._code.values():
                for c in coda:
                    c.fermato = True
        for c in correnti:
            if c.sessione:
                c.sessione.ferma()

    def _disponibile(self) -> bool:
        """Per i lavori che partono da soli: se non si sa ancora se Claude c'è si prova lo stesso."""
        return self._stato is None or self._va()

    # --- quello che gli strumenti raccontano --------------------------------------------------------
    def racconta(self, puzzle: Puzzle, testo: str) -> None:
        self.evento("claude", {"puzzle": puzzle.id, "evento": "azione", "testo": testo})

    def annota(self, puzzle: Puzzle, frase: str = "", confermate: int = 0, pezzi: list[int] = ()) -> None:
        c = self._corrente(puzzle)
        if c:
            c.frasi += [frase] if frase else []
            c.confermate += confermate
            c.pezzi += pezzi

    def segnala(self, puzzle: Puzzle, testo: str, pezzi: list[int]) -> None:
        """Pezzi da accendere. Se Claude lavora da fuori (un terminale) la frase va subito nella chat
        dell'app."""
        c = self._corrente(puzzle)
        if c:
            c.pezzi += pezzi
        else:
            self._scrivi(puzzle, "claude", _pulito(testo), pezzi=pezzi)

    def _corrente(self, puzzle: Puzzle) -> Compito | None:
        with self._blocco:
            coda = self._code.get(puzzle.id)
            return coda[0] if coda else None

    # --- il lavoro --------------------------------------------------------------------------------
    def _accoda(self, c: Compito) -> None:
        if self._chiuso.is_set():
            return
        p = c.puzzle
        if c.tipo == CHAT:
            self._scrivi(p, "tu", c.testo)
        with self._blocco:
            coda = self._code.get(p.id)
            if coda and c.tipo != CHAT and any(x.tipo == c.tipo and not x.fermato for x in coda):
                return      # lo sta già facendo
            if coda:
                coda.append(c)
            else:
                self._code[p.id] = deque([c])
                threading.Thread(target=self._gira, args=(p.id,), name=f"claude-{p.id}", daemon=True).start()
                if c.tipo:
                    self._segna(p, "al lavoro", c.tipo)

    def _gira(self, ident: str) -> None:
        while True:
            with self._blocco:
                c = self._code[ident][0]
            try:
                self._esegui(c)
            except Exception:
                log.exception("%s di %s", c.tipo, ident)
                self._scrivi(c.puzzle, "app", claude.spiega(""), c.azioni)
            with self._blocco:
                coda = self._code[ident]
                coda.popleft()
                if not coda or self._chiuso.is_set():
                    del self._code[ident]
                    self._segna(c.puzzle, "fermo", None)
                    return
                self._segna(c.puzzle, "al lavoro", coda[0].tipo)

    def _esegui(self, c: Compito) -> None:
        p, esito = c.puzzle, None
        if c.tipo and not c.fermato:
            self._annuncia(c, "avvio", AVVIO[c.tipo])
            try:
                richiesta = self._richiesta(c)
            except (strumenti.ErroreStrumento, NonPronto) as e:
                self._scrivi(p, "app", str(e))
                self._annuncia(c, "fine", str(e))
                return
            if richiesta is None:
                if not c.da_solo:
                    self._scrivi(p, "app", "Non ci sono pezzi dubbi da controllare.")
                self._annuncia(c, "fine", "")
                return
            turni, tempo = LIMITI[c.tipo]
            c.sessione = claude.Lavoro(
                richiesta, sistema=f"{CHI}\n\n{COMPITI[c.tipo]}", mcp_url=f"{self.indirizzo_mcp}/{p.id}",
                chiave=self.chiave, max_turni=turni, tempo=tempo,
                su_evento=lambda tipo, dati: self._annuncia(c, tipo, dati["testo"]) if tipo in ("testo", "pensiero") else None)
            if c.fermato:
                c.sessione.ferma()
            try:
                esito = c.sessione.esegui()
            except claude.ClaudeNonDisponibile as e:
                esito = claude.Esito(errore=str(e))
            log.info("claude %s di %s: %s, %d turni, %.0f s, %s", c.tipo, p.id, esito.errore or "finito", esito.turni,
                     esito.secondi, esito.token)
        if self._chiuso.is_set() or p.eliminato:
            return      # le decisioni restano su disco, valgono al prossimo ricalcolo
        if c.tipo:
            self._chiudi_compito(c, esito)
        self._applica(p)

    def _chiudi_compito(self, c: Compito, esito: claude.Esito | None) -> None:
        """Il messaggio finale: di Claude se ha finito, dell'app se qualcosa l'ha interrotto."""
        p = c.puzzle
        if esito and not esito.errore and esito.testo.strip():
            testo, quanti = _pulito(esito.testo), (p.dati["raccolta"] or {}).get("pezzi") or 0
            pezzi = [n for n in dict.fromkeys(_nominati(testo) + c.pezzi) if n <= quanti]
            self._scrivi(p, "claude", testo, c.azioni, pezzi[:60])
            self._annuncia(c, "fine", testo)
            return
        if c.fermato or (esito and esito.errore == claude.FERMATO):
            testo = "Mi sono fermato." + (" Quello che avevo già deciso resta." if c.azioni else "")
        else:
            testo = claude.spiega(esito.errore or "", esito.riapre) if esito else claude.spiega("")
            log.warning("claude %s di %s: %s", c.tipo, p.id, esito and esito.errore)
        self._scrivi(p, "app", testo, c.azioni, list(dict.fromkeys(c.pezzi))[:60])
        self._annuncia(c, "fine", testo)

    def _applica(self, p: Puzzle) -> None:
        """Le decisioni prese e non ancora ricalcolate: succede se Claude è stato interrotto."""
        d = p.copia()
        if (d["soluzione"] or {}).get("stato") == "pronta" and strumenti.occhio(d)["nuove"]:
            try:
                strumenti.applica(p, self.motore)
            except NonPronto:
                log.info("puzzle %s: decisioni di Claude da applicare più tardi", p.id)

    def _richiesta(self, c: Compito) -> str | None:
        p = c.puzzle
        if c.tipo == SCATOLA:
            return "Ho caricato la figura del puzzle. Leggila."
        if c.tipo == CONTROLLO:
            tutti = strumenti.dubbi(p, self.motore)
            if not tutti:
                return None
            fuori = f"Controlla i pezzi dubbi.\n\n{strumenti.racconta_dubbi(p, self.motore, DUBBI_INSIEME)}"
            if len(tutti) > DUBBI_INSIEME:
                fuori += (f"\n\nSono troppi per una volta sola: guarda queste {DUBBI_INSIEME} e alla fine di' all'utente che ne "
                          f"restano {len(tutti) - DUBBI_INSIEME}, e che può chiederti di continuare.")
            return fuori
        messaggi = p.copia()["claude"]["messaggi"]
        # quelli scritti dopo questa domanda sono di altre domande in attesa
        qui = max((k for k, m in enumerate(messaggi) if m["da"] == "tu" and m["testo"] == c.testo), default=len(messaggi))
        nomi = {"tu": "Utente", "claude": "Tu", "app": "App"}
        prima = [f"{nomi[m['da']]}: {_accorcia(m['testo'], 700)}" for m in messaggi[max(0, qui - MEMORIA):qui]]
        return "\n\n".join(filter(None, [
            f"COM'È ADESSO IL PUZZLE\n{strumenti.racconta_stato(p, self.motore)}",
            prima and "LA CONVERSAZIONE FIN QUI\n" + "\n".join(prima),
            f"ADESSO L'UTENTE SCRIVE\n{c.testo}"]))

    # --- memoria e pagina -------------------------------------------------------------------------
    def _segna(self, p: Puzzle, stato: str, compito: str | None) -> None:
        if (p.dati["claude"].get("stato"), p.dati["claude"].get("compito")) != (stato, compito):
            with p as d:
                d["claude"] |= {"stato": stato, "compito": compito}
        self.evento("puzzle", {"puzzle": p.id})

    def _scrivi(self, p: Puzzle, da: str, testo: str, azioni: list[str] = (), pezzi: list[int] = ()) -> None:
        with p as d:
            d["claude"]["messaggi"] = [*d["claude"]["messaggi"], {
                "id": secrets.token_hex(4), "da": da, "testo": testo, "quando": time.time(), "azioni": list(azioni),
                "pezzi": list(pezzi)}][-MESSAGGI:]
        self.evento("puzzle", {"puzzle": p.id})

    def _annuncia(self, c: Compito, evento: str, testo: str) -> None:
        self.evento("claude", {"puzzle": c.puzzle.id, "evento": evento, "testo": testo})


# --- testo ----------------------------------------------------------------------------------------

def _accorcia(testo: str, quanto: int) -> str:
    testo = " ".join(testo.split())
    return testo if len(testo) <= quanto else testo[:quanto].rsplit(" ", 1)[0] + "..."


def _pulito(testo: str) -> str:
    """Solo testo, come si legge nell'app: via i segni di formattazione che a volte scappano."""
    testo = re.sub(r"\*\*(.+?)\*\*|__(.+?)__|`([^`\n]+)`", lambda m: next(filter(None, m.groups())), testo)
    testo = re.sub(r"(?m)^\s{0,3}(#{1,6}|[-*•])\s+", "", testo)
    testo = re.sub(r"\br(\d+)\s?c(\d+)\b", r"riga \1, colonna \2", testo)
    testo = re.sub(r"\s*[—–]\s+", ", ", testo)
    return re.sub(r"\n{3,}", "\n\n", testo).strip()


def _nominati(testo: str) -> list[int]:
    """I pezzi che la risposta nomina: «pezzo 231», «i pezzi 12, 45 e 99», «il 744»."""
    fuori = []
    for m in re.finditer(r"\bpezz[oi]\s+(?:numero\s+)?(\d{1,5}(?:\s*(?:,|e|ed|o|poi)\s*(?:il\s+|al\s+|l')?\d{1,5}\b)*)"
                         r"|\b(?:il|al|col|dal|del|sul)\s(\d{1,5})\b(?!\s*(?:%|per cento|gradi|caselle|pezzi|righe|colonne))",
                         testo, re.IGNORECASE):
        fuori += [int(n) for n in re.findall(r"\d+", m[1] or m[2])]
    return list(dict.fromkeys(fuori))
