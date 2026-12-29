"""I conti pesanti, recitati: rispondono subito, e si possono tenere fermi a metà o far fallire.

Servono a provare tutto quello che ci sta attorno (coda, stati, file, pagine) senza aprire una foto.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest

from incastro import disegni, motore, soluzione, tavolo
from incastro.raccolta import Pezzo, Raccolta
from incastro.riferimento import Allineamento
from incastro.soluzione import DUBBIO, PROBABILE, SICURO, Montato

A_FOTO, COLONNE = 10, 5         # quanti pezzi porta ogni foto, e su quante colonne va il puzzle
CASELLA, ORLO = 40, 12


class Misure(SimpleNamespace):
    """Quello che si sa dei pezzi."""

    def tara(self, pesi) -> None:
        self.pesi = pesi


class Passi:
    """I conti pesanti, recitati."""

    def __init__(self):
        self.fatti: list[tuple[str, object]] = []
        self.rotti: dict[str, Exception] = {}               # passo -> l'errore che deve dare
        self._fermi: dict[str, tuple[threading.Event, threading.Event]] = {}
        self.intanto: dict[str, Callable[[], None]] = {}    # passo -> che cosa succede sul tavolo proprio allora

    def nomi(self) -> list[str]:
        return [n for n, _ in self.fatti]

    def di(self, nome: str) -> list:
        return [cosa for n, cosa in self.fatti if n == nome]

    def tieni(self, nome: str) -> threading.Event:
        """Il passo si fermerà a metà; restituisce il segnale che lo fa ripartire."""
        self._fermi[nome] = (threading.Event(), threading.Event())
        return self._fermi[nome][1]

    def aspetta(self, nome: str) -> None:
        assert self._fermi[nome][0].wait(20), f"{nome} non è mai cominciato: {self.nomi()}"

    def _passo(self, nome: str, cosa: object, dire: Callable[[], None]) -> None:
        self.fatti.append((nome, cosa))
        if nome in self.rotti:
            raise self.rotti[nome]
        if nome in self.intanto:
            self.intanto.pop(nome)()
        if nome in self._fermi:
            arrivato, via = self._fermi[nome]
            arrivato.set()
            while not via.wait(0.005):
                dire()          # come i conti veri: ogni tanto dicono a che punto sono, ed è lì che ci si ferma

    # --- al posto dei moduli veri ---
    def analizza(self, file: str):
        self._passo("foto", file, lambda: None)
        q = np.array([[0, 0], [8, 0], [8, 8], [0, 8]], np.float32)
        return SimpleNamespace(trovati=[SimpleNamespace(contorno=q + 10 * k, bordo_foto=False, attaccato=False)
                                        for k in range(A_FOTO)], lato=120.0, nitidezza=1.0)

    def raccogli(self, foto, analisi, avanza) -> Raccolta:
        self._passo("tavolo", [f.nome for f in foto], lambda: avanza("Unisco le foto", 0.5))
        q = np.array([[-40, -40], [40, -40], [40, 40], [-40, 40]], float)
        centri = [np.array([k % 8 * 150.0, k // 8 * 150.0]) for k in range(A_FOTO * len(foto))]
        return Raccolta(foto, SimpleNamespace(gruppi=1), [Pezzo(c, q + c, 0, [(0, 0)]) for c in centri], 100.0, [])

    def indizi(self, r, avanza):
        self._passo("indizi", len(r.pezzi), lambda: avanza("Misuro le forme", 0.5))
        return Misure(forme=[SimpleNamespace(n_dritti=int(k % 4 == 0)) for k in range(len(r.pezzi))], T=None, M=None, pesi=None)

    def griglia(self, ind, img, angoli, dichiarati, righe, colonne, avanza):
        self._passo("griglia", dichiarati, lambda: avanza(0.5))
        return Allineamento(angoli, righe or len(ind.forme) // COLONNE, colonne or COLONNE, 20, 1.0, 0.0)

    def risolvi(self, ind, img, angoli, righe, colonne, fissi, vietati, avanza, dichiarati=None, griglia="misurata"):
        self._passo("soluzione", (righe, colonne, fissi, vietati), lambda: avanza("Metto i primi pezzi", 0.5))
        n = righe * colonne
        return montato(righe, colonne, np.arange(n), fissi, vietati), np.zeros((n, n, 4), np.float32)

    def rifai(self, ind, U, m, fissi, vietati, avanza):
        self._passo("ricalcolo", (U, fissi, vietati), lambda: avanza("Ricalcolo", 0.5))
        return montato(m.righe, m.colonne, m.pezzo, fissi, vietati)

    def disegna(self, r, ind, m, img, cartella):
        """Caselle tutte quadrate, ognuna del colore del suo pezzo."""
        self._passo("disegno", m.pezzo.tolist(), lambda: None)
        larga, alta, caselle = m.colonne * CASELLA + 2 * ORLO, m.righe * CASELLA + 2 * ORLO, []
        finito = np.full((alta, larga, 3), 35, np.uint8)
        for c, p in enumerate(m.pezzo.tolist()):
            y, x = ORLO + c // m.colonne * CASELLA, ORLO + c % m.colonne * CASELLA
            finito[y:y + CASELLA, x:x + CASELLA] = colore(p)
            caselle.append({"c": [x + CASELLA // 2, y + CASELLA // 2], "n": p + 1, "s": int(m.sicurezza[c]), "g": 0.0,
                            "p": [x, y, x + CASELLA, y, x + CASELLA, y + CASELLA, x, y + CASELLA]})
        dati = tavolo.piramide(finito, cartella / "montato")
        tavolo.piramide(np.full_like(finito, 200), cartella / "figura")
        return {**dati, "righe": m.righe, "colonne": m.colonne, "casella": CASELLA, "caselle": caselle, "avanzati": []}

    def tavolo(self, r, cartella, avanza) -> tavolo.Tavolo:
        t = tavolo.Tavolo(r)
        tavolo.piramide(np.full((t.altezza, t.larghezza, 3), (90, 110, 60), np.uint8), cartella)
        (cartella / "tavolo.json").write_text(json.dumps({"larghezza": t.larghezza, "altezza": t.altezza, "pezzi": len(r.pezzi)}))
        return t


def colore(pezzo: int) -> tuple[int, int, int]:
    """Quello del pezzo nella figura ricomposta (blu, verde, rosso)."""
    return 40 + 37 * pezzo % 200, 40 + 91 * pezzo % 200, 40 + 151 * pezzo % 200


def montato(righe: int, colonne: int, pezzo: np.ndarray, fissi: dict, vietati: set) -> Montato:
    """Una soluzione che rispetta quello che si sa dal tavolo, scambiando di posto i pezzi."""
    pezzo, n = pezzo.copy(), righe * colonne
    for c, (p, _) in fissi.items():
        k = int(np.nonzero(pezzo == p)[0][0])
        pezzo[[c, k]] = pezzo[[k, c]]
    for c in range(n):
        if (c, int(pezzo[c])) in vietati:
            k = next(k for k in range(n) if k not in fissi and k != c and (c, int(pezzo[k])) not in vietati
                     and (k, int(pezzo[c])) not in vietati)
            pezzo[[c, k]] = pezzo[[k, c]]
    z, giro = np.zeros(n), np.zeros(n, int)
    sicurezza = np.full(n, SICURO)
    sicurezza[-2:] = PROBABILE, DUBBIO
    for c, (_, g) in fissi.items():
        giro[c] = g
    return Montato(righe, colonne, pezzo, giro, z, sicurezza, z, z, np.zeros((4, 2)))


def recita(m: pytest.MonkeyPatch) -> Passi:
    """Mette i conti recitati al posto di quelli veri."""
    p = Passi()
    for dove, nome, finto in ((motore, "analizza_foto", p.analizza), (motore, "raccogli", p.raccogli),
                              (soluzione, "prepara", p.indizi), (soluzione, "trova_griglia", p.griglia),
                              (soluzione, "risolvi", p.risolvi),
                              (soluzione, "rifai", p.rifai), (disegni, "disegna_montato", p.disegna),
                              (tavolo, "disegna", p.tavolo), (motore, "CALMA", 0.05)):
        m.setattr(dove, nome, finto)
    return p
