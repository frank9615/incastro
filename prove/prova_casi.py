"""I casi difficili: pezzi che mancano, pezzi di un altro puzzle, poche foto, figure che ingannano, angoli sbagliati.

    python -m prove.prova_casi                       tutti, uno alla volta, e in fondo la tabella
    python -m prove.prova_casi mancano10 foto1       solo questi
    python -m prove.prova_casi --elenco              che casi ci sono
    python -m prove.prova_casi --tabella             ristampa la tabella delle ultime prove, senza rifarle

I casi nascono dai tavoli simulati di `incastro-prove`, cambiando pezzi, figura e foto. Quello che serve
più volte (pezzi misurati, foto analizzate, tavoli nuovi) resta in `incastro-prove/casi`.
"""
import argparse
import copy
import hashlib
import inspect
import json
import os
import pickle
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import incastro
from incastro import colore as co
from incastro import confronto as cf
from incastro import forma as fo
from incastro import lavoro
from incastro import raccolta as ra
from incastro import riferimento as rf
from incastro import soluzione as sl

from . import tavolo as tv
from .dati import CARTELLA, carica
from .figure import figura
from .leggi_foto import cartella
from .prova_pezzi import distorci

CASI = CARTELLA / "casi"
CODICE = Path(incastro.__file__).parent
IGNOTO, ESTRANEO = -1, -2       # pezzo di cui non si sa il posto; pezzo che non c'entra


def impronta(*codice: str | Callable) -> str:
    """Cambia quando cambia il codice (interi moduli, o singole funzioni) da cui dipende quello che è stato
    messo da parte."""
    h = hashlib.sha1()
    for m in codice:
        testo = (CODICE / f"{m}.py").read_text(encoding="utf-8") if isinstance(m, str) else inspect.getsource(m)
        h.update(testo.encode())
    return h.hexdigest()[:8]


def da_parte(nome: str, crea: Callable, *moduli: str | Callable):
    """Il risultato di `crea()`, tenuto su disco finché il codice da cui dipende non cambia."""
    CASI.mkdir(exist_ok=True)
    f = CASI / f"{nome}_{impronta(*moduli)}.pkl"
    if not f.exists():
        dati = crea()
        for vecchio in CASI.glob(f"{nome}_????????.pkl"):
            if time.time() - vecchio.stat().st_mtime > 6 * 3600:
                vecchio.unlink(missing_ok=True)
        with open(f.with_suffix(f".{os.getpid()}"), "wb") as x:
            pickle.dump(dati, x, protocol=5)
        f.with_suffix(f".{os.getpid()}").replace(f)
        return dati
    with open(f, "rb") as x:
        return pickle.load(x)


# --- dai tavoli ai pezzi -------------------------------------------------------------------------

DISEGNATI = {       # tavoli che non ci sono già in incastro-prove/tavoli
    "cinquecento": {"insieme": "test_ordered", "sfondo": "legno", "foto": (4, 3), "focale": 26, "seme": 5},
    "sparso": {"insieme": "deer", "sfondo": "legno", "foto": (4, 3), "focale": 26, "seme": 7, "sormonto": 0.04},
    "spostati": {"insieme": "deer", "sfondo": "legno-scuro", "foto": (4, 3), "focale": 26, "seme": 8, "sposta": (0.45, 60)},
}


def fotografa(nome: str) -> Path:
    """Il tavolo simulato `nome`: la cartella delle foto, disegnate adesso se non ci sono."""
    if nome not in DISEGNATI:
        return CARTELLA / "tavoli" / nome
    uscita = CASI / f"tavolo_{nome}"
    if not (uscita / "verita.json").exists():
        _disegna_tavolo(uscita, **DISEGNATI[nome])
    return uscita


