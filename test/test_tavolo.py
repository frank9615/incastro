"""Numeri, immagine unica del tavolo, tessere: quello che si tocca sullo schermo dev'essere il pezzo giusto."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from incastro import disegni, tavolo
from incastro.raccolta import Pezzo, _avvisi, _numera

from . import finto as fi

LATO = 100.0


def pezzo(centro, gruppo: int = 0, raggio: float = 0.5 * LATO) -> Pezzo:
    q = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * raggio + np.asarray(centro, float)
    return Pezzo(np.asarray(centro, float), q, 0, [(0, 0)], gruppo)


def raccolta(pezzi: list[Pezzo], gruppi: int = 1):
    return SimpleNamespace(pezzi=pezzi, casella=LATO, mosaico=SimpleNamespace(gruppi=gruppi), avvisi=[])


def ordine(r, pezzi: list[Pezzo]) -> list[int]:
    """In che ordine sono finiti i pezzi dati."""
    posto = {id(p): k for k, p in enumerate(pezzi)}
    return [posto[id(p)] for p in r.pezzi]


# --- numeri -------------------------------------------------------------------------------------

@pytest.mark.parametrize("seme", range(8))
def test_numeri_in_ordine_di_lettura(seme):
    """File messe giù a mano, onde comprese, e il tavolo preso un po' di traverso: si conta comunque come si legge."""
    rng = np.random.default_rng(seme)
    colonne, n = int(rng.integers(5, 30)), int(rng.integers(40, 300))
    quadrato = [np.array([[-9, -9], [9, -9], [9, 9], [-9, 9]], float)] * n
    xy, _ = fi.sparpaglia(quadrato, colonne, 36.5, rng, distacco=0.5)
    xy = fi.gira(xy, np.radians(rng.uniform(-1.2, 1.2))) * LATO / 18.7
    P = [pezzo(c) for c in xy]
    r = raccolta([P[k] for k in rng.permutation(n)])        # come arrivano dalle foto: in ordine sparso
    _numera(r)
    assert ordine(r, P) == list(range(n))


