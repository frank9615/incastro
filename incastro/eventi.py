"""Le notizie alle pagine aperte (`GET /api/eventi`): che cosa è cambiato, a che punto è un lavoro, che fa Claude.

Chi lavora in sottofondo chiama `manda` da qualsiasi thread e non aspetta nessuno. Ogni pagina ha la sua fila, e
di un avanzamento ci sta solo l'ultimo: un telefono col Wi-Fi debole salta dei passi e non rallenta gli altri.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json

from starlette.types import Receive, Scope, Send

from .difese import da_qui

BATTITO = 15.0          # secondi: un segno di vita ogni tanto, così le linee cadute si scoprono
PAZIENZA = 30.0         # una pagina che per tanto non legge niente è persa: si chiude, e se c'è si ricollega
FILA = 300              # notizie in attesa per una pagina: oltre si buttano le più vecchie di Claude
RITORNO = 3.0           # un telefono che ricarica la pagina sparisce e torna: prima di dirlo si aspetta
_SOLO_ULTIMA = {"lavoro", "puzzle", "elenco", "stato", "telefoni"}


class _Pagina:
    def __init__(self, telefono: str | None):
        self.telefono = telefono                    # il suo indirizzo; None per le pagine di questo computer
        self.fila: dict[tuple, str] = {}
        self.sveglia = asyncio.Event()
        self.chiusa = False

    def chiudi(self) -> None:
        self.chiusa = True
        self.sveglia.set()


class Eventi:
    def __init__(self):
        self.telefoni = 0                           # quanti telefoni sono collegati
        self._ciclo: asyncio.AbstractEventLoop | None = None
        self._pagine: set[_Pagina] = set()
        self._numero = itertools.count()
        self._conta: asyncio.TimerHandle | None = None
        self._fermo = False

    def apri(self) -> None:
        """Da chiamare nel ciclo che serve le pagine."""
        self._ciclo, self._fermo = asyncio.get_running_loop(), False

    @property
    def pagine(self) -> int:
        """Quante pagine sono aperte adesso, fra computer e telefoni."""
        return len(self._pagine)

    def manda(self, tipo: str, dati: dict) -> None:
        if not self._pagine:
            return
        chiave = (tipo, dati.get("puzzle") if tipo in _SOLO_ULTIMA else next(self._numero))
        testo = json.dumps({"tipo": tipo} | dati, ensure_ascii=False)
        with contextlib.suppress(RuntimeError):     # il ciclo si è appena chiuso: non c'è più nessuno da avvisare
            self._ciclo.call_soon_threadsafe(self._consegna, chiave, testo)

    def _consegna(self, chiave: tuple, testo: str) -> None:
        for p in self._pagine:
            p.fila.pop(chiave, None)                # l'ultima notizia vale più di quella di prima, e sta in fondo
            p.fila[chiave] = testo
            if len(p.fila) > FILA:
                del p.fila[next((k for k in p.fila if k[0] not in _SOLO_ULTIMA), next(iter(p.fila)))]
            p.sveglia.set()

    def chiudi(self, solo_telefoni: bool = False) -> None:
        """Congeda le pagine: finché un flusso resta aperto il server non riesce a fermarsi."""
        self._fermo = self._fermo or not solo_telefoni
        for p in self._pagine:
            if p.telefono or not solo_telefoni:
                p.chiudi()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        p = _Pagina(None if da_qui(scope) else scope["client"][0])
        if self._fermo:
            p.chiudi()
        self._pagine.add(p)
        self._riconta()
        guardia = asyncio.create_task(self._finche_c_e(p, receive))
        try:
            await self._manda(send, type="http.response.start", status=200, headers=[
                (b"content-type", b"text/event-stream; charset=utf-8"), (b"cache-control", b"no-store")])
            await self._manda(send, type="http.response.body", body=b"retry: 2000\n\n", more_body=True)
            while not p.chiusa:
                try:
                    await asyncio.wait_for(p.sveglia.wait(), BATTITO)
                    p.sveglia.clear()
                    testo = "".join(f"data: {t}\n\n" for t in p.fila.values())
                    p.fila.clear()
                except TimeoutError:
                    testo = ": battito\n\n"
                await self._manda(send, type="http.response.body", body=testo.encode(), more_body=True)
            await self._manda(send, type="http.response.body", body=b"", more_body=False)
        except TimeoutError:
            pass        # non legge più: la linea si chiude qui
        finally:
            guardia.cancel()
            self._pagine.discard(p)
            self._riconta()

    @staticmethod
    async def _manda(send: Send, **messaggio) -> None:
        await asyncio.wait_for(send(messaggio), PAZIENZA)

    @staticmethod
    async def _finche_c_e(p: _Pagina, receive: Receive) -> None:
        while (await receive())["type"] != "http.disconnect":
            pass
        p.chiudi()

    def _riconta(self) -> None:
        """Dice subito quando un telefono arriva, e con calma quando se ne va."""
        if self._conta:
            self._conta.cancel()
        arrivato = self._quanti_telefoni() > self.telefoni
        self._conta = asyncio.get_running_loop().call_later(0 if arrivato else RITORNO, self._annuncia)

    def _quanti_telefoni(self) -> int:
        return len({p.telefono for p in self._pagine if p.telefono})

    def _annuncia(self) -> None:
        n = self._quanti_telefoni()
        if n != self.telefoni:
            self.telefoni = n
            self.manda("telefoni", {"collegati": n})
