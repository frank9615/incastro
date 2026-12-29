"""L'avviso delle versioni nuove: una volta al giorno, si spegne, si salta, e senza rete sta zitto."""

from __future__ import annotations

import time

import pytest

from incastro import uscite


@pytest.fixture
def mondo(monkeypatch):
    """Si ha la 0.1.9 e il sito risponde quello che c'è in `sito`."""
    class Mondo:
        sito, chieste, salvate = "0.1.10", 0, 0

        def __init__(self):
            self.i = dict(uscite.IMPOSTAZIONI)
            self.uscite = uscite.Uscite(self.i, self.salva)

        def salva(self):
            self.salvate += 1

        def rispondi(self):
            self.chieste += 1
            if isinstance(self.sito, Exception):
                raise self.sito
            return self.sito

    m = Mondo()
    monkeypatch.setattr(uscite, "VERSIONE", "0.1.9")
    monkeypatch.setattr(uscite, "_uscita", m.rispondi)
    return m


def test_ne_e_uscita_una(mondo):
    """0.1.10 viene dopo 0.1.9. E si chiede una volta al giorno, anche se l'app si apre dieci volte."""
    assert mondo.uscite.da_dire() is None
    assert mondo.uscite.guarda() is True and mondo.uscite.da_dire() == "0.1.10"
    assert mondo.uscite.guarda() is False and mondo.chieste == mondo.salvate == 1
    mondo.i["versione_chiesta"] = time.time() - uscite.GIORNO - 1
    assert mondo.uscite.guarda() is False and mondo.chieste == 2          # è sempre quella: niente di nuovo da dire


@pytest.mark.parametrize("sito", ["0.1.9", "0.1.8", "0.0.99", "0.1"])
def test_non_ce_n_e(mondo, sito):
    mondo.sito = sito
    assert mondo.uscite.guarda() is False and mondo.uscite.da_dire() is None and mondo.chieste == 1


@pytest.mark.parametrize("guasto", [OSError("niente rete"), ValueError("non è JSON"), KeyError("mac"), TimeoutError()])
def test_senza_rete_sta_zitto(mondo, guasto):
    """E riprova dopo un'ora, non il giorno dopo."""
    mondo.sito = guasto
    assert mondo.uscite.guarda() is False and mondo.uscite.da_dire() is None
    mondo.sito = "0.2.0"
    assert mondo.uscite.guarda() is True and mondo.uscite.da_dire() == "0.2.0"


def test_saltata_finche_non_ne_esce_un_altra(mondo):
    mondo.uscite.guarda()
    mondo.i["versione_saltata"] = "0.1.10"
    assert mondo.uscite.da_dire() is None
    mondo.i["versione_chiesta"], mondo.sito = 0.0, "0.1.11"
    assert mondo.uscite.guarda() is True and mondo.uscite.da_dire() == "0.1.11"


def test_spento_non_chiede_niente(mondo):
    mondo.uscite.guarda()
    mondo.i |= {"avvisa_versioni": False, "versione_chiesta": 0.0}
    assert mondo.uscite.da_dire() is None and mondo.uscite.guarda() is False and mondo.chieste == 1


def test_le_versioni_scritte_male_non_passano(mondo):
    for strana in ("<script>", "1", "1.0-beta", "1.2.3.4.5", "", "١.٢"):
        assert not uscite.FORMA.fullmatch(strana)
        mondo.i["versione_uscita"] = strana
        assert mondo.uscite.da_dire() is None