def test_numeri_con_dei_posti_vuoti():
    """Un pezzo che manca in mezzo a una fila non la spezza in due."""
    colonne, buchi = 12, {15, 16, 40, 59}
    P = [pezzo(((k % colonne) * 190, (k // colonne) * 190)) for k in range(60) if k not in buchi]
    r = raccolta(P[::-1])
    _numera(r)
    assert ordine(r, P) == list(range(len(P)))


def test_piu_tavoli_uno_dopo_l_altro():
    P = [pezzo((k % 4 * 200, k // 4 * 200), g) for g in range(3) for k in range(12)]
    r = raccolta(P[::-1], gruppi=3)
    _numera(r)
    assert [p.gruppo for p in r.pezzi] == [0] * 12 + [1] * 12 + [2] * 12
    assert ordine(r, P) == list(range(36))


@pytest.mark.parametrize("quanti", [0, 1, 2])
def test_pochi_pezzi(quanti):
    r = raccolta([pezzo((k * 200, 0)) for k in range(quanti)][::-1])
    _numera(r)
    assert [p.centro[0] for p in r.pezzi] == [k * 200 for k in range(quanti)]


def test_avvisi_sui_pezzi():
    P = [pezzo((k * 300, 0)) for k in range(5)]
    P[1].tagliato = P[1].attaccato = P[2].attaccato = True
    P[3], P[4] = pezzo((900, 0), raggio=0.8 * LATO), pezzo((1200, 0), raggio=0.3 * LATO)
    r = raccolta(P)
    _avvisi(r)
    assert [(a["pezzo"], a["tipo"]) for a in r.avvisi] == [(1, "tagliato"), (2, "attaccato"), (3, "grande"), (4, "piccolo")]
    assert all(a["testo"] for a in r.avvisi)


# --- dove sta ogni punto ------------------------------------------------------------------------

@pytest.mark.parametrize("gruppi, distanza", [(1, 200), (3, 200), (2, 9000)])
def test_andata_e_ritorno(gruppi, distanza):
    """Dal piano dei pezzi all'immagine e ritorno, anche con più tavoli e quando l'immagine va rimpicciolita."""
    rng = np.random.default_rng(3)
    r = raccolta([pezzo((k % 5 * distanza - 700, k // 5 * distanza + 90), g) for g in range(gruppi) for k in range(20)], gruppi)
    t = tavolo.Tavolo(r)
    assert t.larghezza * t.altezza <= tavolo.MASSIMO * 1.001
    assert (t.scala < 1) == (distanza == 9000)
    for g in range(gruppi):
        p = rng.uniform(-900, 4 * distanza, (50, 2))
        np.testing.assert_allclose(t.riporta(g, t.porta(g, p)), p, atol=1e-6)
    tutti = [t.porta(p.gruppo, p.contorno) for p in r.pezzi]
    assert all((c >= 0).all() and (c <= (t.larghezza, t.altezza)).all() for c in tutti)
    # i tavoli stanno uno accanto all'altro senza toccarsi
    fine = 0.0
    for g in range(gruppi):
        suoi = np.vstack([c for c, p in zip(tutti, r.pezzi, strict=True) if p.gruppo == g])
        assert suoi[:, 0].min() > fine
        fine = suoi[:, 0].max()


def test_scena_del_tavolo():
    P = [pezzo((k % 4 * 200, k // 4 * 200)) for k in range(8)]
    P[5].attaccato = True
    r = raccolta(P)
    _avvisi(r)
    t = tavolo.Tavolo(r)
    s = disegni.scena_tavolo(r, t)
    assert (s["larghezza"], s["altezza"], s["livelli"], s["tessera"]) == (t.larghezza, t.altezza, t.livelli, 512)
    assert [p["n"] for p in s["pezzi"]] == list(range(1, 9))
    assert [p["n"] for p in s["pezzi"] if "avviso" in p] == [6]
    assert s["pezzi"][5]["avviso"] == {"tipo": "attaccato", "testo": "toccava un altro pezzo"}
    for v, p in zip(s["pezzi"], r.pezzi, strict=True):
        sagoma = np.array(v["p"], float).reshape(-1, 2)
        assert cv2.pointPolygonTest(sagoma.astype(np.float32), [float(x) for x in v["c"]], False) > 0
        np.testing.assert_allclose(sagoma.min(0), t.porta(0, p.contorno).min(0), atol=1)


# --- tessere ------------------------------------------------------------------------------------

def sfumata(w: int, h: int) -> np.ndarray:
    """Un'immagine in cui dal colore si capisce il punto."""
    x, y = np.meshgrid(np.linspace(0, 255, w), np.linspace(0, 255, h))
    return np.stack([x, y, np.full_like(x, 128)], -1).round().astype(np.uint8)


@pytest.mark.parametrize("w, h", [(300, 200), (512, 512), (513, 40), (1700, 1100)])
def test_livelli_e_tessere(tmp_path, w, h):
    img = sfumata(w, h)
    d = tavolo.piramide(img, tmp_path / "montato")
    assert (d["larghezza"], d["altezza"], d["tessera"]) == (w, h, 512)
    assert sorted(f.name for f in (tmp_path / "montato").iterdir()) == [str(k) for k in range(d["livelli"])]
    for k in range(d["livelli"]):
        w1, h1 = -(-w // 2 ** k), -(-h // 2 ** k)       # la pagina calcola così quante tessere chiedere
        tessere = {f.name for f in (tmp_path / "montato" / str(k)).iterdir()}
        assert tessere == {f"{x}_{y}.jpg" for x in range(-(-w1 // 512)) for y in range(-(-h1 // 512))}
        ultima = cv2.imread(str(tmp_path / "montato" / str(k) / f"{(w1 - 1) // 512}_{(h1 - 1) // 512}.jpg"))
        assert ultima.shape[:2] == ((h1 - 1) % 512 + 1, (w1 - 1) % 512 + 1)
    assert max(-(-w // 2 ** (d["livelli"] - 1)), -(-h // 2 ** (d["livelli"] - 1))) <= 512


def test_una_zona_a_ogni_ingrandimento(tmp_path):
    """Il ritaglio preso dalle tessere è quello dell'immagine intera, anche quando viene da un livello più piccolo."""
    w, h = 1700, 1100
    img = sfumata(w, h)
    tavolo.piramide(img, tmp_path / "x")
    for x, y, a, b, massimo in ((0, 0, w, h, 300), (500, 480, 60, 70, 900), (1000, 300, 640, 700, 640), (-50, -20, 300, 200, 500), (1500, 1000, 900, 900, 400)):
        z, s = tavolo.leggi_zona(tmp_path / "x", (w, h), x, y, a, b, massimo)
        assert max(z.shape[:2]) <= max(massimo, 1) + 1
        x0, y0 = max(0, x), max(0, y)
        assert z.shape[1] == pytest.approx((min(w, x + a) - x0) * s, abs=2)
        assert z.shape[0] == pytest.approx((min(h, y + b) - y0) * s, abs=2)
        for u, v in ((0.1, 0.1), (0.5, 0.7), (0.9, 0.9)):
            i, j = int(u * z.shape[1]), int(v * z.shape[0])
            vero = img[min(h - 1, int(y0 + (j + 0.5) / s)), min(w - 1, int(x0 + (i + 0.5) / s))]
            assert np.abs(z[j, i].astype(int) - vero).max() <= 6


def test_cambiare_tavolo_mentre_la_pagina_lo_guarda(tmp_path):
    """Le tessere si sostituiscono tutte insieme, e chi sta leggendo non ferma lo scambio."""
    casa, guai, fine = tmp_path / "tavolo", [], threading.Event()
    tavolo.piramide(np.zeros((600, 600, 3), np.uint8), casa)

    def guarda():
        while not fine.is_set():
            try:
                (casa / "0" / "0_0.jpg").read_bytes()
            except (FileNotFoundError, PermissionError):
                pass                        # nell'istante dello scambio
            except OSError as e:
                guai.append(e)

    occhi = threading.Thread(target=guarda)
    occhi.start()
    try:
        for k in range(1, 6):
            tavolo.piramide(np.full((600, 600, 3), 40 * k, np.uint8), casa)
            assert abs(int(cv2.imread(str(casa / "0" / "1_1.jpg"))[5, 5, 0]) - 40 * k) <= 3
    finally:
        fine.set()
        occhi.join()
    assert guai == []
    assert [f.name for f in tmp_path.iterdir()] == ["tavolo"]
