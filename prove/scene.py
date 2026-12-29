"""Il ventaglio di tavoli: una foto simulata per ogni cosa che può andare storta, con la verità accanto.

Ogni scena ha pochi pezzi (veri, scansionati) e un guaio solo, così si vede che cosa lo sopporta il ritaglio e
che cosa no. Le foto si generano una volta e restano in `incastro-prove/tavoli/ventaglio`.

    python -m prove.scene [nomi]        # rigenera
"""

from __future__ import annotations

import json
import sys
import time
import zlib

import cv2
import numpy as np
from PIL import Image

from . import sfondi
from .dati import CARTELLA, carica
from .figure import figura
from .tavolo import SPESSORE, H, W, camera, scatta

VENTAGLIO = CARTELLA / "tavoli" / "ventaglio"
MORBIDA = [{"ombra": (1.6, 1.2), "forza": (0.38, 0.42, 0.46), "sfuma": 0.6}, {"ombra": (-0.6, 1.0), "forza": 0.16, "sfuma": 1.3}]
RADENTE = [{"ombra": (10.5, 5.5), "forza": (0.42, 0.50, 0.57), "sfuma": 0.35}, {"ombra": (0.1, 0.1), "forza": 0.18, "sfuma": 1.2}]
FARETTI = [{"ombra": (3.2, 1.0), "forza": 0.26, "sfuma": 0.25}, {"ombra": (-2.4, 2.2), "forza": 0.24, "sfuma": 0.25},
           {"ombra": (-0.5, -3.0), "forza": 0.22, "sfuma": 0.25}, {"ombra": (0.1, 0.1), "forza": 0.15, "sfuma": 1.0}]

# Quel che non è scritto è normale: 12 Mpx, grandangolo, 8 pixel per millimetro, luce morbida, pezzi misti.
SCENE: dict[str, dict] = {
    "legno chiaro": {"sfondo": "legno-chiaro"},
    "legno scuro venato": {"sfondo": "legno-venato"},
    "wengé, vene fortissime": {"sfondo": "wenge", "set": "venice"},
    "panno verde": {"sfondo": "panno-verde2", "set": "venice"},
    "panno blu": {"sfondo": "panno-blu"},
    "foglio bianco": {"sfondo": "carta", "set": "venice"},
    "foglio con i bordi": {"sfondo": "foglio"},
    "nero opaco": {"sfondo": "nero-opaco", "set": "venice"},
    "nero lucido, finestra": {"sfondo": "nero-lucido", "riflesso": True, "specchio": 0.45},
    "nero lucido, pezzi vari": {"sfondo": "nero-legno", "riflesso": True, "specchio": 0.25, "set": "venice"},
    "grigio": {"sfondo": "grigio"},
    "granito": {"sfondo": "granito", "set": "venice"},
    "tovaglia a quadretti": {"sfondo": "quadretti", "set": "venice"},
    "tovaglia a fiori": {"sfondo": "fiori"},
    "luce radente": {"sfondo": "legno-chiaro", "luci": RADENTE, "set": "venice"},
    "luce radente su bianco": {"sfondo": "carta", "luci": RADENTE},
    "tre faretti": {"sfondo": "beige", "luci": FARETTI},
    "luce calda": {"sfondo": "legno-chiaro", "bilancia": (0.50, 0.83, 1.12), "pendenza": (0.45, -0.25)},
    "ombra di chi scatta": {"sfondo": "legno-chiaro", "mano": True, "set": "venice"},
    "mossa": {"sfondo": "beige", "mosso": (9, 35), "set": "venice"},
    "buia e sgranata": {"sfondo": "panno-blu", "guadagno": 0.30, "rumore": 3.2},
    "48 Mpx": {"sfondo": "legno-chiaro", "dim": (5712, 4284), "ingrandisci": 1.4118},
    "WhatsApp": {"sfondo": "legno-chiaro", "riduci": 1600, "qualita": 70, "set": "venice"},
    "da lontano": {"sfondo": "grigio", "larga": 1130, "set": "venice"},
    "telefono inclinato": {"sfondo": "legno-chiaro", "incl": (24, 7, 4)},
    "cielo su bianco": {"sfondo": "carta", "scelti": "chiari"},
    "notte su nero": {"sfondo": "nero-opaco", "scelti": "scuri"},
    "acqua su blu": {"sfondo": "panno-blu", "set": "venice", "scelti": "blu"},
    "tinte piatte su bianco": {"sfondo": "carta", "set": "test_ordered"},
    "dorso grigio": {"sfondo": "legno-chiaro", "rovesci": 16, "dorso": (150, 155, 154), "set": "venice"},
    "dorso blu": {"sfondo": "beige", "rovesci": 16, "dorso": (166, 132, 98)},
    "dorso grigio, cielo chiaro": {"sfondo": "panno-verde2", "rovesci": 12, "dorso": (158, 163, 165), "scelti": "chiari"},
    "pezzi che si toccano": {"sfondo": "panno-verde2", "attaccati": 22},
    "toccano, legno venato": {"sfondo": "legno-venato", "attaccati": 22, "set": "venice"},
    "pezzi già uniti": {"sfondo": "grigio", "uniti": (2, 2, 2, 4, 6, 9), "set": "venice"},
    "briciole": {"sfondo": "legno-chiaro", "briciole": 170},
    "dita": {"sfondo": "beige", "dita": 3, "set": "venice"},
    "scatola nell'inquadratura": {"sfondo": "legno-chiaro", "scatola": True},
    "bordo del tavolo, parquet": {"sfondo": "grigio", "pavimento": "parquet", "set": "venice"},
    "bordo del tavolo, tappeto": {"sfondo": "legno-venato", "pavimento": "tappeto"},
}


