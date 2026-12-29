"""Dai pezzi e dalla figura al puzzle montato: dove va ogni pezzo, quanto è sicuro, in che ordine si mette.

Due giri. Il primo usa la figura così com'è: angoli quasi giusti, colori portati a occhio da quelli delle
foto a quelli della stampa. Quasi tutti i pezzi vanno già a posto, e da loro si impara il resto: dove
cadono davvero le caselle e come cambiano i colori. Il secondo giro riparte da lì.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from . import colore as co
from . import confronto as cf
from . import forma as fo
from . import riferimento as rf
from . import solutore as so
from .lavoro import mappa
from .raccolta import Pezzo, Raccolta, ritaglio

PX = 64                     # pixel per casella dei ritagli su cui si ragiona
VUOTA, DUBBIO, PROBABILE, SICURO = 0, 1, 2, 3
STONA = 28.0                # costo di figura e incastri oltre il quale un pezzo è sospetto comunque
OCCHIO = 60.0               # quanto pesa quello che ha visto Claude: più di ogni calcolo, meno delle mani
Avanza = Callable[[str, float], None]
# quello che dice il tavolo vale più di ogni calcolo
Fissi = dict[int, tuple[int, int]]      # {casella: (pezzo, giro)}: questo pezzo sta qui, provato con le mani
Vietati = set[tuple[int, int]]          # {(casella, pezzo)}: provato, non entra


@dataclass
class Indizi:
    """Quello che si sa dei pezzi prima di guardare la figura."""
    forme: list[fo.Forma | None]
    misura: float                       # lato di una casella, sul piano del tavolo
    T: np.ndarray                       # pezzi messi dritti nei quattro giri, in Lab
    M: np.ndarray                       # le loro maschere
    S: np.ndarray                       # costo di ogni coppia di lati (4N, 4N)

    # su disco bastano metà cifre: cento megabyte invece di duecento
    def __getstate__(self) -> dict:
        return self.__dict__ | {k: getattr(self, k).astype(np.float16) for k in "TMS"}

    def __setstate__(self, stato: dict) -> None:
        self.__dict__.update(stato | {k: stato[k].astype(np.float32) for k in "TMS"})

    @property
    def tipi(self) -> np.ndarray:
        return np.array([f.tipi if f is not None else (fo.IGNOTO,) * 4 for f in self.forme])


@dataclass
class Montato:
    """Il puzzle risolto. Le caselle si contano per righe, da in alto a sinistra."""
    righe: int
    colonne: int
    pezzo: np.ndarray                   # (caselle,) indice del pezzo, -1 se la casella è vuota
    giro: np.ndarray                    # (caselle,) quale lato del pezzo sta in alto
    margine: np.ndarray                 # (caselle,) di quanto batte la migliore alternativa (nat)
    sicurezza: np.ndarray               # (caselle,) VUOTA, DUBBIO, PROBABILE o SICURO
    figura: np.ndarray                  # (caselle,) quanto costa la somiglianza con la figura
    incastro: np.ndarray                # (caselle,) il peggiore dei suoi incastri
    angoli: np.ndarray                  # i quattro angoli della figura, corretti
    costo: float = 0.0
    avanzati: list[int] = field(default_factory=list)   # pezzi che non hanno trovato posto


def prepara(r: Raccolta, avanza: Avanza | None = None) -> Indizi:
    """Forme, incastri e colori di tutti i pezzi. Non serve la figura: si fa appena ci sono le foto."""
    dire = avanza or (lambda testo, quota: None)
    dire("Misuro le forme", 0.0)
    forme, combaci, misura = fo.combacia_tutti([p.contorno for p in r.pezzi],
                                               lambda q: dire("Misuro le forme", 0.5 * q), [p.taglio for p in r.pezzi])
    if combaci is None:
        raise ValueError("Pochi pezzi leggibili: servono foto più nitide o più pezzi in vista")
    dire("Ritaglio i pezzi", 0.5)
    ritagli = ritaglia(r, PX * r.casella / misura, lambda q: dire("Ritaglio i pezzi", 0.5 + 0.2 * q))
    dire("Confronto i lati", 0.7)
    colori = np.zeros((len(forme), 4, combaci_punti(forme), 3), np.float32)
    for p, f in enumerate(forme):
        if f is not None:
            img, alfa, o, s = ritagli[p]
            colori[p] = co.colori_lati(_scala(f, o, s), img, alfa, (0, 0), misura * s)
    S = so.matrice_lati(forme, combaci, co.confronta_colori(combaci, colori))
    dire("Preparo il confronto con la figura", 0.9)
    T, M = cf.impronte(ritagli, forme)
    return Indizi(forme, misura, cf.in_lab(T), M, S)


def combaci_punti(forme: list[fo.Forma | None]) -> int:
    return next(f.profili.shape[1] for f in forme if f is not None)


def _scala(f: fo.Forma, o: np.ndarray, s: float) -> fo.Forma:
    """La forma nelle coordinate del ritaglio."""
    return fo.Forma((f.contorno - o) * s, (f.angoli - o) * s, f.tipi, f.lunghezze * s, f.profili * s, f.qualita,
                    f.lato * s)


def ritaglia(r: Raccolta, px_casella: float, avanza: Callable[[float], None] | None = None,
             quali: list[int] | None = None) -> list[tuple]:
    """I ritagli di tutti i pezzi, una foto alla volta: aprire una foto costa più che ritagliarla."""
    quali = list(range(len(r.pezzi))) if quali is None else quali
    leggera = Raccolta(r.foto, r.mosaico, [], r.casella, [], r.spessore)
    per_foto: dict[int, list] = {}
    for k, n in enumerate(quali):
        per_foto.setdefault(r.pezzi[n].foto, []).append((k, r.pezzi[n]))
    fuori: list = [None] * len(quali)
    for blocco in mappa(_ritagli_foto, [(leggera, c, px_casella) for c in per_foto.values()], avanza):
        for k, rit in blocco:
            fuori[k] = rit
    return fuori


def _ritagli_foto(lavoro: tuple[Raccolta, list[tuple[int, Pezzo]], float]) -> list:
    r, compiti, px = lavoro
    return [(k, ritaglio(r, p, px)) for k, p in compiti]


# --- la figura --------------------------------------------------------------------------------

def griglie(ind: Indizi, angoli: np.ndarray, dichiarati: int | None = None, quante: int = 5) -> list:
    """Le griglie (colonne, righe, penalità) che tornano con i pezzi trovati e la forma della figura."""
    n = len(ind.forme)
    bordo = sum(f is not None and f.n_dritti > 0 for f in ind.forme)
    lati = np.hypot(*(np.roll(angoli, -1, 0) - angoli).T)
    prop = float((lati[0] + lati[2]) / max(lati[1] + lati[3], 1e-6))
    cand = so.dimensioni_possibili(n, bordo, prop, dichiarati)
    return [c for c in cand[:quante] if c[2] < cand[0][2] + 6] if cand else []


def _colori_figura(ind: Indizi, FL: np.ndarray, s: so.Soluzione, righe: int, colonne: int) -> np.ndarray:
    """Come passare dai colori delle foto a quelli della stampa, ora che si sa chi sta dove."""
    da, a = [], []
    d = cf.D
    for c in np.nonzero(s.pezzo >= 0)[0]:
        y, x = (c // colonne) * cf.R, (c % colonne) * cf.R
        p, g = s.pezzo[c], s.giro[c]
        m = ind.M[p, g] > 0.95
        da.append(ind.T[p, g][m][::7])
        a.append(FL[y:y + d, x:x + d][m][::7])
    da, a = np.concatenate(da), np.concatenate(a)
    W = cf.impara_colori(da, a)
    for _ in range(3):      # i punti che non tornano (loghi, riflessi, pezzi sbagliati) contano sempre meno
        e = ((cf.cambia_colori(da, W) - a) ** 2).sum(1)
        W = cf.impara_colori(da, a, 1 / (1 + e / max(np.median(e), 1.0)))
    return W


# --- la soluzione -----------------------------------------------------------------------------

def risolvi(ind: Indizi, immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int,
            fissi: Fissi | None = None, vietati: Vietati | None = None,
            avanza: Avanza | None = None) -> tuple[Montato, np.ndarray]:
    """Mette ogni pezzo al suo posto. Restituisce il puzzle montato e quanto ogni pezzo somiglia a ogni
    casella (serve a `rifai`).
    """
    dire = avanza or (lambda testo, quota: None)
    angoli = np.asarray(angoli, float)
    for prova in range(3):
        dire("Confronto i pezzi con la figura", 0.0)
        FL = cf.in_lab(cf.raddrizza(immagine, angoli, righe, colonne).bgr)
        W = cf.colori_iniziali(ind.T, ind.M, FL, np.ones(FL.shape[:2], np.float32))
        U, _ = cf.energia_figura(cf.cambia_colori(ind.T, W), ind.M, FL, righe, colonne)
        dire("Metto i primi pezzi", 0.35)
        sol = so.Solutore(righe, colonne, ind.tipi, ind.S, U, fissi, vietati)
        s = sol.ripassa(sol.cresci(sol.partenze()), giri=6)
        salto = _bordo_spostato(ind.tipi, s, righe, colonne)
        if salto == (0, 0) or prova == 2:
            break
        # la figura era presa una fila più in là: si vede perché i lati dritti non stanno sul bordo
        angoli = rf.sposta(angoli, righe, colonne, -salto[0], -salto[1])
    # secondo giro: figura rimessa in griglia sui pezzi già a posto, colori imparati da loro
    dire("Correggo la figura", 0.6)
    nuovi = rf.riallinea(cf.cambia_colori(ind.T, W), ind.M, FL, angoli, righe, colonne, s.pezzo, s.giro)
    if nuovi is not None:
        angoli = nuovi
        FL = cf.in_lab(cf.raddrizza(immagine, angoli, righe, colonne).bgr)
    W = _colori_figura(ind, FL, s, righe, colonne)
    U, _ = cf.energia_figura(cf.cambia_colori(ind.T, W), ind.M, FL, righe, colonne)
    dire("Ripasso tutte le caselle", 0.8)
    sol = so.Solutore(righe, colonne, ind.tipi, ind.S, U, fissi, vietati,
                      lambda q, t: dire("Rifaccio le zone incerte", 0.88 + 0.11 * q) if t == "zone incerte" else None)
    a = sol.ripassa(s)
    b = sol.ripassa(sol.cresci(sol.partenze()))     # ripartire da capo a volte trova di meglio
    s = sol.rifinisci(min(a, b, key=lambda x: x.costo))
    dire("Fatto", 1.0)
    return descrivi(sol, s, angoli), U


def rifai(ind: Indizi, U: np.ndarray, m: Montato, fissi: Fissi | None = None, vietati: Vietati | None = None,
          avanza: Avanza | None = None) -> Montato:
    """Ricalcola in pochi secondi quando dal tavolo arriva una notizia: un pezzo entra, un altro no."""
    dire = avanza or (lambda testo, quota: None)
    dire("Ricalcolo", 0.0)
    sol = so.Solutore(m.righe, m.colonne, ind.tipi, ind.S, U, fissi, vietati,
                      lambda q, t: dire("Ricalcolo", 0.2 + 0.7 * q) if t == "zone incerte" else None)
    pezzo, giro = m.pezzo.copy(), m.giro.copy()
    for c, p in vietati or ():
        if pezzo[c] == p:
            pezzo[c] = -1
    for c, (p, g) in (fissi or {}).items():
        pezzo[pezzo == p] = -1
        pezzo[c], giro[c] = p, g
    s = sol.rifinisci(sol.ripassa(so.Soluzione(pezzo, giro), giri=16))
    dire("Fatto", 1.0)
    return descrivi(sol, s, m.angoli)


def _bordo_spostato(tipi: np.ndarray, s: so.Soluzione, righe: int, colonne: int) -> tuple[int, int]:
    """Di quante caselle (colonne, righe) è spostato tutto il puzzle: lo dicono i pezzi col lato dritto."""
    fuori = []
    piene = np.nonzero(s.pezzo >= 0)[0]
    lati = np.array([np.roll(tipi[s.pezzo[c]], -int(s.giro[c])) for c in piene]).reshape(-1, 4) == fo.DRITTO
    r, c = np.divmod(piene, colonne)
    for prima, dopo, dove, quante in ((3, 1, c, colonne), (0, 2, r, righe)):
        conta = np.zeros(2 * quante + 1, int)       # quanti lati dritti tornerebbero, per ogni salto
        for lato, meta in ((prima, 0), (dopo, quante - 1)):
            salti, n = np.unique(dove[lati[:, lato]] - meta, return_counts=True)
            conta[salti + quante] += n
        k = int(conta.argmax()) - quante
        fuori.append(k if conta[k + quante] > 2 * conta[quante] + 4 else 0)
    return fuori[0], fuori[1]


def descrivi(sol: so.Solutore, s: so.Soluzione, angoli: np.ndarray) -> Montato:
    """Quanto fidarsi di ogni pezzo messo."""
    margine = sol.margini(s)
    figura, incastro, stona = np.zeros(sol.N), np.zeros(sol.N), sol._stona(s.pezzo, s.giro)
    for c in np.nonzero(s.pezzo >= 0)[0]:
        p, g = s.pezzo[c], s.giro[c]
        figura[c] = sol.U[c, p, g]
        for d in range(4):
            v = sol.vicini[c, d]
            if v >= 0 and s.pezzo[v] >= 0:
                incastro[c] = max(incastro[c], sol.costo_vicino(d, s.pezzo[v], s.giro[v])[p, g])
    sic = np.where(s.pezzo < 0, VUOTA, np.where(margine >= 12, SICURO, np.where(margine >= 5, PROBABILE, DUBBIO)))
    # niente di meglio non vuol dire giusto: se manca il pezzo vero, quello messo lì stona con tutti i vicini
    sic = np.where((sic > DUBBIO) & (stona > STONA), DUBBIO, sic)
    # riconosciuto da Claude: sicuro solo se lo direbbe anche il calcolo da solo
    da_solo = (margine >= 12 + OCCHIO) & (stona <= STONA - OCCHIO)
    sic = np.where(figura < -OCCHIO / 2, np.where(da_solo, SICURO, PROBABILE), sic)
    for c in sol.fissi:
        sic[c] = SICURO
    messi = set(s.pezzo[s.pezzo >= 0].tolist())
    return Montato(sol.R, sol.C, s.pezzo, s.giro, margine, sic, figura, incastro, np.asarray(angoli, float),
                   s.costo, [p for p in range(sol.P) if p not in messi])


# --- l'ordine ---------------------------------------------------------------------------------

def ordine(righe: int, colonne: int, modo: str = "bordo") -> list[int]:
    """In che ordine si montano le caselle.

    "bordo": prima la cornice, girando in senso orario dall'angolo in alto a sinistra, poi l'interno riga
    per riga: ogni pezzo nuovo tocca sempre almeno due pezzi già messi. "righe": tutto riga per riga.
    """
    if modo == "righe" or righe < 3 or colonne < 3:
        return list(range(righe * colonne))
    alto = list(range(colonne))
    destra = [r * colonne + colonne - 1 for r in range(1, righe)]
    basso = [(righe - 1) * colonne + c for c in range(colonne - 2, -1, -1)]
    sinistra = [r * colonne for r in range(righe - 2, 0, -1)]
    dentro = [r * colonne + c for r in range(1, righe - 1) for c in range(1, colonne - 1)]
    return alto + destra + basso + sinistra + dentro
