"""In che ordine si monta, che pezzo prendere adesso, e che cosa resta scritto di quello che succede sul tavolo."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from incastro import guida
from incastro.motore import NonPronto
from incastro.progetto import Archivio
from incastro.soluzione import ordine


def vicine(c: int, righe: int, colonne: int) -> list[int]:
    r, k = divmod(c, colonne)
    return [(r + a) * colonne + k + b for a, b in ((-1, 0), (1, 0), (0, -1), (0, 1)) if 0 <= r + a < righe and 0 <= k + b < colonne]


MISURE = [(1, 1), (1, 7), (7, 1), (2, 2), (2, 9), (3, 3), (3, 8), (8, 3), (8, 10), (28, 36)]


@pytest.mark.parametrize("righe, colonne", MISURE)
@pytest.mark.parametrize("modo", ["bordo", "righe"])
def test_ogni_casella_una_volta(righe, colonne, modo):
    assert sorted(ordine(righe, colonne, modo)) == list(range(righe * colonne))


@pytest.mark.parametrize("righe, colonne", MISURE)
@pytest.mark.parametrize("modo", ["bordo", "righe"])
def test_ogni_pezzo_tocca_quelli_gia_messi(righe, colonne, modo):
    """Un pezzo lontano da tutti gli altri non si saprebbe dove appoggiarlo."""
    fatte = set()
    for k, c in enumerate(ordine(righe, colonne, modo)):
        toccate = sum(v in fatte for v in vicine(c, righe, colonne))
        r, q = divmod(c, colonne)
        dentro = 0 < r < righe - 1 and 0 < q < colonne - 1
        nuova_riga = modo == "righe" and q == 0
        assert k == 0 or toccate >= (2 if dentro and not nuova_riga else 1), (r, q)
        fatte.add(c)


@pytest.mark.parametrize("righe, colonne", [(3, 3), (8, 10), (28, 36)])
def test_prima_la_cornice(righe, colonne):
    giro = ordine(righe, colonne, "bordo")
    cornice = 2 * (righe + colonne) - 4
    sul_bordo = [min(r, righe - 1 - r) == 0 or min(c, colonne - 1 - c) == 0 for r, c in (divmod(k, colonne) for k in giro)]
    assert sul_bordo == [True] * cornice + [False] * (righe * colonne - cornice)
    # in senso orario dall'angolo in alto a sinistra: prima gli angoli in alto a destra, in basso a destra, in basso a sinistra
    angoli = [giro.index(k) for k in (0, colonne - 1, righe * colonne - 1, (righe - 1) * colonne)]
    assert angoli == sorted(angoli)
    assert giro[:colonne] == list(range(colonne))


# --- passo passo --------------------------------------------------------------------------------

RIGHE, COLONNE, VUOTE = 4, 5, (7, 19)       # una casella vuota dentro e una sul bordo


class Finto:
    """Un motore che non fa conti: segna solo che gli sono stati chiesti."""

    def __init__(self):
        n = RIGHE * COLONNE
        pezzo = np.arange(n)[::-1].copy()       # nella casella 0 il pezzo 19, e così via
        pezzo[list(VUOTE)] = -1
        self.montato = SimpleNamespace(pezzo=pezzo, giro=np.arange(n) % 4)
        self.ricalcoli = []

    def leggi(self, puzzle, nome):
        return self.montato

    def ricalcola(self, puzzle):
        self.ricalcoli.append(puzzle.copia()["montaggio"])
        return [3, 4]


@pytest.fixture
def motore() -> Finto:
    return Finto()


@pytest.fixture
def puzzle(tmp_path, motore):
    p = Archivio(tmp_path).nuovo("x")
    with p as d:
        d["soluzione"] = {"stato": "pronta", "righe": RIGHE, "colonne": COLONNE}
    return p


@pytest.fixture
def caselle(motore) -> list[dict]:
    return [{"n": int(p) + 1} if p >= 0 else {} for p in motore.montato.pezzo]


def test_le_vuote_non_si_chiedono(puzzle, caselle):
    d = puzzle.copia()
    assert guida.da_fare(d, caselle) == [c for c in ordine(RIGHE, COLONNE) if c not in VUOTE]
    assert guida.prossima(d, caselle) == 0


def test_dall_inizio_alla_fine(puzzle, motore, caselle):
    viste = []
    while (c := guida.prossima(puzzle.copia(), caselle)) is not None:
        viste.append(c)
        assert guida.azione(puzzle, motore, "messo", c) == []
        assert len(viste) <= RIGHE * COLONNE
    assert viste == [c for c in ordine(RIGHE, COLONNE) if c not in VUOTE]
    assert motore.ricalcoli == []


def test_le_saltate_tornano_alla_fine(puzzle, motore, caselle):
    for c in (0, 1):
        guida.azione(puzzle, motore, "salta", c)
    assert guida.prossima(puzzle.copia(), caselle) == 2
    guida.azione(puzzle, motore, "salta", 0)        # saltata di nuovo: adesso è l'ultima di tutte
    giro = guida.da_fare(puzzle.copia(), caselle)
    assert giro[-2:] == [1, 0]
    assert sorted(giro) == sorted(c for c in range(RIGHE * COLONNE) if c not in VUOTE)
    guida.azione(puzzle, motore, "messo", 1)        # trovata: non è più fra le saltate
    assert puzzle.dati["montaggio"]["saltati"] == [0]
    assert guida.da_fare(puzzle.copia(), caselle)[-1] == 0
    # quando restano solo le saltate si propongono quelle, senza fermarsi
    guida.azione(puzzle, motore, "messo", caselle=[c for c in range(RIGHE * COLONNE) if c != 0])
    assert guida.prossima(puzzle.copia(), caselle) == 0


def test_messo_e_tolto(puzzle, motore, caselle):
    guida.azione(puzzle, motore, "messo", 2)
    guida.azione(puzzle, motore, "messo", 2)        # due tocchi sul bottone
    m = puzzle.dati["montaggio"]
    assert m["messi"] == [2]
    assert m["fissi"] == {"2": [17, 2]}             # provato con le mani: quel pezzo, girato così
    assert guida.prossima(puzzle.copia(), caselle) == 0
    guida.azione(puzzle, motore, "tolto", 2)
    assert (m["messi"], m["fissi"], m["vietati"]) == ([], {}, [])
    guida.azione(puzzle, motore, "messo", VUOTE[0])  # in una casella vuota non c'è niente da mettere
    assert (m["messi"], m["fissi"]) == ([], {})
    assert motore.ricalcoli == []


def test_tante_insieme(puzzle, motore):
    guida.azione(puzzle, motore, "messo", caselle=[4, 3, 3, 7, 0])
    assert puzzle.dati["montaggio"]["messi"] == [4, 3, 0]
    guida.azione(puzzle, motore, "tolto", caselle=[4, 0])
    assert puzzle.dati["montaggio"]["messi"] == [3]
    assert list(puzzle.dati["montaggio"]["fissi"]) == ["3"]


def test_non_entra(puzzle, motore):
    guida.azione(puzzle, motore, "messo", caselle=[2, 3])
    assert guida.azione(puzzle, motore, "non_entra", 2) == [3, 4]
    # quando partono i conti il divieto è già scritto, e il pezzo non è più dato per certo
    m = motore.ricalcoli[0]
    assert m["vietati"] == [[2, 17]]
    assert m["messi"] == [3]
    assert list(m["fissi"]) == ["3"]
    assert puzzle.dati["montaggio"]["vietati"] == [[2, 17]]


def test_ordine_e_azzera(puzzle, motore, caselle):
    guida.azione(puzzle, motore, "ordine", modo="righe")
    assert guida.passi(puzzle.dati) == list(range(RIGHE * COLONNE))
    guida.azione(puzzle, motore, "messo", caselle=[0, 1])
    guida.azione(puzzle, motore, "salta", 2)
    guida.azione(puzzle, motore, "non_entra", 5)
    guida.azione(puzzle, motore, "azzera")
    m = puzzle.dati["montaggio"]
    assert (m["messi"], m["saltati"], m["fissi"], m["vietati"]) == ([], [], {}, [])
    assert m["ordine"] == "righe"
    assert guida.prossima(puzzle.copia(), caselle) == 0


@pytest.mark.parametrize("cosa, altro", [
    ("messo", {}), ("messo", {"caselle": []}), ("messo", {"casella": -1}), ("messo", {"casella": 20}), ("messo", {"caselle": [0, 99]}),
    ("vola", {"casella": 0}), ("ordine", {}), ("ordine", {"modo": "spirale"})])
def test_richieste_sbagliate(puzzle, motore, cosa, altro):
    prima = puzzle.copia()["montaggio"]
    with pytest.raises(NonPronto) as e:
        guida.azione(puzzle, motore, cosa, **altro)
    assert str(e.value)[0].isupper()        # una frase per chi usa l'app
    assert puzzle.dati["montaggio"] == prima


def test_senza_soluzione(puzzle, motore, caselle):
    with puzzle as d:
        d["soluzione"]["stato"] = "in corso"
    assert guida.passi(puzzle.dati) == []
    assert guida.prossima(puzzle.dati, caselle) is None
    with pytest.raises(NonPronto, match="risolto"):
        guida.azione(puzzle, motore, "messo", 0)