def _disegna_tavolo(uscita: Path, insieme: str, sfondo: str, foto: tuple[int, int], focale: float, seme: int,
                    sormonto: float = 0.32, sposta: tuple[float, int] | None = None) -> None:
    """Come `prove.tavolo`, ma con `sposta` = (parte del tavolo, quanti pezzi): qualcuno ha spostato dei pezzi e
    quella parte è stata fotografata di nuovo."""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image
    rng = np.random.default_rng(seme)
    P = carica(insieme)
    n = len(P.forme)
    xy, ang, tw, th = tv.disponi(n, 37, rng, attaccati=4)
    piano, q = tv.SFONDI[sfondo](tw + 300, th + 300, rng)
    nx, ny = foto
    larg = max((tw + tv.BORDO) / (nx - (nx - 1) * sormonto), (th + tv.BORDO) / (ny - (ny - 1) * sormonto) * tv.W / tv.H)
    f_px = focale / 43.27 * np.hypot(tv.W, tv.H)
    z, alt = larg * f_px / tv.W, larg * tv.H / tv.W
    luce = {"ombra": rng.uniform(0.5, 1.3, 2) * rng.choice([-1, 1], 2), "forza_ombra": 0.45,
            "pendenza": rng.uniform(-0.10, 0.10, 2),
            "riflessi": [(rng.uniform(0, tw), rng.uniform(0, th), rng.uniform(60, 140), rng.uniform(8, 22))
                         for _ in range(3)]}
    disposizioni = [(xy, ang)]
    posti = [(c, r, 0) for r in range(ny) for c in range(nx)]
    if sposta:
        parte, quanti = sposta
        zona = np.nonzero(xy[:, 0] < parte * tw)[0]
        mossi = rng.permutation(zona)[:quanti]
        xy2, ang2 = xy.copy(), ang.copy()
        xy2[mossi] = xy[np.roll(mossi, 1)]      # ognuno al posto di un altro: nella stessa zona c'è un pezzo diverso
        ang2[mossi] = rng.uniform(0, 2 * np.pi, quanti)
        disposizioni.append((xy2, ang2))
        posti += [(c, r, 1) for c, r, _ in posti if (c + 0.5) / nx <= parte + 0.1]
    uscita.mkdir(parents=True, exist_ok=True)
    camere, lavori = [], []
    for c, r, d in posti:
        cx = tw / 2 + (c - (nx - 1) / 2) * (tw + tv.BORDO - larg) / max(nx - 1, 1) + rng.uniform(-9, 9)
        cy = th / 2 + (r - (ny - 1) / 2) * (th + tv.BORDO - alt) / max(ny - 1, 1) + rng.uniform(-9, 9)
        zz = z * rng.uniform(0.97, 1.05)
        Hz = tv.camera(cx, cy, zz, tuple(rng.uniform(-3, 3, 3)), f_px)
        dati = {"guadagno": rng.uniform(0.94, 1.06), "bilanciamento": rng.uniform(0.97, 1.03, 3).tolist(),
                "k1": -0.004, "sfocatura": 0.7}
        camere.append({"H0": Hz(0).tolist(), "Hs": Hz(tv.SPESSORE).tolist(), "centro": [cx, cy, zz], "k1": dati["k1"],
                       "disposizione": d})
        lavori.append((len(lavori), d, Hz, dati))

    def una(lav):
        k, d, Hz, dati = lav
        im = tv.scatta(P, *disposizioni[d], piano, q, Hz, luce, np.random.default_rng(seme * 1000 + k), dati)
        pil = Image.fromarray(im[..., ::-1])
        exif = pil.getexif()
        exif.get_ifd(0x8769)[0xA405] = round(focale)
        pil.save(uscita / f"foto_{k + 1:02d}.jpg", quality=93, exif=exif)

    with ThreadPoolExecutor(3) as ex:
        list(ex.map(una, lavori))
    (uscita / "verita.json").write_text(json.dumps({
        "set": insieme, "xy": xy.tolist(), "ang": ang.tolist(), "camere": camere, "tavolo": [tw, th],
        "altre": [{"xy": a.tolist(), "ang": b.tolist()} for a, b in disposizioni[1:]], "focale": focale, "f_px": f_px}))


def raccolta(nome: str, foto: tuple[int, ...] | None = None, rovina: str = "") -> tuple[ra.Raccolta, np.ndarray]:
    """I pezzi di alcune foto di un tavolo (da 1; tutte se non si dice) e quale pezzo vero è ognuno."""
    def crea():
        cart = fotografa(nome)
        tutte = cartella(cart)
        quali = [k - 1 for k in foto] if foto else list(range(len(tutte)))
        scelte = [tutte[k] for k in quali]
        if rovina:
            scelte = [_rovina(f, rovina, nome) for f in scelte]
        moduli = ("pezzi", "mosaico")
        sigle = [f"foto_{nome}_{k + 1:02d}{'_' + rovina if rovina else ''}" for k in quali]
        mancano = [k for k, s in enumerate(sigle) if not (CASI / f"{s}_{impronta(*moduli)}.pkl").exists()]
        fatte = dict(zip(mancano, lavoro.mappa(ra.analizza_foto, [scelte[k].file for k in mancano]), strict=True))
        analisi = [da_parte(s, lambda k=k: fatte[k], *moduli) for k, s in enumerate(sigle)]
        r = ra.raccogli(scelte, analisi)
        V = json.loads((cart / "verita.json").read_text())
        V["camere"] = [V["camere"][k] for k in quali]
        return r, veri(r, V, carica(V["set"]), 1.0 if not rovina else scelte[0].larghezza / tutte[0].larghezza)
    sigla = f"raccolta_{nome}{'_f' + '-'.join(map(str, foto)) if foto else ''}{'_' + rovina if rovina else ''}"
    return da_parte(sigla, crea, "pezzi", "mosaico", "raccolta", "forma")


def _rovina(f: ra.Foto, come: str, nome: str) -> ra.Foto:
    """La stessa foto fatta male: da lontano, mossa, buia."""
    im = f.leggi()
    s = {"lontana": 0.33, "pessima": 0.25}[come]
    im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    if come == "pessima":
        k = np.zeros((9, 9), np.float32)
        cv2.line(k, (0, 2), (8, 6), 1.0, 1)
        im = cv2.filter2D(im, -1, k / k.sum())
        rng = np.random.default_rng(1)
        im = np.clip(im * 0.45 + rng.standard_normal(im.shape) * 6, 0, 255).astype(np.uint8)
    g = CASI / f"{come}_{nome}_{f.file.name}"
    cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 60 if come == "pessima" else 88])[1].tofile(g)
    return ra.Foto(g, im.shape[1], im.shape[0], f.focale35, f.nome)


