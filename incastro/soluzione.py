"""Dai pezzi e dalla figura al puzzle montato: dove va ogni pezzo, quanto è sicuro, in che ordine si mette.

Due giri. Il primo usa la figura così com'è: angoli quasi giusti, colori portati a occhio da quelli delle
foto a quelli della stampa. Quasi tutti i pezzi vanno già a posto, e da loro si impara il resto: dove
cadono davvero le caselle e come cambiano i colori. Il secondo giro riparte da lì.
"""

from __future__ import annotations

import time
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
SOGLIE = (3.0, 6.0)         # margine di un pezzo probabile e di uno sicuro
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
    combaci: fo.Combaci                 # quanto si scostano le forme di ogni sporgenza e di ogni incavo
    colore: np.ndarray                  # e i colori ai due lati del taglio
    pesi: so.Pesi = field(default_factory=so.Pesi)      # quanto contano: dipende da come sono venute le foto

    # su disco bastano metà cifre
    def __getstate__(self) -> dict:
        c = self.combaci
        return self.__dict__ | {"T": self.T.astype(np.float16), "M": self.M.astype(np.float16), "_S": None,
                                "colore": self.colore.astype(np.float16),
                                "combaci": fo.Combaci(c.sporgenze, c.incavi, c.scarto.astype(np.float16), c.gioco)}

    def __setstate__(self, stato: dict) -> None:
        self.__dict__.update(stato | {k: stato[k].astype(np.float32) for k in ("T", "M", "colore")})
        self.combaci.scarto = self.combaci.scarto.astype(np.float32)

    @property
    def tipi(self) -> np.ndarray:
        return np.array([f.tipi if f is not None else (fo.IGNOTO,) * 4 for f in self.forme])

    @property
    def S(self) -> np.ndarray:
        """Costo di ogni coppia di lati (4N, 4N)."""
        if getattr(self, "_S", None) is None:
            self._S = so.matrice_lati(self.forme, self.combaci, self.colore, self.pesi)
        return self._S

    def tara(self, pesi: so.Pesi) -> None:
        if pesi != self.pesi:
            self.pesi, self._S = pesi, None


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
    pesi: so.Pesi | None = None         # quanto contavano gli incastri: chi ricalcola usa gli stessi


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
    colore = co.confronta_colori(combaci, colori)
    dire("Preparo il confronto con la figura", 0.9)
    T, M = cf.impronte(ritagli, forme)
    return misurati(forme, misura, cf.in_lab(T), M, combaci, colore)


def misurati(forme: list[fo.Forma | None], misura: float, T: np.ndarray, M: np.ndarray, combaci: fo.Combaci,
             colore: np.ndarray) -> Indizi:
    """Gli indizi coi pesi di partenza degli incastri: quelli giusti si imparano mettendo i primi pezzi."""
    return Indizi(forme, misura, T, M, combaci, colore, so.impara_pesi(combaci, colore, np.zeros((0, 2), int)))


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

def griglie(ind: Indizi, angoli: np.ndarray, dichiarati: int | None = None) -> list[tuple[int, int]]:
    """Le griglie (colonne, righe) da provare sulla figura, dalla più plausibile.

    Prima il numero scritto sulla scatola, poi quanti pezzi si sono trovati, poi sempre di più: se si è fotografata
    una parte sola dei pezzi, la griglia vera è molto più grande. Bastano a un ottavo da quella giusta.
    """
    a, b = rf.misure(angoli)
    n = len(ind.forme)
    prove: list[tuple[int, int]] = []
    totali: list[float] = []
    for tot in [dichiarati or n, n, *(n * 1.25 ** k for k in range(1, 40) if n * 1.25 ** k < max(2200, 1.6 * n)), 0.8 * n]:
        if all(abs(np.log(tot / t)) > 0.12 for t in totali):
            totali.append(tot)
            prove.append((max(2, round(np.sqrt(tot * a / b))), max(2, round(np.sqrt(tot * b / a)))))
    return prove


def trova_griglia(ind: Indizi, immagine: np.ndarray, angoli: np.ndarray, dichiarati: int | None = None,
                  righe: int | None = None, colonne: int | None = None,
                  avanza: Callable[[float], None] | None = None) -> rf.Allineamento:
    """Quante righe e colonne ha il puzzle e dove cadono nella figura. `righe` e `colonne` se si sanno già."""
    angoli, n = np.asarray(angoli, float), len(ind.forme)
    fisse = (colonne, righe) if righe and colonne else None
    a = rf.trova_griglia(immagine, angoli, [fisse] if fisse else griglie(ind, angoli, dichiarati), ind.T, ind.M,
                         ind.forme, n, dichiarati, fisse, avanza)
    if a is not None and a.quota > 0.35:
        return a
    # la figura non aiuta: si va a conti, col numero dei pezzi, quelli di bordo e la forma della figura
    c, r = fisse or _a_conti(n, sum(f is not None and f.n_dritti > 0 for f in ind.forme), angoli, dichiarati)
    return rf.Allineamento(angoli, r, c, 0 if a is None else a.ancore, 0.0 if a is None else a.quota, 1.0)


