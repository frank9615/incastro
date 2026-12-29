"""La strada per il telefono: l'indirizzo giusto fra tanti, una porta libera, un codice che si legge."""

from __future__ import annotations

import re
import socket

import cv2
import numpy as np
import pytest

from incastro import rete

CASA = ("Wi-Fi", "192.168.1.50")


@pytest.fixture(autouse=True)
def da_solo(monkeypatch):
    monkeypatch.delenv("INCASTRO_RETE", raising=False)


@pytest.mark.parametrize("schede, uscita, indirizzo, vpn", [
    ([CASA], "192.168.1.50", "192.168.1.50", None),
    # macchine virtuali e contenitori hanno indirizzi che sembrano di casa, ma il telefono lì non arriva
    ([("vEthernet (WSL)", "172.28.0.1"), ("VirtualBox Host-Only Network", "192.168.56.1"), CASA], "192.168.1.50", "192.168.1.50", None),
    ([("Ethernet", "10.0.0.5"), CASA], "10.0.0.5", "10.0.0.5", None),
    # due strade di casa: quella con cui si va su internet
    ([("Ethernet", "192.168.1.20"), CASA], "192.168.1.50", "192.168.1.50", None),
    ([("NordLynx", "10.5.0.2"), CASA], "10.5.0.2", "192.168.1.50", "NordLynx"),
    ([("utun4", "10.9.0.2"), ("en0", "192.168.0.9")], "10.9.0.2", "192.168.0.9", "utun4"),
    # queste uniscono computer lontani: non disturbano, e non sono la rete di casa
    ([("Tailscale", "100.90.1.2"), CASA], "192.168.1.50", "192.168.1.50", None),
    ([("Tailscale", "100.90.1.2")], None, None, None),
    ([], None, None, None),
    ([CASA], None, "192.168.1.50", None),
])
def test_quale_indirizzo(monkeypatch, schede, uscita, indirizzo, vpn):
    monkeypatch.setattr(rete, "_schede", lambda: schede)
    monkeypatch.setattr(rete, "_uscita", lambda: uscita)
    assert rete.guarda() == (indirizzo, vpn)


def test_schede_vere():
    """Su questo computer, qualunque esso sia: niente indirizzi interni o provvisori."""
    for _, indirizzo in rete._schede():
        assert not indirizzo.startswith(("127.", "169.254."))


def test_avvisi(monkeypatch):
    monkeypatch.setattr(rete, "bloccato_da_windows", lambda: False)
    assert rete.avviso("192.168.1.50", None) is None
    assert "Wi-Fi" in rete.avviso(None, None)
    assert "NordLynx" in rete.avviso("192.168.1.50", "NordLynx")
    monkeypatch.setattr(rete, "bloccato_da_windows", lambda: True)
    assert "Firewall" in rete.avviso("192.168.1.50", None)


def test_porta_occupata():
    """Se la porta è presa si usa la prima libera dopo, senza rubarla a chi ce l'ha."""
    with socket.socket() as chi_c_era:
        chi_c_era.bind(("127.0.0.1", 0))
        chi_c_era.listen()
        presa = chi_c_era.getsockname()[1]
        with rete.ascolta("127.0.0.1", presa) as s:
            assert s.getsockname()[0] == "127.0.0.1"
            assert presa < s.getsockname()[1] <= presa + 11
    with pytest.raises(OSError, match="porta"):
        rete.ascolta("203.0.113.7", 50000, tentativi=1)     # un indirizzo che non è di questo computer


@pytest.mark.parametrize("indirizzo", ["http://192.168.1.50:8377/t?k=Zk3-_9aBcD0eFgHiJkLmNo", "http://10.0.0.5:8380/t?k=x#/p/6ca102ec"])
def test_il_codice_si_legge(indirizzo):
    """Si disegna l'SVG come fa la pagina e lo si dà a un lettore di codici, come fa il telefono."""
    svg = rete.qr(indirizzo)
    lato = int(re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)[1])
    scuro = re.search(r'<path[^>]*stroke="#18242b"[^>]* d="([^"]+)"|<path[^>]* d="([^"]+)"[^>]*stroke="#18242b"', svg)
    assert 'fill="#ffffff"' in svg or 'fill="#fff"' in svg
    x = y = 0.0
    img = np.full((lato, lato), 255, np.uint8)
    for comando, numeri in re.findall(r"([Mmh])([^Mmh]+)", scuro[1] or scuro[2]):
        v = [float(n) for n in re.findall(r"-?\d*\.?\d+", numeri)]
        if comando == "h":
            img[int(y), int(x):int(x + v[0])] = 40
            x += v[0]
        else:
            x, y = (v[0], v[1]) if comando == "M" else (x + v[0], y + v[1])
    testo, _, _ = cv2.QRCodeDetector().detectAndDecode(cv2.resize(img, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST))
    assert testo == indirizzo
    # il margine bianco di quattro quadretti, senza il quale molti telefoni non lo vedono
    assert (img[:4] == 255).all()
    assert (img[:, -4:] == 255).all()
