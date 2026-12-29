"""«Che pezzo è?»: riconosce i pezzi di una foto nuova fra quelli già numerati.

Mentre si monta, i pezzi si spostano, e il numero vale solo per il posto in cui stavano. Il contorno di
un pezzo però è come un'impronta digitale: basta una foto, anche di un pezzo solo e un po' di sbieco, per
ritrovarne il numero e sapere dove va e come va girato.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree

from . import confronto as cf
from . import forma as fo
from .disegni import sagoma
from .motore import Motore, NonPronto
from .progetto import FOTO_MASSIMA, Puzzle, apri_immagine
from .raccolta import Foto, Raccolta, analizza_foto, raccogli
from .soluzione import Indizi

PUNTI = 256
RUMORE = 0.0075                 # quanto si scostano due contorni misurati dello stesso pezzo, in parti di lato
SBIECO = 0.05                   # quanto è normale che una foto di sbieco schiacci un pezzo
COLORE = np.array([13.0, 7.0, 7.0], np.float32)     # differenze normali di luce e di bilanciamento, in Lab
GRANA = 7.0                     # differenze normali punto per punto, tolta la media
LATO_DIVERSO = 0.09             # due lati più diversi di così sono «un altro lato» e basta: uno può essere ritagliato male
# Costi misurati con prove/prova_riconosci.py: il pezzo giusto costa quasi sempre meno di 7 e mai più di 10;
# quando il pezzo giusto manca, il più somigliante degli altri costa quasi sempre più di 12.
CERTO, TETTO = 8.0, 12.0        # sotto il primo ci si può fidare, oltre il secondo non è nessuno dei pezzi numerati
POCO, MOLTO = 3.0, 7.0          # vantaggio sul secondo candidato: probabile, sicuro


@dataclass
class Riconosciuto:
    contorno: np.ndarray            # nella foto nuova
    pezzo: int                      # indice fra i pezzi numerati, -1 se non è fra quelli
    angoli: np.ndarray | None       # i quattro angoli del pezzo numerato, riportati nella foto nuova
    costo: float
    secondo: float                  # il costo del secondo candidato
    sicuro: bool


def _tondo(c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Baricentro della sagoma e matrice che la rende «tonda» (stesso ingombro in ogni direzione).

    Una foto di sbieco schiaccia il pezzo; reso tondo, torna uguale a quello visto dall'alto, a meno di una rotazione.
    """
    m = cv2.moments((c - c[0]).astype(np.float32).reshape(-1, 1, 2))
    w, V = np.linalg.eigh(np.array([[m["mu20"], m["mu11"]], [m["mu11"], m["mu02"]]]) / m["m00"])
    return c[0] + np.array([m["m10"], m["m01"]]) / m["m00"], (V / np.sqrt(w)) @ V.T