def veri(r: ra.Raccolta, V: dict, P, scala: float = 1.0) -> np.ndarray:
    """Per ogni pezzo trovato: (pezzo vero, di quanti lati sono sfasati gli angoli), o (-1, 0).

    Si guarda ogni pezzo nella foto che lo mostra meglio: funziona anche con tavoli separati e pezzi spostati.
    """
    disposizioni = [(np.array(V["xy"]), np.array(V["ang"]))]
    disposizioni += [(np.array(a["xy"]), np.array(a["ang"])) for a in V.get("altre", [])]
    out = np.full((len(r.pezzi), 2), (IGNOTO, 0))
    for n, p in enumerate(r.pezzi):
        cam, vista = V["camere"][p.foto], r.mosaico.viste[p.foto]
        xy, ang = disposizioni[cam.get("disposizione", 0)]
        c = vista.verso_foto(p.contorno).mean(0) / scala
        Hs = np.array(cam["Hs"])
        z = np.c_[xy, np.ones(len(xy))] @ Hs.T
        d = np.hypot(*(distorci(z[:, :2] / z[:, 2:], cam["k1"]) - c).T)
        k = int(d.argmin())
        px = np.hypot(*(vista.verso_foto(p.centro + [r.casella, 0]) - vista.verso_foto(p.centro))) / scala
        if d[k] < 0.3 * px:
            q = ((P.forme[k].angoli - P.contorni[k].mean(0)) / P.px_mm) @ [1, 1j] * np.exp(1j * ang[k]) + xy[k] @ [1, 1j]
            z = np.c_[q.real, q.imag, np.ones(4)] @ Hs.T
            out[n] = k, 0
            p.angoli_veri = vista.verso_piano(distorci(z[:, :2] / z[:, 2:], cam["k1"]) * scala)
    return out


@dataclass
class Banco:
    """Pezzi già misurati, pronti da mescolare. Le misure sono in caselle: valgono per qualunque tavolo."""
    insieme: str                        # il puzzle vero da cui vengono
    forme: list
    colori: np.ndarray                  # (N, 4, punti, 3) lungo i lati
    T: np.ndarray
    M: np.ndarray
    G: np.ndarray                       # (N, 2) casella e giro giusti nella griglia della figura
    righe: int
    colonne: int

    def prendi(self, quali) -> "Banco":
        quali = np.asarray(quali, int)
        return Banco(self.insieme, [copy.copy(self.forme[k]) for k in quali], self.colori[quali].copy(),
                     self.T[quali].copy(), self.M[quali].copy(), self.G[quali].copy(), self.righe, self.colonne)

    def __add__(self, altro: "Banco") -> "Banco":
        """Aggiunge pezzi che non c'entrano: di quelli non c'è un posto giusto."""
        G = np.concatenate([self.G, np.tile([ESTRANEO, 0], (len(altro.G), 1))])
        return Banco(self.insieme, self.forme + altro.forme, np.concatenate([self.colori, altro.colori]),
                     np.concatenate([self.T, altro.T]), np.concatenate([self.M, altro.M]), G, self.righe, self.colonne)

    def indizi(self) -> sl.Indizi:
        combaci = fo.confronta_lati(self.forme, 1.0)
        return sl.misurati(self.forme, 1.0, self.T, self.M, combaci, co.confronta_colori(combaci, self.colori))


def banco(nome: str, foto: tuple[int, ...] | None = None, rovina: str = "") -> Banco:
    def crea():
        r, vero = raccolta(nome, foto, rovina)
        P = carica(json.loads((fotografa(nome) / "verita.json").read_text())["set"])
        giri = figura_di(P.nome)[2]
        forme, _, misura = fo.combacia_tutti([p.contorno for p in r.pezzi], None, [p.taglio for p in r.pezzi])
        if not misura:
            return None
        ritagli = sl.ritaglia(r, sl.PX * r.casella / misura)
        colori = np.zeros((len(forme), 4, fo.PUNTI_LATO, 3), np.float32)
        for p, f in enumerate(forme):
            if f is not None:
                img, alfa, o, s = ritagli[p]
                colori[p] = co.colori_lati(sl._scala(f, o, s), img, alfa, (0, 0), misura * s)
        T, M = cf.impronte(ritagli, forme)
        casella, giro = np.full(len(P.forme), IGNOTO), np.zeros(len(P.forme), int)
        A, B = P.pezzo.reshape(P.righe, P.colonne), P.giro.reshape(P.righe, P.colonne)
        for _ in range(giri):
            A, B = np.rot90(A), (np.rot90(B) + 1) % 4
        for c, (p, g) in enumerate(zip(A.ravel(), B.ravel(), strict=True)):
            casella[p], giro[p] = c, g
        G = np.tile([IGNOTO, 0], (len(forme), 1))
        for n, (f, (v, _)) in enumerate(zip(forme, vero, strict=True)):
            if f is None or v < 0:
                continue
            q = r.pezzi[n].angoli_veri @ [1, 1j]
            d = [np.abs((f.angoli @ [1, 1j]) - np.roll(q, k)).sum() for k in range(4)]
            k = int(np.argmin(d))   # lato trovato = lato vero + k
            if d[k] < 0.6 * r.casella:
                G[n] = casella[v], (giro[v] + k) % 4
        normali = [f and sl._scala(f, np.zeros(2), 1 / misura) for f in forme]
        return P.nome, normali, colori.astype(np.float16), cf.in_lab(T).astype(np.float16), M.astype(np.float16), G, *A.shape
    sigla = f"banco_{nome}{'_f' + '-'.join(map(str, foto)) if foto else ''}{'_' + rovina if rovina else ''}"
    v = da_parte(sigla, crea, "pezzi", "mosaico", "raccolta", "forma", "colore", cf.impronte, cf.tessera, cf._riempi)
    return v and Banco(v[0], v[1], *(x.astype(np.float32) for x in v[2:5]), *v[5:])


