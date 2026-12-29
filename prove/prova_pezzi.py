"""Misura il ritaglio dei pezzi: trovati, persi, doppi, attaccati male, inventati, e quanto è preciso il bordo.

    python -m prove.prova_pezzi                                 tutto il ventaglio di tavoli (vedi scene.py)
    python -m prove.prova_pezzi "legno chiaro" granito          solo queste scene
    python -m prove.prova_pezzi --serie prova 1 8 20            alcune foto di una serie lunga
    python -m prove.prova_pezzi --vere                          le foto vere: senza verità, solo quanti e quali avvisi
    python -m prove.prova_pezzi --riquadri                      le foto vere di cui si sa dove sta ogni pezzo

    --salva a.json      tiene i numeri;   --prima a.json   li mette accanto a quelli di adesso
    --viste cartella    disegna i contorni sulle foto: verde buono, giallo impreciso, rosso sbagliato, viola perso
"""
import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from incastro import forma, lavoro, motore, pezzi, raccolta

from .dati import CARTELLA, carica

BRUTTO = 25         # millesimi di casella: oltre, un lato comincia a somigliare ad altri
SFORMATO = 0.12     # lati: un incavo tappato o una sporgenza mangiata


def distorci(p, k1, W=4032, H=3024):
    """Dalla foto ideale a quella con la distorsione dell'obiettivo (inversa, a passi)."""
    u = (p - (W / 2, H / 2)) / (W / 2)
    v = u.copy()
    for _ in range(6):
        v = u / (1 + k1 * (v ** 2).sum(-1, keepdims=True))
    return v * (W / 2) + (W / 2, H / 2)


def bordo_sagoma(sopra, sotto):
    """Bordo dell'unione fra faccia di sopra e di sotto (il cartone che si vede di sbieco)."""
    q = 8
    tutti = [sotto + (sopra - sotto) * t for t in np.linspace(0, 1, 9)]
    o = np.floor(np.min([x.min(0) for x in tutti], 0)) - 3
    d = np.ceil(np.max([x.max(0) for x in tutti], 0)) + 3 - o
    m = np.zeros((int(d[1] * q), int(d[0] * q)), np.uint8)
    for x in tutti:
        cv2.fillPoly(m, [np.round((x - o + 0.5) * q * 16 - 8).astype(np.int32)], 1, cv2.LINE_8, 4)
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)[:, 0]
    return (c + 0.5) / q - 0.5 + o


def sagome_vere(P, V, k, quale="Hs"):
    """Contorno vero della faccia di sopra (Hs) o di sotto (H0) di ogni pezzo, nella foto k."""
    Hs, xy, ang = np.array(V["camere"][k][quale]), np.array(V["xy"]), np.array(V["ang"])
    quali, rov = V.get("quali", range(len(xy))), V.get("rovescio", [False] * len(xy))
    dim, scala = V.get("dim", (4032, 3024)), V.get("scala", 1.0)
    out = []
    for p in range(len(xy)):
        c = P.contorni[quali[p]]
        q = (c - c.mean(0)) / P.px_mm * (-1 if rov[p] else 1, 1)
        co, si = np.cos(ang[p]), np.sin(ang[p])
        m = np.stack([q[:, 0] * co - q[:, 1] * si + xy[p][0], q[:, 0] * si + q[:, 1] * co + xy[p][1], np.ones(len(q))])
        f = Hs @ m
        v = distorci((f[:2] / f[2]).T, V["camere"][k]["k1"], *dim)
        out.append(v if scala == 1 else (v + 0.5) * scala - 0.5)
    return out


def _apri(file: Path) -> np.ndarray:
    """La foto come la vede l'app, ridotta se è enorme."""
    from incastro.progetto import FOTO_MASSIMA, apri_immagine
    im, _ = apri_immagine(file.read_bytes(), FOTO_MASSIMA)
    return np.asarray(im)[..., ::-1].copy()


