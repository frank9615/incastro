"""Il lavoro in sottofondo: guarda le foto appena arrivano, unisce il tavolo, risolve, ridisegna.

Un solo lavoro pesante alla volta. Se arriva una foto nuova mentre si sta unendo il tavolo, quel lavoro
si ferma e riparte con la foto in più.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import disegni, lavoro, soluzione, tavolo
from . import riferimento as rf
from .progetto import Archivio, Puzzle, leggi_dati, scrivi_dati, scrivi_json
from .raccolta import Foto, Raccolta, analizza_foto, raccogli
from .soluzione import DUBBIO, PROBABILE, SICURO, Indizi, Montato

log = logging.getLogger("incastro.motore")

FOTO, RACCOLTA, SOLUZIONE = "foto", "raccolta", "soluzione"
CALMA = 2.5             # secondi senza foto nuove prima di unire il tavolo


class Annullato(Exception):
    pass


class NonPronto(ValueError):
    """Manca qualcosa per andare avanti: il messaggio è per chi usa l'app."""


@dataclass
class Caldo:
    """I dati pesanti del puzzle aperto, tenuti in memoria."""
    id: str
    raccolta: Raccolta | None = None
    indizi: Indizi | None = None
    montato: Montato | None = None
    U: np.ndarray | None = None


