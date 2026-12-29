"""Quello che si vede nell'app: il puzzle ricomposto con le foto dei pezzi, la figura, le sagome numerate."""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
from pathlib import Path

import cv2
import numpy as np

from . import montaggio, tavolo
from .progetto import Puzzle, sostituisci
from .raccolta import Raccolta
from .soluzione import Indizi, Montato, _scala, ritaglia

PX_CASELLA = 112
ANTEPRIMA = 1                       # cambia quando cambia il disegno, così quelle già salvate si rifanno
VELO = (246, 247, 245)              # la carta chiara della pagina


def sagoma(c: np.ndarray, fine: float) -> list[int]:
    """Un contorno con pochi punti, arrotondato: x, y, x, y..."""
    return np.round(cv2.approxPolyDP(c.astype(np.float32).reshape(-1, 1, 2), fine, True)).astype(int).ravel().tolist()


def scena_tavolo(r: Raccolta, t: tavolo.Tavolo) -> dict:
    """Le sagome dei pezzi sull'immagine unica del tavolo."""
    lato = r.casella * t.scala
    avvisi: dict[int, dict] = {a["pezzo"]: a for a in r.avvisi}
    pezzi = []
    for n, p in enumerate(r.pezzi):
        q = t.porta(p.gruppo, p.contorno)
        voce = {"n": n + 1, "c": np.round(t.porta(p.gruppo, p.centro)).astype(int).tolist(), "p": sagoma(q, 0.008 * lato)}
        if n in avvisi:
            voce["avviso"] = {"tipo": avvisi[n]["tipo"], "testo": avvisi[n]["testo"]}
        pezzi.append(voce)
    return {"larghezza": t.larghezza, "altezza": t.altezza, "livelli": t.livelli, "tessera": tavolo.TESSERA,
            "casella": round(lato, 1), "pezzi": pezzi}


def disegna_montato(r: Raccolta, ind: Indizi, m: Montato, immagine: np.ndarray, cartella: Path) -> dict:
    """Il puzzle finito, due volte nelle stesse coordinate: coi pezzi fotografati e con la figura.

    Scrive le tessere in `cartella/montato` e `cartella/figura` e restituisce le sagome di ogni casella.
    """
    s = PX_CASELLA / ind.misura
    ok = np.array([p >= 0 and ind.forme[p] is not None for p in m.pezzo])
    pezzo = np.where(ok, m.pezzo, -1)
    forme = [f and _scala(f, np.zeros(2), s) for f in ind.forme]
    M, nodi = montaggio.pose(forme, pezzo, m.giro, m.righe, m.colonne)
    ritagli = dict(zip(pezzo[ok].tolist(), ritaglia(r, PX_CASELLA * r.casella / ind.misura, quali=pezzo[ok].tolist()),
                       strict=True))

    def ritaglio(p):
        img, alfa, o, _ = ritagli[p]
        return img, alfa, o * s

    img, sc, orig = montaggio.disegna(ritaglio, M, nodi, pezzo, PX_CASELLA)
    dati = tavolo.piramide(img, cartella / "montato")
    # la figura stampata sulle stesse caselle: si passa dall'una all'altra senza che niente si muova
    q = np.array([nodi[0, 0], nodi[0, -1], nodi[-1, -1], nodi[-1, 0]]) * sc + orig
    fig = _raddrizza(immagine, m.angoli, q, img.shape[1], img.shape[0])
    fuori = np.ones(img.shape[:2], np.uint8)
    cv2.fillPoly(fuori, [np.round(q).astype(np.int32)], 0)
    fig[fuori > 0] = (38, 34, 32)
    tavolo.piramide(fig, cartella / "figura")
    caselle = []
    for c in range(m.righe * m.colonne):
        i, j = divmod(c, m.colonne)
        nodo = np.array([nodi[i, j], nodi[i, j + 1], nodi[i + 1, j + 1], nodi[i + 1, j]]) * sc + orig
        voce = {"c": np.round(nodo.mean(0)).astype(int).tolist()}
        if m.pezzo[c] >= 0:
            voce |= {"n": int(m.pezzo[c]) + 1, "s": int(m.sicurezza[c])}
        if ok[c]:
            q = (forme[pezzo[c]].contorno @ M[c][:, :2].T + M[c][:, 2]) * sc + orig
            voce["p"] = sagoma(q, 0.9)
            # quanto va girato rispetto a come sta sul tavolo, in gradi, in senso orario
            voce["g"] = round(float(np.degrees(np.arctan2(M[c][1, 0], M[c][0, 0]))), 1)
        else:
            voce["p"] = np.round(nodo).astype(int).ravel().tolist()
        caselle.append(voce)
    return {**dati, "righe": m.righe, "colonne": m.colonne, "casella": PX_CASELLA, "caselle": caselle,
            "avanzati": [int(p) + 1 for p in m.avanzati]}


def foto_pezzo(r: Raccolta, n: int, px_casella: float = 300) -> bytes:
    """Un pezzo solo, grande, con lo sfondo trasparente (PNG)."""
    img, alfa, _, _ = ritaglia(r, px_casella, quali=[n])[0]
    return cv2.imencode(".png", np.dstack([img, np.round(alfa * 255).astype(np.uint8)]))[1].tobytes()


