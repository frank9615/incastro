"""Il puzzle finto dev'essere un puzzle: se sbaglia lui, le prove che si fidano della sua verità non valgono niente."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from PIL import Image

from . import finto as fi


@pytest.fixture(scope="module")
def taglio() -> fi.Taglio:
    return fi.taglia(7, 9, 1.03, np.random.default_rng(4))


def dentro(sagoma: np.ndarray, punti: np.ndarray) -> np.ndarray:
    return np.array([cv2.pointPolygonTest(sagoma.astype(np.float32), [float(v) for v in p], False) > 0 for p in punti])


def test_i_pezzi_riempiono_il_puzzle(taglio):
    """Ogni punto della figura sta in un pezzo solo; fuori non c'è niente."""
    s, orlo = 8, 40
    conta = np.zeros((int(taglio.altezza * s) + 2 * orlo, int(taglio.larghezza * s) + 2 * orlo), np.uint8)
    for c in taglio.contorni:
        uno = np.zeros_like(conta)
        cv2.fillPoly(uno, [np.round(c * s + orlo).astype(np.int32)], 1)
        conta += uno
    figura = conta[orlo:-orlo, orlo:-orlo]
    assert (figura == 1).mean() > 0.95 and (figura == 0).mean() < 0.03      # il resto è il filo del taglio
    assert (cv2.erode((figura > 1).astype(np.uint8), np.ones((4, 4))) == 0).all()
    assert conta[:orlo - 2].max() == conta[:, :orlo - 2].max() == conta[-orlo + 2:].max() == conta[:, -orlo + 2:].max() == 0


def test_i_lati_dicono_il_vero(taglio):
    """Sporgenze e incavi: opposti fra vicini, dritti solo sul bordo, e come li disegna la sagoma."""
    t = taglio.tipi.reshape(taglio.righe, taglio.colonne, 4)
    assert (t[:, :-1, 1] == -t[:, 1:, 3]).all() and (t[:-1, :, 2] == -t[1:, :, 0]).all()
    dritti = np.zeros_like(t, bool)
    dritti[0, :, 0] = dritti[:, -1, 1] = dritti[-1, :, 2] = dritti[:, 0, 3] = True
    assert ((t == 0) == dritti).all()
    assert (t == 1).sum() == (t == -1).sum() and 0.3 < (t[:, :, 1:3] == 1).mean() < 0.6
    for sagoma, a, tipi in zip(taglio.contorni, taglio.angoli, taglio.tipi, strict=True):
        for k in range(4):
            p, q = a[k], a[(k + 1) % 4]
            fuori = np.array([(q - p)[1], -(q - p)[0]]) / np.hypot(*(q - p))
            # il collo della linguetta passa da qualche parte in mezzo al lato
            tratto = p + (q - p) * np.linspace(0.3, 0.7, 21)[:, None]
            assert dentro(sagoma, tratto + 0.2 * fi.LATO * fuori).any() == (tipi[k] == 1)
            assert (~dentro(sagoma, tratto - 0.2 * fi.LATO * fuori)).any() == (tipi[k] == -1)


def test_nessuna_linguetta_uguale_a_un_altra():
    linee = fi._linguette(300, np.zeros(300), np.zeros(300), np.random.default_rng(0))
    q = np.stack([fi._uniformi(l, 40) for l in linee])
    d = np.sqrt(((q[:, None] - q[None]) ** 2).sum(-1).mean(-1))     # scarto fra due tagli, in quote di lato
    np.fill_diagonal(d, 1)
    assert d.min() > 0.004
    assert np.median(d.min(1)) > 0.012


def test_sparsi_senza_toccarsi(taglio):
    rng = np.random.default_rng(9)
    ordine = rng.permutation(len(taglio.contorni))
    sagome = [taglio.contorni[c] - taglio.centri[c] for c in ordine]
    xy, ang = fi.sparpaglia(sagome, 11, 36.5, rng)
    assert len(np.unique(ang.round(3))) == len(ang) and ang.max() - ang.min() > 5       # girati ognuno a caso
    s = 6
    lati = (xy.max(0) + 40) * s
    tavolo = np.zeros((int(lati[1]), int(lati[0])), np.uint8)
    for q, p, a in zip(sagome, xy, ang, strict=True):
        uno = np.zeros_like(tavolo)
        cv2.fillPoly(uno, [np.round((fi.gira(q, a) + p) * s).astype(np.int32)], 1)
        tavolo += cv2.dilate(uno, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))      # mezzo millimetro per parte
    assert tavolo.max() == 1


def test_niente_spazio(taglio):
    with pytest.raises(ValueError, match="passo più largo"):
        fi.sparpaglia([c - c.mean(0) for c in taglio.contorni], 5, 20.0, np.random.default_rng(0))


