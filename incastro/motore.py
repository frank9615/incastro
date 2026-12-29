"""Il lavoro in sottofondo: guarda le foto appena arrivano, unisce il tavolo, risolve, ridisegna.

Un solo lavoro pesante alla volta. Se arriva una foto nuova mentre si sta unendo il tavolo, quel lavoro
si ferma e riparte con la foto in più. I risultati si scrivono tutti alla fine: chi ferma un lavoro a metà
ritrova quello di prima.
"""

from __future__ import annotations

import errno
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from . import disegni, lavoro, raccolta, soluzione, tavolo
from .progetto import Archivio, FotoIllegibile, Puzzle, butta, leggi_dati, scrivi_dati, scrivi_json
from .raccolta import Foto, Raccolta, analizza_foto, raccogli
from .soluzione import DUBBIO, PROBABILE, SICURO, Indizi, Montato

log = logging.getLogger("incastro.motore")

FOTO, RACCOLTA, SOLUZIONE = "foto", "raccolta", "soluzione"
CALMA = 2.5             # secondi senza foto nuove prima di unire il tavolo
RIPOSO = 600.0          # dopo tanti secondi senza che nessuno li guardi, i dati pesanti escono dalla memoria


class Annullato(Exception):
    pass


class NonPronto(ValueError):
    """Manca qualcosa per andare avanti: il messaggio è per chi usa l'app."""


def spiega(e: Exception) -> str:
    """Che cosa dire a chi usa l'app quando qualcosa si rompe. Il dettaglio tecnico va nel registro."""
    if isinstance(e, (NonPronto, FotoIllegibile)):
        return str(e)
    if isinstance(e, MemoryError) or "insufficient memory" in str(e).lower():
        return "Il computer ha finito la memoria: chiudi qualche programma e riprova."
    if isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, "winerror", None) == 112):
        return "Il disco è pieno: libera un po' di spazio e riprova."
    return "Qualcosa è andato storto. Riprova: se succede ancora, chiudi e riapri Incastro."


@dataclass
class Caldo:
    """I dati pesanti del puzzle aperto, tenuti in memoria."""
    id: str
    raccolta: Raccolta | None = None
    indizi: Indizi | None = None
    montato: Montato | None = None
    U: np.ndarray | None = None
    usato: float = field(default_factory=time.monotonic)
    blocco: threading.Lock = field(default_factory=threading.Lock)      # per non leggere due volte lo stesso file