def _a_conti(pezzi: int, bordo: int, angoli: np.ndarray, dichiarati: int | None) -> tuple[int, int]:
    """(colonne, righe) senza guardare la figura: con c colonne e r righe i pezzi sono c*r, quelli di bordo 2(c+r)-4."""
    a, b = rf.misure(angoli)
    c, r = np.meshgrid(np.arange(2, 90), np.arange(2, 90), indexing="ij")
    pena = rf.quante(c * r, pezzi, dichiarati) + (np.log(a / b * r / c) / 0.09) ** 2 / 2
    if pezzi > 0.8 * (dichiarati or pezzi):
        pena += np.minimum(np.abs(2 * (c + r) - 4 - bordo) / 3, 6)
    i, j = np.unravel_index(int(pena.argmin()), pena.shape)
    return int(c[i, j]), int(r[i, j])


def _impara_lati(ind: Indizi, U: np.ndarray, colonne: int, netto: float = 5.0) -> None:
    """Quanto contano gli incastri in questa partita: si impara dai pezzi che la figura, da sola, mette accanto.

    Con le foto fatte da vicino due lati giusti si scostano di mezzo centesimo di casella, con quelle fatte da
    lontano di due: lo stesso scarto prima è un no e poi un sì.
    """
    u = U.min(2)                                        # (caselle, pezzi)
    dove, chi = u.argmin(0), u.argmin(1)
    due = np.partition(u, 1, axis=0)[:2]
    primi = np.partition(u, 1, axis=1)[:, :2]
    p = np.nonzero((due[1] - due[0] > netto) & (chi[dove] == np.arange(len(dove)))
                   & (primi[dove, 1] - primi[dove, 0] > netto / 2))[0]
    pezzo, giro = np.full(len(u), -1), np.zeros(len(u), int)
    pezzo[dove[p]], giro[dove[p]] = p, U[dove[p], p].argmin(1)
    n = 4 * len(ind.forme)
    quale = [np.full(n, -1), np.full(n, -1)]            # che riga è ogni sporgenza, che colonna ogni incavo
    for q, lati in zip(quale, (ind.combaci.sporgenze, ind.combaci.incavi), strict=True):
        q[lati[:, 0] * 4 + lati[:, 1]] = np.arange(len(lati))
    coppie = []
    for d, passo in ((1, 1), (2, colonne)):
        a = np.nonzero(pezzo >= 0)[0]
        a = a[(a % colonne < colonne - 1) if d == 1 else (a + passo < len(u))]
        a = a[pezzo[a + passo] >= 0]
        b = a + passo
        i, j = 4 * pezzo[a] + (d + giro[a]) % 4, 4 * pezzo[b] + (d + 2 + giro[b]) % 4
        for x, y in ((i, j), (j, i)):
            k = np.stack([quale[0][x], quale[1][y]], 1)
            coppie.append(k[(k >= 0).all(1)])
    ind.tara(so.impara_pesi(ind.combaci, ind.colore, np.concatenate(coppie)))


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
            fissi: Fissi | None = None, vietati: Vietati | None = None, avanza: Avanza | None = None,
            dichiarati: int | None = None, griglia: str = "misurata") -> tuple[Montato, np.ndarray]:
    """Mette ogni pezzo al suo posto. Restituisce il puzzle montato e quanto ogni pezzo somiglia a ogni
    casella (serve a `rifai`).

    `griglia`: "misurata" sulla figura, e se i pezzi montati dicono altro hanno ragione loro; "imposta" da chi usa
    l'app, e resta solo da trovare dove comincia; "ferma" quando dei pezzi sono già stati messi sul tavolo.
    """
    dire = avanza or (lambda testo, quota: None)
    if fissi or vietati:
        griglia = "ferma"
    fisse = (colonne, righe) if griglia == "imposta" else None
    dire("Confronto i pezzi con la figura", 0.0)
    angoli, righe, colonne, s, W = _primo_giro(ind, immagine, np.asarray(angoli, float), righe, colonne, fissi, vietati,
                                               dire, dichiarati, griglia)
    for prova in range(3):
        angoli, sol, s, U = _secondo_giro(ind, immagine, angoli, righe, colonne, fissi, vietati, dire, s, W)
        dove = intera = (0, colonne - 1, 0, righe - 1)
        if griglia != "ferma":      # ora che i pezzi ci sono tutti, il bordo sta dove dicono loro
            dove = _bordi(ind, sol, s, dichiarati, fisse, 0)
        torna = dove == intera
        if torna or prova == 2:
            break
        angoli, s = rf.sposta(angoli, righe, colonne, *dove), _ritaglia(s, colonne, *dove)
        colonne, righe = dove[1] - dove[0] + 1, dove[3] - dove[2] + 1
    dire("Fatto", 1.0)
    return descrivi(sol, s, angoli, ind.pesi), U


