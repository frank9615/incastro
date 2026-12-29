"""Una volta al giorno guarda sul sito se è uscita una versione nuova di Incastro.

Non scarica e non installa niente: lo dice nella prima pagina. Del computer e di chi lo usa non manda nulla.
"""

from __future__ import annotations

import http.client
import json
import re
import ssl
import sys
import threading
import time
import urllib.request
from collections.abc import Callable

from . import VERSIONE

PAGINA = "https://apps.diluxon.it/incastro/"
IMPOSTAZIONI = {"avvisa_versioni": True, "versione_uscita": "", "versione_saltata": "", "versione_chiesta": 0.0}
GIORNO, ORA = 24 * 3600.0, 3600.0
FORMA = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}", re.ASCII)


def _numeri(versione: str) -> tuple[int, ...]:
    """Numero per numero: 0.1.10 viene dopo 0.1.9."""
    return tuple(int(n) for n in (versione.split(".") + ["0"] * 4)[:4])


def _uscita() -> str:
    """L'ultima versione per questo sistema. Il sito risponde {"mac": "0.1.0", "windows": "0.1.0"}."""
    mac = sys.platform == "darwin"
    # il Python impacchettato sul Mac non sa dove stanno i certificati del sistema
    certificati = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if mac else None)
    richiesta = urllib.request.Request(f"{PAGINA}version.json", headers={"User-Agent": "Incastro"})
    with urllib.request.urlopen(richiesta, timeout=10, context=certificati) as r:
        versione = json.loads(r.read(4096))["mac" if mac else "windows"]
    if not FORMA.fullmatch(versione):
        raise ValueError(versione)
    return versione


class Uscite:
    """`impostazioni` è il dizionario del server, con dentro anche le `IMPOSTAZIONI` di qui; `salva` lo scrive."""

    def __init__(self, impostazioni: dict, salva: Callable[[], None]):
        self._i, self._salva, self._fine = impostazioni, salva, threading.Event()

    def da_dire(self) -> str | None:
        """La versione nuova, se c'è e se chi usa l'app la vuole sapere."""
        v = self._i["versione_uscita"]
        nuova = FORMA.fullmatch(v) and _numeri(v) > _numeri(VERSIONE) and v != self._i["versione_saltata"]
        return v if nuova and self._i["avvisa_versioni"] else None

    def guarda(self) -> bool:
        """Chiede al sito, se è passato un giorno. Vero se ora c'è da dire qualcosa di diverso."""
        if not self._i["avvisa_versioni"] or 0 <= time.time() - self._i["versione_chiesta"] < GIORNO:
            return False
        prima = self.da_dire()
        try:
            self._i["versione_uscita"] = _uscita()
            self._i["versione_chiesta"] = time.time()
            self._salva()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return False        # niente rete, o il sito non risponde bene: si riprova fra un'ora
        return self.da_dire() != prima

    def comincia(self, dillo: Callable[[], None]) -> None:
        def segui():
            attesa = 10.0       # prima si apre la finestra
            while not self._fine.wait(attesa):
                if self.guarda():
                    dillo()
                attesa = ORA
        threading.Thread(target=segui, name="uscite", daemon=True).start()

    def chiudi(self) -> None:
        self._fine.set()
