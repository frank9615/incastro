"""Il lavoro in sottofondo: che cosa si fa prima, che cosa succede se arriva una foto a metà, che cosa resta su disco.

I conti veri qui sono recitati: rispondono subito, e si possono tenere fermi a metà. Chi li fa sul serio è in `test_giro`.
"""

from __future__ import annotations

import errno
import json
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest

from incastro import disegni, motore, raccolta, soluzione, tavolo
from incastro.lavoro import Chiuso
from incastro.motore import FOTO, RACCOLTA, SOLUZIONE, NonPronto
from incastro.progetto import FotoIllegibile, leggi_dati
from incastro.raccolta import Pezzo, Raccolta
from incastro.soluzione import DUBBIO, PROBABILE, SICURO, VUOTA, Montato

from .attrezzi import Pronto, aspetta, immagine

A_FOTO, COLONNE = 10, 5         # quanti pezzi porta ogni foto, e su quante colonne va il puzzle


class Passi:
    """I conti pesanti, recitati."""

    def __init__(self):
        self.fatti: list[tuple[str, object]] = []
        self.rotti: dict[str, Exception] = {}               # passo -> l'errore che deve dare
        self._fermi: dict[str, tuple[threading.Event, threading.Event]] = {}
        self.intanto: dict[str, Callable[[], None]] = {}    # passo -> che cosa succede sul tavolo proprio allora

    def nomi(self) -> list[str]:
        return [n for n, _ in self.fatti]

    def di(self, nome: str) -> list:
        return [cosa for n, cosa in self.fatti if n == nome]

    def tieni(self, nome: str) -> threading.Event:
        """Il passo si fermerà a metà; restituisce il segnale che lo fa ripartire."""
        self._fermi[nome] = (threading.Event(), threading.Event())
        return self._fermi[nome][1]

    def aspetta(self, nome: str) -> None:
        assert self._fermi[nome][0].wait(20), f"{nome} non è mai cominciato: {self.nomi()}"

    def _passo(self, nome: str, cosa: object, dire: Callable[[], None]) -> None:
        self.fatti.append((nome, cosa))
        if nome in self.rotti:
            raise self.rotti[nome]
        if nome in self.intanto:
            self.intanto.pop(nome)()
        if nome in self._fermi:
            arrivato, via = self._fermi[nome]
            arrivato.set()
            while not via.wait(0.005):
                dire()          # come i conti veri: ogni tanto dicono a che punto sono, ed è lì che ci si ferma

    # --- al posto dei moduli veri ---
    def analizza(self, file: str):
        self._passo("foto", file, lambda: None)
        t = SimpleNamespace(bordo_foto=False, attaccato=False)
        return SimpleNamespace(trovati=[t] * A_FOTO, lato=120.0, nitidezza=1.0)

    def raccogli(self, foto, analisi, avanza) -> Raccolta:
        self._passo("tavolo", [f.nome for f in foto], lambda: avanza("Unisco le foto", 0.5))
        q = np.array([[-40, -40], [40, -40], [40, 40], [-40, 40]], float)
        centri = [np.array([k % 8 * 150.0, k // 8 * 150.0]) for k in range(A_FOTO * len(foto))]
        return Raccolta(foto, SimpleNamespace(gruppi=1), [Pezzo(c, q + c, 0, [(0, 0)]) for c in centri], 100.0, [])

    def indizi(self, r, avanza):
        self._passo("indizi", len(r.pezzi), lambda: avanza("Misuro le forme", 0.5))
        return SimpleNamespace(forme=[SimpleNamespace(n_dritti=int(k % 4 == 0)) for k in range(len(r.pezzi))], T=None, M=None)

    def griglie(self, ind, angoli, dichiarati):
        self._passo("griglia", dichiarati, lambda: None)
        return [(COLONNE, len(ind.forme) // COLONNE, 0.0)]

    def risolvi(self, ind, img, angoli, righe, colonne, fissi, vietati, avanza):
        self._passo("soluzione", (righe, colonne, fissi, vietati), lambda: avanza("Metto i primi pezzi", 0.5))
        n = righe * colonne
        return montato(righe, colonne, np.arange(n), fissi, vietati), np.zeros((n, n, 4), np.float32)

    def rifai(self, ind, U, m, fissi, vietati, avanza):
        self._passo("ricalcolo", (U, fissi, vietati), lambda: avanza("Ricalcolo", 0.5))
        return montato(m.righe, m.colonne, m.pezzo, fissi, vietati)

    def disegna(self, r, ind, m, img, cartella):
        self._passo("disegno", m.pezzo.tolist(), lambda: None)
        return {"caselle": [{"n": int(p) + 1} for p in m.pezzo]}


def montato(righe: int, colonne: int, pezzo: np.ndarray, fissi: dict, vietati: set) -> Montato:
    """Una soluzione che rispetta quello che si sa dal tavolo, scambiando di posto i pezzi."""
    pezzo, n = pezzo.copy(), righe * colonne
    for c, (p, _) in fissi.items():
        k = int(np.nonzero(pezzo == p)[0][0])
        pezzo[[c, k]] = pezzo[[k, c]]
    for c in range(n):
        if (c, int(pezzo[c])) in vietati:
            k = next(k for k in range(n) if k not in fissi and k != c and (c, int(pezzo[k])) not in vietati
                     and (k, int(pezzo[c])) not in vietati)
            pezzo[[c, k]] = pezzo[[k, c]]
    z = np.zeros(n)
    giro = np.zeros(n, int)
    for c, (_, g) in fissi.items():
        giro[c] = g
    return Montato(righe, colonne, pezzo, giro, z, np.full(n, SICURO), z, z, np.zeros((4, 2)))


@pytest.fixture
def passi(monkeypatch) -> Passi:
    p = Passi()
    for dove, nome, finto in ((motore, "analizza_foto", p.analizza), (motore, "raccogli", p.raccogli),
                              (soluzione, "prepara", p.indizi), (soluzione, "griglie", p.griglie),
                              (motore.rf, "scegli_griglia", lambda *_: None), (soluzione, "risolvi", p.risolvi),
                              (soluzione, "rifai", p.rifai), (disegni, "disegna_montato", p.disegna),
                              (tavolo, "disegna", disegna_tavolo), (motore, "CALMA", 0.05)):
        monkeypatch.setattr(dove, nome, finto)
    return p


def disegna_tavolo(r, cartella, avanza) -> tavolo.Tavolo:
    cartella.mkdir()
    (cartella / "di").write_text(str(len(r.pezzi)))
    return tavolo.Tavolo(r)


@pytest.fixture
def app(tmp_path, passi, in_casa) -> Pronto:
    with Pronto(None, tmp_path / "casa") as p:
        p.finiti = []
        p.motore.finito = lambda puzzle, tipo: p.finiti.append(tipo)
        p.puzzle = p.archivio.nuovo("Prova")
        p.puzzle.metti_figura(immagine(400, 300))
        yield p


def foto(app: Pronto, *nomi: str) -> list[dict]:
    voci = [app.puzzle.aggiungi_foto(immagine(), n) for n in nomi]
    app.motore.chiedi(app.puzzle, FOTO)
    return voci


def risolto(app: Pronto) -> dict:
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    d = app.fermo()
    assert d["soluzione"]["stato"] == "pronta"
    return d


def su_disco(app: Pronto) -> dict:
    return json.loads(app.puzzle.file("puzzle.json").read_text(encoding="utf-8"))


# --- tutto il percorso ----------------------------------------------------------------------------

def test_dalle_foto_alla_soluzione(app, passi):
    """Basta chiedere la soluzione: il resto viene da sé, una cosa alla volta e nell'ordine giusto."""
    d = risolto(app)
    assert passi.nomi() == ["foto", "foto", "tavolo", "indizi", "griglia", "soluzione", "disegno"]
    assert [(f["stato"], f["pezzi"], f["avviso"]) for f in d["foto"]] == [("pronta", A_FOTO, None)] * 2
    assert passi.di("tavolo") == [["a", "b"]]
    r, s = d["raccolta"], d["soluzione"]
    assert (r["stato"], r["pezzi"], r["bordo"], r["gruppi"]) == ("pronta", 20, 5, 1)
    assert r["foto"] == [f["id"] for f in d["foto"]]
    assert (s["righe"], s["colonne"], s["messi"], s["sicuri"], s["vuote"]) == (4, 5, 20, 20, 0)
    assert "da_finire" not in s
    aspetta(lambda: app.finiti == [FOTO, RACCOLTA, SOLUZIONE], 5)
    assert su_disco(app)["soluzione"] == s
    assert len(app.scena("tavolo")["pezzi"]) == len(app.scena("montato")["caselle"]) == 20
    assert app.puzzle.file("tavolo").joinpath("di").read_text() == "20"


def test_la_pagina_sa_sempre_a_che_punto_siamo(app):
    risolto(app)
    lavori = [e["lavoro"] for e in app.eventi.di("lavoro")]
    assert lavori[-1] is None and app.motore.lavori == {}
    detti = [v for v in lavori if v]
    assert {v["tipo"] for v in detti} == {FOTO, RACCOLTA, SOLUZIONE}
    assert all(v["testo"] and 0 <= v["quota"] <= 1 and v["iniziato"] <= time.time() for v in detti)
    for tipo in (RACCOLTA, SOLUZIONE):
        quote = [v["quota"] for v in detti if v["tipo"] == tipo]
        assert quote == sorted(quote)
    assert {e["puzzle"] for tipo in ("lavoro", "puzzle") for e in app.eventi.di(tipo)} == {app.puzzle.id}


@pytest.mark.parametrize("cosa", ["figura", "foto"])
def test_manca_qualcosa(app, cosa):
    if cosa == "figura":
        with app.puzzle as d:
            d["figura"] = None
    with pytest.raises(NonPronto, match="figura" if cosa == "figura" else "foto"):
        app.motore.risolvi(app.puzzle)
    assert app.puzzle.dati["soluzione"] is None


def test_chi_vuole_la_soluzione_non_aspetta_altre_foto(app, passi, monkeypatch):
    monkeypatch.setattr(motore, "CALMA", 60.0)
    foto(app, "a", "b")
    aspetta(lambda: app.finiti == [FOTO], 10)
    time.sleep(0.05)
    assert "tavolo" not in passi.nomi()         # il tavolo non si unisce finché possono arrivare altre foto
    app.motore.risolvi(app.puzzle)
    assert app.fermo(20)["soluzione"]["stato"] == "pronta"


def test_niente_rifatto_per_niente(app, passi):
    """Chiedere di nuovo la soluzione non ricomincia dalle foto."""
    risolto(app)
    passi.fatti.clear()
    app.motore.risolvi(app.puzzle)
    app.fermo()
    assert passi.nomi() == ["griglia", "soluzione", "disegno"]


# --- foto --------------------------------------------------------------------------------------------

def test_una_foto_illeggibile_non_ferma_le_altre(app, passi, monkeypatch):
    vera = passi.analizza
    rotta = app.puzzle.aggiungi_foto(immagine(), "rotta")

    def analizza(file):
        if rotta["id"] in file:
            raise OSError("non riesco ad aprire")
        return vera(file)

    monkeypatch.setattr(motore, "analizza_foto", analizza)
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    d = app.fermo()
    assert [(f["nome"], f["stato"], f["pezzi"]) for f in d["foto"]] == [("rotta", "errore", 0), ("a", "pronta", 10), ("b", "pronta", 10)]
    assert d["foto"][0]["avviso"] == "Non riesco a leggere questa foto."
    assert passi.di("tavolo") == [["a", "b"]]
    assert d["soluzione"]["stato"] == "pronta"
    # e non si riprova all'infinito
    app.motore.risolvi(app.puzzle)
    assert app.fermo()["foto"][0]["stato"] == "errore"


def test_solo_foto_illeggibili(app, monkeypatch):
    def rotta(file):
        raise ValueError

    monkeypatch.setattr(motore, "analizza_foto", rotta)
    foto(app, "a")
    aspetta(lambda: not app.motore.occupato(app.puzzle), 10)
    with pytest.raises(NonPronto, match="Mancano le foto"):
        app.motore.risolvi(app.puzzle)


def test_foto_in_piu_a_puzzle_risolto(app, passi):
    """I numeri cambiano: soluzione e montaggio di prima non valgono più."""
    risolto(app)
    with app.puzzle as d:
        d["montaggio"] |= {"ordine": "righe", "messi": [0, 1], "fissi": {"0": [0, 0]}, "vietati": [[3, 3]], "saltati": [2]}
    foto(app, "c")
    aspetta(lambda: app.finiti[-1:] == [RACCOLTA] and not app.motore.occupato(app.puzzle), 20)
    d = app.puzzle.copia()
    assert d["raccolta"]["pezzi"] == 30
    assert d["soluzione"] is None
    assert d["montaggio"] == {"ordine": "righe", "messi": [], "fissi": {}, "vietati": [], "saltati": []}
    assert app.motore.leggi(app.puzzle, "montato") is None
    assert not list(app.puzzle.cartella.glob("montato.*")) and not app.puzzle.file("confronto.pkl").exists()
    assert app.puzzle.file("tavolo").joinpath("di").read_text() == "30"
    assert {f.name for f in app.puzzle.cartella.glob("tavolo*")} == {"tavolo", "tavolo.json"}     # niente resti
    app.motore.risolvi(app.puzzle)
    assert app.fermo()["soluzione"]["messi"] == 30


def test_foto_che_arriva_mentre_si_unisce_il_tavolo(app, passi):
    passi.tieni("tavolo")
    foto(app, "a")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("tavolo")
    passi._fermi.clear()
    foto(app, "b")
    d = app.fermo()
    assert passi.di("tavolo") == [["a"], ["a", "b"]]            # il primo si è fermato
    assert passi.di("indizi") == [20]
    assert d["raccolta"]["pezzi"] == 20 and d["soluzione"]["messi"] == 20


def test_foto_che_arriva_mentre_si_risolve(app, passi):
    passi.tieni("soluzione")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("soluzione")
    passi._fermi.clear()
    foto(app, "c")
    d = app.fermo()
    assert passi.di("tavolo") == [["a", "b"], ["a", "b", "c"]]
    assert [s[:2] for s in passi.di("soluzione")] == [(4, 5), (6, 5)]
    assert d["soluzione"]["messi"] == 30 and passi.di("disegno")[-1] == list(range(30))


def test_togliere_tutte_le_foto(app):
    d = risolto(app)
    for f in d["foto"]:
        app.puzzle.togli_foto(f["id"])
    app.motore.chiedi(app.puzzle, RACCOLTA)
    d = app.fermo()
    assert d["foto"] == [] and d["raccolta"] is None and d["soluzione"] is None


@pytest.mark.parametrize("trovati, lato, stato, avviso", [
    (None, 0, "errore", "Non riesco a leggere"),
    ("..", 120, "pronta", "Qui non vedo pezzi"),
    ("tttttttttt", 120, "pronta", "Qui non vedo pezzi"),        # solo pezzi tagliati dal bordo della foto
    ("..........", 41, "pronta", "Troppo da lontano"),
    ("aa........", 120, "pronta", "2 pezzi si toccano"),
    ("a.........", 120, "pronta", None),
    ("..........tt", 120, "pronta", None),
])
def test_giudizio_su_una_foto(trovati, lato, stato, avviso):
    a = trovati and SimpleNamespace(lato=lato, nitidezza=1.234, trovati=[
        SimpleNamespace(bordo_foto=t == "t", attaccato=t == "a") for t in trovati])
    g = motore.giudizio(a, {})
    assert g["stato"] == stato
    assert (g["avviso"] is None) if avviso is None else avviso in g["avviso"]
    if a:
        assert (g["pezzi"], g["tagliati"]) == (len(trovati) - trovati.count("t"), trovati.count("t"))


# --- fermare -----------------------------------------------------------------------------------------

def test_fermare_la_prima_soluzione(app, passi):
    passi.tieni("soluzione")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("soluzione")
    assert app.puzzle.dati["soluzione"]["stato"] == "in corso"
    app.motore.ferma(app.puzzle)
    d = app.fermo(10)
    assert d["soluzione"]["stato"] == "fermato" and "disegno" not in passi.nomi()
    assert d["raccolta"]["stato"] == "pronta"


def test_fermare_una_soluzione_rifatta(app, passi):
    """Chi ferma a metà ritrova quella di prima."""
    prima = risolto(app)["soluzione"]
    passi.tieni("soluzione")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("soluzione")
    app.motore.ferma(app.puzzle)
    assert app.fermo(10)["soluzione"] == prima | {"errore": None}
    assert app.motore.leggi(app.puzzle, "montato").pezzo.tolist() == list(range(20))


def test_fermare_quello_che_aspetta(app, passi):
    """Il lavoro non ancora cominciato non comincia più."""
    passi.tieni("tavolo")
    foto(app, "a")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("tavolo")
    app.motore.ferma(app.puzzle)
    d = app.fermo(10)
    assert (d["raccolta"]["stato"], d["soluzione"]["stato"]) == ("fermato", "fermato")
    assert passi.nomi() == ["foto", "tavolo"]


def test_fermare_solo_la_soluzione(app, passi):
    via = passi.tieni("tavolo")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("tavolo")
    app.motore.ferma(app.puzzle, SOLUZIONE)
    via.set()
    d = app.fermo(10)
    assert d["raccolta"]["stato"] == "pronta" and "soluzione" not in passi.nomi()
    assert d["soluzione"] is None


def test_eliminare_un_puzzle_mentre_lavora(app, passi):
    passi.tieni("soluzione")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("soluzione")
    inizio = time.monotonic()
    app.motore.dimentica(app.puzzle)
    app.archivio.elimina(app.puzzle.id)
    assert time.monotonic() - inizio < 5
    aspetta(lambda: not app.puzzle.cartella.exists(), 5)
    assert app.archivio.elenco() == [] and app.motore._caldo is None


def test_chiudere_e_riaprire_a_meta(app, passi):
    """L'app si chiude mentre lavora: al riavvio finisce da sola quello che stava facendo."""
    passi.tieni("soluzione")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    passi.aspetta("soluzione")
    inizio = time.monotonic()
    app.motore.chiudi()
    assert time.monotonic() - inizio < 5
    assert su_disco(app)["soluzione"]["stato"] == "in corso"
    passi._fermi.clear()
    with Pronto(None, app.casa) as dopo:
        dopo.motore.riprendi()
        d = dopo.fermo(20)
        assert d["soluzione"]["stato"] == "pronta" and passi.nomi().count("tavolo") == 1


@pytest.mark.parametrize("manca", ["foto", "raccolta", "disegno"])
def test_riprendere_dopo_uno_spegnimento(app, passi, manca):
    risolto(app)
    app.motore.chiudi()
    with app.puzzle as d:
        if manca == "foto":
            d["foto"][1]["stato"] = "analisi"
        elif manca == "raccolta":
            d["raccolta"]["stato"] = "in corso"
        else:                                   # il computer si è spento mentre si ridisegnava la soluzione
            d["soluzione"]["da_finire"] = True
    passi.fatti.clear()
    with Pronto(None, app.casa) as dopo:
        dopo.motore.riprendi()
        d = dopo.fermo(20)
    assert passi.nomi()[0] == {"foto": "foto", "raccolta": "tavolo", "disegno": "griglia"}[manca]
    assert [f["stato"] for f in d["foto"]] == ["pronta"] * 2 and d["raccolta"]["stato"] == "pronta"
    if manca == "disegno":
        assert d["soluzione"]["stato"] == "pronta" and "da_finire" not in d["soluzione"]


# --- quando va male ----------------------------------------------------------------------------------

@pytest.mark.parametrize("passo, tipo", [("tavolo", RACCOLTA), ("disegno", SOLUZIONE)])
def test_un_errore_si_dice_e_non_ferma_l_app(app, passi, passo, tipo):
    passi.rotti[passo] = RuntimeError("index 7 is out of bounds")
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    d = app.fermo(20)
    assert d[tipo]["stato"] == "errore" and "chiudi e riapri Incastro" in d[tipo]["errore"]
    assert "index" not in json.dumps(d)
    if tipo == RACCOLTA:        # senza tavolo la soluzione non può andare avanti, e dice perché
        assert d["soluzione"] == {"stato": "errore", "errore": d["raccolta"]["errore"]}
        assert not app.puzzle.file("tavolo.nuovo").exists()
    passi.rotti.clear()
    app.motore.risolvi(app.puzzle)
    d = app.fermo(20)
    assert d["soluzione"]["stato"] == "pronta" and not d["soluzione"].get("errore")


def test_un_tavolo_venuto_male_lascia_quello_di_prima(app, passi):
    prima = risolto(app)
    passi.rotti["indizi"] = MemoryError()
    foto(app, "c")
    app.fermo(20)
    d = app.puzzle.copia()
    assert d["raccolta"]["stato"] == "errore" and "memoria" in d["raccolta"]["errore"]
    assert len(app.scena("tavolo")["pezzi"]) == 20 == prima["raccolta"]["pezzi"]
    assert app.puzzle.file("tavolo").joinpath("di").read_text() == "20"
    assert not app.puzzle.file("tavolo.nuovo").exists()


@pytest.mark.parametrize("errore, parole", [
    (NonPronto("Manca la scatola."), "Manca la scatola."),
    (FotoIllegibile("Ricaricala."), "Ricaricala."),
    (MemoryError(), "finito la memoria"),
    (RuntimeError("OpenCV(5.1.0) error: (-4:Insufficient memory) Failed to allocate"), "finito la memoria"),
    (OSError(errno.ENOSPC, "No space left on device"), "disco è pieno"),
    (OSError(13, "Permission denied"), "Riprova"),
    (ZeroDivisionError("division by zero"), "Riprova"),
])
def test_errori_in_parole_semplici(errore, parole):
    detto = motore.spiega(errore)
    assert parole in detto
    assert not any(tecnico in detto for tecnico in ("division", "OpenCV", "Permission", "device"))


def test_pochi_pezzi(app, passi):
    """Sotto i dodici pezzi non si misura niente: lo si dice, senza errori tecnici."""
    foto(app, "a")
    app.motore.risolvi(app.puzzle)
    d = app.fermo(20)
    assert d["raccolta"]["stato"] == "pronta" and d["raccolta"]["pezzi"] == 10 and "indizi" not in passi.nomi()
    assert d["soluzione"]["stato"] == "errore" and "pochi pezzi" in d["soluzione"]["errore"]


def test_nessun_pezzo(app, monkeypatch):
    monkeypatch.setattr(motore, "raccogli", lambda foto, analisi, avanza: raccolta.Raccolta(foto, None, [], 1.0, []))
    foto(app, "a")
    d = app.fermo(20)
    assert d["raccolta"]["stato"] == "errore" and "non trovo pezzi" in d["raccolta"]["errore"]


# --- notizie dal tavolo ------------------------------------------------------------------------------

def test_ricalcola(app, passi):
    risolto(app)
    app.motore.occhio = lambda puzzle, U: U + 7
    with app.puzzle as d:
        d["montaggio"] |= {"messi": [0], "fissi": {"0": [0, 0]}, "vietati": [[3, 3]]}
    cambiate = app.motore.ricalcola(app.puzzle)
    U, fissi, vietati = passi.di("ricalcolo")[-1]
    assert (U == 7).all() and fissi == {0: (0, 0)} and vietati == {(3, 3)}
    assert cambiate == [1, 3]                   # si sono scambiati il posto; il fisso non si è mosso
    scena = [k["n"] for k in app.scena("montato")["caselle"]]
    assert scena[:4] == [1, 4, 3, 2]
    assert leggi_dati(app.puzzle.file("montato.pkl")).pezzo[:4].tolist() == [0, 3, 2, 1]
    assert app.motore.lavori == {} and app.eventi.di("lavoro")[-1]["lavoro"] is None


def test_ricalcola_dopo_aver_riaperto_l_app(app, passi):
    """Il confronto coi pezzi si ritrova su disco: niente da rifare da capo."""
    risolto(app)
    app.motore.chiudi()
    passi.fatti.clear()
    with Pronto(None, app.casa) as dopo:
        with dopo.puzzle as d:
            d["montaggio"]["vietati"] = [[0, 0]]
        assert dopo.motore.ricalcola(dopo.puzzle) == [0, 1]
        assert "soluzione" not in passi.nomi()
        dopo.puzzle.file("confronto.pkl").unlink()          # e se manca si rifà anche quello, senza lamentarsi
        dopo.motore._caldo = None
        with dopo.puzzle as d:
            d["montaggio"]["vietati"] += [[5, 5]]
        assert 5 in dopo.motore.ricalcola(dopo.puzzle)
        assert "soluzione" in passi.nomi()


def test_ricalcola_senza_soluzione(app):
    with pytest.raises(NonPronto, match="non è ancora risolto"):
        app.motore.ricalcola(app.puzzle)


def test_notizia_arrivata_mentre_si_ridisegna(app, passi):
    """Uno dice «non entra» proprio mentre la soluzione nuova si sta scrivendo: vale anche quella notizia."""
    risolto(app)

    def non_entra():
        with app.puzzle as d:
            d["montaggio"]["vietati"].append([6, 6])

    passi.intanto["disegno"] = non_entra
    app.motore.risolvi(app.puzzle)
    app.fermo(20)
    assert app.motore.leggi(app.puzzle, "montato").pezzo[6] != 6
    assert app.scena("montato")["caselle"][6]["n"] != 7


def test_figura_cambiata_mentre_si_ridisegna(app, passi):
    """La soluzione calcolata sulla figura di prima si butta."""
    passi.intanto["disegno"] = lambda: app.puzzle.metti_figura(immagine(300, 200))
    foto(app, "a", "b")
    app.motore.risolvi(app.puzzle)
    d = app.fermo(20)
    assert (d["soluzione"] or {}).get("stato") != "pronta"
    assert not app.puzzle.file("montato.json").exists()


def test_griglia_diversa(app, passi, monkeypatch):
    """Con righe e colonne diverse le caselle già segnate non sono più quelle."""
    risolto(app)
    with app.puzzle as d:
        d["montaggio"] |= {"messi": [2], "fissi": {"2": [2, 0]}}
    app.motore.risolvi(app.puzzle)
    assert app.fermo(20)["montaggio"]["messi"] == [2]           # stessa griglia: resta
    with app.puzzle as d:
        d["figura"] |= {"righe": 10, "colonne": 2}
    app.motore.risolvi(app.puzzle)
    d = app.fermo(20)
    assert (d["soluzione"]["righe"], d["soluzione"]["colonne"]) == (10, 2)
    assert d["montaggio"]["messi"] == [] and d["montaggio"]["fissi"] == {}
    assert passi.di("soluzione")[-1][2] == {}


def test_due_puzzle_uno_alla_volta(app, passi, monkeypatch):
    insieme, massimo = [0], [0]
    vera = passi.raccogli

    def raccogli(*a):
        insieme[0] += 1
        massimo[0] = max(massimo[0], insieme[0])
        time.sleep(0.02)
        insieme[0] -= 1
        return vera(*a)

    monkeypatch.setattr(motore, "raccogli", raccogli)
    altro = app.archivio.nuovo("Altro")
    altro.metti_figura(immagine())
    for p in (app.puzzle, altro):
        for n in "ab":
            p.aggiungi_foto(immagine(), n)
        app.motore.risolvi(p)
    aspetta(lambda: not app.motore.occupato(app.puzzle) and not app.motore.occupato(altro), 30)
    assert app.puzzle.dati["soluzione"]["stato"] == altro.dati["soluzione"]["stato"] == "pronta"
    assert massimo == [1]


def test_riassunto():
    s = np.array([SICURO, SICURO, PROBABILE, DUBBIO, VUOTA, SICURO])
    pezzo = np.array([3, 1, 0, 2, -1, 5])
    z = np.zeros(6)
    r = motore.riassunto(Montato(2, 3, pezzo, z, z, s, z, z, np.zeros((4, 2)), 0.0, [4, 6]))
    assert {k: r[k] for k in ("righe", "colonne", "messi", "sicuri", "probabili", "dubbi", "vuote", "avanzati")} == {
        "righe": 2, "colonne": 3, "messi": 5, "sicuri": 3, "probabili": 1, "dubbi": 1, "vuote": 1, "avanzati": 2}
    json.dumps(r)       # finisce in puzzle.json: niente numeri di numpy


def test_conti_fermati_dalla_chiusura(app, passi):
    """Se i processi vengono chiusi a metà non è un errore da raccontare."""
    passi.rotti["tavolo"] = Chiuso("conti fermati")
    foto(app, "a")
    d = app.fermo(10)
    assert d["raccolta"]["stato"] == "fermato"