def figura_di(insieme: str):
    """La scatola di un puzzle vero; se non c'è, se ne finge una dai pezzi."""
    if insieme != "deer" and not (CARTELLA / "scatole" / f"{insieme}.json").exists():
        argomenti, sys.argv = sys.argv, ["fingi_scatola", insieme]
        try:
            from .fingi_scatola import main as fingi
            fingi()
        finally:
            sys.argv = argomenti
    return figura(insieme)


# --- cambiare i pezzi -----------------------------------------------------------------------------

def ritaglia_puzzle(b: Banco, immagine, angoli, r0: int, c0: int, righe: int, colonne: int):
    """Un puzzle più piccolo: un rettangolo di quello grande, coi lati di fuori tagliati dritti."""
    R, C = np.divmod(b.G[:, 0], b.colonne)
    dentro = (b.G[:, 0] >= 0) & (R >= r0) & (R < r0 + righe) & (C >= c0) & (C < c0 + colonne)
    q = b.prendi(np.nonzero(dentro)[0])
    R, C = R[dentro] - r0, C[dentro] - c0
    q.G[:, 0] = R * colonne + C
    for n in range(len(q.forme)):
        for d, fuori in enumerate((R[n] == 0, C[n] == colonne - 1, R[n] == righe - 1, C[n] == 0)):
            if fuori:
                _raddrizza_lato(q, n, (d + q.G[n, 1]) % 4)
    a, b0 = np.array([[c0, r0], [c0 + colonne, r0], [c0 + colonne, r0 + righe], [c0, r0 + righe]], float), \
        np.array([[0, 0], [b.colonne, 0], [b.colonne, b.righe], [0, b.righe]], np.float32)
    H = cv2.getPerspectiveTransform(b0, np.asarray(angoli, np.float32))
    q.righe, q.colonne = righe, colonne
    return q, immagine, rf._verso(H, a)


def _raddrizza_lato(b: Banco, n: int, i: int) -> None:
    f = b.forme[n]
    f.tipi, f.profili = f.tipi.copy(), f.profili.copy()
    p0, p1 = f.angoli[i], f.angoli[(i + 1) % 4]
    f.tipi[i] = fo.DRITTO
    f.profili[i] = np.stack([np.linspace(0, f.lunghezze[i], fo.PUNTI_LATO), np.zeros(fo.PUNTI_LATO)], 1)
    k = [int(np.hypot(*(f.contorno - a).T).argmin()) for a in (p0, p1)]
    m = len(f.contorno)
    resto = f.contorno[np.arange(k[1], k[0] + (m if k[0] < k[1] else 0)) % m]
    f.contorno = np.vstack([resto, np.linspace(p0, p1, 60)])
    for g in range(4):      # nel pezzo girato di g il lato i guarda in direzione i - g
        d = (i - g) % 4
        fuori = [(slice(0, cf.BORDO), slice(None)), (slice(None), slice(cf.BORDO + cf.R, None)),
                 (slice(cf.BORDO + cf.R, None), slice(None)), (slice(None), slice(0, cf.BORDO))][d]
        b.M[n, g][fuori] = 0


def scarto_vero(b: Banco) -> float:
    """Quanto si scostano, a metà classifica, i lati di pezzi che stanno davvero accanto (in caselle)."""
    c = fo.confronta_lati(b.forme, 1.0)
    riga = {tuple(x): k for k, x in enumerate(c.sporgenze.tolist())}
    colonna = {tuple(x): k for k, x in enumerate(c.incavi.tolist())}
    chi = {int(x): n for n, x in enumerate(b.G[:, 0]) if x >= 0}
    s = []
    for x, n in chi.items():
        for d, y in ((1, x + 1 if (x + 1) % b.colonne else -1), (2, x + b.colonne)):
            if y in chi:
                q = chi[y]
                i, j = (n, int((d + b.G[n, 1]) % 4)), (q, int((d + 2 + b.G[q, 1]) % 4))
                s += [c.scarto[riga[u], colonna[v]] for u, v in ((i, j), (j, i)) if u in riga and v in colonna]
    return float(np.median(s))


def _disturba(f: fo.Forma, quanto: float, misure: tuple[float, float], rng) -> fo.Forma:
    """Il contorno con un tremolio liscio, di traverso al bordo; i lati restano numerati come prima."""
    n = len(f.contorno)
    passo = np.hypot(*(np.roll(f.contorno, -1, 0) - f.contorno).T).mean()
    onda = fo._liscia(rng.standard_normal((n, 1)), 0.05 / passo) * np.sqrt(2 * np.sqrt(np.pi) * 0.05 / passo)
    punti = 100.0       # `analizza` si aspetta un contorno in punti di foto
    g = fo.analizza((f.contorno + fo._normali(fo._liscia(f.contorno, 1.5)) * onda * quanto) * punti,
                    (misure[0] * punti, misure[1] * punti))
    if g is None:
        return f
    g = sl._scala(g, np.zeros(2), 1 / punti)
    k = int(np.argmin([np.hypot(*(np.roll(g.angoli, -k, 0) - f.angoli).T).sum() for k in range(4)]))
    tipi = np.where(f.tipi == fo.IGNOTO, fo.IGNOTO, np.roll(g.tipi, -k))
    return fo.Forma(g.contorno, np.roll(g.angoli, -k, 0), tipi, np.roll(g.lunghezze, -k), np.roll(g.profili, -k, 0),
                    g.qualita, g.lato)


