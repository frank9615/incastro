"""Il percorso vero, dalle foto al puzzle finito: niente è recitato. Sono le prove più lente.

    .venv/Scripts/python.exe -m prove.turno python -m pytest -q -m lento
"""

from __future__ import annotations

import asyncio

import cv2
import numpy as np
import pytest

from incastro import disegni, guida, riconosci, soluzione, stampa, strumenti

from . import finto as fi
from .attrezzi import Pronto, al_posto, chi_e, storti

pytestmark = pytest.mark.lento


def montato(p: Pronto) -> soluzione.Montato:
    return p.motore.leggi(p.puzzle, "montato")


def controlla(p: Pronto) -> None:
    """Ogni pezzo nella sua casella, e girato per il verso giusto."""
    s, m, vero = p.puzzle.copia()["soluzione"], montato(p), p.verita
    assert s["stato"] == "pronta", s
    assert (m.righe, m.colonne) == (p.finto.righe, p.finto.colonne)
    assert np.flatnonzero(~al_posto(p.finto, vero, m.pezzo)).tolist() == []
    assert np.abs(storti(p.finto, vero, p.scena("montato")["caselle"])).max() < 4


# --- foto, pezzi, soluzione --------------------------------------------------------------------------

def test_tutti_i_pezzi_al_loro_posto(pronto):
    controlla(pronto)
    d = pronto.puzzle.copia()
    assert d["raccolta"]["pezzi"] == 24
    # su questo panno scuro il ritaglio morde una macchia marrone, e quel lato non risulta più dritto. Il conto del bordo
    # serve solo a indovinare la griglia quando la figura non si riconosce: uno in meno non cambia niente
    assert 15 <= d["raccolta"]["bordo"] <= 16
    assert (d["soluzione"]["messi"], d["soluzione"]["vuote"], d["soluzione"]["figura_riconosciuta"]) == (24, 0, True)


@pytest.fixture(scope="module")
def due(tmp_path_factory) -> fi.Finto:
    """Gli stessi 24 pezzi in due foto che si sovrappongono."""
    f = fi.genera(tmp_path_factory.mktemp("due"), righe=4, colonne=6, foto=(2, 1), dimensioni=(1125, 1500),
                  tavolo="panno grigio", seme=4)
    assert np.any([x.interi for x in f.foto], axis=0).all() and not f.foto[0].interi.all()
    return f


def test_una_foto_alla_volta_anche_con_una_rovinata(due, tmp_path, in_casa):
    with Pronto(due, tmp_path / "casa") as p:
        p.nuovo()
        p.aggiungi(due.foto[0].file)
        assert p.fermo()["raccolta"]["stato"] == "pronta"
        prima = chi_e(due, p.motore.leggi(p.puzzle, "raccolta"), [0])
        assert set(np.flatnonzero(due.foto[0].interi)) <= set(prima)
        rotta = p.puzzle.aggiungi_foto(due.foto[0].file, "rotta.jpg")
        p.puzzle.foto_file(rotta["id"]).write_bytes(b"il disco ha perso il resto")
        p.aggiungi(due.foto[1].file)
        p.motore.risolvi(p.puzzle)
        d = p.fermo()
        assert [f["stato"] for f in d["foto"]] == ["pronta", "errore", "pronta"] and d["foto"][1]["avviso"]
        vero = p.verita
        assert sorted(vero) == list(range(24))                  # ognuno una volta sola, anche quelli visti in due foto
        assert vero[:len(prima)].tolist() != prima.tolist()     # i numeri sono quelli del tavolo intero
        controlla(p)


# --- quello che succede sul tavolo ---------------------------------------------------------------------

def test_un_pezzo_che_non_entra_non_torna(pronto):
    messe, prima = [0, 1, 2, 6], montato(pronto).pezzo.copy()

    def rispetta(p: Pronto) -> None:
        adesso, vietati = montato(p).pezzo, p.puzzle.copia()["montaggio"]["vietati"]
        assert [8, prima[8]] in vietati and not [(c, q) for c, q in vietati if adesso[c] == q]
        assert adesso[messe].tolist() == prima[messe].tolist()      # quello provato con le mani non si muove
        assert np.unique(adesso[adesso >= 0], return_counts=True)[1].max() == 1

    guida.azione(pronto.puzzle, pronto.motore, "messo", caselle=messe)
    assert 8 in guida.azione(pronto.puzzle, pronto.motore, "non_entra", 8)
    rispetta(pronto)
    for casella in (9, 8, 9):       # chi ha preso il suo posto non entra nemmeno lui, e quello di prima resta fuori
        guida.azione(pronto.puzzle, pronto.motore, "non_entra", casella)
        rispetta(pronto)
    with Pronto(pronto.finto, pronto.casa) as riaperto:
        riaperto.motore.ricalcola(riaperto.puzzle)
        rispetta(riaperto)
        guida.azione(riaperto.puzzle, riaperto.motore, "azzera")
        riaperto.motore.ricalcola(riaperto.puzzle)
        controlla(riaperto)         # senza più divieti ognuno torna al suo posto


