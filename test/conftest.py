"""L'ambiente delle prove: cartella dati provvisoria, niente rete, puzzle finti preparati una volta sola.

    .venv/Scripts/python.exe -m pytest -q            il giro di sempre, senza le lente
    .venv/Scripts/python.exe -m prove.turno python -m pytest -q -m lento
                                                     le lente: il motore vero, dalle foto al puzzle finito
    -m "lento or not lento"                          tutte
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import tempfile
from pathlib import Path

import pytest

from . import finto as fi
from .attrezzi import ClaudeFinto, InCasa, Pronto, prepara
from .recita import Passi, recita

_casa = tempfile.mkdtemp(prefix="incastro-test-")


def pytest_configure(config):
    config.addinivalue_line("markers", "lento: fa i conti veri sulle foto; parte solo se lo si chiede con -m")
    config.option.markexpr = config.option.markexpr or "not lento"
    config.addinivalue_line("filterwarnings", "ignore:Using `httpx` with `starlette.testclient`")
    # mai la cartella dei puzzle veri, nemmeno per sbaglio
    os.environ["INCASTRO_CASA"] = _casa


def pytest_unconfigure(config):
    shutil.rmtree(_casa, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def senza_rete():
    """Chi prova a uscire da questo computer se ne accorge subito."""
    def proteggi(vera):
        def connetti(presa, indirizzo):
            if presa.type == socket.SOCK_STREAM and isinstance(indirizzo, tuple):
                try:
                    qui = ipaddress.ip_address(indirizzo[0]).is_loopback
                except ValueError:
                    qui = indirizzo[0] == "localhost"
                if not qui:
                    raise OSError(f"nelle prove non si va in rete: {indirizzo}")
            return vera(presa, indirizzo)
        return connetti

    with pytest.MonkeyPatch.context() as m:
        m.setattr(socket.socket, "connect", proteggi(socket.socket.connect))
        m.setattr(socket.socket, "connect_ex", proteggi(socket.socket.connect_ex))
        yield


@pytest.fixture(autouse=True)
def senza_claude(monkeypatch):
    """Il Claude Code vero non parte mai: costerebbe, e non risponde due volte uguale."""
    from incastro import claude
    monkeypatch.setattr(claude, "_posti", lambda: iter(()))
    for k in list(os.environ):          # chi lancia le prove può avere le sue impostazioni, o essere Claude
        if k.startswith(("CLAUDE", "ANTHROPIC")) or k == "AI_AGENT":
            monkeypatch.delenv(k)


@pytest.fixture
def claude_finto(tmp_path, monkeypatch, senza_claude) -> ClaudeFinto:
    """Al suo posto un programma che recita un copione."""
    from incastro import claude
    finto = ClaudeFinto(tmp_path / "claude finto")
    monkeypatch.setattr(claude, "_posti", lambda: iter([finto.programma]))
    return finto


@pytest.fixture
def in_casa(monkeypatch):
    """I conti che di solito vanno in altri processi si fanno qui: per pochi pezzi farli partire costa di più."""
    from incastro import lavoro
    monkeypatch.setattr(lavoro, "_apri", InCasa)


@pytest.fixture
def passi(monkeypatch, in_casa) -> Passi:
    """I conti pesanti recitati: niente foto da aprire."""
    return recita(monkeypatch)


@pytest.fixture(scope="session")
def piccolo(tmp_path_factory) -> fi.Finto:
    """24 pezzi in una foto."""
    return fi.genera(tmp_path_factory.mktemp("piccolo"), righe=4, colonne=6, foto=(1, 1), dimensioni=(1500, 1125),
                     tavolo="panno grigio", seme=1)


@pytest.fixture(scope="session")
def _pronto(piccolo, tmp_path_factory) -> Pronto:
    from incastro import lavoro
    with pytest.MonkeyPatch.context() as m:
        m.setattr(lavoro, "_apri", InCasa)
        return prepara(piccolo, tmp_path_factory.mktemp("pronto"))


@pytest.fixture
def pronto(_pronto, tmp_path, in_casa) -> Pronto:
    """Il puzzle piccolo già risolto, in una copia tutta per questa prova."""
    casa = tmp_path / "casa"
    shutil.copytree(_pronto.casa, casa)
    with Pronto(_pronto.finto, Path(casa)) as p:
        yield p
