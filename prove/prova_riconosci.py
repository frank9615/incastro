"""Riconoscere pezzi già numerati in una foto nuova: altri posti, altro tavolo, altra luce, un po' di sbieco.

    python -m prove.prova_riconosci cervo12
"""
import argparse
import pickle
import time
from pathlib import Path

import numpy as np
from PIL import Image

from incastro import riconosci as ri
from incastro.raccolta import Foto

from .dati import CARTELLA, PuzzleVero
from .prova_raccolta import abbina
from .tavolo import SFONDI, SPESSORE, H, W, camera, disponi, scatta
from .verita import apri


def fingi(P, quali, passo, sfondo, incl, uscita, seme):
    """Una foto con solo questi pezzi, sparsi di nuovo, inquadrati al centro anche col telefono inclinato."""
    rng = np.random.default_rng(seme)
    Q = PuzzleVero(P.nome, [P.contorni[i] for i in quali], [P.forme[i] for i in quali], [P.ritagli[i] for i in quali], P.righe,
                   P.colonne, P.pezzo, P.giro, P.px_mm)
    xy, ang, tw, th = disponi(len(quali), passo, rng)
    s, q = SFONDI[sfondo](tw + 300, th + 300, rng)
    larg = 1.12 * max(tw + 40, (th + 40) * W / H)
    f_px = 26 / 43.27 * np.hypot(W, H)
    z = larg * f_px / W
    # la posa si sposta finché il centro dei pezzi cade in mezzo alla foto
    cx, cy = tw / 2, th / 2
    for _ in range(6):
        c = np.linalg.inv(camera(cx, cy, z, incl, f_px)(0)) @ np.array([W / 2, H / 2, 1])
        cx, cy = cx + tw / 2 - c[0] / c[2], cy + th / 2 - c[1] / c[2]
    Hz = camera(cx, cy, z, incl, f_px)
    luce = {"ombra": (0.9, 0.7), "forza_ombra": 0.45, "pendenza": (0.05, -0.05), "riflessi": []}
    im = scatta(Q, xy, ang, s, q, Hz, luce, rng, {"guadagno": 1.03, "bilanciamento": [1.05, 1, 0.94], "k1": -0.004, "sfocatura": 0.8})
    pil = Image.fromarray(im[..., ::-1])
    pil.thumbnail((3000, 3000), Image.Resampling.LANCZOS)       # come la manda il telefono
    pil.save(uscita, quality=88)
    k = pil.width / W
    qui = []
    for x in xy:
        c = Hz(SPESSORE) @ np.array([*x, 1])
        qui.append(c[:2] / c[2] * k)
    return np.array(qui), pil.size


CASI = {"molti": (60, 40, "panno-verde", (4, -3, 20)), "sbieco": (24, 38, "legno", (15, 9, -30)), "pochi": (4, 45, "legno-scuro", (8, 6, 100)),
        "uno": (1, 90, "panno-verde", (12, -8, 45)), "bianco": (8, 45, "bianco", (5, 3, 10)), "nero": (12, 42, "nero", (6, -9, 200))}


def noti_da(nome):
    """Le impronte dei pezzi numerati, messe da parte in piccolo: così la prova è leggera."""
    f = CARTELLA / "cache" / f"riconosci_{nome}.pkl"
    if not f.exists():
        with open(CARTELLA / "cache" / f"indizi_{nome}.pkl", "rb") as x:
            r, ind = pickle.load(x)
        V, P = apri(nome)
        vero, _ = abbina(r, V, P)
        with open(f, "wb") as x:
            pickle.dump(([p.contorno for p in r.pezzi], ind.forme, ind.T[:, 0].copy(), ind.M[:, 0].copy(), vero), x)
    with open(f, "rb") as x:
        *a, vero = pickle.load(x)
    return ri.Riconoscitore(*a), vero, apri(nome)[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("nome")
    ap.add_argument("--uscita", type=Path, required=True)
    ap.add_argument("--casi", nargs="*", default=list(CASI))
    ap.add_argument("--nuove", action="store_true", help="rifà le foto")
    o = ap.parse_args()
    o.uscita.mkdir(parents=True, exist_ok=True)
    noti, vero, P = noti_da(o.nome)
    for nome in o.casi:
        n, passo, sfondo, incl = CASI[nome]
        f, g = o.uscita / f"{nome}.jpg", o.uscita / f"{nome}.pkl"
        quali = np.random.default_rng(len(nome) * 100 + n).choice(len(P.forme), n, replace=False)
        if o.nuove or not g.exists():
            with open(g, "wb") as x:
                pickle.dump(fingi(P, quali, passo, sfondo, incl, f, 3), x)
        with open(g, "rb") as x:
            qui, (w, h) = pickle.load(x)
        t = time.time()
        esiti = ri.riconosci(Foto(f, w, h, 26.0, nome), noti)
        dt = time.time() - t
        bene, male, no = [], [], []
        for e in esiti:
            d = np.hypot(*(qui - e.contorno.mean(0)).T)
            v = quali[np.argmin(d)] if d.min() < 0.8 * np.sqrt(abs(np.ptp(e.contorno, 0).prod())) else -1
            (no if e.pezzo < 0 else bene if vero[e.pezzo] == v else male).append(e)
        print(f"{nome:7} {n:3} pezzi, trovati {len(esiti):3}, giusti {len(bene):3} (sicuri {sum(e.sicuro for e in bene)}), sbagliati {len(male)} "
              f"(sicuri {sum(e.sicuro for e in male)}), non riconosciuti {len(no)}, {dt:.1f}s | costo dei giusti "
              f"{np.round(np.quantile([e.costo for e in bene] or [0], [.5, .9, 1]), 1)}, vantaggio minimo "
              f"{min([e.secondo - e.costo for e in bene] or [0]):.1f} | non riconosciuti {[(round(e.costo, 1), round(e.secondo - e.costo, 1)) for e in no][:6]}",
              flush=True)


if __name__ == "__main__":
    main()
