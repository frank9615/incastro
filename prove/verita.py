"""La risposta giusta per un tavolo simulato: quale pezzo vero è ogni pezzo trovato, e dove va."""
import json
import pickle

import numpy as np

from .dati import CARTELLA, carica


def carica_raccolta(nome):
    with open(CARTELLA / "cache" / f"raccolta_{nome}.pkl", "rb") as f:
        r, _F, m, _v = pickle.load(f)
    V = json.loads((CARTELLA / "tavoli" / nome / "verita.json").read_text())
    return r, m, V, carica(V["set"])


def apri(nome):
    V = json.loads((CARTELLA / "tavoli" / nome / "verita.json").read_text())
    return V, carica(V["set"])


def giuste(r, F, V, P, giri_figura):
    """Per ogni pezzo trovato: (casella, giro) giusti nella griglia girata come la figura, o (-1, 0).

    `giri_figura`: quarti di giro (antiorari) fra la griglia della soluzione nota e la figura.
    Restituisce anche righe e colonne della figura.
    """
    from .prova_raccolta import abbina
    vero, _ = abbina(r, V, P)
    # posizione degli angoli veri sul piano trovato
    xy = np.array(V["xy"])
    a, b = [], []
    for p, v in enumerate(vero):
        if v >= 0:
            a.append(xy[v])
            b.append(r.pezzi[p].centro)
    A, B = np.array(a) @ [1, 1j], np.array(b) @ [1, 1j]
    s = (np.conj(A - A.mean()) @ (B - B.mean())) / (np.conj(A - A.mean()) @ (A - A.mean()))
    t = B.mean() - s * A.mean()
    casella = np.full(len(P.forme), -1)
    giro = np.zeros(len(P.forme), int)
    G, Q = P.pezzo.reshape(P.righe, P.colonne), P.giro.reshape(P.righe, P.colonne)
    for _ in range(giri_figura):
        G, Q = np.rot90(G), (np.rot90(Q) + 1) % 4
    for c, (p, g) in enumerate(zip(G.ravel(), Q.ravel(), strict=True)):
        casella[p], giro[p] = c, g
    out = np.full((len(F), 2), -1)
    for p, (f, v) in enumerate(zip(F, vero, strict=True)):
        if f is None or v < 0:
            continue
        c = P.contorni[v]
        q = ((P.forme[v].angoli - c.mean(0)) / P.px_mm) @ [1, 1j] * np.exp(1j * V["ang"][v]) + xy[v] @ [1, 1j]
        q = s * q + t
        d = [np.abs((f.angoli @ [1, 1j]) - np.roll(q, k)).sum() for k in range(4)]
        k = int(np.argmin(d))   # lato trovato = lato vero + k
        if d[k] < 0.6 * r.casella:
            out[p] = casella[v], (giro[v] + k) % 4
    return out, G.shape[0], G.shape[1]