def contorni_incerti(b: Banco, scarto: float, seme: int = 6) -> Banco:
    """Foto fatte da più lontano: i contorni tremano finché due lati giusti si scostano di `scarto` caselle."""
    misure = fo.misure_tipiche(b.forme)
    prima, quanto = scarto_vero(b), 0.0
    if scarto <= prima:
        return b
    ora = b
    for _ in range(3):      # i quadrati si sommano: due misure bastano a sapere quanto deve tremare
        quanto = 0.7 * scarto if not quanto else quanto * np.sqrt((scarto ** 2 - prima ** 2)
                                                                  / max(scarto_vero(ora) ** 2 - prima ** 2, 1e-8))
        rng = np.random.default_rng(seme)
        ora = b.prendi(np.arange(len(b.forme)))
        ora.forme = [f and _disturba(f, quanto, misure, rng) for f in b.forme]
    return ora


def tinta_unita(b: Banco, immagine, angoli, zona: tuple[int, int, int, int], colore=(62, -8, -32), seme: int = 3):
    """Cielo (o notte): in quelle caselle (r0, c0, r1, c1) figura e pezzi hanno un colore solo, appena sfumato."""
    rng = np.random.default_rng(seme)
    r0, c0, r1, c1 = zona
    b = b.prendi(np.arange(len(b.forme)))
    R, C = np.divmod(b.G[:, 0], b.colonne)

    def cielo(y, x):    # colore in Lab nel punto (y, x) della figura, in caselle
        return np.stack([colore[0] + 0.45 * (y - r0), colore[1] + 0.05 * (x - c0), colore[2] + 0.35 * (y - r0)], -1)

    yy, xx = (np.mgrid[:cf.D, :cf.D] + 0.5 - cf.BORDO) / cf.R
    for n in np.nonzero((b.G[:, 0] >= 0) & (R >= r0) & (R < r1) & (C >= c0) & (C < c1))[0]:
        luce = rng.normal(0, 0.6, 3)
        for g in range(4):      # nel giro g il pezzo è ruotato rispetto a come sta nella figura
            y, x = np.rot90(yy, g - b.G[n, 1]), np.rot90(xx, g - b.G[n, 1])
            b.T[n, g] = cielo(R[n] + y, C[n] + x) + luce + rng.normal(0, 0.8, (cf.D, cf.D, 3))
        for i in range(4):
            d = (i - b.G[n, 1]) % 4
            y, x = [(0, .5), (.5, 1), (1, .5), (.5, 0)][d]
            b.colori[n, i] = cielo(R[n] + y, C[n] + x) + luce + rng.normal(0, 0.5, (fo.PUNTI_LATO, 3))
    im = immagine.copy()
    H = cv2.getPerspectiveTransform(np.array([[0, 0], [b.colonne, 0], [b.colonne, b.righe], [0, b.righe]], np.float32),
                                    np.asarray(angoli, np.float32))
    gx, gy = np.meshgrid(np.arange(im.shape[1]), np.arange(im.shape[0]))
    q = rf._verso(np.linalg.inv(H), np.stack([gx, gy], -1).reshape(-1, 2).astype(float)).reshape(*im.shape[:2], 2)
    m = (q[..., 0] >= c0) & (q[..., 0] < c1) & (q[..., 1] >= r0) & (q[..., 1] < r1)
    lab = cielo(q[..., 1][m], q[..., 0][m]).astype(np.float32) * (1.05, 1.15, 1.15)
    im[m] = np.clip(cv2.cvtColor(lab.astype(np.float32)[None], cv2.COLOR_LAB2BGR)[0] * 255
                    + rng.normal(0, 1.5, (int(m.sum()), 3)), 0, 255)
    return b, im, angoli


# --- cambiare la figura ---------------------------------------------------------------------------

def muovi_angoli(angoli, quanto: float, seme: int = 1):
    """Ogni angolo segnato fuori posto, fino a `quanto` volte la diagonale in ogni direzione."""
    rng = np.random.default_rng(seme)
    v = rng.uniform(-1, 1, (4, 2))
    v *= quanto / max(np.abs(v).max(), 1e-9)        # almeno un angolo sbaglia davvero di tanto
    return angoli + v * np.hypot(*(angoli[2] - angoli[0]))


def satura(im):
    lab = cv2.cvtColor(im.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    lab[..., 0] = 100 * np.clip(lab[..., 0] / 100, 0, 1) ** 1.35
    lab[..., 1:] = lab[..., 1:] * 1.6 + (4, -6)
    return (np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0, 1) * 255).astype(np.uint8)


