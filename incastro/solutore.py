"""Mette ogni pezzo nella sua casella.

Due indizi, misurati nella stessa unità (logaritmi di probabilità, "nat"):
- l'immagine: quanto il pezzo somiglia alla figura di riferimento in quella casella (`U`);
- la forma: quanto i lati combaciano con quelli dei pezzi vicini (`S`).

Si parte dai pezzi sicuri, si cresce attorno a loro, poi si ripassa tutto: a turno si prendono
caselle che non si toccano fra loro e se ne ridistribuiscono i pezzi nel modo migliore possibile
(problema di assegnazione, risolto in modo esatto). Ogni ripasso può solo migliorare il totale.

Direzioni: 0 su, 1 destra, 2 giù, 3 sinistra. Un pezzo con giro r mostra in direzione d il suo
lato (d + r) % 4.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from .forma import DRITTO, Combaci, Forma

DR, DC = (-1, 0, 1, 0), (0, 1, 0, -1)
VIETATO = 14.0      # lati che non possono stare vicini (due sporgenze, un lato dritto all'interno...)
CASELLA_VUOTA = 75.0  # più di quattro lati sbagliati: una casella resta vuota solo se i pezzi sono finiti


def dimensioni_possibili(n_pezzi: int, n_bordo: int, proporzione: float | None = None,
                         dichiarati: int | None = None) -> list[tuple[int, int, float]]:
    """Griglie (colonne, righe, penalità) compatibili con pezzi trovati, pezzi di bordo e forma della figura.

    Un puzzle da "1000" quasi mai ha 1000 pezzi: Ravensburger ne ha 36x28 = 1008, altri 40x25 o 38x27.
    Con c colonne e r righe i pezzi sono c*r e quelli di bordo 2(c+r)-4: due conti che insieme
    individuano la griglia.
    """
    candidati = []
    for c in range(2, 200):
        for r in range(2, 200):
            tot = c * r
            if not 0.9 * n_pezzi - 6 <= tot <= 1.12 * n_pezzi + 10:
                continue
            p = abs(tot - n_pezzi) / max(3.0, 0.004 * n_pezzi) + abs(2 * (c + r) - 4 - n_bordo) / 2.0
            if proporzione:
                # caselle circa quadrate: l'altezza va da 0,8 a 1,25 volte la larghezza
                p += (np.log(proporzione * r / c) / 0.09) ** 2 / 2
            if dichiarati:
                p += 3.0 * (abs(tot - dichiarati) / dichiarati > 0.05)
            candidati.append((c, r, float(p)))
    return sorted(candidati, key=lambda x: x[2])


# Tarati su 1900 coppie di lati vere, fotografate col telefono: quanto pesa uno scarto di forma e quanto
# una differenza di colore ai due lati del taglio.
PESO_FORMA, E0 = 5.4, 0.002
PESO_COLORE, C0 = 3.2, 12.8
TIPICO = 0.004                       # scarto di forma normale fra due lati giusti


def matrice_lati(forme: list[Forma | None], combaci: Combaci, colore: np.ndarray | None = None) -> np.ndarray:
    """S[4p+i, 4q+j]: costo (nat) di mettere il lato i del pezzo p contro il lato j del pezzo q."""
    n = 4 * len(forme)
    S = np.full((n, n), VIETATO, np.float32)
    a = combaci.sporgenze[:, 0] * 4 + combaci.sporgenze[:, 1]
    b = combaci.incavi[:, 0] * 4 + combaci.incavi[:, 1]
    v = PESO_FORMA * (np.log1p((combaci.scarto / E0) ** 2) - np.log1p((TIPICO / E0) ** 2))
    if colore is not None:
        v = v + PESO_COLORE * np.log1p((colore / C0) ** 2)
    v = np.minimum(v, VIETATO).astype(np.float32)
    S[np.ix_(a, b)] = v
    S[np.ix_(b, a)] = v.T
    for p in range(len(forme)):
        S[4 * p:4 * p + 4, 4 * p:4 * p + 4] = VIETATO
        if forme[p] is None:  # forma illeggibile: non si sa, costo neutro
            S[4 * p:4 * p + 4, :] = S[:, 4 * p:4 * p + 4] = 0.35 * VIETATO
    return S


@dataclass
class Soluzione:
    pezzo: np.ndarray   # (righe*colonne,) indice del pezzo, -1 se vuota
    giro: np.ndarray    # (righe*colonne,)
    costo: float = np.inf
    margine: np.ndarray | None = None   # quanto la scelta batte la migliore alternativa (nat)


class Solutore:
    def __init__(self, righe: int, colonne: int, tipi: np.ndarray, S: np.ndarray, U: np.ndarray | None = None,
                 fissi: dict[int, tuple[int, int]] | None = None,
                 vietati: set[tuple[int, int]] | None = None,
                 avanzamento: Callable[[float, str], None] | None = None, seme: int = 0):
        self.R, self.C, self.N, self.P = righe, colonne, righe * colonne, len(tipi)
        self.tipi, self.S = tipi, S
        self.U = np.zeros((self.N, self.P, 4), np.float32) if U is None else U.astype(np.float32).copy()
        self.avanzamento = avanzamento or (lambda f, t: None)
        self.rng = np.random.default_rng(seme)
        self.fissi = dict(fissi or {})
        lati = np.arange(4 * self.P).reshape(self.P, 4)
        self.idx = [lati[:, [(d + r) % 4 for r in range(4)]] for d in range(4)]
        self.vicini = np.full((self.N, 4), -1)
        for c in range(self.N):
            for d in range(4):
                r, k = c // self.C + DR[d], c % self.C + DC[d]
                if 0 <= r < self.R and 0 <= k < self.C:
                    self.vicini[c, d] = r * self.C + k
        # bordo: verso l'esterno ci vuole un lato dritto, verso l'interno no
        dritto = (tipi == DRITTO)
        for d in range(4):
            fd = dritto[:, [(d + r) % 4 for r in range(4)]].astype(np.float32)
            fuori = self.vicini[:, d] < 0
            self.U[fuori] += VIETATO * (1 - fd)
            self.U[~fuori] += 0.6 * VIETATO * fd
        for c, p in (vietati or ()):
            self.U[c, p] += 1e3
        for c, (p, g) in self.fissi.items():
            self.U[c] += 1e4
            self.U[:, p] += 1e4
            self.U[c, p, g] = -100.0

    # --- costi -------------------------------------------------------------------------------
    def costo_vicino(self, d: int, q: int, g: int) -> np.ndarray:
        """Per ogni (pezzo, giro): costo del lato d contro il pezzo q con giro g che sta in direzione d."""
        return self.S[4 * q + (d + 2 + g) % 4][self.idx[d]]

    def costi_casella(self, c: int, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        t = self.U[c].copy()
        for d in range(4):
            v = self.vicini[c, d]
            if v >= 0 and pezzo[v] >= 0:
                t += self.costo_vicino(d, pezzo[v], giro[v])
        return t

    def totale(self, pezzo: np.ndarray, giro: np.ndarray) -> float:
        piene = np.nonzero(pezzo >= 0)[0]
        t = float(self.U[piene, pezzo[piene], giro[piene]].sum()) + CASELLA_VUOTA * (self.N - len(piene))
        for d in (1, 2):
            v = self.vicini[:, d]
            ok = (v >= 0) & (pezzo >= 0)
            ok[ok] &= pezzo[v[ok]] >= 0
            c = np.nonzero(ok)[0]
            w = v[c]
            t += float(self.S[4 * pezzo[c] + (d + giro[c]) % 4, 4 * pezzo[w] + (d + 2 + giro[w]) % 4].sum())
        return t

    # --- crescita ----------------------------------------------------------------------------
    def cresci(self, partenza: dict[int, tuple[int, int]], minimo_vicini: int = 1) -> Soluzione:
        """Aggiunge un pezzo alla volta, sempre dove la scelta è più netta."""
        pezzo, giro = np.full(self.N, -1), np.zeros(self.N, int)
        libero = np.ones(self.P, bool)
        costi = self.U.copy()
        n_vic = np.zeros(self.N, int)
        migliore = np.full(self.N, -1)
        secondo = np.full(self.N, -1)
        voto = np.full(self.N, -np.inf)
        gm = np.zeros(self.N, int)

        def valuta(c):
            t = costi[c].min(1)
            t = np.where(libero, t, np.inf)
            k = min(2, int(libero.sum()))
            if k == 0:
                voto[c] = -np.inf
                return
            if k == 1:
                a = int(np.argmin(t))
                migliore[c], secondo[c], voto[c] = a, -1, 20.0 - t[a] / max(n_vic[c] + 1, 1)
            else:
                i = np.argpartition(t, 1)[:2]
                a, b = i[np.argsort(t[i])]
                migliore[c], secondo[c] = a, b
                # scelta netta, e meglio se appoggiata a più vicini e con un costo basso in assoluto
                voto[c] = min(t[b] - t[a], 25.0) - 0.35 * t[a] + 0.8 * n_vic[c]
            gm[c] = int(np.argmin(costi[c, migliore[c]]))

        def metti(c, p, g):
            pezzo[c], giro[c], libero[p] = p, g, False
            voto[c] = -np.inf
            for d in range(4):
                v = self.vicini[c, d]
                if v >= 0 and pezzo[v] < 0:
                    # visto dalla casella v, c sta in direzione opposta
                    costi[v] += self.costo_vicino((d + 2) % 4, p, g)
                    n_vic[v] += 1

        for c, (p, g) in partenza.items():
            metti(c, p, g)
        frontiera = {c for c in range(self.N) if pezzo[c] < 0 and n_vic[c] >= minimo_vicini}
        for c in frontiera:
            valuta(c)
        passi = 0
        while frontiera and libero.any():
            f = np.fromiter(frontiera, int)
            c = int(f[np.argmax(voto[f])])
            if not np.isfinite(voto[c]):
                break
            p = int(migliore[c])
            metti(c, p, int(gm[c]))
            frontiera.discard(c)
            for d in range(4):
                v = self.vicini[c, d]
                if v >= 0 and pezzo[v] < 0 and n_vic[v] >= minimo_vicini:
                    frontiera.add(int(v))
                    valuta(v)
            for v in frontiera:
                if migliore[v] == p or secondo[v] == p:
                    valuta(v)
            passi += 1
            if passi % 100 == 0:
                self.avanzamento(passi / self.N, "crescita")
        return Soluzione(pezzo, giro, self.totale(pezzo, giro))

    def partenze(self, sicuri: float = 6.0) -> dict[int, tuple[int, int]]:
        """Pezzi che la figura riconosce senza dubbi: un solo posto possibile, e quel posto vuole lui."""
        per_pezzo = self.U.min(2)                     # (caselle, pezzi)
        c1 = per_pezzo.argmin(0)
        due = np.partition(per_pezzo, 1, axis=0)[:2]
        netto_p = due[1] - due[0]
        p1 = per_pezzo.argmin(1)
        tre = np.partition(per_pezzo, 1, axis=1)[:, :2]
        netto_c = tre[:, 1] - tre[:, 0]
        presi: dict[int, tuple[int, int]] = {}
        for p in np.argsort(-netto_p):
            c = int(c1[p])
            if netto_p[p] < sicuri or p1[c] != p or netto_c[c] < sicuri / 2 or c in presi:
                continue
            g = int(self.U[c, p].argmin())
            if np.partition(self.U[c, p], 1)[1] - self.U[c, p, g] < 3 or self.U[c, p, g] > 0.7 * VIETATO:
                continue
            # chi è già accanto deve poterci stare
            v = [(d, int(v)) for d, v in enumerate(self.vicini[c]) if v in presi]
            if any(self.costo_vicino(d, *presi[w])[p, g] > 0.7 * VIETATO for d, w in v):
                continue
            presi[c] = (int(p), g)
        for c, (p, g) in self.fissi.items():
            presi = {k: v for k, v in presi.items() if v[0] != p}
            presi[c] = (p, g)
        return presi

    # --- ripasso -----------------------------------------------------------------------------
    def ripassa(self, s: Soluzione, giri: int = 40, pazienza: int = 8) -> Soluzione:
        """Riassegna i pezzi di molte caselle insieme, in modo esatto, finché non migliora più."""
        pezzo, giro = s.pezzo.copy(), s.giro.copy()
        corrente, fermo = self.totale(pezzo, giro), 0
        for k in range(giri):
            for insieme in self._insiemi(k):
                self._riassegna(insieme, pezzo, giro)
            nuovo = self.totale(pezzo, giro)
            fermo = fermo + 1 if nuovo > corrente - 0.05 else 0
            corrente = nuovo
            self.avanzamento((k + 1) / giri, "ripasso")
            if fermo >= pazienza:
                break
        return Soluzione(pezzo, giro, corrente)

    def _insiemi(self, k: int):
        """Gruppi di caselle che non si toccano: la scacchiera, poi estrazioni a caso."""
        righe, col = np.divmod(np.arange(self.N), self.C)
        if k % 4 == 0:
            return [np.nonzero((righe + col) % 2 == q)[0] for q in (0, 1)]
        gruppi = []
        for _ in range(2):
            preso, vietato = [], np.zeros(self.N, bool)
            for c in self.rng.permutation(self.N):
                if not vietato[c]:
                    preso.append(c)
                    v = self.vicini[c]
                    vietato[v[v >= 0]] = True
            gruppi.append(np.array(preso))
        return gruppi

    def _riassegna(self, caselle: np.ndarray, pezzo: np.ndarray, giro: np.ndarray):
        caselle = np.array([c for c in caselle if c not in self.fissi])
        if not len(caselle):
            return
        usati = np.zeros(self.P, bool)
        usati[pezzo[pezzo >= 0]] = True
        attuali = pezzo[caselle]
        disponibili = np.concatenate([attuali[attuali >= 0], np.nonzero(~usati)[0]])
        M = np.empty((len(caselle), len(disponibili) + len(caselle)), np.float32)
        G = np.empty((len(caselle), len(disponibili)), np.int8)
        for i, c in enumerate(caselle):
            t = self.costi_casella(c, pezzo, giro)[disponibili]
            G[i] = t.argmin(1)
            M[i, :len(disponibili)] = np.take_along_axis(t, G[i][:, None].astype(int), 1)[:, 0]
        M[:, len(disponibili):] = CASELLA_VUOTA
        i, j = linear_sum_assignment(M)
        pieno = j < len(disponibili)
        pezzo[caselle[i[~pieno]]] = -1
        pezzo[caselle[i[pieno]]] = disponibili[j[pieno]]
        giro[caselle[i[pieno]]] = G[i[pieno], j[pieno]]

    # --- sicurezza ---------------------------------------------------------------------------
    def margini(self, s: Soluzione) -> np.ndarray:
        """Per ogni casella: di quanto il pezzo scelto batte la migliore alternativa, scambi compresi."""
        m = np.full(self.N, -np.inf)
        propri = np.zeros(self.N)
        tutti = np.empty((self.N, self.P), np.float32)
        for c in range(self.N):
            tutti[c] = self.costi_casella(c, s.pezzo, s.giro).min(1)
            if s.pezzo[c] >= 0:
                propri[c] = tutti[c, s.pezzo[c]]
        dove = np.full(self.P, -1)
        dove[s.pezzo[s.pezzo >= 0]] = np.nonzero(s.pezzo >= 0)[0]
        for c in range(self.N):
            p = s.pezzo[c]
            if p < 0:
                continue
            # mettere q al posto di p: se q era in un'altra casella, p va lì
            perdita = tutti[c] - propri[c]
            altrove = dove >= 0
            perdita[altrove] += tutti[dove[altrove], p] - propri[dove[altrove]]
            perdita[p] = np.inf
            m[c] = perdita.min()
        return m
