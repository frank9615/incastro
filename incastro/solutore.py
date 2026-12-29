"""Mette ogni pezzo nella sua casella.

Due indizi, misurati nella stessa unità (logaritmi di probabilità, "nat"):
- l'immagine: quanto il pezzo somiglia alla figura di riferimento in quella casella (`U`);
- la forma: quanto i lati combaciano con quelli dei pezzi vicini (`S`).

Non è detto che ci siano tutti i pezzi, né che siano tutti di questo puzzle: una casella può restare vuota
e un pezzo può restare fuori, se metterli costa più che lasciarli lì.

Si parte dai pezzi sicuri, si cresce attorno a loro, poi si ripassa tutto: a turno si prendono
caselle che non si toccano fra loro e se ne ridistribuiscono i pezzi nel modo migliore possibile
(problema di assegnazione, risolto in modo esatto). Ogni ripasso può solo migliorare il totale.

Direzioni: 0 su, 1 destra, 2 giù, 3 sinistra. Un pezzo con giro r mostra in direzione d il suo
lato (d + r) % 4.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from scipy.optimize import linear_sum_assignment, minimize
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .forma import DRITTO, IGNOTO, Combaci, Forma

DR, DC = (-1, 0, 1, 0), (0, 1, 0, -1)
# Costi di un incastro, in nat: sotto zero è un indizio che i due pezzi sono vicini, sopra che non lo sono, zero
# non dice niente. VIETATO è il massimo: più di così no, perché ogni tanto un lato è letto male (un lato vero
# su centocinquanta).
VIETATO = 5.0
FUORI_POSTO = 6.0       # un lato dritto verso l'interno, o una sporgenza verso l'esterno
RARO = 5.3              # un pezzo perso, o uno di un altro puzzle: uno su duecento


@dataclass(frozen=True)
class Pesi:
    """Quanto conta uno scarto di forma, quanto una differenza di colore ai due lati del taglio, e quanto danno
    insieme due lati a caso. Dipende dal taglio del puzzle e da come sono venute le foto: vedi `impara_pesi`. Quelli
    di partenza vengono da quattro puzzle veri."""
    forma: float = 6.2
    e0: float = 0.0062
    colore: float = 3.4
    c0: float = 13.3
    caso: float = 12.0

    def grezzo(self, scarto: np.ndarray, colore: np.ndarray) -> np.ndarray:
        return self.forma * np.log1p((scarto / self.e0) ** 2) + self.colore * np.log1p((colore / self.c0) ** 2)

    def costo(self, scarto: np.ndarray, colore: np.ndarray) -> np.ndarray:
        return -np.logaddexp(self.caso - self.grezzo(scarto, colore), np.float32(-VIETATO))


def impara_pesi(combaci: Combaci, colore: np.ndarray, coppie: np.ndarray, seme: int = 0) -> Pesi:
    """I pesi con cui, in questa partita, il lato giusto vince contro tutti gli altri.

    `coppie`: (k, 2) sporgenza e incavo di pezzi che stanno accanto per certo. Se sono poche contano di più i pesi
    di partenza.
    """
    rng = np.random.default_rng(seme)
    base = Pesi()
    da = np.log([base.forma, base.e0, base.colore, base.c0])
    coppie = coppie[rng.permutation(len(coppie))[:300]]
    blocchi = []
    if len(coppie) >= 20:
        for asse in (0, 1):     # ogni sporgenza contro gli incavi, ogni incavo contro le sporgenze
            s, c = (combaci.scarto, colore) if asse == 0 else (combaci.scarto.T, colore.T)
            altri = rng.permutation(s.shape[1])[:500]
            i, j = coppie[:, asse], coppie[:, 1 - asse]
            blocchi.append((np.concatenate([s[i, j][:, None], s[np.ix_(i, altri)]], 1),
                            np.concatenate([c[i, j][:, None], c[np.ix_(i, altri)]], 1),
                            np.concatenate([np.full((len(i), 1), False), altri[None] == j[:, None]], 1),
                            np.log(s.shape[1] / len(altri))))

        def perdita(t):
            p, somma = Pesi(*np.exp(t), base.caso), 0.0
            for s, c, stesso, quanti in blocchi:
                v = np.where(stesso, -np.inf, -p.costo(s, c))
                v[:, 1:] += quanti
                somma += float(np.mean(np.logaddexp.reduce(v, axis=1) - v[:, 0])) * len(v)
            return somma + float((((t - da) / 0.5) ** 2).sum()) * 2

        da_qui = min((da, da + [0, 0.7, 0, 0], da + [0, 1.2, 0, 0]), key=perdita)
        t = minimize(perdita, da_qui, method="Nelder-Mead", options={"maxiter": 150, "xatol": 0.03, "fatol": 0.05}).x
        base = Pesi(*(float(x) for x in np.exp(t)))
    # due lati a caso, in media, non devono essere un indizio né a favore né contro; il migliore di ogni riga può
    # essere quello giusto e non si conta
    righe = rng.permutation(len(combaci.sporgenze))[:400]
    v = np.sort(base.grezzo(combaci.scarto[righe], colore[righe]).astype(np.float64), 1)[:, 1:]
    return replace(base, caso=float(-np.log(np.exp(-v).mean())) if v.size else base.caso)


def matrice_lati(forme: list[Forma | None], combaci: Combaci, colore: np.ndarray, pesi: Pesi) -> np.ndarray:
    """S[4p+i, 4q+j]: costo (nat) di mettere il lato i del pezzo p contro il lato j del pezzo q."""
    n = 4 * len(forme)
    S = np.full((n, n), VIETATO, np.float32)
    a = combaci.sporgenze[:, 0] * 4 + combaci.sporgenze[:, 1]
    b = combaci.incavi[:, 0] * 4 + combaci.incavi[:, 1]
    v = pesi.costo(combaci.scarto, colore).astype(np.float32)
    S[np.ix_(a, b)] = v
    S[np.ix_(b, a)] = v.T
    # un lato che la foto non mostra può combaciare con tutto; uno dritto, se è all'interno, è letto male
    muti = np.array([f is None or f.tipi[i] in (IGNOTO, DRITTO) for f in forme for i in range(4)])
    S[muti, :] = S[:, muti] = 0
    for p in range(len(forme)):     # un pezzo spostato di una casella non trova più sé stesso accanto
        S[4 * p:4 * p + 4, 4 * p:4 * p + 4] = 0
    return S


def _zitto(quota: float, testo: str) -> None:
    pass


@dataclass
class Soluzione:
    pezzo: np.ndarray   # (righe*colonne,) indice del pezzo, -1 se vuota
    giro: np.ndarray    # (righe*colonne,)
    costo: float = np.inf


@dataclass
class Margini:
    """Quanto costerebbe cambiare ogni casella, in nat."""
    duro: np.ndarray    # l'alternativa migliore
    dolce: np.ndarray   # tutte le alternative insieme: cento pezzi quasi uguali fanno un dubbio anche se nessuno vince
    altra: np.ndarray   # la casella con cui si farebbe lo scambio, -1 se nessuna
    libero: np.ndarray  # il pezzo rimasto fuori che ci andrebbe, -1 se nessuno


class Solutore:
    def __init__(self, righe: int, colonne: int, tipi: np.ndarray, S: np.ndarray, U: np.ndarray | None = None,
                 fissi: dict[int, tuple[int, int]] | None = None,
                 vietati: set[tuple[int, int]] | None = None,
                 avanzamento: Callable[[float, str], None] | None = None, seme: int = 0, bordo: bool = True):
        """`bordo`: la griglia finisce dove finisce il puzzle. Se non si sa ancora, i lati dritti non contano."""
        self.R, self.C, self.N, self.P = righe, colonne, righe * colonne, len(tipi)
        self.tipi, self.S = tipi, S
        self.U = np.zeros((self.N, self.P, 4), np.float32) if U is None else U.astype(np.float32).copy()
        self.avanzamento = avanzamento or _zitto
        self.rng = np.random.default_rng(seme)
        self.fissi = dict(fissi or {})
        self.vicini = np.full((self.N, 4), -1)
        for c in range(self.N):
            for d in range(4):
                r, k = c // self.C + DR[d], c % self.C + DC[d]
                if 0 <= r < self.R and 0 <= k < self.C:
                    self.vicini[c, d] = r * self.C + k
        self.vuota, self.fuori = self._assenze()
        # bordo: verso l'esterno ci vuole un lato dritto, verso l'interno no
        dritto, ignoto = tipi == DRITTO, tipi == IGNOTO
        fuori_posto = np.where(ignoto, 0.7, np.where(dritto, 0, FUORI_POSTO)).astype(np.float32)
        for d in range(4 if bordo else 0):
            lati = [(d + r) % 4 for r in range(4)]
            fuori = self.vicini[:, d] < 0
            self.U[fuori] += fuori_posto[:, lati]
            self.U[~fuori] += FUORI_POSTO * dritto[:, lati]
        for c, p in (vietati or ()):
            self.U[c, p] += 1e3
        for c, (p, g) in self.fissi.items():
            self.U[c] += 1e4
            self.U[:, p] += 1e4
            self.U[c, p, g] = -100.0
        # quanto conviene ogni pezzo in ogni casella, coi vicini segnati in `_firma`: vedi `_netti`
        self._firma = np.full((self.N, 4), -2)
        self._netto = np.empty((self.N, self.P), np.float32)
        self._verso = np.empty((self.N, self.P), np.int8)

    def _assenze(self) -> tuple[float, np.ndarray]:
        """Quanto costa una casella vuota, e quanto ogni pezzo lasciato fuori.

        Se i pezzi sono meno delle caselle si sa già che qualcuna resterà vuota: costa meno. Lasciare fuori un
        pezzo costa di meno se la figura non dice niente di lui (un cielo tutto uguale), perché metterlo in un
        posto qualunque fra cento uguali non è un'informazione.
        """
        parte = np.clip(self.P / max(self.N, 1), 0.02, 1.0)
        vuota = float(np.clip(np.log(parte / max(1.0 - parte, 1e-9)), -2.0, RARO))
        # sotto zero c'è solo quello che ha visto Claude: vale per dove sta il pezzo, non per lasciarlo fuori
        u = np.maximum(self.U, 0).reshape(self.N, -1, 4)
        m = u.min((0, 2))
        neutro = m - np.log(np.exp(m[None, :, None] - u).sum((0, 2)))
        return vuota, (RARO + neutro).astype(np.float32)

    # --- costi -------------------------------------------------------------------------------
    def costo_vicino(self, d: int, q: int, g: int) -> np.ndarray:
        """Per ogni (pezzo, giro): costo del lato d contro il pezzo q con giro g che sta in direzione d."""
        return np.roll(self.S[4 * q + (d + 2 + g) % 4].reshape(-1, 4), -d, 1)

    def costi_casella(self, c: int, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        """(pezzi, giri): figura e incastri coi vicini di adesso."""
        return self._costi(np.array([c]), pezzo, giro)[0]

    def _costi(self, caselle: np.ndarray, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        """`costi_casella` per molte caselle insieme: (caselle, pezzi, giri)."""
        t = self.U[caselle]     # con un elenco di indici è già una copia
        for d in range(4):
            v = self.vicini[caselle, d]
            ok = np.nonzero(v >= 0)[0]
            ok = ok[pezzo[v[ok]] >= 0]
            w = v[ok]
            s = self.S[4 * pezzo[w] + (d + 2 + giro[w]) % 4].reshape(len(ok), self.P, 4)
            t[ok, :, :4 - d] += s[..., d:]
            if d:
                t[ok, :, 4 - d:] += s[..., :d]
        return t

    def _netti(self, caselle: np.ndarray, pezzo: np.ndarray, giro: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(caselle, pezzi): quanto cambia il totale a mettere ogni pezzo in ogni casella, se fosse vuota, e con
        che giro. Si rifà il conto solo dove i vicini sono cambiati: in un ripasso quasi nessuno."""
        v = self.vicini[caselle]
        firma = np.where((v >= 0) & (pezzo[v] >= 0), 4 * pezzo[v] + giro[v], -1)
        rifare = (self._firma[caselle] != firma).any(1)
        vecchie = caselle[rifare]
        for b in np.array_split(vecchie, len(vecchie) // 128 + 1):
            t = self._costi(b, pezzo, giro)
            g = t.argmin(2)
            self._verso[b] = g
            self._netto[b] = np.take_along_axis(t, g[..., None], 2)[..., 0] - self.fuori - np.float32(self.vuota)
        self._firma[vecchie] = firma[rifare]
        return self._netto[caselle], self._verso[caselle]

    def _costi_di(self, caselle: np.ndarray, chi: np.ndarray, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        """Quanto costa il pezzo `chi[k]` nella casella `caselle[k]`, nei quattro giri: (k, 4)."""
        t = self.U[caselle, chi]
        for d in range(4):
            v = self.vicini[caselle, d]
            ok = np.nonzero(v >= 0)[0]
            ok = ok[pezzo[v[ok]] >= 0]
            w = v[ok]
            t[ok] += self.S[(4 * pezzo[w] + (d + 2 + giro[w]) % 4)[:, None],
                            4 * chi[ok, None] + (d + np.arange(4)) % 4]
        return t

    def totale(self, pezzo: np.ndarray, giro: np.ndarray) -> float:
        """Il costo di tutto: chi è messo, chi manca, chi è rimasto fuori."""
        piene = np.nonzero(pezzo >= 0)[0]
        fuori = np.ones(self.P, bool)
        fuori[pezzo[piene]] = False
        t = float(self.U[piene, pezzo[piene], giro[piene]].sum()) + self.vuota * (self.N - len(piene)) \
            + float(self.fuori[fuori].sum())
        for d in (1, 2):
            c = piene[self.vicini[piene, d] >= 0]
            w = self.vicini[c, d]
            c, w = c[pezzo[w] >= 0], w[pezzo[w] >= 0]
            t += float(self.S[4 * pezzo[c] + (d + giro[c]) % 4, 4 * pezzo[w] + (d + 2 + giro[w]) % 4].sum())
        return t

    # --- crescita ----------------------------------------------------------------------------
    def cresci(self, partenza: dict[int, tuple[int, int]]) -> Soluzione:
        """Aggiunge un pezzo alla volta accanto a quelli già messi, sempre dove la scelta è più netta.

        Dove mettere un pezzo qualunque costa più che lasciare vuoto, resta vuoto.
        """
        pezzo, giro = np.full(self.N, -1), np.zeros(self.N, int)
        libero = np.ones(self.P, bool)
        costi = self.U.copy()
        migliore, secondo, gm = np.full(self.N, -1), np.full(self.N, -1), np.zeros(self.N, int)
        voto = np.full(self.N, -np.inf)

        def valuta(c):
            v = np.where(libero, self.vuota + self.fuori - costi[c].min(1), -np.inf)    # quanto conviene
            a = int(v.argmax())
            va, v[a] = float(v[a]), -np.inf
            b = int(v.argmax())
            migliore[c], secondo[c], gm[c] = a, b, int(costi[c, a].argmin())
            voto[c] = min(va - max(float(v[b]), 0.0), 25.0) + 0.35 * va if va > 0 else -np.inf

        def metti(c, p, g):
            pezzo[c], giro[c], libero[p] = p, g, False
            voto[c] = -np.inf
            for d in range(4):
                v = self.vicini[c, d]
                if v >= 0 and pezzo[v] < 0:
                    # visto dalla casella v, c sta in direzione opposta
                    costi[v] += self.costo_vicino((d + 2) % 4, p, g)

        for c, (p, g) in partenza.items():
            metti(c, p, g)
        for c in range(self.N):
            if pezzo[c] < 0 and any(v >= 0 and pezzo[v] >= 0 for v in self.vicini[c]):
                valuta(c)
        passi = 0
        while libero.any():
            c = int(voto.argmax())
            if not np.isfinite(voto[c]):
                break
            p = int(migliore[c])
            metti(c, p, int(gm[c]))
            rifare = set(np.nonzero(np.isfinite(voto) & ((migliore == p) | (secondo == p)))[0].tolist())
            for v in rifare | {int(v) for v in self.vicini[c] if v >= 0 and pezzo[v] < 0}:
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
        tre = np.partition(per_pezzo, 1, axis=1)[:, :2] if self.P > 1 else np.repeat(per_pezzo, 2, 1)
        netto_c = tre[:, 1] - tre[:, 0]
        presi: dict[int, tuple[int, int]] = {}
        for p in np.argsort(-netto_p):
            c = int(c1[p])
            if netto_p[p] < sicuri or p1[c] != p or netto_c[c] < sicuri / 2 or c in presi:
                continue
            g = int(self.U[c, p].argmin())
            if np.partition(self.U[c, p], 1)[1] - self.U[c, p, g] < 3 or self.U[c, p, g] > 4:
                continue
            # chi è già accanto deve poterci stare
            v = [(d, int(v)) for d, v in enumerate(self.vicini[c]) if v in presi]
            if any(self.costo_vicino(d, *presi[w])[p, g] > 1 for d, w in v):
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
        caselle = np.array([c for c in caselle if c not in self.fissi], int)
        if not len(caselle):
            return
        usati = np.zeros(self.P, bool)
        usati[pezzo[pezzo >= 0]] = True
        attuali = pezzo[caselle]
        disponibili = np.concatenate([attuali[attuali >= 0], np.nonzero(~usati)[0]])
        M, G = self._netti(caselle, pezzo, giro)
        M, G = M[:, disponibili], G[:, disponibili]
        conviene = M < 0
        # chi finisce su un pezzo che non conviene resta vuoto; servono almeno tante colonne quante caselle
        mancano = max(0, len(caselle) - len(disponibili))
        M = np.concatenate([np.where(conviene, M, 0), np.zeros((len(caselle), mancano), M.dtype)], 1)
        i, j = linear_sum_assignment(M)
        pieno = j < len(disponibili)
        pieno[pieno] = conviene[i[pieno], j[pieno]]
        pezzo[caselle[i[~pieno]]] = -1
        pezzo[caselle[i[pieno]]] = disponibili[j[pieno]]
        giro[caselle[i[pieno]]] = G[i[pieno], j[pieno]]

    # --- rifinitura --------------------------------------------------------------------------
    def rifinisci(self, s: Soluzione, soglia: float = 7.0, giri: int = 6, tempo: float = np.inf) -> Soluzione:
        """Rifà da capo le zone incerte, tenendo in piedi molte ipotesi insieme.

        Il ripasso sposta un pezzo alla volta e non vede i gruppi intrecciati: sotto un logo, o in mezzo al
        cielo, possono essere da ridistribuire dieci pezzi in un colpo solo. `tempo`: dopo tanti secondi basta così.
        """
        fine = time.monotonic() + tempo
        pezzo, giro = s.pezzo.copy(), s.giro.copy()
        costo = self.totale(pezzo, giro)
        fatte: dict[frozenset, bytes] = {}
        for g in range(giri):
            m = self._scambia(pezzo, giro)
            incerta = m.duro < soglia
            incerta[list(self.fissi)] = False
            zone = self._zone(incerta)
            # chi ha un rivale altrove: le due zone insieme
            zone += [self._allarga([int(c), int(m.altra[c])], 1) for c in np.nonzero(incerta & (m.altra >= 0))[0]]
            for k, z in enumerate(zone):
                if time.monotonic() > fine:
                    break
                z = [c for c in z if c not in self.fissi]
                chiave = frozenset(z)
                attorno = self._allarga(z, 1)
                stato = pezzo[attorno].tobytes() + giro[attorno].tobytes()
                if len(z) > 1 and fatte.get(chiave) != stato:   # niente è cambiato lì attorno: già provata
                    self._zona(z, pezzo, giro)
                    fatte[chiave] = pezzo[attorno].tobytes() + giro[attorno].tobytes()
                self.avanzamento((g + k / len(zone)) / giri, "zone incerte")
            nuovo = self.totale(pezzo, giro)
            if nuovo > costo - 0.05 or time.monotonic() > fine:
                break
            costo = nuovo
        self._scambia(pezzo, giro)
        return Soluzione(pezzo, giro, self.totale(pezzo, giro))

    def _scambia(self, pezzo: np.ndarray, giro: np.ndarray) -> Margini:
        """Scambi a due che migliorano, finché ce ne sono."""
        for _ in range(12):
            m = self.margini(Soluzione(pezzo, giro))
            toccate: set[int] = set()
            for c in np.argsort(m.duro):
                if m.duro[c] > -0.05:
                    break
                zona = [int(c)] + ([int(m.altra[c])] if m.altra[c] >= 0 else [])
                if toccate & set(self._allarga(zona, 1)) or set(zona) & set(self.fissi):
                    continue
                self._zona(zona, pezzo, giro, extra=int(m.libero[c]))
                toccate |= set(zona)
            if not toccate:
                break
        return m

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

    def _zona(self, zona: list[int], pezzo: np.ndarray, giro: np.ndarray, fascio: int = 250, extra: int = -1) -> None:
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
        caselle = np.array(ordine)
        chi = [int(p) for p in pezzo[caselle] if p >= 0]
        usati = np.zeros(self.P, bool)
        usati[pezzo[pezzo >= 0]] = True
        liberi = np.nonzero(~usati)[0]
        if len(liberi):
            t = self._netti(caselle, pezzo, giro)[0][:, liberi]
            chi += np.unique(liberi[np.argsort(t, 1)[:, :3]]).tolist()
            if extra >= 0 and extra not in chi:
                chi.append(extra)
        chi = np.array(chi, int)
        n, m = len(ordine), len(chi)
        if not m:
            return
        posto = {c: k for k, c in enumerate(ordine)}
        fermi = pezzo.copy()        # solo chi resta dov'è
        fermi[caselle] = -1
        base = self._costi(caselle, fermi, giro)[:, chi] - self.fuori[chi][None, :, None]
        coppie = [[(d, posto[int(v)]) for d, v in enumerate(self.vicini[c]) if posto.get(int(v), n) < k]
                  for k, c in enumerate(ordine)]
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
        costo_ora = sum(float(aggiunta(k, ora)[0, ora[0, k]]) if ora[0, k] >= 0 else self.vuota for k in range(n))
        costo, scelta = self._fascio(base, aggiunta, fascio)
        if n > 5:
            vicine = np.array([[posto.get(int(v), -1) for v in self.vicini[c]] for c in ordine])
            decisi = np.array([sum(v >= 0 and fermi[v] >= 0 for v in self.vicini[c]) for c in ordine])
            altro, altra = self._semina(base, Z, colonne, vicine, decisi)
            if altro < costo:
                costo, scelta = altro, altra
        if costo < costo_ora - 0.01:
            for c, q in zip(ordine, scelta, strict=True):
                pezzo[c], giro[c] = (int(chi[q // 4]), int(q % 4)) if q >= 0 else (-1, 0)

    def _fascio(self, base: np.ndarray, aggiunta, fascio: int) -> tuple[float, np.ndarray]:
        """Riempie le caselle in ordine tenendo in piedi le ipotesi migliori."""
        n, m = base.shape[:2]
        minimi = np.minimum(base.min(2), self.vuota)        # (caselle, pezzi): il meno che può costare ognuno
        voti, scelte = np.zeros(1, np.float32), np.full((1, n), -1)
        presi = np.zeros((1, m), bool)
        for k in range(n):
            t = voti[:, None] + aggiunta(k, scelte)
            t[np.repeat(presi, 4, 1)] = np.inf
            t = np.concatenate([t, voti[:, None] + self.vuota], 1)
            piatto = t.ravel()
            quanti = min(3 * fascio, int(np.isfinite(piatto).sum()))
            i = np.argpartition(piatto, quanti - 1)[:quanti] if quanti < len(piatto) else np.arange(len(piatto))
            b, q = np.divmod(i, 4 * m + 1)
            q = np.where(q == 4 * m, -1, q)
            voti, scelte, presi = piatto[i], scelte[b].copy(), presi[b].copy()
            scelte[:, k] = q
            pieni = q >= 0
            presi[np.nonzero(pieni)[0], q[pieni] // 4] = True
            if len(voti) > fascio:      # si tengono quelle che lasciano pezzi buoni per le caselle dopo
                resta = np.zeros(len(voti), np.float32)
                for j in range(k + 1, n):
                    resta += np.where(presi, self.vuota, minimi[j]).min(1)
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
            due = np.partition(t, 1, axis=2)[..., :2] if m > 1 else np.concatenate([t, t + 1e3], 2)
            conviene = self.vuota - due[..., 0]
            voto = np.minimum(np.minimum(due[..., 1], self.vuota) - due[..., 0], 25) + 0.35 * conviene
            voto = voto + caso * self.rng.standard_normal(voto.shape)
            voto[toccate == 0] -= 100
            voto[~libere] = -np.inf
            k = voto.argmax(1)
            libere[R, k] = False
            p = t[R, k].argmin(1)
            costo = t[R, k, p]
            pieni = costo < self.vuota
            q = 4 * p + C.reshape(volte, n, m, 4)[R, k, p].argmin(1)
            totale += np.where(pieni, costo, self.vuota)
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
    def margini(self, s: Soluzione) -> Margini:
        """Per ogni casella, quanto costano le alternative: un altro giro, un altro pezzo, lo scambio con
        un'altra casella, il vuoto."""
        pezzo, giro = s.pezzo, s.giro
        netti = self._netti(np.arange(self.N), pezzo, giro)[0]
        piene, vuote = np.nonzero(pezzo >= 0)[0], np.nonzero(pezzo < 0)[0]
        chi = pezzo[piene]
        k = len(piene)
        m = Margini(np.full(self.N, np.inf), np.full(self.N, np.inf), np.full(self.N, -1), np.full(self.N, -1))
        liberi = np.setdiff1d(np.arange(self.P), chi)
        if len(liberi) and len(vuote):
            t = netti[np.ix_(vuote, liberi)]
            j = t.argmin(1)
            m.duro[vuote], m.libero[vuote] = t[np.arange(len(vuote)), j], liberi[j]
            m.dolce[vuote] = -np.logaddexp.reduce(-t, axis=1)
        if not k:
            return m
        q = np.arange(k)
        propri = self._costi_di(piene, chi, pezzo, giro)
        ora = propri[q, giro[piene]] - self.fuori[chi] - self.vuota
        altri = propri - propri[q, giro[piene]][:, None]
        altri[q, giro[piene]] = np.inf
        # scambio fra due caselle piene; se lì il pezzo dell'altra non conviene, una resta vuota
        A = np.minimum(netti[np.ix_(piene, chi)], 0)
        D = A + A.T - ora[:, None] - ora[None]
        D[q, q] = np.inf
        self._scambi_vicini(D, piene, ora, pezzo, giro)
        voci = np.concatenate([altri, -ora[:, None], netti[np.ix_(piene, liberi)] - ora[:, None],
                               netti[np.ix_(vuote, chi)].T - ora[:, None], D], 1)
        j = voci.argmin(1)
        m.duro[piene] = voci[q, j]
        m.dolce[piene] = -np.logaddexp.reduce(-voci, axis=1)
        f, v = len(liberi), len(vuote)
        m.libero[piene] = np.where((j >= 5) & (j < 5 + f), np.append(liberi, -1)[np.clip(j - 5, 0, f)], -1)
        dove = np.concatenate([vuote, piene])
        m.altra[piene] = np.where(j >= 5 + f, dove[np.clip(j - 5 - f, 0, v + k - 1)], -1)
        return m

    def in_blocco(self, s: Soluzione, soli: np.ndarray) -> np.ndarray:
        """Per ogni casella piena, quanto costerebbe portare altrove tutto il gruppo di pezzi di cui fa parte.

        Dieci pezzi di cielo che si tengono bene fra loro e male con gli altri sembrano sicuri uno per uno, ma il
        gruppo intero può stare una fila più in là. I gruppi si fanno tagliando gli incastri più deboli, a quattro
        livelli. `soli`: quanto costa cambiare una casella alla volta (`margini`).
        """
        pezzo, giro = s.pezzo, s.giro
        fuori = np.full(self.N, np.inf)
        a, b, forza = [], [], []
        for d in (1, 2):
            i = np.nonzero((pezzo >= 0) & (self.vicini[:, d] >= 0))[0]
            i = i[pezzo[self.vicini[i, d]] >= 0]
            j = self.vicini[i, d]
            a.append(i)
            b.append(j)
            forza.append(self.S[4 * pezzo[i] + (d + giro[i]) % 4, 4 * pezzo[j] + (d + 2 + giro[j]) % 4])
        a, b, forza = np.concatenate(a), np.concatenate(b), np.concatenate(forza)
        gruppi = []
        for taglio in (-2.0, -4.0, -6.0, -8.0):
            forti = forza < taglio
            _, chi = connected_components(coo_matrix((forti[forti], (a[forti], b[forti])), (self.N, self.N)), False)
            chi[pezzo < 0] = -1
            legame = np.zeros(chi.max() + 1)
            fra = chi[a] != chi[b]
            np.add.at(legame, chi[a[fra]], -forza[fra])
            np.add.at(legame, chi[b[fra]], -forza[fra])
            ordine = np.argsort(chi, kind="stable")
            ordine = ordine[chi[ordine] >= 0]
            gruppi += [(g, float(legame[chi[g[0]]])) for g in np.split(ordine, np.nonzero(np.diff(chi[ordine]))[0] + 1)
                       if len(g) > 1]
        # chi sta nel posto d'arrivo si sposta gratis solo se è incerto anche lui
        posto = np.zeros(self.N)
        for _ in range(2):
            fuori[:] = np.inf
            for g, legame in gruppi:
                fuori[g] = np.minimum(fuori[g], legame + self._altrove(g, pezzo, giro, posto))
            posto = np.where((pezzo >= 0) & (fuori > 8), np.maximum(soli, 0), 0.0)
        return fuori

    def _altrove(self, g: np.ndarray, pezzo: np.ndarray, giro: np.ndarray, posto: np.ndarray) -> float:
        """Di quanto somiglierebbe meno alla figura il gruppo di caselle `g` spostato altrove, sommando tutti i posti."""
        p, r, c = pezzo[g], g // self.C, g % self.C
        ora = float(self.U[g, p, giro[g]].sum())
        libero = posto.copy()
        libero[g] = 0
        somme = []
        for giri in range(4):
            y, x = r - r.min(), c - c.min()
            alto, largo = self.R - y.max(), self.C - x.max()
            if alto > 0 and largo > 0:
                dy, dx = np.mgrid[:alto, :largo].reshape(2, -1)
                k = (y[:, None] + dy) * self.C + x[:, None] + dx
                t = self.U[k, p[:, None], (giro[g] - giri)[:, None] % 4].sum(0) + libero[k].sum(0)
                if not giri:
                    t[r.min() * largo + c.min()] = np.inf
                somme.append(t)
            r, c = c, -r        # un quarto di giro in senso orario
        return -float(np.logaddexp.reduce(ora - np.concatenate(somme))) if somme else np.inf

    def _scambi_vicini(self, D: np.ndarray, piene: np.ndarray, ora: np.ndarray, pezzo: np.ndarray,
                       giro: np.ndarray) -> None:
        """Se le due caselle si toccano lo scambio va contato coi due pezzi già al posto nuovo."""
        indice = np.full(self.N, -1)
        indice[piene] = np.arange(len(piene))
        for d in (1, 2):
            a = piene[self.vicini[piene, d] >= 0]
            a = a[pezzo[self.vicini[a, d]] >= 0]
            if len(a):
                b = self.vicini[a, d]
                i, j = indice[a], indice[b]
                insieme, uno_solo, fra = self._scambio(a, b, d, pezzo, giro)
                D[i, j] = D[j, i] = np.minimum(np.minimum(insieme, uno_solo), 0) - (ora[i] + ora[j] - fra)

    def _scambio(self, a: np.ndarray, b: np.ndarray, d: int, pezzo: np.ndarray, giro: np.ndarray) -> tuple:
        """Coppie di caselle vicine, `b` in direzione `d` da `a`: quanto costa scambiarne i pezzi, quanto
        spostarne uno solo buttando fuori l'altro, e quanto vale adesso l'incastro fra i due."""
        p, q, giri = pezzo[a], pezzo[b], np.arange(4)
        in_a = self._costi_di(a, q, pezzo, giro) - self.fuori[q, None] - self.vuota
        in_b = self._costi_di(b, p, pezzo, giro) - self.fuori[p, None] - self.vuota
        incastro = self.S[4 * q[:, None, None] + (d + giri[:, None]) % 4, 4 * p[:, None, None] + (d + 2 + giri) % 4]
        insieme = (in_a[:, :, None] + in_b[:, None, :] + incastro).reshape(len(a), -1).min(1)
        fra = self.S[4 * p + (d + giro[a]) % 4, 4 * q + (d + 2 + giro[b]) % 4]
        return insieme, np.minimum(in_a.min(1), in_b.min(1)), fra

    def perdite(self, c: int, pezzo: np.ndarray, giro: np.ndarray) -> np.ndarray:
        """Per ogni pezzo: di quanto peggiora il totale a metterlo in questa casella. Chi c'era prima va al posto
        che lui lascia, o resta fuori."""
        netti = self._netti(np.arange(self.N), pezzo, giro)[0]
        piene = np.nonzero(pezzo >= 0)[0]
        ora = self._costi_di(piene, pezzo[piene], pezzo, giro)[np.arange(len(piene)), giro[piene]] \
            - self.fuori[pezzo[piene]] - self.vuota
        p = int(pezzo[c])
        t = netti[c].copy()
        t[pezzo[piene]] -= ora
        if p < 0:
            return t
        mia = float(ora[piene == c][0])
        t[pezzo[piene]] += np.minimum(netti[piene, p], 0)
        t -= mia
        for d in range(4):
            v = int(self.vicini[c, d])
            if v >= 0 and pezzo[v] >= 0:
                insieme, _, fra = self._scambio(np.array([c]), np.array([v]), d, pezzo, giro)
                t[pezzo[v]] = insieme[0] - (mia + ora[piene == v][0] - fra[0])
        t[p] = 0
        return t