def test_i_pezzi_spostati_si_riconoscono(pronto, tmp_path):
    quali = [3, 10, 17, 22]
    m = fi.mucchio(pronto.finto, quali, tmp_path / "mucchio", dimensioni=(900, 1200), seme=2)
    esito = riconosci.in_foto(pronto.puzzle, pronto.motore, m.foto[0].file.read_bytes())
    vero, visti = pronto.verita, []
    for e in esito["pezzi"]:
        k = int(np.hypot(*(m.foto[0].centri - e["c"]).T).argmin())
        visti.append(k)
        assert e["n"] and vero[e["n"] - 1] == quali[k]
        assert e["casella"] == pronto.finto.casella[quali[k]]
        # girato di `g` in senso orario, il suo lato alto torna orizzontale
        a, b = m.angoli_in_foto(k, 0)[:2]
        storto = e["g"] + np.degrees(np.arctan2(*(b - a)[::-1]))
        assert abs((storto + 180) % 360 - 180) < 8
    assert sorted(visti) == [0, 1, 2, 3] and sum(e["s"] == 3 for e in esito["pezzi"]) >= 3


def test_la_foto_accanto_al_numero_e_di_quel_pezzo(pronto):
    r, vero = pronto.motore.leggi(pronto.puzzle, "raccolta"), pronto.verita
    foto = cv2.imread(str(pronto.finto.foto[0].file))
    for n in range(24):
        im = cv2.imdecode(np.frombuffer(disegni.foto_pezzo(r, n, 90), np.uint8), cv2.IMREAD_UNCHANGED)
        dentro = np.zeros(foto.shape[:2], np.uint8)
        cv2.fillPoly(dentro, [np.round(pronto.finto.in_foto(vero[n], 0)).astype(np.int32)], 1)
        diverso = np.abs(im[im[..., 3] > 250][:, :3].mean(0) - foto[dentro > 0].mean(0)).max()
        assert diverso < 8, f"pezzo {n + 1}: {diverso:.1f}"
        assert not im[[0, 0, -1, -1], [0, -1, 0, -1], 3].any()      # attorno è trasparente


def test_la_guida_da_stampare(pronto, tmp_path):
    stampa.guida(pronto.puzzle, tmp_path / "guida.pdf")
    dati = (tmp_path / "guida.pdf").read_bytes()
    assert dati.startswith(b"%PDF-") and dati.rstrip().endswith(b"%%EOF") and len(dati) > 20_000


# --- quello che decide Claude ----------------------------------------------------------------------------

def test_claude_corregge_ma_le_mani_hanno_ragione(pronto):
    p, motore = pronto.puzzle, pronto.motore
    motore.occhio = strumenti.con_occhio
    mcp = strumenti.crea(pronto.archivio, motore)

    def usa(nome: str, male: bool = False, **argomenti) -> str:
        r = asyncio.run(mcp.chiama(nome, argomenti, p.id))
        assert bool(r.get("isError")) is male, r
        return "\n".join(x["text"] for x in r["content"] if x["type"] == "text")

    # lo scambio sbagliato che al calcolo dispiace di meno: è fra questi che Claude deve scegliere
    o = strumenti.occhi(p, motore)
    dentro = [c for c in range(24) if (o.sol.vicini[c] >= 0).all()]
    qui, la = min(((a, b) for a in dentro for b in dentro if a != b), key=lambda x: o.perdite(x[0])[o.m.pezzo[x[1]]])
    giusto, altro, casella = int(o.m.pezzo[qui]) + 1, int(o.m.pezzo[la]) + 1, o.nome(qui)
    r, c = qui // 6 + 1, qui % 6 + 1

    assert f"va in {casella}" in usa("trova", pezzi=[giusto])
    assert f"pezzo {giusto}" in usa("confronta", caselle=[casella])
    usa("metti", mosse=[{"pezzo": altro, "casella": casella}])
    assert montato(pronto).pezzo[qui] == giusto - 1     # finché non si ricalcola non cambia niente
    usa("ricalcola")
    assert montato(pronto).pezzo[qui] == altro - 1      # quello che ha visto vale più del calcolo
    usa("montaggio", azione="messo", pezzi=[giusto], caselle=[f"riga {r}, colonna {c}"])
    assert montato(pronto).pezzo[qui] == giusto - 1     # ma cede a chi l'ha provato con le mani
    assert "non si tocca" in usa("metti", male=True, mosse=[{"pezzo": altro, "casella": casella}])
    assert "non esiste" in usa("confronta", male=True, caselle=["r9 c1"])