def riflesso_e_bollini(im, angoli, seme: int = 4):
    """Un riflesso di lampada sulla scatola lucida e tre bollini appiccicati sopra."""
    rng = np.random.default_rng(seme)
    H = cv2.getPerspectiveTransform(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32), np.asarray(angoli, np.float32))
    lato = np.hypot(*(angoli[1] - angoli[0]))
    yy, xx = np.mgrid[:im.shape[0], :im.shape[1]].astype(np.float32)
    x, y = rf._verso(H, np.array([[0.68, 0.36]]))[0]
    g = np.exp(-(((xx - x) / (0.16 * lato)) ** 2 + ((yy - y) / (0.10 * lato)) ** 2) ** 1.3)[..., None]
    out = im * (1 - 0.92 * g) + 255 * 0.92 * g
    for u, v, raggio in ((0.22, 0.74, 0.075), (0.47, 0.13, 0.05), (0.83, 0.82, 0.09)):
        cx, cy = rf._verso(H, np.array([[u, v]]))[0]
        cv2.circle(out, (int(cx), int(cy)), int(raggio * lato), tuple(rng.uniform(0, 255, 3).tolist()), -1, cv2.LINE_AA)
    return np.clip(out, 0, 255).astype(np.uint8)


def rimpicciolisci(im, angoli, lato: int):
    """La figura presa da un sito: `lato` punti sul lato lungo, compressa."""
    a, b = np.maximum(angoli.min(0) - 4, 0).astype(int), np.ceil(angoli.max(0) + 4).astype(int)
    im, angoli = im[a[1]:b[1], a[0]:b[0]], angoli - a
    s = lato / max(im.shape[:2])
    im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 70])[1], 1), angoli * s


def taglia_figura(im, angoli, sinistra: float, alto: float, destra: float, basso: float):
    """La scatola mostra solo una parte del puzzle: gli angoli segnati sono quelli della parte che si vede."""
    H = cv2.getPerspectiveTransform(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32), np.asarray(angoli, np.float32))
    q = rf._verso(H, np.array([[sinistra, alto], [1 - destra, alto], [1 - destra, 1 - basso], [sinistra, 1 - basso]]))
    m = np.zeros(im.shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(q).astype(np.int32)], 1)
    return np.where(m[..., None] > 0, im, 235).astype(np.uint8), q


# --- i casi ---------------------------------------------------------------------------------------

@dataclass
class Prova:
    b: Banco
    immagine: np.ndarray
    angoli: np.ndarray
    dichiarati: int | None = 1000
    risolvibile: bool = True


CASI_DIFFICILI: dict[str, tuple[str, Callable[[], Prova]]] = {}


def caso(nome: str, che: str):
    def segna(f):
        CASI_DIFFICILI[nome] = (che, f)
        return f
    return segna


def _figura(b: Banco, angoli: float = 0.01, seme: int = 1):
    im, a, _ = figura_di(b.insieme)
    return im, muovi_angoli(a, angoli, seme)


def _scegli(n: int, quanti: int, seme: int = 1) -> np.ndarray:
    return np.sort(np.random.default_rng(seme).permutation(n)[:quanti])


def _semplice(tavolo: str, dichiarati: int | None = 1000, angoli: float = 0.01, seme: int = 1) -> Prova:
    b = banco(tavolo)
    return Prova(b, *_figura(b, angoli, seme), dichiarati)


caso("cervo", "cervo12 com'è, angoli a occhio (1%)")(lambda: _semplice("cervo12"))
caso("venezia", "venezia20 com'è, angoli a occhio (1%)")(lambda: _semplice("venezia20"))
caso("prova", "tavolo «prova» com'è, angoli a occhio (1%)")(lambda: _semplice("prova"))


def _senza(tavolo: str, mancano: int, altro: str = "", estranei: int = 0, dichiarati: int | None = 1000) -> Prova:
    b = banco(tavolo)
    n = len(b.forme)
    q = b.prendi(_scegli(n, n - mancano)) if mancano else b
    if estranei:
        e = banco(altro)
        q = q + e.prendi(_scegli(len(e.forme), estranei, 2))
    return Prova(q, *_figura(b), dichiarati)


caso("mancano10", "cervo, 10 pezzi persi")(lambda: _senza("cervo12", 10))
caso("mancano50", "venezia, 50 pezzi persi")(lambda: _senza("venezia20", 50))
caso("estranei10", "venezia, 10 pezzi in più di un altro puzzle")(lambda: _senza("venezia20", 0, "cervo12", 10))
caso("estranei50", "cervo, 50 pezzi in più di un altro puzzle")(lambda: _senza("cervo12", 0, "venezia20", 50))
caso("misti50", "cervo, 50 persi e 50 di un altro puzzle")(lambda: _senza("cervo12", 50, "venezia20", 50))
caso("parte60", "venezia, solo il 60% dei pezzi")(lambda: _senza("venezia20", 403))
caso("parte30", "cervo, solo il 30% dei pezzi")(lambda: _senza("cervo12", 706))
caso("parte30-senza-numero", "cervo, il 30% dei pezzi e numero non dichiarato")(
    lambda: _senza("cervo12", 706, dichiarati=None))


def _foto(tavolo: str, quali: tuple[int, ...] | None, rovina: str = "", risolvibile: bool = True) -> Prova:
    b = banco(tavolo, quali, rovina)
    if b is None:
        raise ValueError("pezzi illeggibili")
    return Prova(b, *_figura(b), 1000 if b.insieme != "test_ordered" else 500, risolvibile)


caso("foto1", "cervo, una foto sola")(lambda: _foto("cervo12", (6,)))
caso("foto2", "venezia, due foto vicine")(lambda: _foto("venezia20", (7, 8)))
caso("foto3", "cervo, tre foto")(lambda: _foto("cervo12", (1, 2, 6)))
caso("gruppi", "cervo, quattro foto che non si toccano")(lambda: _foto("cervo12", (1, 4, 9, 12)))
caso("sparso", "cervo, 12 foto quasi senza parti in comune")(lambda: _foto("sparso", None))
caso("spostati", "cervo, mezza tavola rifotografata dopo aver spostato 60 pezzi")(lambda: _foto("spostati", None))
caso("lontane", "cervo, foto fatte da lontano (45 punti a pezzo)")(lambda: _foto("cervo12", None, "lontana"))