def _firma(c: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Il contorno reso tondo, a passi uguali, come numeri complessi: girarlo è moltiplicarlo. Con centro e matrice."""
    if fo.area(c) < 0:
        c = c[::-1]
    o, B = _tondo(c)
    z = fo.ricampiona((c - o) @ B, PUNTI, chiuso=True) @ [1, 1j]
    return z / np.sqrt(np.mean(np.abs(z) ** 2)), o, B


def _affina(noto: np.ndarray, nuovo: np.ndarray, albero: cKDTree, A: np.ndarray, giri: int = 8) -> tuple[float, float, np.ndarray]:
    """Porta il contorno noto su quello nuovo con una trasformazione affine: così perdona la foto di sbieco.

    Restituisce lo scarto rimasto (in punti della foto), quanto la trasformazione schiaccia, e la trasformazione.
    """
    U = np.column_stack([noto, np.ones(len(noto))])
    for _ in range(giri):
        d, i = albero.query(U @ A)
        ok = d <= max(np.quantile(d, 0.92), 1e-9)       # un granello di sporco non deve tirare tutto
        A = np.linalg.lstsq(U[ok], nuovo[i[ok]], rcond=None)[0]
    q = U @ A
    avanti, indietro = albero.query(q)[0], cKDTree(q).query(nuovo)[0]
    s = np.linalg.svd(A[:2], compute_uv=False)
    if np.linalg.det(A[:2]) <= 0 or s[0] > 1.5 * s[1]:
        return np.inf, np.inf, A
    # i punti lontani contano, ma non all'infinito: può esserci un'ombra o un dito
    tetto = 4 * np.median(avanti) + 1e-9
    scarto = np.sqrt((np.mean(np.minimum(avanti, tetto) ** 2) + np.mean(np.minimum(indietro, tetto) ** 2)) / 2)
    return float(scarto), float(np.log(s[0] / s[1])), A


class Riconoscitore:
    """Tiene pronte le impronte dei pezzi numerati: riconoscerne uno nuovo costa pochi centesimi di secondo."""

    def __init__(self, contorni: list[np.ndarray | None], forme: list[fo.Forma | None], T: np.ndarray, M: np.ndarray):
        self.quali = np.array([p for p, f in enumerate(forme) if f is not None])
        self.contorni = [contorni[p] for p in self.quali]
        self.angoli = [forme[p].angoli for p in self.quali]
        self.lato = np.array([forme[p].lato for p in self.quali])
        self.radi = [fo.ricampiona(c, 90, chiuso=True) for c in self.contorni]
        self.T, self.M = T, M           # il primo giro dei pezzi già messi dritti, in Lab
        firme = [_firma(c) for c in self.contorni]
        self.firme = np.fft.fft(np.array([z for z, _, _ in firme]), axis=1)
        self.tondi = [(o, B) for _, o, B in firme]
        self.lati = np.array([forme[p].profili / forme[p].lunghezze[:, None, None] for p in self.quali], np.float32)
        self.tipi = np.array([forme[p].tipi for p in self.quali])

    @classmethod
    def da(cls, r: Raccolta, ind: Indizi) -> Riconoscitore:
        return cls([p.contorno for p in r.pezzi], ind.forme, ind.T[:, 0], ind.M[:, 0])

    def candidati(self, contorno: np.ndarray, foto_lab: np.ndarray | None = None, quanti: int = 16) -> list[tuple]:
        """[(costo, posto fra i noti, trasformazione, scarto, schiacciato, colore)], dal più probabile."""
        nuovo = fo.ricampiona(contorno, 900, chiuso=True)
        albero = cKDTree(nuovo)
        # una prima occhiata veloce a tutti, poi i conti precisi solo per chi può vincere
        svelti = []
        for k, A in [*self._per_contorno(contorno, quanti), *self._per_lati(contorno, quanti)]:
            s, _, A = _affina(self.radi[k], nuovo, albero, A, giri=3)
            svelti.append((s / np.sqrt(abs(np.linalg.det(A[:2]))) / self.lato[k] if np.isfinite(s) else np.inf, k, A))
        esiti: dict[int, tuple] = {}
        for grezzo, k, A in sorted(svelti, key=lambda e: e[0])[:quanti // 2]:
            if not np.isfinite(grezzo):
                break
            noto = fo.ricampiona(self.contorni[k], 360, chiuso=True)
            s, sch, A = _affina(noto, nuovo, albero, A)
            if not np.isfinite(s):
                continue
            s /= np.sqrt(abs(np.linalg.det(A[:2]))) * self.lato[k]
            col = self._colore(k, A, foto_lab) if foto_lab is not None else 0.0
            e = ((s / RUMORE) ** 2 + 0.5 * (sch / SBIECO) ** 2 + col, k, A, s, sch, col)
            if k not in esiti or e[0] < esiti[k][0]:
                esiti[k] = e
        return sorted(esiti.values(), key=lambda e: e[0])

    def _per_contorno(self, contorno: np.ndarray, quanti: int) -> list[tuple[int, np.ndarray]]:
        """I pezzi con tutto il contorno più simile, ognuno con la trasformazione da cui partire."""
        z, o, B = _firma(contorno)
        c = np.fft.ifft(np.fft.fft(z) * np.conj(self.firme), axis=1)    # quanto si somigliano, per ogni punto di partenza
        fuori = []
        for k in np.argsort(-np.abs(c).max(1))[:quanti]:
            v = c[k][int(np.argmax(np.abs(c[k])))]
            w = v / abs(v)
            # punti in riga per matrice: si rende tondo il noto, lo si gira, e lo si schiaccia come nella foto
            ok, Bk = self.tondi[k]
            A = Bk @ np.array([[w.real, w.imag], [-w.imag, w.real]]) @ np.linalg.inv(B)
            fuori.append((int(k), np.vstack([A, o - ok @ A])))
        return fuori

    def _per_lati(self, contorno: np.ndarray, quanti: int) -> list[tuple[int, np.ndarray]]:
        """I pezzi con i lati più simili. Un lato può essere anche tutto sbagliato: gli altri tre bastano."""
        o, B = _tondo(contorno)
        f = fo.analizza((contorno - o) @ B * 100)
        if f is None:
            return []
        mio = (f.profili / f.lunghezze[:, None, None]).astype(np.float32)
        d = np.sqrt(((self.lati[:, None] - mio[None, :, None]) ** 2).sum(-1).mean(-1))      # pezzo, lato mio, lato suo
        d[self.tipi[:, None, :] != f.tipi[None, :, None]] = LATO_DIVERSO
        d = np.minimum(d, LATO_DIVERSO)
        i = np.arange(4)
        giri = np.stack([d[:, i, (i + g) % 4].sum(1) for g in i], 1)
        angoli = f.angoli / 100 @ np.linalg.inv(B) + o
        fuori = []
        for k in np.argsort(giri.min(1))[:quanti]:
            suoi = np.roll(self.angoli[k], -int(giri[k].argmin()), axis=0)
            fuori.append((int(k), np.linalg.lstsq(np.column_stack([suoi, np.ones(4)]), angoli, rcond=None)[0]))
        return fuori

    def _colore(self, k: int, A: np.ndarray, lab: np.ndarray) -> float:
        """Quanto il disegno stampato è diverso, perdonando luce e bilanciamento."""
        p = self.quali[k]
        q = np.array([[0, 0], [cf.R, 0], [cf.R, cf.R], [0, cf.R]], float) + cf.BORDO - 0.5
        S = np.vstack([cf._simile(self.angoli[k], q), [0, 0, 1]])           # pezzo noto -> tessera
        V = np.vstack([A.T, [0, 0, 1]]) @ np.linalg.inv(S)                  # tessera -> foto
        t = cv2.warpAffine(lab, V[:2], (cf.D, cf.D), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        m = self.M[p]
        n = max(float(m.sum()), 1e-3)
        d = t - self.T[p]
        media = (d * m[..., None]).sum((0, 1)) / n
        resto = float((((d - media) ** 2).sum(-1) * m).sum() / n)
        return float(((media / COLORE) ** 2).sum()) + resto / GRANA ** 2


def riconosci(foto: Foto, noti: Riconoscitore) -> list[Riconosciuto]:
    """I pezzi interi di una foto nuova, ognuno col numero che aveva."""
    a = analizza_foto(foto.file)
    interi = [t for t in a.trovati if not t.bordo_foto]
    if not interi:
        return []
    im = foto.leggi()
    # la tessera è larga 24 punti per casella: si lavora su una foto ridotta di altrettanto, senza scalettature
    rid = float(np.sqrt(np.median([t.area for t in interi]))) / (1.6 * cf.R)
    piccola = cv2.resize(im, None, fx=1 / rid, fy=1 / rid, interpolation=cv2.INTER_AREA) if rid > 1 else im
    lab = cf.in_lab(piccola)
    k = piccola.shape[1] / im.shape[1]
    contorni = {id(t): t.contorno for t in interi}
    if len(interi) >= 6:
        # con abbastanza pezzi si toglie lo spessore del cartone, che di sbieco si vede
        r = raccogli([foto], [a])
        v = r.mosaico.viste[0]
        contorni |= {id(a.trovati[p.viste[0][1]]): v.verso_foto(p.contorno) for p in r.pezzi if not p.tagliato}
    fuori = []
    for t in interi:
        c = (contorni[id(t)] + 0.5) * k - 0.5
        e = noti.candidati(c, lab)
        if not e:
            fuori.append(Riconosciuto(t.contorno, -1, None, np.inf, np.inf, False))
            continue
        costo, n, A = e[0][:3]
        altro = e[1][0] if len(e) > 1 else np.inf
        buono = costo < TETTO and altro - costo > POCO
        q = (np.column_stack([noti.angoli[n], np.ones(4)]) @ A + 0.5) / k - 0.5
        fuori.append(Riconosciuto(t.contorno, int(noti.quali[n]) if buono else -1, q if buono else None, costo, altro,
                                  buono and costo < CERTO and altro - costo > MOLTO))
    return fuori


def da_girare(angoli: np.ndarray, sopra: int) -> float:
    """Di quanti gradi (orari) va girato il pezzo della foto perché il lato `sopra` finisca in alto."""
    a = np.roll(angoli, -sopra, axis=0) @ [1, 1j]
    # in alto si va verso destra, a destra verso il basso, e così via: ogni lato dice la sua
    lati = (np.roll(a, -1) - a) * np.array([1, -1j, -1, 1j])
    return float(-np.degrees(np.angle(lati.sum())))


_pronto: tuple[Indizi, Riconoscitore] | None = None


def in_foto(puzzle: Puzzle, motore: Motore, dati: bytes) -> dict:
    """La risposta per la pagina: che pezzi sono quelli della foto, dove vanno e come vanno girati."""
    global _pronto
    im, info = apri_immagine(dati, FOTO_MASSIMA)
    if not motore.pesante.acquire(timeout=25):
        raise NonPronto("Sto finendo un altro conto: riprova fra poco.")
    try:
        c = motore.caldo(puzzle)
        if c.indizi is None:
            raise NonPronto("Prima servono le foto di tutti i pezzi: poi li riconosco anche se li sposti.")
        if _pronto is None or _pronto[0] is not c.indizi:
            _pronto = (c.indizi, Riconoscitore.da(c.raccolta, c.indizi))
        with tempfile.TemporaryDirectory(prefix="incastro-", ignore_cleanup_errors=True) as cartella:
            f = Path(cartella) / "foto.jpg"
            im.save(f, quality=95, subsampling=0)
            esiti = riconosci(Foto(f, im.width, im.height, info["focale35"], "foto"), _pronto[1])
        posto = {} if c.montato is None else {int(p): k for k, p in enumerate(c.montato.pezzo) if p >= 0}
    finally:
        motore.pesante.release()
    pezzi = []
    for e in sorted(esiti, key=lambda e: tuple(e.contorno.mean(0)[::-1])):
        voce = {"p": sagoma(e.contorno, 1.2), "c": np.round(e.contorno.mean(0)).astype(int).tolist(),
                "n": e.pezzo + 1 if e.pezzo >= 0 else None, "s": 3 if e.sicuro else 1, "casella": posto.get(e.pezzo), "g": None}
        if voce["casella"] is not None:
            voce["g"] = round(da_girare(e.angoli, int(c.montato.giro[voce["casella"]])), 1)
        pezzi.append(voce)
    return {"larghezza": im.width, "altezza": im.height, "pezzi": pezzi}