class Motore:
    def __init__(self, archivio: Archivio, evento: Callable[[str, dict], None]):
        self.archivio, self.evento = archivio, evento
        self._attesa: dict[tuple[str, str], float] = {}
        self._cambio = threading.Condition()
        self._annulla = threading.Event()
        self._corrente: tuple[str, str] | None = None
        self.lavori: dict[str, dict] = {}       # puzzle -> {tipo, testo, quota, iniziato}
        self._caldo: Caldo | None = None
        self._scambio = threading.Lock()        # per cambiare `_caldo`
        self.pesante = threading.RLock()        # un conto grosso alla volta, anche se lo chiede Claude
        self.finito: Callable[[Puzzle, str], None] = lambda puzzle, tipo: None
        # corregge quanto ogni pezzo somiglia a ogni casella con quello che Claude ha visto guardando
        self.occhio: Callable[[Puzzle, np.ndarray], np.ndarray] = lambda puzzle, U: U
        self._chiuso = False
        self._filo = threading.Thread(target=self._gira, name="motore", daemon=True)
        self._filo.start()

    # --- coda --------------------------------------------------------------------------------
    def chiedi(self, puzzle: Puzzle, tipo: str, tra: float = 0.0) -> None:
        with self._cambio:
            ora = time.monotonic()
            self._attesa[puzzle.id, tipo] = ora + tra
            if tipo == SOLUZIONE and (puzzle.id, RACCOLTA) in self._attesa:
                self._attesa[puzzle.id, RACCOLTA] = ora     # chi vuole la soluzione non aspetta altre foto
            adesso = self._corrente[1] if self._corrente and self._corrente[0] == puzzle.id else None
            if tipo != SOLUZIONE and adesso in (RACCOLTA, SOLUZIONE):
                # le foto sono cambiate: quello che si sta facendo con quelle di prima si rifà
                self._attesa.setdefault((puzzle.id, RACCOLTA), ora + CALMA)
                self._attesa.setdefault((puzzle.id, adesso), ora)
                self._annulla.set()
            self._cambio.notify_all()

    def risolvi(self, puzzle: Puzzle) -> None:
        """Tutto quello che manca per arrivare alla soluzione, a partire dalle foto non ancora guardate."""
        d = puzzle.copia()
        if not d["figura"]:
            raise NonPronto("Manca la figura del puzzle finito: carica una foto della scatola.")
        if not any(f["stato"] != "errore" for f in d["foto"]):
            raise NonPronto("Mancano le foto dei pezzi: aggiungine almeno una.")
        pronte = [f["id"] for f in d["foto"] if f["stato"] == "pronta" and f["pezzi"]]
        if any(f["stato"] in ("attesa", "analisi") for f in d["foto"]):
            self.chiedi(puzzle, FOTO)
        elif (d["raccolta"] or {}).get("stato") != "pronta" or d["raccolta"]["foto"] != pronte:
            self.chiedi(puzzle, RACCOLTA)
        self._segna(puzzle, SOLUZIONE, stato="in corso", errore=None)
        self.chiedi(puzzle, SOLUZIONE)

    def ferma(self, puzzle: Puzzle, solo: str | None = None) -> None:
        """Ferma i lavori di questo puzzle, o solo quelli di un tipo. Si vede subito, anche se il conto in corso ci
        mette ancora qualche secondo ad accorgersene."""
        with self._cambio:
            via = [k for k in self._attesa if k[0] == puzzle.id and solo in (None, k[1])]
            for k in via:
                del self._attesa[k]
            al_lavoro = self._corrente and self._corrente[0] == puzzle.id and solo in (None, self._corrente[1])
            if al_lavoro:
                self._annulla.set()
                via.append(self._corrente)
        for _, tipo in via:
            self._fermato(puzzle, tipo)
        if al_lavoro and self.lavori.pop(puzzle.id, None):
            self.evento("lavoro", {"puzzle": puzzle.id, "lavoro": None})

    def occupato(self, puzzle: Puzzle) -> bool:
        with self._cambio:
            return (self._corrente or ("",))[0] == puzzle.id or any(k[0] == puzzle.id for k in self._attesa)

    def dimentica(self, puzzle: Puzzle) -> None:
        """Prima di cancellare un puzzle: il suo lavoro si ferma e la sua memoria si libera."""
        self.ferma(puzzle)
        fine = time.monotonic() + 8
        with self._cambio:
            while (self._corrente or ("",))[0] == puzzle.id and time.monotonic() < fine:
                self._cambio.wait(0.2)
        with self._scambio:
            if self._caldo and self._caldo.id == puzzle.id:
                self._caldo = None

    def riprendi(self, tra: float = 0.0) -> None:
        """All'avvio: finisce quello che era rimasto a metà."""
        for p in self.archivio.elenco():
            d = p.copia()
            if any(f["stato"] in ("attesa", "analisi") for f in d["foto"]):
                self.chiedi(p, FOTO, tra)
            if (d["raccolta"] or {}).get("stato") == "in corso":
                self.chiedi(p, RACCOLTA, tra)
            s = d["soluzione"] or {}
            if s.get("stato") == "in corso" or s.get("da_finire"):
                self.chiedi(p, SOLUZIONE, tra)

    def chiudi(self) -> None:
        """Ferma tutto e aspetta che il lavoro in corso se ne accorga: riprenderà al prossimo avvio."""
        self._chiuso = True
        self._annulla.set()
        with self._cambio:
            self._cambio.notify_all()
        lavoro.chiudi()
        if threading.current_thread() is not self._filo:
            self._filo.join(6)
        lavoro.chiudi()

    def _gira(self) -> None:
        peso = {FOTO: 0, RACCOLTA: 1, SOLUZIONE: 2}
        while not self._chiuso:
            with self._cambio:
                ora = time.monotonic()
                # la soluzione di un puzzle aspetta che le sue foto siano a posto
                foto = {k[0] for k in self._attesa if k[1] != SOLUZIONE}
                possibili = {k: t for k, t in self._attesa.items() if k[1] != SOLUZIONE or k[0] not in foto}
                pronti = [(peso[k[1]], t, k) for k, t in possibili.items() if t <= ora]
                if pronti:
                    ident, tipo = min(pronti)[2]
                    del self._attesa[ident, tipo]
                    self._corrente = (ident, tipo)
                    self._annulla.clear()
                else:
                    self._cambio.wait(min(15.0, max(0.05, min(possibili.values(), default=ora + 15) - ora)))
            if pronti:
                self._lavora(ident, tipo)
            else:
                self._riposa()

    def _lavora(self, ident: str, tipo: str) -> None:
        puzzle, esito = None, None
        try:
            puzzle = self.archivio.apri(ident)
            with self.pesante, lavoro.con_calma():
                {FOTO: self._foto, RACCOLTA: self._raccolta, SOLUZIONE: self._soluzione}[tipo](puzzle)
            esito = tipo
        except (Annullato, lavoro.Chiuso):
            self._fermato(puzzle, tipo)
        except Exception as e:
            if puzzle is not None and not puzzle.eliminato and not self._chiuso:
                if not isinstance(e, NonPronto):
                    log.exception("%s di %s", tipo, ident)
                self._segna(puzzle, tipo, stato="errore", errore=spiega(e))
        finally:
            with self._cambio:
                self._corrente = None
                self._cambio.notify_all()
            self.lavori.pop(ident, None)
            if puzzle is not None and puzzle.eliminato:
                butta(puzzle.cartella)          # quello che il lavoro ha scritto dopo la cancellazione
            self.evento("lavoro", {"puzzle": ident, "lavoro": None})
            self.evento("puzzle", {"puzzle": ident})
        if esito:
            try:
                self.finito(puzzle, esito)
            except Exception:
                log.exception("dopo %s di %s", tipo, ident)

    def _riposa(self) -> None:
        """Niente da fare: si restituisce la memoria, perché l'app resta aperta tutto il giorno."""
        lavoro.riposa()
        with self._scambio:
            if self._caldo and time.monotonic() - self._caldo.usato > RIPOSO:
                self._caldo = None
                raccolta._apri.cache_clear()

    def _segna(self, puzzle: Puzzle, tipo: str, **voci) -> None:
        if puzzle.eliminato:
            return
        with puzzle as d:
            if tipo != FOTO:
                d[tipo] = (d[tipo] or {}) | voci
            elif voci["stato"] == "errore":
                for f in d["foto"]:
                    if f["stato"] == "analisi":
                        f.update(stato="errore", pezzi=0, avviso=voci["errore"])
        self.evento("puzzle", {"puzzle": puzzle.id})

    def _fermato(self, puzzle: Puzzle, tipo: str) -> None:
        """Lavoro interrotto. Se è solo rimandato, o se l'app si sta chiudendo, resta da finire; se l'ha fermato
        l'utente torna buono quello che c'era prima."""
        with self._cambio:
            if self._chiuso or puzzle.eliminato or (puzzle.id, tipo) in self._attesa:
                return
        with puzzle as d:
            if tipo == FOTO:
                for f in d["foto"]:
                    if f["stato"] == "analisi":
                        f["stato"] = "attesa"
            elif d[tipo] and d[tipo].get("stato") == "in corso":
                d[tipo]["stato"] = "pronta" if d[tipo].get("versione") else "fermato"

    def _avanza(self, puzzle: Puzzle, tipo: str) -> Callable[[str, float], None]:
        inizio, ultimo = time.time(), [0.0]

        def dire(testo: str, quota: float) -> None:
            if self._chiuso or puzzle.eliminato or (self._annulla.is_set() and threading.current_thread() is self._filo):
                raise Annullato
            ora = time.time()
            voce = {"tipo": tipo, "testo": testo, "quota": round(float(quota), 3), "iniziato": inizio}
            prima = self.lavori.get(puzzle.id, {})
            self.lavori[puzzle.id] = voce
            if ora - ultimo[0] > 0.12 or prima.get("testo") != testo:
                ultimo[0] = ora
                self.evento("lavoro", {"puzzle": puzzle.id, "lavoro": voce})
        return dire

    # --- foto --------------------------------------------------------------------------------
    def _foto(self, puzzle: Puzzle) -> None:
        dire = self._avanza(puzzle, FOTO)
        while True:
            attesa = [f["id"] for f in puzzle.copia()["foto"] if f["stato"] in ("attesa", "analisi")]
            if not attesa:
                break
            insieme = attesa[:lavoro.quanti()]
            with puzzle as d:
                for f in d["foto"]:
                    if f["id"] in insieme:
                        f["stato"] = "analisi"
            self.evento("puzzle", {"puzzle": puzzle.id})
            totale = len(puzzle.dati["foto"])
            dire("Cerco i pezzi nelle foto", (totale - len(attesa)) / max(totale, 1))
            esiti = lavoro.mappa(_analizza, [(i, str(puzzle.foto_file(i))) for i in insieme])
            for ident, a in esiti:
                if a is not None and puzzle.foto_file(ident).exists():
                    scrivi_dati(puzzle.cartella / "foto" / f"{ident}.pkl", a)
                with puzzle as d:
                    for f in d["foto"]:
                        if f["id"] == ident:
                            f.update(giudizio(a, f))
            self.evento("puzzle", {"puzzle": puzzle.id})
        if any(f["stato"] == "pronta" for f in puzzle.dati["foto"]):
            self.chiedi(puzzle, RACCOLTA, CALMA)

    # --- tavolo ------------------------------------------------------------------------------
    def _raccolta(self, puzzle: Puzzle) -> None:
        d = puzzle.copia()
        usate = [f for f in d["foto"] if f["stato"] == "pronta" and f["pezzi"]]
        if not usate:
            with puzzle as d:
                d["raccolta"] = d["soluzione"] = None
                azzera(d)
            return
        if (d["raccolta"] or {}).get("stato") == "pronta" and d["raccolta"]["foto"] == [f["id"] for f in usate]:
            return
        self._segna(puzzle, RACCOLTA, stato="in corso", errore=None)
        dire = self._avanza(puzzle, RACCOLTA)
        foto = [Foto(puzzle.foto_file(f["id"]), f["larghezza"], f["altezza"], f["focale35"], f["nome"]) for f in usate]
        analisi = [leggi_dati(puzzle.cartella / "foto" / f"{f['id']}.pkl") for f in usate]
        r = raccogli(foto, analisi, lambda t, q: dire(t, max(0.0, (q - 0.35) / 0.65) * 0.6))
        if not r.pezzi:
            raise NonPronto("In queste foto non trovo pezzi di puzzle.")
        dire("Metto insieme l'immagine del tavolo", 0.6)
        prossimo = puzzle.file("tavolo.nuovo")
        try:
            t = tavolo.disegna(r, prossimo, lambda q: dire("Metto insieme l'immagine del tavolo", 0.6 + 0.2 * q))
            dire("Misuro i pezzi", 0.8)
            ind = self._indizi(puzzle, r, dire)
        except BaseException:
            butta(prossimo)
            raise
        # da qui in poi non ci si ferma più: il tavolo di prima lascia il posto a quello nuovo, tutto insieme
        for nome in ("montato.pkl", "montato.json", "confronto.pkl", "indizi.pkl", "tavolo.jpg"):
            butta(puzzle.file(nome))
        tavolo.scambia(prossimo, puzzle.file("tavolo"))
        scrivi_json(puzzle.file("tavolo.json"), disegni.scena_tavolo(r, t))
        scrivi_dati(puzzle.file("raccolta.pkl"), r)
        if ind is not None:
            scrivi_dati(puzzle.file("indizi.pkl"), ind)
        with self._scambio:
            self._caldo = Caldo(puzzle.id, r, ind)
        bordo = sum(f is not None and f.n_dritti > 0 for f in ind.forme) if ind else 0
        avvisi: dict[str, int] = {}
        for a in r.avvisi:
            avvisi[a["tipo"]] = avvisi.get(a["tipo"], 0) + 1
        with puzzle as d:
            d["raccolta"] = {"stato": "pronta", "foto": [f["id"] for f in usate], "pezzi": len(r.pezzi), "bordo": bordo,
                             "gruppi": r.mosaico.gruppi, "avvisi": avvisi, "larghezza": t.larghezza,
                             "altezza": t.altezza, "casella": round(r.casella * t.scala), "versione": time.time()}
            # la numerazione è cambiata: quello che era montato non vale più
            d["soluzione"] = {"stato": "in corso"} if (puzzle.id, SOLUZIONE) in self._attesa else None
            azzera(d)

    def _indizi(self, puzzle: Puzzle, r: Raccolta, dire: Callable[[str, float], None]) -> Indizi | None:
        if len(r.pezzi) < 12:
            return None
        try:
            return soluzione.prepara(r, lambda testo, q: dire(testo, 0.8 + 0.2 * q))
        except ValueError:
            log.info("puzzle %s: pezzi non ancora misurabili", puzzle.id)
            return None

    # --- soluzione ---------------------------------------------------------------------------
    def _memoria(self, puzzle: Puzzle) -> Caldo:
        with self._scambio:
            if self._caldo is None or self._caldo.id != puzzle.id:
                self._caldo = Caldo(puzzle.id)
            self._caldo.usato = time.monotonic()
            return self._caldo

    def _apri(self, puzzle: Puzzle, c: Caldo, nome: str) -> Raccolta | Indizi | Montato | None:
        with c.blocco:
            f = puzzle.file(f"{nome}.pkl")
            if getattr(c, nome) is None and f.exists():
                try:
                    setattr(c, nome, leggi_dati(f))
                except KeyError:        # misurati da una versione vecchia dell'app: si rifanno dai pezzi
                    if nome != "indizi":
                        raise
                    c.indizi = self._indizi(puzzle, leggi_dati(puzzle.file("raccolta.pkl")), lambda testo, quota: None)
                    scrivi_dati(f, c.indizi)
            return getattr(c, nome)

    def leggi(self, puzzle: Puzzle, nome: str) -> Raccolta | Indizi | Montato | None:
        """Una parte sola dei dati (`raccolta`, `indizi`, `montato`), senza aspettare che finisca il conto in corso."""
        return self._apri(puzzle, self._memoria(puzzle), nome)

    def caldo(self, puzzle: Puzzle) -> Caldo:
        """I dati in memoria di questo puzzle, letti dal disco se serve."""
        with self.pesante:
            c = self._memoria(puzzle)
            for nome in ("raccolta", "indizi", "montato"):
                self._apri(puzzle, c, nome)
            f = puzzle.file("confronto.pkl")
            if c.U is None and c.montato is not None and f.exists():
                U = leggi_dati(f)
                c.U = U.astype(np.float32) if len(U) == len(c.montato.pezzo) else None
            if c.indizi is not None and c.montato is not None:
                c.indizi.tara(c.montato.pesi or c.indizi.pesi)
            return c

    def _vincoli(self, d: dict) -> tuple[dict, set]:
        m = d["montaggio"]
        return ({int(c): (int(p), int(g)) for c, (p, g) in m["fissi"].items()}, {(int(c), int(p)) for c, p in m["vietati"]})

    def _soluzione(self, puzzle: Puzzle) -> None:
        d = puzzle.copia()
        if not d["figura"]:
            raise NonPronto("Manca la figura del puzzle finito.")
        r = d["raccolta"] or {}
        if r.get("stato") != "pronta":
            raise NonPronto(r.get("errore") or "Mancano le foto dei pezzi.")
        c = self.caldo(puzzle)
        if c.indizi is None:
            raise NonPronto("Ci sono troppo pochi pezzi leggibili: aggiungi foto più nitide.")
        dire = self._avanza(puzzle, SOLUZIONE)
        self._segna(puzzle, SOLUZIONE, stato="in corso", errore=None)
        immagine, fig = puzzle.leggi_figura(), d["figura"]
        dire("Cerco la griglia della figura", 0.02)
        righe, colonne = fig.get("righe"), fig.get("colonne")
        prima, griglia = d["montaggio"].get("griglia"), "imposta" if righe else "misurata"
        if prima and [righe, colonne] in ([None, None], prima) and (d["montaggio"]["messi"] or d["montaggio"]["fissi"]):
            (righe, colonne), griglia = prima, "ferma"      # si sta già montando: le caselle restano quelle
        a = soluzione.trova_griglia(c.indizi, immagine, np.array(fig["angoli"], float), fig.get("dichiarati"), righe,
                                    colonne, lambda q: dire("Cerco la griglia della figura", 0.02 + 0.25 * q))
        if prima not in (None, [a.righe, a.colonne]):
            with puzzle as d:       # righe e colonne diverse: le caselle di prima non sono più quelle
                azzera(d)
        fissi, vietati = self._vincoli(puzzle.copia())
        m, U = soluzione.risolvi(c.indizi, immagine, a.angoli, a.righe, a.colonne, fissi, vietati,
                                 lambda t, q: dire(t, 0.28 + 0.6 * q), fig.get("dichiarati"), griglia)
        if prima not in (None, [m.righe, m.colonne]) and (m.righe, m.colonne) != (a.righe, a.colonne):
            with puzzle as d:
                azzera(d)
        # con la figura di un altro puzzle i pezzi trovano posto lo stesso, ma quasi nessuno è sicuro
        riconosciuta = a.convince and (m.sicurezza == soluzione.SICURO).sum() > 0.1 * (m.pezzo >= 0).sum()
        self._pubblica(puzzle, c, m, U, immagine, fig["file"], bool(riconosciuta), dire)

    def _pubblica(self, puzzle: Puzzle, c: Caldo, m: Montato, U: np.ndarray, immagine: np.ndarray, figura: str,
                  sicura: bool, dire: Callable[[str, float], None]) -> Montato:
        """Scrive la soluzione. Se intanto dal tavolo è arrivata una notizia che la smentisce, prima la corregge;
        se è cambiata la figura non vale più e si butta."""
        for prova in range(3):
            fissi, vietati = self._vincoli(puzzle.copia())
            if not _rispetta(m, fissi, vietati):
                m = soluzione.rifai(c.indizi, self.occhio(puzzle, U), m, fissi, vietati, lambda t, q: dire(t, 0.88))
            dire("Ricompongo la figura", 0.9)
            self._segna(puzzle, SOLUZIONE, da_finire=True)      # se il computer si spegne qui, al riavvio si rifà
            scena = disegni.disegna_montato(c.raccolta, c.indizi, m, immagine, puzzle.cartella)
            with puzzle as d:
                if (d["figura"] or {}).get("file") != figura:
                    raise Annullato
                if prova < 2 and not _rispetta(m, *self._vincoli(d)):
                    continue
                scrivi_json(puzzle.file("montato.json"), scena)
                scrivi_dati(puzzle.file("montato.pkl"), m)
                scrivi_dati(puzzle.file("confronto.pkl"), U.astype(np.float16))     # serve a `ricalcola` anche domani
                c.montato, c.U = m, U
                with self._scambio:
                    self._caldo = c
                d["soluzione"] = riassunto(m) | {"stato": "pronta", "figura_riconosciuta": sicura, "versione": time.time()}
                d["montaggio"]["griglia"] = [int(m.righe), int(m.colonne)]
            break
        return m

    def ricalcola(self, puzzle: Puzzle) -> list[int]:
        """Rifà i conti con le notizie arrivate dal tavolo. Restituisce le caselle cambiate."""
        with self.pesante:
            c = self.caldo(puzzle)
            if c.montato is None or c.indizi is None:
                raise NonPronto("Il puzzle non è ancora risolto.")
            dire = self._avanza(puzzle, SOLUZIONE)
            d = puzzle.copia()
            fissi, vietati = self._vincoli(d)
            prima = c.montato
            immagine = puzzle.leggi_figura()
            try:
                if c.U is None:
                    dire("Riapro il puzzle", 0.0)
                    m, U = soluzione.risolvi(c.indizi, immagine, prima.angoli, prima.righe, prima.colonne, fissi, vietati,
                                             lambda t, q: dire(t, 0.85 * q), griglia="ferma")
                else:
                    U = c.U
                    m = soluzione.rifai(c.indizi, self.occhio(puzzle, U), prima, fissi, vietati,
                                        lambda t, q: dire(t, 0.85 * q))
                sicura = (d["soluzione"] or {}).get("figura_riconosciuta", True)
                m = self._pubblica(puzzle, c, m, U, immagine, d["figura"]["file"], sicura, dire)
                cambiate = np.nonzero((m.pezzo != prima.pezzo) | ((m.giro != prima.giro) & (m.pezzo >= 0)))[0]
            finally:
                self.lavori.pop(puzzle.id, None)
                self.evento("lavoro", {"puzzle": puzzle.id, "lavoro": None})
                self.evento("puzzle", {"puzzle": puzzle.id})
            return cambiate.tolist()