def _raddrizza(img: np.ndarray, angoli: np.ndarray, dove: np.ndarray, larghezza: int, altezza: int) -> np.ndarray:
    """La figura con i suoi quattro angoli portati su `dove`."""
    A = cv2.getPerspectiveTransform(np.asarray(angoli, np.float32), np.asarray(dove, np.float32))
    rid = np.sqrt(abs(np.linalg.det(A[:2, :2])))
    img = cv2.GaussianBlur(img, (0, 0), 0.4 / rid) if rid < 0.75 else img
    return cv2.warpPerspective(img, A, (larghezza, altezza), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


# --- l'anteprima -------------------------------------------------------------------------------------

def versione_anteprima(d: dict) -> str:
    """Cambia quando l'anteprima di questo puzzle (`Puzzle.dati`) va rifatta: sta nel suo indirizzo e nel nome del file."""
    f, s = d["figura"] or {}, d["soluzione"] or {}
    cosa = [ANTEPRIMA, f.get("file")]
    if s.get("stato") == "pronta":
        cosa += [s["versione"], sorted(d["montaggio"]["messi"])]
    elif f.get("da") != "prova":
        cosa += [f.get("angoli")]
    return hashlib.sha256(json.dumps(cosa).encode()).hexdigest()[:12]


def anteprima(puzzle: Puzzle, lato: int = 900) -> bytes:
    """La figura in piccolo (JPEG), per l'elenco dei puzzle. Prima della soluzione è la foto della scatola, raddrizzata se
    si sanno gli angoli; dopo è il puzzle ricomposto, a colori dove i pezzi sono messi e pallido dove mancano."""
    d = puzzle.copia()
    file = puzzle.file(f"anteprima-{versione_anteprima(d)}-{lato}.jpg")
    with contextlib.suppress(OSError):
        return file.read_bytes()
    if (d["soluzione"] or {}).get("stato") == "pronta":
        img = _a_che_punto(puzzle.cartella, set(d["montaggio"]["messi"]), lato)
    else:
        img, f = puzzle.leggi_figura(), d["figura"]
        a = np.array(f["angoli"] if f["da"] != "prova" else [[0, 0], [img.shape[1], 0], img.shape[1::-1], [0, img.shape[0]]], float)
        lati = np.hypot(*(np.roll(a, -1, 0) - a).T)
        dim = np.array([lati[0] + lati[2], lati[1] + lati[3]]) / 2
        w, h = np.maximum(np.round(dim * min(1.0, lato / dim.max())), 1).astype(int).tolist()
        img = _raddrizza(img, a, [[0, 0], [w, 0], [w, h], [0, h]], w, h)
    dati = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
    vecchie = [x for x in puzzle.cartella.glob(f"anteprima-*-{lato}.jpg") if x != file]
    provvisorio = file.with_suffix(f".{secrets.token_hex(3)}.tmp")
    provvisorio.write_bytes(dati)
    sostituisci(provvisorio, file)
    for x in vecchie:
        with contextlib.suppress(OSError):      # qualcuno la sta leggendo: se ne va la prossima volta
            x.unlink()
    return dati


def _a_che_punto(cartella: Path, messi: set[int], lato: int) -> np.ndarray:
    """Il puzzle ricomposto, col montaggio fin qui: i pezzi messi fanno ombra su quelli pallidi ancora da mettere."""
    m = json.loads((cartella / "montato.json").read_text(encoding="utf-8"))
    dim = (m["larghezza"], m["altezza"])
    img, s = tavolo.leggi_zona(cartella / "montato", dim, 0, 0, *dim, 2 * lato)     # il doppio, poi si dimezza: tagli puliti
    forme = [np.round(np.reshape(c["p"], (-1, 2)) * s).astype(np.int32) for c in m["caselle"]]
    vuote = [q for q, c in zip(forme, m["caselle"], strict=True) if "n" not in c]
    if vuote:       # dove manca il pezzo si vede la figura
        buco = np.zeros(img.shape[:2], np.uint8)
        cv2.fillPoly(buco, vuote, 1)
        img = np.where(buco[..., None] > 0, tavolo.leggi_zona(cartella / "figura", dim, 0, 0, *dim, 2 * lato)[0], img)
    pieno, tagli = np.zeros(img.shape[:2], np.uint8), np.zeros(img.shape[:2], np.uint8)
    for k in messi:
        cv2.fillPoly(pieno, [forme[k]], 255)
    cv2.polylines(tagli, forme, True, 255, 2, cv2.LINE_AA)
    pieno = cv2.GaussianBlur(pieno, (0, 0), 0.8).astype(np.float32)[..., None] / 255
    img = img.astype(np.float32)
    grigio = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[..., None]
    pallido = 0.34 * (0.45 * img + 0.55 * grigio) + 0.66 * np.array(VELO, np.float32)
    t = 0.22 * tagli.astype(np.float32)[..., None] / 255
    pallido = pallido * (1 - t) + np.array((150, 140, 120), np.float32) * t
    ombra = cv2.GaussianBlur(np.roll(pieno[..., 0], (5, 3), (0, 1)), (0, 0), 7)[..., None]
    img = img * pieno + pallido * (1 - 0.45 * ombra) * (1 - pieno)
    # il taglio esterno non è mai dritto del tutto: si tiene quello che sta dentro
    tutti = np.concatenate(forme)
    x0, y0, x1, y1 = *(tutti.min(0) + 4), *(tutti.max(0) - 4)
    img = np.clip(img[y0:y1, x0:x1], 0, 255).astype(np.uint8)
    k = lato / max(img.shape[:2])
    return cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
