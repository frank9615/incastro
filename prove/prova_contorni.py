"""Quanto combaciano i lati che si toccano davvero, dopo tutto il percorso dalle foto ai contorni: è il numero che
decide se il puzzle si risolve. Conta anche i pezzi persi e i lati letti al contrario (incavo tappato, sporgenza persa).

    python -m prove.turno python -m prove.prova_contorni esempio|prova|cervo12|venezia20 [--tieni file.pkl]
"""
import argparse
import json
import pickle
import time
from pathlib import Path

import numpy as np

from incastro import forma, lavoro, raccolta

from .dati import CARTELLA
from .leggi_foto import cartella


def _posti_esempio(r, F):
    """Casella vera di ogni pezzo trovato, e quale suo lato sta in alto nella figura."""
    V = json.loads((CARTELLA / "esempio" / "verita.json").read_text(encoding="utf8"))
    centri, angoli = np.array(V["centro"]) @ [1, 1j], np.array(V["angolo"])
    vero = np.full(len(r.pezzi), -1)
    for n, q in enumerate(r.pezzi):
        k, i = q.viste[0]
        d = np.hypot(*(np.array(V["foto"][k]["centri"]) - r.trovati[k][i].contorno.mean(0)).T)
        if d.min() < 0.4 * np.sqrt(r.trovati[k][i].area):
            vero[n] = int(d.argmin())
    ok = np.nonzero(vero >= 0)[0]
    a, b = centri[vero[ok]], np.array([r.pezzi[n].centro for n in ok]) @ [1, 1j]
    s = np.conj(a - a.mean()) @ (b - b.mean())
    s /= abs(s)
    fuori = np.full((len(F), 2), -1)
    for n in ok:
        if F[n] is not None:
            m = (F[n].angoli + np.roll(F[n].angoli, -1, 0)) / 2 - F[n].angoli.mean(0)
            su = -1j * np.exp(1j * angoli[vero[n]]) * s
            fuori[n] = V["casella"][vero[n]], int(np.argmax((m @ [1, 1j] / np.abs(m @ [1, 1j]) * np.conj(su)).real))
    return fuori, V["righe"], V["colonne"], len(V["casella"])


def _posti(nome, r, F):
    if nome == "esempio":
        return _posti_esempio(r, F)
    from .verita import apri, giuste
    V, P = apri(nome)
    fuori, righe, colonne = giuste(r, F, V, P, 0)
    return fuori, righe, colonne, len(P.forme)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("nome")
    a.add_argument("--tieni")
    o = a.parse_args()
    foto = cartella(Path(raccolta.__file__).parent / "esempio" if o.nome == "esempio" else CARTELLA / "tavoli" / o.nome)
    t = time.time()
    r = raccolta.raccogli(foto)
    t1 = time.time() - t
    F, K, _misura = forma.combacia_tutti([p.contorno for p in r.pezzi], tagli=[p.taglio for p in r.pezzi])
    lavoro.chiudi()
    posti, righe, colonne, quanti = _posti(o.nome, r, F)
    dove = {int(c): (n, int(g)) for n, (c, g) in enumerate(posti) if c >= 0}
    sp = {tuple(x): k for k, x in enumerate(K.sporgenze.tolist())}
    inc = {tuple(x): k for k, x in enumerate(K.incavi.tolist())}
    scarti, posto, storti = [], [], set()
    for c in range(righe * colonne):
        for d, v in ((1, c + 1 if c % colonne < colonne - 1 else -1), (2, c + colonne if c + colonne < righe * colonne else -1)):
            if v not in dove or c not in dove:
                continue
            (p, g), (q, h) = dove[c], dove[v]
            x, y = (p, (d + g) % 4), (q, (d + 2 + h) % 4)
            if x in inc:
                x, y = y, x
            if x in sp and y in inc:
                e = K.scarto[sp[x], inc[y]]
                scarti.append(e)
                posto.append((K.scarto[sp[x]] < e).sum())
            else:
                storti |= {p, q}
    scarti, posto = np.array(scarti), np.array(posto)
    print(f"{o.nome}: {len(foto)} foto in {t1:.0f}s, pezzi {len(dove)} su {quanti} (in tutto {len(r.pezzi)}), avvisi {len(r.avvisi)}, gioco {K.gioco:+.4f}")
    print(f"  lati veri {len(scarti)}: scarto mediano {np.median(scarti):.4f}, 90% {np.quantile(scarti, .9):.4f}, 99% {np.quantile(scarti, .99):.4f}; "
          f"il giusto è il primo {np.mean(posto == 0) * 100:.1f}%, fra i primi 10 {np.mean(posto < 10) * 100:.1f}%; pezzi con un lato letto male o vicini a uno: {len(storti)}")
    if o.tieni:
        with open(o.tieni, "wb") as f:
            pickle.dump((r, F, posti, sorted(storti)), f)


if __name__ == "__main__":
    main()