class Motore:
    def __init__(self, archivio: Archivio, evento: Callable[[str, dict], None]):
        self.archivio, self.evento = archivio, evento
        self._attesa: dict[tuple[str, str], float] = {}
        self._cambio = threading.Condition()
        self._annulla = threading.Event()
        self._corrente: tuple[str, str] | None = None
        self.lavori: dict[str, dict] = {}       # puzzle -> {tipo, testo, quota, iniziato}
        self._caldo: Caldo | None = None
        self.pesante = threading.RLock()        # un conto grosso alla volta, anche se lo chiede Claude
        self.finito: Callable[[Puzzle, str], None] = lambda puzzle, tipo: None
        self._chiuso = False
        threading.Thread(target=self._gira, name="motore", daemon=True).start()

    # --- coda --------------------------------------------------------------------------------
    def chiedi(self, puzzle: Puzzle, tipo: str, tra: float = 0.0) -> None:
        with self._cambio:
            self._attesa[puzzle.id, tipo] = time.time() + tra
            if tipo == FOTO and self._corrente == (puzzle.id, RACCOLTA):
                self._attesa.setdefault((puzzle.id, RACCOLTA), time.time() + CALMA)
                self._annulla.set()
            self._cambio.notify_all()

    def ferma(self, puzzle: Puzzle) -> None:
        with self._cambio:
            for k in [k for k in self._attesa if k[0] == puzzle.id]:
                del self._attesa[k]
            if self._corrente and self._corrente[0] == puzzle.id:
                self._annulla.set()

    def occupato(self, puzzle: Puzzle) -> bool:
        with self._cambio:
            return (self._corrente or ("",))[0] == puzzle.id or any(k[0] == puzzle.id for k in self._attesa)

    def dimentica(self, puzzle: Puzzle) -> None:
        self.ferma(puzzle)
        with self.pesante:
            if self._caldo and self._caldo.id == puzzle.id:
                self._caldo = None

    def riprendi(self) -> None:
        """All'avvio: finisce quello che era rimasto a metà."""
        for p in self.archivio.elenco():
            if any(f["stato"] in ("attesa", "analisi") for f in p.dati["foto"]):
                self.chiedi(p, FOTO)
            elif (p.dati["raccolta"] or {}).get("stato") == "in corso":
                self.chiedi(p, RACCOLTA)
            elif (p.dati["soluzione"] or {}).get("stato") == "in corso":
                self.chiedi(p, SOLUZIONE)

    def chiudi(self) -> None:
        self._chiuso = True
        self._annulla.set()
        with self._cambio:
            self._cambio.notify_all()
        lavoro.chiudi()

    def _gira(self) -> None:
        lavoro.rilassa()
        peso = {FOTO: 0, RACCOLTA: 1, SOLUZIONE: 2}
        while not self._chiuso:
            with self._cambio:
                ora = time.time()
                pronti = [(peso[k[1]], t, k) for k, t in self._attesa.items() if t <= ora]
                if not pronti:
                    prossimo = min(self._attesa.values(), default=ora + 3600)
                    self._cambio.wait(max(0.05, prossimo - ora))
                    continue
                ident, tipo = min(pronti)[2]
                del self._attesa[ident, tipo]
                self._corrente = (ident, tipo)
                self._annulla.clear()
            try:
                puzzle = self.archivio.apri(ident)
            except KeyError:
                continue
            try:
                with self.pesante:
                    {FOTO: self._foto, RACCOLTA: self._raccolta, SOLUZIONE: self._soluzione}[tipo](puzzle)
                esito = tipo
            except Annullato:
                esito = None
                self._segna(puzzle, tipo, stato="fermato")
            except NonPronto as e:
                esito = None
                self._segna(puzzle, tipo, stato="errore", errore=str(e))
            except Exception as e:
                log.exception("%s di %s", tipo, ident)
                esito = None
                self._segna(puzzle, tipo, stato="errore", errore=f"Qualcosa è andato storto ({type(e).__name__}: {e})")
            finally:
                with self._cambio:
                    self._corrente = None
                self.lavori.pop(ident, None)
                self.evento("lavoro", {"puzzle": ident, "lavoro": None})
                self.evento("puzzle", {"puzzle": ident})
            if esito:
                self.finito(puzzle, esito)

    def _segna(self, puzzle: Puzzle, tipo: str, **voci) -> None:
        if tipo == FOTO or not puzzle.file("puzzle.json").exists():
            return
        with puzzle as d:
            d[tipo] = (d[tipo] or {}) | voci

    def _avanza(self, puzzle: Puzzle, tipo: str) -> Callable[[str, float], None]:
        inizio, ultimo = time.time(), [0.0]

        def dire(testo: str, quota: float) -> None:
            if self._annulla.is_set() and threading.current_thread().name == "motore":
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
                d["raccolta"] = None
            return
        if (d["raccolta"] or {}).get("stato") == "pronta" and d["raccolta"]["foto"] == [f["id"] for f in usate]:
            return
        self._segna(puzzle, RACCOLTA, stato="in corso")
        dire = self._avanza(puzzle, RACCOLTA)
        foto = [Foto(puzzle.foto_file(f["id"]), f["larghezza"], f["altezza"], f["focale35"], f["nome"]) for f in usate]
        analisi = [leggi_dati(puzzle.cartella / "foto" / f"{f['id']}.pkl") for f in usate]
        r = raccogli(foto, analisi, lambda t, q: dire(t, max(0.0, (q - 0.35) / 0.65) * 0.6))
        if not r.pezzi:
            raise NonPronto("In queste foto non trovo pezzi di puzzle.")
        dire("Metto insieme l'immagine del tavolo", 0.6)
        t = tavolo.disegna(r, puzzle.file("tavolo"), lambda q: dire("Metto insieme l'immagine del tavolo", 0.6 + 0.2 * q))
        scrivi_json(puzzle.file("tavolo.json"), disegni.scena_tavolo(r, t))
        puzzle.file("tavolo.jpg").unlink(missing_ok=True)
        scrivi_dati(puzzle.file("raccolta.pkl"), r)
        dire("Misuro i pezzi", 0.8)
        ind = None
        if len(r.pezzi) >= 12:
            try:
                ind = soluzione.prepara(r, lambda testo, q: dire(testo, 0.8 + 0.2 * q))
                scrivi_dati(puzzle.file("indizi.pkl"), ind)
            except ValueError:
                log.info("puzzle %s: pezzi non ancora misurabili", puzzle.id)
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
            d["soluzione"] = None
            d["montaggio"] |= {"messi": [], "fissi": {}, "vietati": [], "saltati": []}

    # --- soluzione ---------------------------------------------------------------------------
    def caldo(self, puzzle: Puzzle) -> Caldo:
        """I dati in memoria di questo puzzle, letti dal disco se serve."""
        with self.pesante:
            if self._caldo is None or self._caldo.id != puzzle.id:
                self._caldo = Caldo(puzzle.id)
            c = self._caldo
            for nome in ("raccolta", "indizi", "montato"):
                f = puzzle.file(f"{nome}.pkl")
                if getattr(c, nome) is None and f.exists():
                    setattr(c, nome, leggi_dati(f))
            return c

    def _vincoli(self, d: dict) -> tuple[dict, set]:
        m = d["montaggio"]
        return ({int(c): (int(p), int(g)) for c, (p, g) in m["fissi"].items()}, {(int(c), int(p)) for c, p in m["vietati"]})

    def _soluzione(self, puzzle: Puzzle) -> None:
        d = puzzle.copia()
        if not d["figura"]:
            raise NonPronto("Manca la figura del puzzle finito.")
        if (d["raccolta"] or {}).get("stato") != "pronta":
            raise NonPronto("Mancano le foto dei pezzi.")
        c = self.caldo(puzzle)
        if c.indizi is None:
            raise NonPronto("Ci sono troppo pochi pezzi leggibili: aggiungi foto più nitide.")
        dire = self._avanza(puzzle, SOLUZIONE)
        self._segna(puzzle, SOLUZIONE, stato="in corso", errore=None)
        immagine, fig = puzzle.leggi_figura(), d["figura"]
        dire("Cerco la griglia della figura", 0.02)
        angoli = np.array(fig["angoli"], float)
        if fig.get("righe") and fig.get("colonne"):
            candidate = [(fig["colonne"], fig["righe"], 0.0)]
        else:
            candidate = soluzione.griglie(c.indizi, angoli, fig.get("dichiarati"))
        if not candidate:
            raise NonPronto("Con questi pezzi non riesco a capire quante righe e colonne ha il puzzle.")
        a = rf.scegli_griglia(immagine, angoli, candidate, c.indizi.T, c.indizi.M, c.indizi.forme,
                              lambda q: dire("Cerco la griglia della figura", 0.02 + 0.25 * q))
        if a is None:
            colonne, righe = candidate[0][:2]
            griglia = (angoli, righe, colonne, False)
        else:
            griglia = (a.angoli, a.righe, a.colonne, True)
        fissi, vietati = self._vincoli(d)
        m, U = soluzione.risolvi(c.indizi, immagine, *griglia[:3], fissi, vietati,
                                 lambda t, q: dire(t, 0.28 + 0.6 * q))
        self._pubblica(puzzle, c, m, U, immagine, griglia[3], dire)

    def _pubblica(self, puzzle: Puzzle, c: Caldo, m: Montato, U: np.ndarray, immagine: np.ndarray, sicura: bool,
                  dire: Callable[[str, float], None]) -> None:
        dire("Ricompongo la figura", 0.9)
        c.montato, c.U = m, U
        scrivi_dati(puzzle.file("montato.pkl"), m)
        scena = disegni.disegna_montato(c.raccolta, c.indizi, m, immagine, puzzle.cartella)
        scrivi_json(puzzle.file("montato.json"), scena)
        with puzzle as d:
            d["soluzione"] = riassunto(m) | {"stato": "pronta", "figura_riconosciuta": sicura, "versione": time.time()}
        dire("Fatto", 1.0)

    def ricalcola(self, puzzle: Puzzle) -> list[int]:
        """Rifà i conti con le notizie arrivate dal tavolo. Restituisce le caselle cambiate."""
        with self.pesante:
            c = self.caldo(puzzle)
            if c.montato is None or c.indizi is None:
                raise NonPronto("Il puzzle non è ancora risolto.")
            dire = self._avanza(puzzle, SOLUZIONE)
            fissi, vietati = self._vincoli(puzzle.copia())
            prima = c.montato
            immagine = puzzle.leggi_figura()
            try:
                if c.U is None:
                    dire("Riapro il puzzle", 0.0)
                    m, U = soluzione.risolvi(c.indizi, immagine, prima.angoli, prima.righe, prima.colonne, fissi, vietati,
                                             lambda t, q: dire(t, 0.85 * q))
                else:
                    U = c.U
                    m = soluzione.rifai(c.indizi, U, prima, fissi, vietati, lambda t, q: dire(t, 0.85 * q))
                cambiate = np.nonzero((m.pezzo != prima.pezzo) | ((m.giro != prima.giro) & (m.pezzo >= 0)))[0]
                self._pubblica(puzzle, c, m, U, immagine, True, dire)
            finally:
                self.lavori.pop(puzzle.id, None)
                self.evento("lavoro", {"puzzle": puzzle.id, "lavoro": None})
                self.evento("puzzle", {"puzzle": puzzle.id})
            return cambiate.tolist()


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