def _piccolo(tavolo: str, r0: int, c0: int, righe: int, colonne: int, dichiarati: int | None) -> Prova:
    b = banco(tavolo)
    im, a, _ = figura_di(b.insieme)
    q, im, a = ritaglia_puzzle(b, im, a, r0, c0, righe, colonne)
    return Prova(q, im, muovi_angoli(a, 0.01), dichiarati)


caso("piccolo100", "100 pezzi, quadrato (10x10)")(lambda: _piccolo("cervo12", 6, 8, 10, 10, 100))
caso("piccolo300", "300 pezzi, 4:3 (20x15)")(lambda: _piccolo("venezia20", 5, 9, 15, 20, 300))
caso("piccolo500", "500 pezzi veri di un'altra marca, quasi tutti bianchi e neri")(lambda: _foto("cinquecento", None))
caso("panorama", "360 pezzi, panorama (36x10)")(lambda: _piccolo("venezia20", 6, 0, 10, 36, None))


def _altra_figura(tavolo: str, cambia: Callable) -> Prova:
    b = banco(tavolo)
    im, a, _ = figura_di(b.insieme)
    im, a = cambia(im, a)
    return Prova(b, im, muovi_angoli(a, 0.01))


caso("satura", "cervo, stampa della scatola molto più satura")(lambda: _altra_figura("cervo12", lambda i, a: (satura(i), a)))
caso("riflesso", "venezia, riflesso sulla scatola e tre bollini")(
    lambda: _altra_figura("venezia20", lambda i, a: (riflesso_e_bollini(i, a), a)))
caso("600px", "cervo, figura da 600 punti")(lambda: _altra_figura("cervo12", lambda i, a: rimpicciolisci(i, a, 600)))
caso("ritagliata", "venezia, la scatola mostra il 4% in meno a sinistra e il 3% in basso")(
    lambda: _altra_figura("venezia20", lambda i, a: taglia_figura(i, a, 0.04, 0, 0, 0.03)))
caso("angoli2", "cervo, angoli sbagliati fino al 2%")(lambda: _semplice("cervo12", angoli=0.02, seme=2))
caso("angoli3", "venezia, angoli sbagliati fino al 3%")(lambda: _semplice("venezia20", angoli=0.03, seme=3))
caso("angoli4", "cervo, angoli sbagliati fino al 4%")(lambda: _semplice("cervo12", angoli=0.04, seme=4))
caso("angoli4b", "venezia, angoli sbagliati fino al 4%")(lambda: _semplice("venezia20", angoli=0.04, seme=5))
caso("senza-numero", "cervo, numero dei pezzi non dichiarato")(lambda: _semplice("cervo12", None))
caso("numero-basso", "venezia, dichiarati 500 invece di 1000")(lambda: _semplice("venezia20", 500))
caso("numero-alto", "cervo, dichiarati 1500 invece di 1000")(lambda: _semplice("cervo12", 1500))


def _uniforme(tavolo: str, zona, colore) -> Prova:
    b = banco(tavolo)
    im, a, _ = figura_di(b.insieme)
    b, im, a = tinta_unita(b, im, a, zona, colore)
    return Prova(b, im, muovi_angoli(a, 0.01))


caso("cielo", "venezia, 200 pezzi di cielo tutto uguale")(lambda: _uniforme("venezia20", (0, 8, 10, 28), (62, -8, -32)))
caso("notte", "cervo, metà figura quasi nera")(lambda: _uniforme("cervo12", (18, 0, 36, 28), (12, 1, -5)))


def _figura_sbagliata(tavolo: str, altra: str) -> Prova:
    b = banco(tavolo)
    im, a, _ = figura_di(altra)
    if (np.ptp(a[:, 0]) > np.ptp(a[:, 1])) != (b.colonne > b.righe):    # stesso verso: così sbaglia solo il disegno
        im, a = np.ascontiguousarray(np.rot90(im)), np.stack([a[:, 1], im.shape[1] - 1 - a[:, 0]], 1)[[1, 2, 3, 0]]
    return Prova(b, im, a, 1000, False)


def _incerto(tavolo: str, scarto: float) -> Prova:
    b = banco(tavolo)
    return Prova(contorni_incerti(b, scarto), *_figura(b), 1000)


for _t, _nome in (("cervo12", "cervo"), ("venezia20", "venezia"), ("prova", "prova")):
    for _s in (0.010, 0.015, 0.020):
        caso(f"{_nome}-{1000 * _s:.0f}", f"{_nome}, contorni incerti: due lati giusti si scostano di {_s} caselle")(
            lambda t=_t, s=_s: _incerto(t, s))


caso("altra-figura", "pezzi del cervo, figura di Venezia")(lambda: _figura_sbagliata("cervo12", "venice"))
caso("altra-figura2", "pezzi di Venezia, figura del cervo")(lambda: _figura_sbagliata("venezia20", "deer"))
caso("foto-pessime", "cervo, foto minuscole, mosse e buie")(lambda: _foto("cervo12", None, "pessima", False))


# --- la prova -------------------------------------------------------------------------------------