def _scegli(P, quali: str, n: int, rng) -> np.ndarray:
    tutti = rng.permutation(len(P.forme))
    if quali == "misti":
        return tutti[:n]
    medie = np.array([_colore(P, p) for p in tutti])
    chiaro = medie.mean(1)
    voto = {"chiari": -chiaro, "scuri": chiaro, "blu": np.abs(np.log(medie + 5) - np.log([140, 90, 45])).sum(1)}[quali]
    return rng.permutation(tutti[np.argsort(voto)[:n]])


def _colore(P, p: int) -> np.ndarray:
    c, a, _ = P.ritaglio(p)
    return np.median(c[a > 0.98], 0)


def _in_mm(P, p: int, xy, ang: float, rovescio: bool = False) -> np.ndarray:
    c = P.contorni[p]
    q = (c - c.mean(0)) / P.px_mm * (-1 if rovescio else 1, 1)
    co, si = np.cos(ang), np.sin(ang)
    return q @ np.array([[co, si], [-si, co]]) + xy


def _accosta(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Di quanto spostare b verso a perché si tocchino appena."""
    d = a.mean(0) - b.mean(0)
    d /= np.hypot(*d)
    o = np.minimum(a.min(0), b.min(0)) - 40
    q = 8
    fermo = np.zeros((900, 900), np.uint8)
    cv2.fillPoly(fermo, [np.round((a - o) * q).astype(np.int32)], 1)
    for passo in np.arange(0, 30, 0.12):
        m = np.zeros_like(fermo)
        cv2.fillPoly(m, [np.round((b + d * passo - o) * q).astype(np.int32)], 1)
        if (m & fermo).any():
            return d * max(passo - 0.06, 0)
    return d * 0


def _blocco(P, righe: int, colonne: int, rng) -> tuple[list[int], np.ndarray, np.ndarray]:
    """Pezzi veri già montati fra loro: quali, posizioni (mm) attorno a zero, angoli."""
    r0, c0 = rng.integers(2, P.righe - righe - 1), rng.integers(2, P.colonne - colonne - 1)
    quali, xy, ang = [], [], []
    posa = {}       # casella -> (giro complesso, spostamento): punto del pezzo in mm -> piano
    for r in range(righe):
        for c in range(colonne):
            k = (r0 + r) * P.colonne + c0 + c
            p, g = int(P.pezzo[k]), int(P.giro[k])
            f = P.forme[p]
            A = ((np.roll(f.angoli, -g, 0) - P.contorni[p].mean(0)) / P.px_mm) @ [1, 1j]     # dall'alto-sinistra, in senso orario
            voluti, miei = [], []
            for dr, dc, qui, la in ((0, -1, (0, 3), (1, 2)), (-1, 0, (0, 1), (3, 2))):
                v = posa.get((r + dr, c + dc))
                if v is not None:
                    voluti += [v[2][la[0]], v[2][la[1]]]
                    miei += [A[qui[0]], A[qui[1]]]
            if voluti:
                x, y = np.array(miei), np.array(voluti)
                s = (np.conj(x - x.mean()) @ (y - y.mean()))
                s /= abs(s)
                t = y.mean() - s * x.mean()
            else:
                s, t = np.exp(1j * rng.uniform(0, 2 * np.pi)), 0j
            posa[r, c] = (s, t, s * A + t)
            quali.append(p)
            xy.append((t.real, t.imag))
            ang.append(float(np.angle(s)))
    xy = np.array(xy)
    return quali, xy - xy.mean(0), np.array(ang)


def costruisci(nome: str) -> None:
    """Disegna una scena e scrive foto e verità."""
    o = SCENE[nome]
    rng = np.random.default_rng(zlib.crc32(nome.encode()))
    P = carica(o.get("set", "deer"))
    dim = o.get("dim", (W, H))
    focale = o.get("focale", 26)
    f_px = focale / 43.27 * np.hypot(*dim)
    larga = o.get("larga", 500)                     # millimetri di tavolo nella foto
    z = larga * f_px / dim[0]
    alta = larga * dim[1] / dim[0]
    passo = 37.0
    nx, ny = int((larga + 20) // passo), int((alta + 20) // passo)
    posti = np.array([(x, y) for y in range(ny) for x in range(nx)], float)
    posti = posti[np.sort(rng.permutation(len(posti))[:max(int(0.62 * len(posti)), 70)])] if len(posti) < 200 else posti
    xy = (posti + 0.5) * passo + (np.array([larga, alta]) - np.array([nx, ny]) * passo) / 2 + rng.uniform(-4, 4, posti.shape)
    ang = rng.uniform(0, 2 * np.pi, len(xy))
    vietato = []                                    # zone occupate da altro: lì niente pezzi
    sc: dict = {"cartone": [(142, 152, 158), (168, 156, 140), (176, 194, 202), (112, 138, 160)][rng.integers(4)]}
    if "dita" in o:
        base = rng.uniform(0.35, 0.6) * larga
        sc["dita"] = [sfondi.dito(np.array([base + 21 * k, alta * 0.66 - 9 * (k == 1)]), np.pi / 2 + 0.12 * (1 - k))
                      for k in range(o["dita"])]
        vietato += [(d, 5) for d in sc["dita"]]
    if "scatola" in o:
        im, a, _ = figura(o.get("set", "deer"))
        x0, y0, x1, y1 = *np.floor(a.min(0)).astype(int), *np.ceil(a.max(0)).astype(int)
        q = np.array([[-90, -140], [150, -100], [105, 170], [-135, 130.0]])
        sc["scatola"] = {"angoli": q, "alta": 45, "figura": cv2.resize(im[y0:y1, x0:x1], (900, 1250), interpolation=cv2.INTER_AREA)}
        vietato.append((q, 32))
    if "pavimento" in o:
        q = np.array([[-300, 46], [larga - 88, 8], [larga - 60, alta + 300], [-300, alta + 300.0]])
        sc["pavimento"] = {"sfondo": sfondi.SFONDI[o["pavimento"]](1400, 1100, rng), "bordo": q}
        vietato.append((np.array([[-300, -300], [larga + 300, -300], [larga + 300, alta + 300], [larga - 60, alta + 300],
                                  [larga - 88, 8], [-300, 46.0]]), 16))
    blocchi = []
    for n in o.get("uniti", ()):
        r, c = {2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3)}[n]
        blocchi.append(_blocco(P, r, c, rng))
    centri = [(0.15, 0.2), (0.5, 0.12), (0.84, 0.25), (0.2, 0.75), (0.52, 0.55), (0.82, 0.74)]
    for (_, bxy, _), c in zip(blocchi, centri, strict=False):
        c = np.array(c) * (larga, alta)
        R = np.hypot(*bxy.T).max() + 15
        t = np.linspace(0, 2 * np.pi, 20)[:-1]
        vietato.append((c + np.stack([np.cos(t), np.sin(t)], 1) * R, 17))
    for poli, margine in vietato:
        d = np.array([cv2.pointPolygonTest(poli.astype(np.float32), tuple(map(float, p)), True) for p in xy])
        xy, ang = xy[d < -margine], ang[d < -margine]
    quali = _scegli(P, o.get("scelti", "misti"), len(xy), rng)
    rov = np.zeros(len(xy), bool)
    if "rovesci" in o:
        rov[rng.permutation(len(xy))[:o["rovesci"]]] = True
        sc["dorso"] = o["dorso"]
    coppie = []
    if "attaccati" in o:                            # coppie e qualche terzetto che si toccano davvero
        presi: set[int] = set()
        for i in rng.permutation(len(xy)):
            d = np.hypot(*(xy - xy[i]).T)
            for j in np.argsort(d)[1:3]:
                if len(coppie) < o["attaccati"] and d[j] < 1.25 * passo and j not in presi and (i not in presi or rng.random() < 0.3):
                    xy[j] += _accosta(_in_mm(P, quali[i], xy[i], ang[i]), _in_mm(P, quali[j], xy[j], ang[j]))
                    presi |= {int(i), int(j)}
                    coppie.append((int(i), int(j)))
                    break
    gruppi = [-1] * len(xy)
    for g, ((bq, bxy, bang), c) in enumerate(zip(blocchi, centri, strict=False)):
        xy, ang = np.vstack([xy, bxy + np.array(c) * (larga, alta)]), np.concatenate([ang, bang])
        quali, rov = np.concatenate([quali, bq]), np.concatenate([rov, np.zeros(len(bq), bool)])
        gruppi += [g] * len(bq)
    sfondo, q = sfondi.SFONDI[o["sfondo"]](larga + 300, alta + 300, rng)
    incl = o.get("incl", tuple(rng.uniform(-3, 3, 3)))
    # il telefono inclinato guarda sempre il centro del tavolo
    cx, cy = larga / 2 - z * np.tan(np.radians(incl[1])), alta / 2 + z * np.tan(np.radians(incl[0]))
    Hz = camera(cx, cy, z, incl, f_px, dim)
    if o.get("riflesso"):
        sc["riflesso"] = sfondi.finestra(Hz(0), dim[::-1], rng, (larga, alta))
        sc["specchio"] = o.get("specchio", 0)
    if "briciole" in o:
        sc["briciole"] = sfondi.briciole(o["briciole"], (larga, alta), rng)
    sc |= {"quali": quali, "rovescio": rov}
    luce = {"luci": o.get("luci", MORBIDA), "pendenza": o.get("pendenza", rng.uniform(-0.12, 0.12, 2)), "metà": (larga / 2, alta / 2),
            "riflessi": [(rng.uniform(0, larga), rng.uniform(0, alta), rng.uniform(60, 140), rng.uniform(6, 18)) for _ in range(2)]}
    if "mano" in o:         # telefono e braccia fra la lampada e il tavolo
        c = np.array([larga * 0.62, alta * 0.62])
        luce["mano"] = {"forza": (0.42, 0.50, 0.56), "sfuma": 26, "sagoma": c + np.array(
            [[-85, -48], [82, -44], [90, -10], [140, 60], [170, 260], [90, 260], [62, 90], [40, 42], [-40, 40], [-60, 100],
             [-95, 260], [-170, 260], [-120, 40], [-92, 0.0]])}
    foto = {"guadagno": o.get("guadagno", 1.0), "bilanciamento": o.get("bilancia", rng.uniform(0.95, 1.05, 3).tolist()), "k1": -0.004,
            "sfocatura": 0.7 * dim[0] / W, "nitido": 0.55, "dim": dim, "rumore": o.get("rumore", 1.0)}
    if "mosso" in o:
        foto["mosso"] = o["mosso"]
    im = scatta(P, xy, ang, sfondo, q, Hz, luce, rng, foto, sc)
    scala = 1.0
    if "ingrandisci" in o:      # i sensori da 48 Mpx hanno tanti punti ma non più dettaglio
        scala = o["ingrandisci"]
        im = cv2.resize(im, None, fx=scala, fy=scala, interpolation=cv2.INTER_CUBIC)
    if "riduci" in o:
        scala = o["riduci"] / im.shape[1]
        im = cv2.resize(im, None, fx=scala, fy=scala, interpolation=cv2.INTER_AREA)
    VENTAGLIO.mkdir(parents=True, exist_ok=True)
    pil = Image.fromarray(im[..., ::-1])
    exif = pil.getexif()
    exif.get_ifd(0x8769)[0xA405] = focale
    qualita = o.get("qualita", 93)
    pil.save(VENTAGLIO / f"{nome}.jpg", quality=qualita, exif=exif, subsampling=2 if qualita < 90 else 0)
    (VENTAGLIO / f"{nome}.json").write_text(json.dumps({
        "set": P.nome, "quali": np.asarray(quali).tolist(), "xy": xy.tolist(), "ang": ang.tolist(), "rovescio": rov.tolist(),
        "gruppi": gruppi, "coppie": coppie, "dim": dim, "scala": scala, "f_px": f_px, "sfondo": o["sfondo"],
        "camere": [{"H0": Hz(0).tolist(), "Hs": Hz(SPESSORE).tolist(), "centro": [cx, cy, z], "k1": foto["k1"]}]}))


def main() -> None:
    for nome in sys.argv[1:] or SCENE:
        t = time.time()
        costruisci(nome)
        print(f"{nome}: {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
