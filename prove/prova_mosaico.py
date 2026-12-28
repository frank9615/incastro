"""Misura l'unione delle foto contro la posizione vera del telefono.

    python -m prove.prova_mosaico prova
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

from incastro import mosaico, pezzi

from .dati import CARTELLA


def maschera_pezzi(im, T):
    m = np.zeros(im.shape[:2], np.uint8)
    for x in T:
        cv2.fillPoly(m, [np.round(x.contorno).astype(np.int32)], 255)
    return m


if __name__ == "__main__":
    cart = CARTELLA / "tavoli" / sys.argv[1]
    V = json.loads((cart / "verita.json").read_text())
    file = sorted(cart.glob("foto_*.jpg"))
    t0 = time.time()

    def prepara(f):
        im = cv2.imread(str(f))
        T, _ = pezzi.trova(im)
        eq = Image.open(f).getexif().get_ifd(0x8769).get(0xA405)
        return mosaico.punti(im, maschera_pezzi(im, T)), (im.shape[1], im.shape[0]), eq, T

    with ThreadPoolExecutor(4) as ex:
        R = list(ex.map(prepara, file))
    t1 = time.time()
    mos = mosaico.unisci([r[0] for r in R], [r[1] for r in R],
                         [mosaico.focale_pixel({"focale35": r[2]}, *r[1]) for r in R])
    t2 = time.time()
    print(f"pezzi e punti {t1 - t0:.1f}s, unione {t2 - t1:.1f}s, punti a foto {np.median([len(r[0][0]) for r in R]):.0f}, "
          f"gruppi {mos.gruppi}, errore mediano {mos.errore:.2f} px, focale {mos.viste[0].f:.0f} (vera {V['f_px']:.0f}), "
          f"k1 {mos.viste[0].k1:.4f}")
    # confronto: punti del piano vero -> foto -> piano trovato; resta solo una similitudine
    from .prova_pezzi import distorci
    Q, Z = [], []
    for k, v in enumerate(mos.viste):
        Hs = np.array(V["camere"][k]["Hs"])
        g = np.stack(np.meshgrid(np.linspace(300, 3700, 5), np.linspace(300, 2700, 4)), -1).reshape(-1, 2)
        w = np.linalg.inv(Hs) @ np.vstack([g.T, np.ones(len(g))])
        Z.append((w[:2] / w[2]).T)
        Q.append(v.verso_piano(distorci(g, V["camere"][k]["k1"])))
    Q, Z = np.concatenate(Q), np.concatenate(Z)
    zc, qc = Z.mean(0), Q.mean(0)
    a = ((Z - zc) @ np.array([1, 1j]))
    b = ((Q - qc) @ np.array([1, 1j]))
    s = (np.conj(a) @ b) / (np.conj(a) @ a)
    e = np.abs(b - s * a) / abs(s)
    print(f"errore sul tavolo intero: mediano {np.median(e):.2f} mm, massimo {e.max():.2f} mm; scala {abs(s):.2f} px/mm")
    alt = np.array([v.telefono for v in mos.viste])
    vera = np.array([c["centro"] for c in V["camere"]])
    p = ((vera[:, :2] - zc) @ np.array([1, 1j])) * s
    d = np.abs(((alt[:, :2] - qc) @ np.array([1, 1j])) - p) / abs(s)
    print(f"posizione del telefono: errore mediano {np.median(d):.1f} mm, massimo {d.max():.1f} mm; "
          f"altezza {np.median(alt[:, 2]) / abs(s):.0f} mm (vera {np.median(vera[:, 2]):.0f})")