def percorso(ind: sl.Indizi, immagine, angoli, dichiarati):
    """Lo stesso giro che fa l'app quando si preme «risolvi»."""
    return sl.trova(ind, immagine, angoli, dichiarati)[0]


def esito(p: Prova, m: sl.Montato | None, secondi: float, errore: str = "") -> dict:
    """I conti contro la verità. Un pezzo estraneo messo da qualche parte è uno sbaglio."""
    G = p.b.G
    noti = G[:, 0] >= 0
    voci = {"righe": p.b.righe, "colonne": p.b.colonne, "risolvibile": p.risolvibile, "secondi": round(secondi, 1),
            "pezzi": len(G), "noti": int(noti.sum()), "estranei": int((G[:, 0] == ESTRANEO).sum()), "errore": errore}
    if m is None:
        return voci | {"giusti": 0, "sbagliati": 0, "fuori": int(noti.sum()), "classi": {}, "griglia": None, "affidabile": False}
    stessa = (m.righe, m.colonne) == (p.b.righe, p.b.colonne)
    # lo stesso pezzo può essere finito nell'elenco due volte: va bene uno qualsiasi dei due
    posti: dict[int, list[int]] = {}
    for n in np.nonzero(noti)[0]:
        posti.setdefault(int(G[n, 0]), []).append(int(n))
    messi, giusti, righe = {}, set(), []
    for c, (q, g) in enumerate(zip(m.pezzo, m.giro, strict=True)):
        if q < 0 or G[q, 0] == IGNOTO:
            continue
        ok = stessa and tuple(G[q]) == (c, g)
        messi[int(q)] = ok
        if ok:
            giusti.add(c)
        righe.append((float(m.margine[c]), int(m.sicurezza[c]), bool(ok)))
    classi = {}
    for k, nome in ((3, "sicuri"), (2, "probabili"), (1, "dubbi")):
        x = [ok for _, s, ok in righe if s == k]
        classi[nome] = (len(x), len(x) - sum(x))
    return voci | {"griglia": [m.righe, m.colonne], "giusti": len(giusti), "sbagliati": sum(not ok for ok in messi.values()),
                   "fuori": len([c for c in posti if c not in giusti and not any(q in messi for q in posti[c])]),
                   "classi": classi, "doppi": sum(len(v) - 1 for v in posti.values()), "vuote": int((m.pezzo < 0).sum()),
                   "affidabile": bool(getattr(m, "affidabile", True)), "voti": righe,
                   "fiducia": getattr(m, "fiducia", None)}


def una(nome: str, uscita: Path) -> dict:
    p = CASI_DIFFICILI[nome][1]()
    ind = p.b.indizi()
    t = time.time()
    try:
        m, errore = percorso(ind, p.immagine, p.angoli, p.dichiarati), ""
    except ValueError as e:
        m, errore = None, str(e)
    v = esito(p, m, time.time() - t, errore)
    uscita.mkdir(parents=True, exist_ok=True)
    (uscita / f"{nome}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    print(riga(nome, v), flush=True)
    lavoro.chiudi()
    return v


TESTA = (f"{'caso':21} {'griglia':>8} {'pezzi':>5} {'giusti':>6} {'su':>5} {'sbagl.':>6} {'fuori':>5}   "
         f"{'sicuri':>9} {'probabili':>9} {'dubbi':>9}  {'fidarsi':>7} {'sec':>5}")


def riga(nome: str, v: dict) -> str:
    g = v["griglia"]
    griglia = "-" if g is None else f"{g[1]}x{g[0]}" + ("" if g == [v["righe"], v["colonne"]] else "!")
    classi = [f"{a}/{b}" for a, b in (v["classi"].get(k, (0, 0)) for k in ("sicuri", "probabili", "dubbi"))]
    return (f"{nome:21} {griglia:>8} {v['pezzi']:5} {v['giusti']:6} {v['noti'] - v.get('doppi', 0):5} {v['sbagliati']:6} "
            f"{v['fuori']:5}   {classi[0]:>9} {classi[1]:>9} {classi[2]:>9}  {'sì' if v['affidabile'] else 'NO':>7} "
            f"{v['secondi']:5.0f}" + (f"  {v['errore']}" if v["errore"] else ""))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("casi", nargs="*")
    a.add_argument("--elenco", action="store_true")
    a.add_argument("--tabella", action="store_true")
    a.add_argument("--uscita", type=Path, default=CASI / "esiti")
    a.add_argument("--qui", action="store_true", help="in questo processo, senza aspettare il turno")
    o = a.parse_args()
    nomi = o.casi or list(CASI_DIFFICILI)
    if o.elenco:
        for n in nomi:
            print(f"{n:21} {CASI_DIFFICILI[n][0]}")
        return
    if o.tabella:
        print(TESTA)
        for n in nomi:
            f = o.uscita / f"{n}.json"
            if f.exists():
                print(riga(n, json.loads(f.read_text(encoding="utf-8"))))
        return
    if o.qui:
        for n in nomi:
            una(n, o.uscita)
        return
    print(TESTA, flush=True)
    for n in nomi:      # ogni caso è un processo a sé e chiede il turno: in mezzo passano le prove degli altri
        subprocess.run([sys.executable, "-m", "prove.turno", "python", "-m", "prove.prova_casi", n, "--qui",
                        "--uscita", str(o.uscita)], check=False)


if __name__ == "__main__":
    main()
