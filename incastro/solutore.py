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

from .forma import DRITTO, IGNOTO, Combaci, Forma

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
    # un lato che la foto non mostra può combaciare con tutto: costo neutro
    ignoti = np.array([f is None or f.tipi[i] == IGNOTO for f in forme for i in range(4)])
    S[ignoti, :] = S[:, ignoti] = 0.35 * VIETATO
    for p in range(len(forme)):
        S[4 * p:4 * p + 4, 4 * p:4 * p + 4] = VIETATO
    return S


def _zitto(quota: float, testo: str) -> None:
    pass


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
        self.avanzamento = avanzamento or _zitto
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
        dritto = np.where(tipi == IGNOTO, 0.5, tipi == DRITTO).astype(np.float32)
        for d in range(4):
            fd = dritto[:, [(d + r) % 4 for r in range(4)]]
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
    def ripassa(self, s: Soluzione, giri: int = 40, pazienza: int = 8, solo: np.ndarray | None = None) -> Soluzione:
        """Riassegna i pezzi di molte caselle insieme, in modo esatto, finché non migliora più.

        `solo`: tocca soltanto queste caselle.
        """
        pezzo, giro = s.pezzo.copy(), s.giro.copy()
        corrente, fermo = self.totale(pezzo, giro), 0
        for k in range(giri):
            for insieme in self._insiemi(k):
                self._riassegna(insieme if solo is None else np.intersect1d(insieme, solo), pezzo, giro)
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

    # --- rifinitura --------------------------------------------------------------------------
    def rifinisci(self, s: Soluzione, soglia: float = 12.0, giri: int = 6) -> Soluzione:
        """Rifà da capo le zone incerte, tenendo in piedi molte ipotesi insieme.

        Il ripasso sposta un pezzo alla volta e non vede i gruppi intrecciati: sotto un logo, o in mezzo al
        cielo, possono essere da ridistribuire dieci pezzi in un colpo solo.
        """
        pezzo, giro = s.pezzo.copy(), s.giro.copy()
        costo = self.totale(pezzo, giro)
        fatte: dict[frozenset, bytes] = {}
        for g in range(giri):
            m, rivale = self._scambia(pezzo, giro)
            dove = np.full(self.P, -1)
            dove[pezzo[pezzo >= 0]] = np.nonzero(pezzo >= 0)[0]
            incerta = (m < soglia) | (self._stona(pezzo, giro) > 24)
            incerta[list(self.fissi)] = False
            zone = self._zone(incerta)
            for c in np.nonzero(m < soglia)[0]:     # chi ha un rivale altrove: le due zone insieme
                r = dove[rivale[c]] if rivale[c] >= 0 else -1
                if r >= 0:
                    zone.append(self._allarga([int(c), int(r)], 1))
            for k, z in enumerate(zone):
                z = [c for c in z if c not in self.fissi]
                chiave = frozenset(z)
                attorno = self._allarga(z, 1)
                stato = pezzo[attorno].tobytes() + giro[attorno].tobytes()
                if len(z) > 1 and fatte.get(chiave) != stato:   # niente è cambiato lì attorno: già provata
                    self._zona(z, pezzo, giro)
                    fatte[chiave] = pezzo[attorno].tobytes() + giro[attorno].tobytes()
                self.avanzamento((g + k / len(zone)) / giri, "zone incerte")
            nuovo = self.totale(pezzo, giro)
            if nuovo > costo - 0.05:
                break
            costo = nuovo
        self._scambia(pezzo, giro)
        return Soluzione(pezzo, giro, self.totale(pezzo, giro))

    def _scambia(self, pezzo: np.ndarray, giro: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Scambi a due che migliorano, finché ce ne sono. Restituisce margini e rivali."""
        for _ in range(12):
            m, rivale = self._margini(Soluzione(pezzo, giro))
            dove = np.full(self.P, -1)
            dove[pezzo[pezzo >= 0]] = np.nonzero(pezzo >= 0)[0]
            toccate: set[int] = set()
            for c in np.argsort(m):
                if m[c] > -0.05:
                    break
                r = int(dove[rivale[c]])
                zona = [int(c)] + ([r] if r >= 0 else [])
                if m[c] == -np.inf or toccate & set(self._allarga(zona, 1)) or set(zona) & set(self.fissi):
                    continue
                self._zona(zona, pezzo, giro, extra=[int(rivale[c])])
                toccate |= set(zona)
            if not toccate:
                break
        return m, rivale

    def _stona(self, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        """Quanto ogni pezzo messo stona con la figura e con i vicini, oltre il normale."""
        fuori = np.zeros(self.N)
        for c in np.nonzero(pezzo >= 0)[0]:
            fuori[c] = self.costi_casella(c, pezzo, giro)[pezzo[c], giro[c]] - 2.0 * (pezzo[self.vicini[c]] >= 0).sum()
        return fuori

    def _allarga(self, zona: list[int], passi: int) -> list[int]:
        zona = set(zona)
        for _ in range(passi):
            zona |= {int(v) for c in zona for v in self.vicini[c] if v >= 0}
        return sorted(zona)

    def _zone(self, incerta: np.ndarray, massimo: int = 45) -> list[list[int]]:
        """Le macchie di caselle incerte, allargate alle vicine; quelle grandi si coprono a finestre."""
        resto, zone = set(np.nonzero(incerta)[0].tolist()), []
        while resto:
            macchia, coda = [], [resto.pop()]
            while coda:
                c = coda.pop()
                macchia.append(c)
                for v in self._allarga([c], 2):     # anche se fra le due ce n'è una che sembra certa
                    if v in resto:
                        resto.discard(v)
                        coda.append(v)
            larga = self._allarga(macchia, 1)
            if len(larga) <= massimo:
                zone.append(larga)
                due = self._allarga(larga, 1)
                if len(macchia) > 3 and len(due) <= massimo:
                    zone.append(due)
                continue
            r, c = np.divmod(np.array(macchia), self.C)
            for y in range(r.min() - 1, r.max() + 1, 2):
                for x in range(c.min() - 1, c.max() + 1, 3):
                    if ((r >= y) & (r < y + 5) & (c >= x) & (c < x + 7)).sum() > 2:
                        zone.append([i * self.C + j for i in range(max(y, 0), min(y + 5, self.R))
                                     for j in range(max(x, 0), min(x + 7, self.C))])
        return zone

    def _zona(self, zona: list[int], pezzo: np.ndarray, giro: np.ndarray, fascio: int = 250,
              extra: list[int] | None = None) -> None:
        """La disposizione migliore dei pezzi di poche caselle: si riempiono una alla volta tenendo in piedi
        le `fascio` ipotesi migliori."""
        # in ordine: prima le caselle che toccano più pezzi già decisi
        ordine: list[int] = []
        resto = set(zona)
        while resto:
            c = max(resto, key=lambda z: (sum(v >= 0 and (v in ordine or (v not in resto and pezzo[v] >= 0))
                                              for v in self.vicini[z]), -z))
            ordine.append(c)
            resto.discard(c)
        chi = [int(pezzo[c]) for c in ordine if pezzo[c] >= 0]
        usati = np.zeros(self.P, bool)
        usati[pezzo[pezzo >= 0]] = True
        liberi = np.nonzero(~usati)[0]
        if len(liberi):
            vicini = np.unique([liberi[np.argsort(self.costi_casella(c, pezzo, giro)[liberi].min(1))[:3]]
                                for c in ordine])
            chi += [int(p) for p in vicini]
        chi = np.array(chi + [p for p in extra or [] if p not in chi and not usati[p]])
        n, m = len(ordine), len(chi)
        posto = {c: k for k, c in enumerate(ordine)}
        base = np.empty((n, m, 4), np.float32)
        coppie: list[list[tuple[int, int]]] = [[] for _ in range(n)]
        for k, c in enumerate(ordine):
            t = self.U[c][chi].copy()
            for d in range(4):
                v = int(self.vicini[c, d])
                if v in posto:
                    if posto[v] < k:
                        coppie[k].append((d, posto[v]))
                elif v >= 0 and pezzo[v] >= 0:
                    t += self.costo_vicino(d, pezzo[v], giro[v])[chi]
            base[k] = t
        lati = (4 * chi[:, None] + np.arange(4)).ravel()
        Z = self.S[np.ix_(lati, lati)]
        colonne = [(4 * np.arange(m)[:, None] + (d + np.arange(4)) % 4).ravel() for d in range(4)]

        def aggiunta(k, scelte):
            """Costo della casella k per ogni ipotesi e ogni (pezzo, giro): (ipotesi, 4m)."""
            t = np.repeat(base[k].reshape(1, -1), len(scelte), 0)
            for d, j in coppie[k]:
                q = scelte[:, j]
                a = Z[(q // 4) * 4 + (d + 2 + q % 4) % 4][:, colonne[d]]
                a[q < 0] = 0
                t += a
            return t

        indice = {int(p): i for i, p in enumerate(chi)}
        ora = np.array([[4 * indice[int(pezzo[c])] + int(giro[c]) if pezzo[c] >= 0 else -1 for c in ordine]])
        costo_ora = sum(float(aggiunta(k, ora)[0, ora[0, k]]) if ora[0, k] >= 0 else CASELLA_VUOTA for k in range(n))
        costo, scelta = self._fascio(base, aggiunta, fascio)
        if n > 5:
            vicine = np.array([[posto.get(int(v), -1) for v in self.vicini[c]] for c in ordine])
            decisi = np.array([sum(v >= 0 and int(v) not in posto and pezzo[v] >= 0 for v in self.vicini[c])
                               for c in ordine])
            altro, altra = self._semina(base, Z, colonne, vicine, decisi)
            if altro < costo:
                costo, scelta = altro, altra
        if costo < costo_ora - 0.01:
            for c, q in zip(ordine, scelta, strict=True):
                pezzo[c], giro[c] = (int(chi[q // 4]), int(q % 4)) if q >= 0 else (-1, 0)

    @staticmethod
    def _fascio(base: np.ndarray, aggiunta, fascio: int) -> tuple[float, np.ndarray]:
        """Riempie le caselle in ordine tenendo in piedi le ipotesi migliori."""
        n, m = base.shape[:2]
        minimi = base.min(2)        # (caselle, pezzi): il meno che può costare ognuno in ognuna
        voti, scelte = np.zeros(1, np.float32), np.full((1, n), -1)
        presi = np.zeros((1, m), bool)
        for k in range(n):
            t = voti[:, None] + aggiunta(k, scelte)
            t[np.repeat(presi, 4, 1)] = np.inf
            if m < n:       # mancano pezzi: qualche casella resta vuota
                t = np.concatenate([t, voti[:, None] + CASELLA_VUOTA], 1)
            piatto = t.ravel()
            quanti = min(3 * fascio, int(np.isfinite(piatto).sum()))
            i = np.argpartition(piatto, quanti - 1)[:quanti] if quanti < len(piatto) else np.arange(len(piatto))
            b, q = np.divmod(i, t.shape[1])
            q = np.where(q == 4 * m, -1, q)
            voti, scelte, presi = piatto[i], scelte[b].copy(), presi[b].copy()
            scelte[:, k] = q
            pieni = q >= 0
            presi[np.nonzero(pieni)[0], q[pieni] // 4] = True
            if len(voti) > fascio:      # si tengono quelle che lasciano pezzi buoni per le caselle dopo
                resta = np.zeros(len(voti), np.float32)
                for j in range(k + 1, n):
                    resta += np.where(presi, CASELLA_VUOTA, minimi[j]).min(1)
                i = np.argpartition(voti + resta, fascio)[:fascio]
                voti, scelte, presi = voti[i], scelte[i], presi[i]
        j = int(voti.argmin())
        return float(voti[j]), scelte[j]

    def _semina(self, base: np.ndarray, Z: np.ndarray, colonne: list, vicine: np.ndarray, decisi: np.ndarray,
                volte: int = 72) -> tuple[float, np.ndarray]:
        """Fa ricrescere la zona da zero tante volte insieme, ogni volta con un ordine un po' diverso.

        Come `cresci`: si mette sempre il pezzo dalla scelta più netta. Un po' di caso nell'ordine basta a
        uscire dagli errori a catena, dove una fila intera è spostata di uno.
        """
        n, m = base.shape[:2]
        C = np.repeat(base.reshape(1, n, 4 * m), volte, 0)
        libere, usati = np.ones((volte, n), bool), np.zeros((volte, m), bool)
        toccate = np.repeat(decisi[None], volte, 0)
        scelte = np.full((volte, n), -1)
        totale = np.zeros(volte)
        caso = np.linspace(0, 7, volte)[:, None]
        R = np.arange(volte)
        for _ in range(n):
            t = C.reshape(volte, n, m, 4).min(3)
            t = np.where(usati[:, None], 1e3, t)
            due = np.partition(t, 1, axis=2)[..., :2] if m > 1 else np.repeat(t, 2, 2)
            voto = np.minimum(due[..., 1] - due[..., 0], 25) - 0.35 * due[..., 0] + 0.8 * toccate
            voto = voto + caso * self.rng.standard_normal(voto.shape)
            voto[toccate == 0] -= 100
            voto[~libere] = -np.inf
            k = voto.argmax(1)
            libere[R, k] = False
            p = t[R, k].argmin(1)
            costo = t[R, k, p]
            pieni = costo < 900
            q = 4 * p + C.reshape(volte, n, m, 4)[R, k, p].argmin(1)
            totale += np.where(pieni, costo, CASELLA_VUOTA)
            scelte[R, k] = np.where(pieni, q, -1)
            usati[R[pieni], p[pieni]] = True
            for d in range(4):
                j = vicine[k, d]
                ok = pieni & (j >= 0)
                r = R[ok]
                # visto dalla casella vicina, il pezzo appena messo sta in direzione opposta
                C[r, j[ok]] += Z[(q[ok] // 4) * 4 + (d + q[ok] % 4) % 4][:, colonne[(d + 2) % 4]]
                toccate[r, j[ok]] += 1
        j = int(totale.argmin())
        return float(totale[j]), scelte[j]

    # --- sicurezza ---------------------------------------------------------------------------
    def margini(self, s: Soluzione) -> np.ndarray:
        """Per ogni casella: di quanto il pezzo scelto batte la migliore alternativa, scambi compresi."""
        return self._margini(s)[0]

    def _margini(self, s: Soluzione) -> tuple[np.ndarray, np.ndarray]:
        m, rivale = np.full(self.N, -np.inf), np.full(self.N, -1)
        propri = np.zeros(self.N)
        tutti = np.empty((self.N, self.P), np.float32)
        for c in range(self.N):
            tutti[c] = self.costi_casella(c, s.pezzo, s.giro).min(1)
            if s.pezzo[c] >= 0:
                propri[c] = tutti[c, s.pezzo[c]]
        dove = np.full(self.P, -1)
        dove[s.pezzo[s.pezzo >= 0]] = np.nonzero(s.pezzo >= 0)[0]
        altrove = dove >= 0
        for c in range(self.N):
            p = s.pezzo[c]
            if p < 0:
                continue
            # mettere q al posto di p: se q era in un'altra casella, p va lì
            perdita = tutti[c] - propri[c]
            perdita[altrove] += tutti[dove[altrove], p] - propri[dove[altrove]]
            perdita[p] = np.inf
            # se le due caselle si toccano il conto sopra è falso: la rifinitura le prova davvero, qui no
            for v in self.vicini[c]:
                if v >= 0 and s.pezzo[v] >= 0:
                    perdita[s.pezzo[v]] = max(perdita[s.pezzo[v]], self._scambio(c, int(v), s))
            rivale[c] = int(perdita.argmin())
            m[c] = perdita[rivale[c]]
        return m, rivale

    def _scambio(self, a: int, b: int, s: Soluzione) -> float:
        """Quanto costerebbe scambiare i pezzi di due caselle vicine, coi giri migliori."""
        pa, pb = s.pezzo[a], s.pezzo[b]
        d = int(np.nonzero(self.vicini[a] == b)[0][0])
        e = (d + 2) % 4

        def conto(c, p, salta):
            t = self.U[c][p].copy()
            for k in range(4):
                v = self.vicini[c, k]
                if k != salta and v >= 0 and s.pezzo[v] >= 0:
                    t += self.costo_vicino(k, s.pezzo[v], s.giro[v])[p]
            return t

        def fra(p, q):      # p in a, q in b, per tutti i giri
            i, j = 4 * p + (d + np.arange(4)) % 4, 4 * q + (e + np.arange(4)) % 4
            return self.S[np.ix_(i, j)]

        ora = conto(a, pa, d)[s.giro[a]] + conto(b, pb, e)[s.giro[b]] + fra(pa, pb)[s.giro[a], s.giro[b]]
        poi = conto(a, pb, d)[:, None] + conto(b, pa, e)[None] + fra(pb, pa)
        return float(poi.min() - ora)