def misura(voce: tuple) -> dict:
    """Una foto contro la verità. `voce`: (nome, file, verità, indice della foto, cartella per i disegni)."""
    nome, file, verita, k, viste = voce
    V = json.loads(Path(verita).read_text())
    P = carica(V["set"])
    im = _apri(Path(file))
    h, w = im.shape[:2]
    rid = w / (V.get("dim", (4032, 3024))[0] * V.get("scala", 1.0))
    V["scala"] = V.get("scala", 1.0) * rid
    t0 = time.time()
    T, tav = pezzi.trova(im)
    secondi = time.time() - t0
    veri, sotto = sagome_vere(P, V, k), sagome_vere(P, V, k, "H0")
    n = len(veri)
    casella = float(np.sqrt(np.median([abs(forma.area(c)) for c in veri])))
    gruppi, rov = np.array(V.get("gruppi", [-1] * n)), np.array(V.get("rovescio", [False] * n))
    quali = V.get("quali", range(n))
    dentro = np.array([c.min() > 6 and c[:, 0].max() < w - 7 and c[:, 1].max() < h - 7 for c in veri])
    # chi copre chi, su una copia ridotta
    s = min(1.0, 45 / casella)
    mappa = np.zeros((int(h * s) + 2, int(w * s) + 2), np.int32)
    aree = np.zeros(n)
    for p in range(n):
        for c in (sotto[p], (sotto[p] + veri[p]) / 2, veri[p]):
            cv2.fillPoly(mappa, [np.round(c * s * 16).astype(np.int32)], p + 1, cv2.LINE_8, 4)
    conta = np.bincount(mappa.ravel(), minlength=n + 1)
    aree = conta[1:]
    di_chi, colori = np.full(n, -1), []
    r = {"nome": nome, "s": round(secondi, 1), "veri": int((dentro & (gruppi < 0) & ~rov).sum()), "doppi": 0, "male": 0,
         "male_detti": 0, "inventati": 0, "inventati_detti": 0, "rovesci": int((dentro & rov).sum()), "rovesci_detti": 0,
         "rovesci_falsi": 0, "uniti": int((gruppi >= 0).sum()), "uniti_detti": 0}
    for i, x in enumerate(T):
        m = np.zeros_like(mappa, np.uint8)
        cv2.fillPoly(m, [np.round(x.contorno * s * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        c = np.bincount(mappa[m > 0], minlength=n + 1)
        p = int(c[1:].argmax())
        colori.append((0, 200, 0))
        if x.bordo_foto:
            colori[i] = (255, 160, 0)
            continue
        detto = bool(getattr(x, "dubbio", ""))
        if c[1:].sum() < 0.3 * m.sum():
            r["inventati_detti" if detto else "inventati"] += 1
            colori[i] = (0, 0, 255)
        elif c[p + 1] / (m.sum() + aree[p] - c[p + 1]) < 0.8:
            colori[i] = (0, 0, 255)
            if dentro[p] or gruppi[p] >= 0:
                r["uniti_detti" if gruppi[p] >= 0 and (detto or x.attaccato) else "male_detti" if detto else "male"] += 1
        elif di_chi[p] >= 0:
            r["doppi"] += 1
            colori[i] = (0, 0, 255)
        else:
            di_chi[p] = i
            if rov[p] and dentro[p]:
                r["rovesci_detti"] += bool(getattr(x, "rovescio", False))
            elif getattr(x, "rovescio", False):
                r["rovesci_falsi"] += 1
    buoni = np.nonzero(dentro & (gruppi < 0) & ~rov & (di_chi >= 0))[0]
    r["presi"], r["persi"] = len(buoni), r["veri"] - len(buoni)
    r["trovati"] = sum(not x.bordo_foto for x in T)
    r["attaccati"] = sum(x.attaccato for x in T if not x.bordo_foto)
    r["detti"] = sum(bool(getattr(T[di_chi[p]], "dubbio", "")) for p in buoni)
    # il bordo, nei due versi: così conta anche una sporgenza mangiata
    err = np.zeros((len(buoni), 3))
    for j, p in enumerate(buoni):
        B, c = forma.ricampiona(veri[p], 500, chiuso=True), T[di_chi[p]].contorno
        a, b = cKDTree(B).query(c)[0], cKDTree(c).query(B)[0]
        e = np.concatenate([a, b])
        err[j] = np.median(e), np.quantile(e, 0.95), max(np.quantile(a, 0.985), np.quantile(b, 0.985)) / casella
        if err[j, 2] > SFORMATO:
            colori[di_chi[p]] = (0, 0, 255)
    r["bordo"] = [round(float(x), 2) for x in np.median(err[:, :2], 0)] if len(err) else [0, 0]
    r["sformati"] = int((err[:, 2] > SFORMATO).sum())
    r["casella"] = round(casella)
    # la faccia stampata, tolto lo spessore: è quella che poi si confronta coi vicini
    from .prova_faccia import con_segno
    sporge = {p: sotto[p].mean(0) - veri[p].mean(0) for p in buoni}
    larghi = sorted(buoni, key=lambda p: -np.hypot(*sporge[p]))[:24]
    if larghi and np.hypot(*sporge[larghi[0]]) > 3:
        pezzi.impara_cartone(im, tav, [(T[di_chi[p]].contorno, sporge[p]) for p in larghi])
    resti, giuste, zitti = [], 0, 0
    for j, p in enumerate(buoni):
        x = T[di_chi[p]]
        if j < 60:
            c, _ = pezzi.faccia(im, x.contorno, sporge[p], tav)
            e = con_segno(c, veri[p]) / casella * 1000
            e = np.abs(e - np.median(e))
            f, v = forma.analizza(c), P.forme[quali[p]].tipi
            ok = f is not None and any((np.roll(f.tipi, g) == v).all() for g in range(4))
            resti.append((e.mean(), np.quantile(e, 0.95)))
            giuste += ok
            brutto = resti[-1][1] > BRUTTO or not ok
            if brutto:
                colori[di_chi[p]] = (0, 220, 255)
                zitti += not getattr(x, "dubbio", "")
    resti = np.array(resti).reshape(-1, 2)
    r["provati"] = len(resti)
    r["faccia"] = [round(float(x), 1) for x in np.median(resti, 0)] if len(resti) else [0, 0]
    r["brutti"] = int((resti[:, 1] > BRUTTO).sum())
    r["forme"] = int(giuste)
    r["zitti"] = int(zitti)         # imprecisi o letti male senza che il ritaglio se ne accorga
    a = raccolta.Analisi(T, tav, (np.zeros((0, 2)), np.zeros((0, 128), np.float32)), _lato(T), _nitidezza(T))
    r["avviso"] = motore.giudizio(a, {"larghezza": w, "altezza": h})["avviso"]
    r["contrasto"] = round(float(np.median([x.contrasto for x in T])), 2) if T else 0
    if viste:
        persi = [veri[p] for p in np.nonzero(dentro & (gruppi < 0) & ~rov & (di_chi < 0))[0]]
        disegna(im, T, colori, persi, Path(viste) / f"{nome}.jpg")
    return r


def _lato(T: list) -> float:
    interi = [x.area for x in T if not x.bordo_foto]
    return float(np.sqrt(np.median(interi))) if interi else 0.0


def _nitidezza(T: list) -> float:
    interi = [x.nitidezza for x in T if not x.bordo_foto]
    return float(np.median(interi)) if interi else 0.0


def disegna(im: np.ndarray, T: list, colori: list, persi: list, file: Path, lato: int = 2000) -> None:
    v = im.copy()
    spesso = max(2, round(max(v.shape) / 1300))
    for c in persi:
        cv2.polylines(v, [np.round(c * 8).astype(np.int32)], True, (255, 0, 255), spesso * 2, cv2.LINE_AA, 3)
    for x, col in zip(T, colori, strict=True):
        cv2.polylines(v, [np.round(x.contorno * 8).astype(np.int32)], True, col, spesso, cv2.LINE_AA, 3)
        testo = ("R" if getattr(x, "rovescio", False) else "") + ("?" if getattr(x, "dubbio", "") else "") + ("+" if x.attaccato else "")
        if testo:
            cv2.putText(v, testo, tuple(int(a) for a in x.centro - (20, -15)), 0, 1.6 * spesso / 3, (0, 0, 255), spesso + 1)
    v = cv2.resize(v, None, fx=lato / max(v.shape), fy=lato / max(v.shape), interpolation=cv2.INTER_AREA)
    file.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".jpg", v, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(str(file))


def vera(voce: tuple) -> dict:
    """Una foto vera: non si sa la risposta, si conta e si guarda."""
    file, viste = voce
    im = _apri(Path(file))
    t0 = time.time()
    T, tav = pezzi.trova(im)
    t = time.time() - t0
    a = raccolta.Analisi(T, tav, (np.zeros((0, 2)), np.zeros((0, 128), np.float32)), _lato(T), _nitidezza(T))
    if viste:
        colori = [(255, 160, 0) if x.bordo_foto else (0, 200, 0) for x in T]
        disegna(im, T, colori, [], Path(viste) / f"{Path(file).stem}.jpg")
    interi = [x for x in T if not x.bordo_foto]
    return {"nome": Path(file).stem, "s": round(t, 1), "pezzi": len(interi), "attaccati": sum(x.attaccato for x in interi),
            "dubbi": sum(bool(getattr(x, "dubbio", "")) for x in interi),
            "rovesci": sum(bool(getattr(x, "rovescio", False)) for x in interi), "lato": round(a.lato),
            "contrasto": round(float(np.median([x.contrasto for x in T])), 2) if T else 0,
            "nitidezza": round(a.nitidezza, 2), "avviso": motore.giudizio(a, {"larghezza": im.shape[1], "altezza": im.shape[0]})["avviso"]}


def coi_riquadri(voce: tuple) -> dict:
    """Una foto vera di cui si conosce il riquadro di ogni pezzo: presi, persi, e oggetti scambiati per pezzi."""
    file, giusti, viste = voce
    im = _apri(Path(file))
    t0 = time.time()
    T, tav = pezzi.trova(im)
    t = time.time() - t0
    G = np.array(giusti, float)
    R = np.array([[*x.contorno.min(0), *x.contorno.max(0)] for x in T]).reshape(-1, 4)
    lati = np.minimum(R[:, None, 2:], G[None, :, 2:]) - np.maximum(R[:, None, :2], G[None, :, :2])
    insieme = np.maximum(lati, 0).prod(-1)
    quanto = insieme / ((R[:, 2:] - R[:, :2]).prod(1)[:, None] + (G[:, 2:] - G[:, :2]).prod(1)[None] - insieme)
    chi, quale = linear_sum_assignment(-quanto)
    coppie = {int(i): int(j) for i, j in zip(chi, quale, strict=True) if quanto[i, j] >= 0.5}
    estranei = [x for i, x in enumerate(T) if i not in coppie]
    a = raccolta.Analisi(T, tav, (np.zeros((0, 2)), np.zeros((0, 128), np.float32)), _lato(T), _nitidezza(T))
    if viste:
        colori = [(0, 200, 0) if i in coppie else (0, 0, 255) for i in range(len(T))]
        persi = [np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) for j, (x0, y0, x1, y1) in enumerate(G) if j not in coppie.values()]
        disegna(im, T, colori, persi, Path(viste) / f"{Path(file).stem}.jpg")
    return {"nome": Path(file).stem, "s": round(t, 1), "veri": len(G), "presi": len(coppie), "persi": len(G) - len(coppie),
            "scambiati": sum(not x.bordo_foto and not getattr(x, "dubbio", "") for x in estranei),
            "scambiati detti": sum(not x.bordo_foto and bool(getattr(x, "dubbio", "")) for x in estranei),
            "scambiati al bordo": sum(x.bordo_foto for x in estranei),
            "dubbi": sum(bool(getattr(T[i], "dubbio", "")) for i in coppie),
            "precisione riquadro": round(float(np.median([quanto[i, j] for i, j in coppie.items()])), 3) if coppie else 0,
            "lato": round(a.lato), "avviso": motore.giudizio(a, {"larghezza": im.shape[1], "altezza": im.shape[0]})["avviso"]}


COLONNE = (("veri", "veri"), ("presi", "presi"), ("persi", "persi"), ("doppi", "doppi"), ("male", "male"), ("inv.", "inventati"),
           ("sform.", "sformati"), ("forme", "forme"), ("brutti", "brutti"), ("zitti", "zitti"), ("dubbi", "detti"))


def riga(r: dict, prima: dict | None = None) -> str:
    def voce(c):
        a = str(r[c])
        return f"{a}" if prima is None or prima.get(c) == r[c] else f"{prima.get(c)}>{a}"

    testo = f"{r['nome'][:30]:30s}" + "".join(f"{voce(c):>8s}" for _, c in COLONNE)
    testo += f"  {r['bordo'][0]:4.2f}/{r['bordo'][1]:4.2f}px  {r['faccia'][0]:4.1f}/{r['faccia'][1]:4.1f}‰"
    if prima:
        testo += f" (era {prima['faccia'][0]:.1f}/{prima['faccia'][1]:.1f})"
    testo += f"  {r['s']:4.1f}s"
    if r["rovesci"] or r["rovesci_falsi"]:
        testo += f"  rovesci {r['rovesci_detti']}/{r['rovesci']} falsi {r['rovesci_falsi']}"
    if r["uniti"]:
        testo += f"  gruppi uniti detti {r['uniti_detti']}"
    return testo + (f"  «{r['avviso']}»" if r["avviso"] else "")


def main():
    from .scene import SCENE, VENTAGLIO
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("nomi", nargs="*")
    a.add_argument("--serie", action="store_true")
    a.add_argument("--vere", action="store_true")
    a.add_argument("--riquadri", action="store_true")
    a.add_argument("--parte", help="2/3 = la seconda di tre parti")
    a.add_argument("--salva")
    a.add_argument("--prima")
    a.add_argument("--viste")
    o = a.parse_args()
    if o.vere:
        voci = [(str(f), o.viste) for f in sorted((CARTELLA / "foto-vere").glob("*.jpg"), key=lambda f: int(f.stem.split("_")[1]))
                if not o.nomi or f.stem in o.nomi]
    elif o.riquadri:
        c = CARTELLA / "foto-vere-tavolo"
        voci = [(str(c / n), v["riquadri"], o.viste) for n, v in json.loads((c / "riquadri.json").read_text(encoding="utf8")).items()
                if not o.nomi or Path(n).stem in o.nomi]
    elif o.serie:
        c = CARTELLA / "tavoli" / o.nomi[0]
        voci = [(f"{o.nomi[0]} {k}", str(c / f"foto_{int(k):02d}.jpg"), str(c / "verita.json"), int(k) - 1, o.viste) for k in o.nomi[1:]]
    else:
        voci = [(n, str(VENTAGLIO / f"{n}.jpg"), str(VENTAGLIO / f"{n}.json"), 0, o.viste) for n in o.nomi or SCENE
                if (VENTAGLIO / f"{n}.json").exists()]
    if o.parte:
        i, n = map(int, o.parte.split("/"))
        voci = voci[i - 1::n]
    prima = {r["nome"]: r for r in json.loads(Path(o.prima).read_text(encoding="utf8"))} if o.prima else {}
    fatti = lavoro.mappa(vera if o.vere else coi_riquadri if o.riquadri else misura, voci)
    lavoro.chiudi()
    if o.salva:
        f = Path(o.salva)
        vecchi = json.loads(f.read_text(encoding="utf8")) if f.exists() else []
        nuovi = {r["nome"]: r for r in vecchi} | {r["nome"]: r for r in fatti}
        f.write_text(json.dumps(list(nuovi.values()), ensure_ascii=False, indent=1), encoding="utf8")
    if o.vere or o.riquadri:
        for r in fatti:
            p = prima.get(r["nome"])
            print("  ".join(f"{k} {v}" if not p or p.get(k) == v else f"{k} {p.get(k)}>{v}" for k, v in r.items()))
        if o.riquadri:
            print("totale: " + ", ".join(f"{k} {sum(r[k] for r in fatti)}" for k in ("veri", "presi", "persi", "scambiati", "scambiati detti")))
        return
    print(f"{'':30s}" + "".join(f"{t:>8s}" for t, _ in COLONNE) + "  bordo med/95    faccia med/95  tempo")
    for r in fatti:
        print(riga(r, prima.get(r["nome"])))
    tot = {c: sum(r[c] for r in fatti) for _, c in COLONNE}
    print(f"{'totale':30s}" + "".join(f"{tot[c]:8d}" for _, c in COLONNE) + f"  pezzi provati {sum(r['provati'] for r in fatti)}")


if __name__ == "__main__":
    main()