ATTORNO = 2         # file in più da ogni parte: nel primo giro i pezzi si montano senza sapere dove finisce il puzzle


def _primo_giro(ind: Indizi, immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int, fissi: Fissi | None,
                vietati: Vietati | None, dire: Avanza, dichiarati: int | None, griglia: str) -> tuple:
    """I pezzi messi con la figura così com'è, su una griglia più larga del dovuto: il bordo vero lo mostrano i
    lati dritti dei pezzi montati, che sono tanti e non si sbagliano tutti insieme."""
    k = 0 if griglia == "ferma" else ATTORNO
    for _ in range(3):
        larghi, R, C = rf.sposta(angoli, righe, colonne, -k, colonne - 1 + k, -k, righe - 1 + k), righe + 2 * k, colonne + 2 * k
        FL = cf.in_lab(cf.raddrizza(immagine, larghi, R, C).bgr)
        dentro = FL[k * cf.R:len(FL) - k * cf.R, k * cf.R:FL.shape[1] - k * cf.R]
        W = cf.colori_iniziali(ind.T, ind.M, dentro, np.ones(dentro.shape[:2], np.float32))
        U, _ = cf.energia_figura(cf.cambia_pezzi(ind.T, W), ind.M, FL, R, C)
        _impara_lati(ind, U, C)
        dire("Metto i primi pezzi", 0.35)
        sol = so.Solutore(R, C, ind.tipi, ind.S, U, fissi, vietati, bordo=k == 0)
        s = sol.ripassa(sol.cresci(sol.partenze()), giri=6)
        if not k:
            return angoli, righe, colonne, s, W
        x0, x1, y0, y1 = _bordi(ind, sol, s, dichiarati, (colonne, righe) if griglia == "imposta" else None)
        angoli = rf.sposta(larghi, R, C, x0, x1, y0, y1)
        righe, colonne = y1 - y0 + 1, x1 - x0 + 1
        if min(x0, y0) >= 0 and x1 < C and y1 < R:
            break
    return angoli, righe, colonne, _ritaglia(s, C, x0, x1, y0, y1), W


def _secondo_giro(ind: Indizi, immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int, fissi: Fissi | None,
                  vietati: Vietati | None, dire: Avanza, s: so.Soluzione, W: np.ndarray) -> tuple:
    """Figura rimessa in griglia sui pezzi già a posto, colori imparati da loro, e si ripassa tutto."""
    inizio = time.monotonic()
    dire("Correggo la figura", 0.6)
    FL = cf.in_lab(cf.raddrizza(immagine, angoli, righe, colonne).bgr)
    nuovi = rf.riallinea(cf.cambia_pezzi(ind.T, W), ind.M, FL, angoli, righe, colonne, s.pezzo, s.giro)
    if nuovi is not None:
        angoli = nuovi
        FL = cf.in_lab(cf.raddrizza(immagine, angoli, righe, colonne).bgr)
    U, _ = cf.energia_figura(cf.cambia_pezzi(ind.T, _colori_figura(ind, FL, s, righe, colonne)), ind.M, FL, righe, colonne)
    _impara_lati(ind, U, colonne)
    dire("Ripasso tutte le caselle", 0.8)
    sol = so.Solutore(righe, colonne, ind.tipi, ind.S, U, fissi, vietati,
                      lambda q, t: dire("Rifaccio le zone incerte", 0.88 + 0.11 * q) if t == "zone incerte" else None)
    a = sol.ripassa(s)
    b = sol.ripassa(sol.cresci(sol.partenze()))     # ripartire da capo a volte trova di meglio
    s = sol.rifinisci(min(a, b, key=lambda x: x.costo),
                      tempo=min(0.5 * (time.monotonic() - inizio), 0.06 * len(ind.forme)))
    return angoli, sol, s, U