def test_dal_tavolo_alla_foto_e_ritorno():
    rng = np.random.default_rng(1)
    for _ in range(10):
        dim = (4032, 3024) if rng.random() < 0.5 else (1500, 2000)
        t = fi._punta(rng.uniform(0, 400, 2), 420, dim, 26 / 43.27 * float(np.hypot(*dim)), rng.uniform(-9, 9, 3))
        p = rng.uniform(0, dim, (60, 2))
        for quota in (0.0, fi.SPESSORE):
            np.testing.assert_allclose(t.proietta(t.riporta(p, quota), quota), p, atol=0.02)
        # inquadra quello che si voleva: 420 mm da un lato all'altro
        lato = t.riporta(np.array([[0, dim[1] / 2], [dim[0], dim[1] / 2]]), 0.0)
        assert np.hypot(*(lato[1] - lato[0])) == pytest.approx(420, rel=0.06)
        assert t.densita(t.riporta(t.mezzo)) == pytest.approx(dim[0] / 420, rel=0.06)
        # quello che sta più in alto appare più grande
        a, b = t.riporta(t.mezzo) + (-30, 0), t.riporta(t.mezzo) + (30, 0)
        assert np.hypot(*(t.proietta(a, 2.0) - t.proietta(b, 2.0))) > np.hypot(*(t.proietta(a, 0.0) - t.proietta(b, 0.0)))


def test_stesso_seme_stesso_puzzle(tmp_path):
    a, b, c = (fi.genera(tmp_path / n, righe=2, colonne=3, foto=(1, 1), dimensioni=(400, 300), seme=s)
               for n, s in (("a", 1), ("b", 1), ("c", 2)))
    assert a.foto[0].file.read_bytes() == b.foto[0].file.read_bytes() and a.verita() == b.verita()
    assert a.figura.read_bytes() == b.figura.read_bytes()
    assert (a.centro != c.centro).any() and (a.casella != c.casella).any()


def test_la_verita_e_quella_della_foto(piccolo):
    """Riportando ogni pezzo dalla foto alla sua casella si ritrova la figura stampata."""
    foto, t, s = piccolo.foto[0], piccolo.taglio, 4
    im = cv2.GaussianBlur(cv2.imread(str(foto.file)), (0, 0), 1.0)
    w, h = round(t.larghezza * s), round(t.altezza * s)
    rifatta = np.zeros((h, w, 3), np.float32)
    griglia = (np.stack(np.meshgrid(np.arange(w), np.arange(h)), -1) + 0.5) / s
    for k, c in enumerate(piccolo.casella):
        sua = np.zeros((h, w), np.uint8)
        cv2.fillPoly(sua, [np.round(t.contorni[c] * s - 0.5).astype(np.int32)], 1)
        sua = cv2.erode(sua, np.ones((5, 5), np.uint8)) > 0
        dove = foto.telefono.proietta(piccolo.sul_tavolo(k, griglia[sua])).astype(np.float32)
        rifatta[sua] = cv2.remap(im, dove[None], None, cv2.INTER_LINEAR)[0]
    vera = cv2.resize(piccolo.studio.stampa, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    ok = rifatta.any(-1)
    assert ok.mean() > 0.75
    for k in range(3):
        assert np.corrcoef(rifatta[ok][:, k], vera[ok][:, k])[0, 1] > 0.95
    assert foto.interi.all() and foto.visti.all()


def test_una_foto_da_telefono(piccolo):
    """Dentro ci sono i dati dello scatto, e l'app ci legge la focale."""
    from incastro.progetto import apri_immagine
    im, info = apri_immagine(piccolo.foto[0].file, 1e9)
    assert im.size == (1500, 1125) and info["focale35"] == 26 and info["presa"].startswith("2026")


def test_la_scatola(piccolo):
    """Raddrizzando la foto della scatola coi suoi angoli si ritrova la figura."""
    im = cv2.imread(str(piccolo.figura))
    w, h = 600, round(600 * piccolo.taglio.altezza / piccolo.taglio.larghezza)
    A = cv2.getPerspectiveTransform(piccolo.angoli.astype(np.float32), np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32))
    dritta = cv2.warpPerspective(im, A, (w, h)).astype(np.float32)
    vera = cv2.resize(piccolo.studio.stampa, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    sotto = slice(int(0.15 * h), None)      # in alto c'è il marchio
    assert np.corrcoef(cv2.GaussianBlur(dritta, (0, 0), 1.5)[sotto].ravel(), cv2.GaussianBlur(vera, (0, 0), 1.5)[sotto].ravel())[0, 1] > 0.9


def test_un_mucchio_preso_in_mano(piccolo, tmp_path):
    quali = [3, 17, 8]
    m = fi.mucchio(piccolo, quali, tmp_path / "mano", dimensioni=(900, 1200))
    assert m.casella.tolist() == piccolo.casella[quali].tolist()
    assert m.foto[0].interi.all() and Image.open(m.foto[0].file).size == (900, 1200)


@pytest.mark.parametrize("tavolo", list(fi.TAVOLI))
def test_i_tavoli(tavolo):
    """Una superficie credibile e diversa in ogni punto: dello stesso colore in media, mai liscia, senza salti fra le strisce."""
    p = fi._piano(tavolo, 300, 260, 6.0, np.random.default_rng(0))
    assert p.mappa.shape == (1560, 1800)
    colori = cv2.LUT(cv2.merge([p.mappa] * 3), p.tabella)
    base = np.array(fi.TAVOLI[tavolo][0])
    assert (np.abs(np.median(colori.reshape(-1, 3), 0) - base) < 0.12 * base + 3).all()
    assert p.mappa.std() > 5
    righe = cv2.blur(p.mappa.astype(np.float32), (1, 5)).mean(1)
    salti = np.abs(np.diff(righe))
    assert salti[fi.STRISCIA - 3:fi.STRISCIA + 3].max() < 3 * np.percentile(salti, 99)