def azzera(d: dict) -> None:
    """Il montaggio riparte da capo (l'ordine scelto resta)."""
    d["montaggio"] = {"ordine": d["montaggio"].get("ordine", "bordo"), "messi": [], "fissi": {}, "vietati": [],
                      "saltati": []}


def _rispetta(m: Montato, fissi: soluzione.Fissi, vietati: soluzione.Vietati) -> bool:
    """La soluzione tiene conto di quello che si è visto sul tavolo?"""
    return (all(m.pezzo[c] == p and m.giro[c] == g for c, (p, g) in fissi.items())
            and all(m.pezzo[c] != p for c, p in vietati))


def riassunto(m: Montato) -> dict:
    return {"righe": m.righe, "colonne": m.colonne, "messi": int((m.pezzo >= 0).sum()),
            "sicuri": int((m.sicurezza == SICURO).sum()), "probabili": int((m.sicurezza == PROBABILE).sum()),
            "dubbi": int((m.sicurezza == DUBBIO).sum()), "vuote": int((m.pezzo < 0).sum()),
            "avanzati": len(m.avanzati), "angoli": m.angoli.round(1).tolist()}


def _analizza(a: tuple[str, str]):
    ident, file = a
    try:
        return ident, analizza_foto(file)
    except Exception:       # una foto rovinata non deve fermare le altre
        log.exception("foto %s", ident)
        return ident, None


def giudizio(a, foto: dict) -> dict:
    """Che cosa dire subito a chi ha appena scattato."""
    if a is None:
        return {"stato": "errore", "pezzi": 0, "avviso": "Non riesco a leggere questa foto."}
    interi = [t for t in a.trovati if not t.bordo_foto]
    fuori = {"stato": "pronta", "pezzi": len(interi), "tagliati": len(a.trovati) - len(interi),
             "lato": round(a.lato, 1), "nitidezza": round(a.nitidezza, 2), "avviso": None}
    attaccati = sum(t.attaccato for t in interi)
    if len(interi) < 3:
        fuori["avviso"] = "Qui non vedo pezzi: controlla che il tavolo sia di un colore solo e ben illuminato."
    elif a.lato < 60:
        fuori["avviso"] = "Troppo da lontano: avvicinati, i pezzi sono piccoli."
    elif attaccati > 0.15 * len(interi):
        fuori["avviso"] = f"{attaccati} pezzi si toccano: allargali un po' e rifai la foto."
    return fuori