def _bordi(ind: Indizi, sol: so.Solutore, s: so.Soluzione, dichiarati: int | None, fisse: tuple[int, int] | None,
           attorno: int = ATTORNO) -> tuple[int, int, int, int]:
    """Dove cominciano e dove finiscono colonne e righe, secondo i pezzi montati su una griglia più larga di
    `attorno` file da ogni parte."""
    piene = np.nonzero(s.pezzo >= 0)[0]
    lati = np.take_along_axis(ind.tipi[s.pezzo[piene]], (np.arange(4) + s.giro[piene][:, None]) % 4, 1)
    previsti = np.array([attorno, sol.C - 1 - attorno, attorno, sol.R - 1 - attorno], float)
    posti = np.stack([piene % sol.C, piene // sol.C], 1)
    certi = sol.margini(s).dolce[piene] > SOGLIE[0]     # dove non si è capito niente i lati dritti sono a caso
    return rf.confini(posti[certi], lati[certi], previsti, len(ind.forme), dichiarati, fisse, posti)


def _ritaglia(s: so.Soluzione, colonne: int, x0: int, x1: int, y0: int, y1: int) -> so.Soluzione:
    """La parte di una soluzione che sta fra quelle colonne e quelle righe."""
    r, c = np.mgrid[y0:y1 + 1, x0:x1 + 1].reshape(2, -1)
    righe = len(s.pezzo) // colonne
    dentro = (r >= 0) & (r < righe) & (c >= 0) & (c < colonne)
    k = np.where(dentro, r * colonne + c, 0)
    return so.Soluzione(np.where(dentro, s.pezzo[k], -1), np.where(dentro, s.giro[k], 0))


def trova(ind: Indizi, immagine: np.ndarray, angoli: np.ndarray, dichiarati: int | None = None,
          avanza: Avanza | None = None) -> tuple[Montato, np.ndarray]:
    """Dalla figura e dal numero scritto sulla scatola al puzzle montato: prima la griglia, poi i pezzi."""
    a = trova_griglia(ind, immagine, angoli, dichiarati)
    return risolvi(ind, immagine, a.angoli, a.righe, a.colonne, avanza=avanza, dichiarati=dichiarati)


def rifai(ind: Indizi, U: np.ndarray, m: Montato, fissi: Fissi | None = None, vietati: Vietati | None = None,
          avanza: Avanza | None = None) -> Montato:
    """Ricalcola in pochi secondi quando dal tavolo arriva una notizia: un pezzo entra, un altro no."""
    dire = avanza or (lambda testo, quota: None)
    dire("Ricalcolo", 0.0)
    ind.tara(m.pesi or ind.pesi)
    sol = so.Solutore(m.righe, m.colonne, ind.tipi, ind.S, U, fissi, vietati,
                      lambda q, t: dire("Ricalcolo", 0.2 + 0.7 * q) if t == "zone incerte" else None)
    pezzo, giro = m.pezzo.copy(), m.giro.copy()
    for c, p in vietati or ():
        if pezzo[c] == p:
            pezzo[c] = -1
    for c, (p, g) in (fissi or {}).items():
        pezzo[pezzo == p] = -1
        pezzo[c], giro[c] = p, g
    s = sol.rifinisci(sol.ripassa(so.Soluzione(pezzo, giro), giri=16), tempo=0.01 * len(ind.forme))
    dire("Fatto", 1.0)
    return descrivi(sol, s, m.angoli, ind.pesi)


def descrivi(sol: so.Solutore, s: so.Soluzione, angoli: np.ndarray, pesi: so.Pesi | None = None) -> Montato:
    """Quanto fidarsi di ogni pezzo messo."""
    margine = sol.margini(s).dolce
    margine = np.minimum(margine, sol.in_blocco(s, margine))
    figura, incastro = np.zeros(sol.N), np.zeros(sol.N)
    for c in np.nonzero(s.pezzo >= 0)[0]:
        p, g = s.pezzo[c], s.giro[c]
        figura[c] = sol.U[c, p, g]
        for d in range(4):
            v = sol.vicini[c, d]
            if v >= 0 and s.pezzo[v] >= 0:
                incastro[c] = max(incastro[c], sol.costo_vicino(d, s.pezzo[v], s.giro[v])[p, g])
    # quello che ha visto Claude conta per mettere il pezzo; sicuro lo è solo se lo direbbe anche il calcolo da solo
    margine = np.where(figura < -OCCHIO / 2, np.maximum(margine - OCCHIO, SOGLIE[0]), margine)
    sic = np.where(s.pezzo < 0, VUOTA, 1 + np.searchsorted(SOGLIE, margine, "right"))
    for c in sol.fissi:
        sic[c] = SICURO
    messi = set(s.pezzo[s.pezzo >= 0].tolist())
    return Montato(sol.R, sol.C, s.pezzo, s.giro, margine, sic, figura, incastro, np.asarray(angoli, float),
                   s.costo, [p for p in range(sol.P) if p not in messi], pesi)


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
