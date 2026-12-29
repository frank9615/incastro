"""Il server: le pagine e l'API di docs/contratto.md.

Traduce fra le pagine e il motore. Non sa come si risolve un puzzle né come si parla con Claude; chi può entrare
lo decide `difese.py`, su quali porte si ascolta `rete.py`, le notizie in diretta le manda `eventi.py`.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import importlib.metadata
import json
import logging
import math
import re
import secrets
import threading
import time
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote, unquote

import anyio
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from . import disegni, esempio, guida, lavoro, rete, riconosci, stampa, tavolo
from .difese import Difese, da_qui
from .eventi import Eventi
from .motore import CALMA, FOTO, RACCOLTA, SOLUZIONE, Annullato, Motore, NonPronto, spiega
from .progetto import Archivio, FotoIllegibile, Puzzle, butta, casa, leggi_dati, scrivi_json

try:
    from . import strumenti
    from .aiutante import Aiutante
except ImportError:
    strumenti = Aiutante = None

log = logging.getLogger("incastro.server")

WEB = Path(__file__).parent / "web"
try:
    VERSIONE = importlib.metadata.version("incastro")
except importlib.metadata.PackageNotFoundError:
    VERSIONE = "0.0.0"
IMMAGINE_MASSIMA = 60           # MB
FOTO_MASSIME = 200              # per puzzle
CORPO_MASSIMO = 1_000_000       # byte di una richiesta JSON
BLOCCO = 1 << 20
SEGUENTI = 12

# i tipi stanno scritti qui: su Windows quelli di sistema si leggono dal registro, e un altro programma può averli cambiati
TIPI = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".txt": "text/plain",
        ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon",
        ".woff2": "font/woff2", ".webmanifest": "application/manifest+json", ".pdf": "application/pdf"}
DA_STRINGERE = {".html", ".css", ".js", ".json", ".txt", ".svg", ".webmanifest"}
DA_RIVEDERE, PER_SEMPRE = "no-cache", "private, max-age=31536000, immutable"

# quello che la pagina vede; il resto (scelte del solutore, file, vincoli) resta qui
_FIGURA = ("larghezza", "altezza", "angoli", "da", "dichiarati", "titolo", "marca", "righe", "colonne")
_FOTO = ("id", "nome", "larghezza", "altezza", "stato", "pezzi", "tagliati", "lato", "nitidezza", "avviso")
_RACCOLTA = ("stato", "pezzi", "bordo", "gruppi", "avvisi", "larghezza", "altezza", "casella", "versione", "errore")
_SOLUZIONE = ("stato", "righe", "colonne", "messi", "sicuri", "probabili", "dubbi", "vuote", "avanzati", "angoli", "versione",
              "errore")
_MESSAGGIO = ("id", "da", "testo", "quando", "azioni", "pezzi")


class Errore(Exception):
    """Una risposta andata male: codice HTTP, frase per chi usa l'app, e quello che serve alla pagina per reagire."""

    def __init__(self, stato: int, frase: str, **altro):
        super().__init__(frase)
        self.stato, self.altro = stato, altro


class Servizio:
    """Tutto quello che serve alle rotte, che sono i suoi metodi `async`."""

    def __init__(self, cartella: Path | None = None, aiutante: Callable[..., Any] | None = None):
        self.cartella = Path(cartella or casa())
        self.arrivi = self.cartella / "arrivi"          # le immagini mentre arrivano
        self.arrivi.mkdir(parents=True, exist_ok=True)
        self.eventi = Eventi()
        self.archivio = Archivio(self.cartella)
        self.motore = Motore(self.archivio, self.eventi.manda)
        self._impostazioni = self._leggi_impostazioni()
        self.chiave: str = self._impostazioni["chiave"]
        self.chiave_mcp: str = self._impostazioni["chiave_mcp"]
        self.aiutante = (aiutante or Aiutante or _SenzaClaude)(self.archivio, self.motore, self.eventi.manda)
        self.aiutante.chiave = self.chiave_mcp
        self.aiutante.da_solo = self._impostazioni["claude_da_solo"]
        self.motore.finito = self.aiutante.lavoro_finito
        self.mcp = strumenti.crea(self.archivio, self.motore, self.aiutante) if strumenti else None
        self.telefono: rete.Telefono | None = None      # lo mette `crea`, che conosce l'app
        self.finestra: Callable[[], None] | None = None     # porta avanti la finestra; None se non c'è
        self.porta = rete.PORTA
        self._poche = anyio.CapacityLimiter(2)          # aprire una foto costa centinaia di MB: due alla volta
        self._una = anyio.CapacityLimiter(1)
        self._intero = threading.Lock()
        self._caselle: dict[str, tuple[float, list[dict]]] = {}

    # --- vita ----------------------------------------------------------------------------------------
    @property
    def porta(self) -> int:
        return self._porta

    @porta.setter
    def porta(self, n: int) -> None:
        self._porta = n
        self.aiutante.indirizzo_mcp = f"http://{rete.QUI}:{n}/mcp"
        if self.telefono:
            self.telefono.preferita = n

    def _leggi_impostazioni(self) -> dict:
        file = self.cartella / "impostazioni.json"
        try:
            dati = json.loads(file.read_text(encoding="utf-8"))
            assert isinstance(dati, dict)
        except (OSError, ValueError, AssertionError):
            dati = {}
        completi = {"chiave": secrets.token_urlsafe(16), "chiave_mcp": secrets.token_urlsafe(24), "claude_da_solo": True} | dati
        if completi != dati:
            scrivi_json(file, completi)
            with contextlib.suppress(OSError):
                file.chmod(0o600)
        return completi

    @contextlib.asynccontextmanager
    async def vita(self, app: Starlette) -> AsyncIterator[None]:
        self.eventi.apri()
        await run_in_threadpool(self._comincia)
        veglia = asyncio.create_task(self._veglia())
        try:
            yield
        finally:
            veglia.cancel()
            lavoro.tieni_sveglio(False)
            self.eventi.chiudi()
            await self.telefono.spegni()
            await run_in_threadpool(self.aiutante.chiudi)
            await run_in_threadpool(self.motore.chiudi)

    def _comincia(self) -> None:
        for f in self.arrivi.iterdir():
            butta(f)
        self.archivio.pulisci()
        self.motore.riprendi(tra=3)     # prima si apre la finestra, poi si torna al lavoro

    async def _veglia(self) -> None:
        while True:
            lavoro.tieni_sveglio(bool(self.motore.lavori or self.eventi.telefoni))
            await asyncio.sleep(15)

    def congeda(self) -> None:
        """Appena si chiude: via le pagine, e i conti che qualcuno sta aspettando si fermano a metà."""
        self.eventi.chiudi()
        threading.Thread(target=self.motore.chiudi, daemon=True).start()

    # --- quello che vede la pagina ----------------------------------------------------------------------
    def per_la_pagina(self, p: Puzzle) -> dict:
        d, caselle = self._leggi(p)
        base, f, s, m, c = f"/api/puzzle/{p.id}", d["figura"], d["soluzione"], d["montaggio"], d["claude"]
        if f:
            f = _voci(f, _FIGURA) | {"url": f"{base}/figura.jpg?v={_versione(f)}"}
        foto = [_voci(x, _FOTO) | {"mini": f"{base}/foto/{x['id']}.mini.jpg", "url": f"{base}/foto/{x['id']}.jpg"}
                for x in d["foto"]]
        mancano = guida.da_fare(d, caselle) if caselle else []
        return {
            "id": p.id, "nome": d["nome"], "creato": d["creato"], "aggiornato": d["aggiornato"], "figura": f, "foto": foto,
            "raccolta": d["raccolta"] and _voci(d["raccolta"], _RACCOLTA), "soluzione": s and _voci(s, _SOLUZIONE),
            "montaggio": {"ordine": m["ordine"], "messi": m["messi"], "saltati": m.get("saltati", []),
                          "prossima": next(iter(mancano), None), "seguenti": mancano[1:1 + SEGUENTI],
                          "fatti": len(m["messi"]), "totale": (s or {}).get("messi") or 0},
            "claude": {"stato": c.get("stato") or "fermo", "compito": c.get("compito"),
                       "messaggi": [_voci(x, _MESSAGGIO) for x in c["messaggi"]]},
            "lavoro": self.motore.lavori.get(p.id)}

    def _leggi(self, p: Puzzle) -> tuple[dict, list[dict]]:
        """I dati del puzzle e, se è risolto, quali caselle hanno un pezzo (come le vuole `guida`)."""
        for _ in range(4):
            d = p.copia()
            s = d["soluzione"] or {}
            if s.get("stato") != "pronta":
                return d, []
            versione, caselle = self._caselle.get(p.id, (None, []))
            if versione == s["versione"]:
                return d, caselle
            try:
                montato = leggi_dati(p.file("montato.pkl"))
            except (OSError, EOFError):     # le foto sono appena cambiate e la soluzione sta sparendo
                time.sleep(0.05)
                continue
            self._caselle[p.id] = s["versione"], [{"n": int(k) + 1} if k >= 0 else {} for k in montato.pezzo]
        return d | {"soluzione": None}, []

    def scheda(self, p: Puzzle) -> dict:
        """Il puzzle nell'elenco."""
        d = p.copia()
        r, s, fatti = d["raccolta"] or {}, d["soluzione"] or {}, len(d["montaggio"]["messi"])
        totale = s.get("messi") or 0
        if not d["figura"]:
            fase = "figura"
        elif r.get("stato") != "pronta":
            fase = "foto"
        elif s.get("stato") != "pronta":
            fase = "soluzione"
        else:
            fase = "finito" if 0 < totale <= fatti else "montaggio"
        figura = d["figura"] and f"/api/puzzle/{p.id}/anteprima.jpg?v={disegni.versione_anteprima(d)}"
        return {"id": p.id, "nome": d["nome"], "aggiornato": d["aggiornato"], "figura": figura, "pezzi": r.get("pezzi") or 0,
                "fatti": fatti, "totale": totale, "fase": fase}

    def _stato(self, qui: bool) -> dict:
        claude = dict(self.aiutante.stato())
        if not qui:
            claude.pop("comando", None)     # contiene una chiave che vale solo da questo computer
        return {"versione": VERSIONE, "puzzle": [self.scheda(p) for p in self.archivio.elenco()], "claude": claude,
                "rete": self._rete(qui), "impostazioni": {"claude_da_solo": self.aiutante.da_solo},
                "telefoni": self.eventi.telefoni, "esempio": esempio.disponibile()}

    def _rete(self, qui: bool, puzzle: str | None = None) -> dict:
        t, link = self.telefono, None
        if qui and t.indirizzo:
            link = f"http://{t.indirizzo}:{t.porta}/t?k={self.chiave}" + (f"#/p/{puzzle}" if puzzle else "")
        return {"acceso": t.acceso, "indirizzo": t.indirizzo, "telefono": link, "qr": link and rete.qr(link), "avviso": t.avviso}

    # --- attrezzi delle rotte ----------------------------------------------------------------------------
    def _p(self, r: Request) -> Puzzle:
        try:
            return self.archivio.apri(r.path_params["id"])
        except (KeyError, OSError, ValueError):
            raise Errore(404, "Questo puzzle non c'è più.") from None

    async def _fuori(self, r: Request, p: Puzzle) -> Response:
        return _json(r, await run_in_threadpool(self.per_la_pagina, p))

    def _avvisa(self, p: Puzzle, elenco: bool = False) -> None:
        self.eventi.manda("puzzle", {"puzzle": p.id})
        if elenco:
            self.eventi.manda("elenco", {})

    @contextlib.asynccontextmanager
    async def _immagine(self, r: Request) -> AsyncIterator[Path]:
        """L'immagine che sta arrivando, scritta su disco man mano: dieci foto insieme non riempiono la memoria."""
        troppo = Errore(413, f"Questa immagine è troppo grande: al massimo {IMMAGINE_MASSIMA} MB.")
        massimo = IMMAGINE_MASSIMA * 1024 * 1024
        if int(r.headers.get("content-length") or 0) > massimo:
            raise troppo
        file, pezzo, totale = self.arrivi / secrets.token_hex(8), bytearray(), 0
        try:
            with await run_in_threadpool(open, file, "wb") as f:
                async for b in r.stream():
                    totale += len(b)
                    if totale > massimo:
                        raise troppo
                    pezzo += b
                    if len(pezzo) >= BLOCCO:
                        await run_in_threadpool(f.write, pezzo)
                        pezzo = bytearray()
                await run_in_threadpool(f.write, pezzo)
            if not totale:
                raise Errore(400, "Non è arrivata nessuna immagine: riprova.")
            yield file
        finally:
            await run_in_threadpool(butta, file)

    def _rotta(self, percorso: str, fai: Callable[[Request], Awaitable[Response]], *metodi: str) -> Route:
        """Qualunque cosa succeda, la risposta è una frase che si può leggere."""
        async def gestisci(r: Request) -> Response:
            try:
                return await fai(r)
            except Exception as e:
                risposta = self._spiegata(r, e)
                if risposta is None:
                    log.exception("%s %s", r.method, r.url.path)
                    risposta = _json(r, {"errore": spiega(e)}, 500)
                return risposta
        return Route(percorso, gestisci, methods=metodi or ["GET"])

    def _spiegata(self, r: Request, e: Exception) -> Response | None:
        """La risposta per i guai previsti; None se è un baco."""
        if isinstance(e, Errore):
            return _json(r, {"errore": str(e)} | e.altro, e.stato)
        if isinstance(e, NonPronto):
            return _json(r, {"errore": str(e)}, 409)
        if isinstance(e, FotoIllegibile):
            return _json(r, {"errore": str(e)}, 415)
        if isinstance(e, ClientDisconnect):
            return Response(status_code=400)        # non la leggerà nessuno
        if "id" in r.path_params:
            try:
                self._p(r)
            except Errore as via:                   # cancellato mentre si lavorava: è questo il vero motivo
                return _json(r, {"errore": str(via)}, via.stato)
        if isinstance(e, (Annullato, lavoro.Chiuso)):
            return _json(r, {"errore": "Il conto si è fermato a metà: riprova."}, 409)
        return None

    # --- rotte: pagine ------------------------------------------------------------------------------------
    async def pagina(self, r: Request) -> Response:
        return await run_in_threadpool(_file, r, WEB / ("telefono.html" if r.url.path == "/t" else "index.html"))

    async def web(self, r: Request) -> Response:
        percorso = r.path_params["percorso"]
        if not all(re.fullmatch(r"\w[\w.-]*", x, re.ASCII) for x in percorso.split("/")):
            raise Errore(404, "Questo file non c'è.")
        return await run_in_threadpool(_file, r, WEB / percorso)

    # --- rotte: l'app ---------------------------------------------------------------------------------------
    async def stato(self, r: Request) -> Response:
        return _json(r, await run_in_threadpool(self._stato, da_qui(r.scope)))

    async def imposta(self, r: Request) -> Response:
        c = await _oggetto(r)
        if not isinstance(c.get("claude_da_solo"), bool):
            raise Errore(400, "Questa impostazione non esiste.")
        self._impostazioni["claude_da_solo"] = self.aiutante.da_solo = c["claude_da_solo"]
        await run_in_threadpool(scrivi_json, self.cartella / "impostazioni.json", self._impostazioni)
        self.eventi.manda("stato", {})
        return await self.stato(r)

    async def apri_telefono(self, r: Request) -> Response:
        if not da_qui(r.scope):
            raise Errore(403, "Il collegamento col telefono si accende e si spegne dal computer.")
        c = await _oggetto(r)
        if c.get("acceso", True):
            try:
                await self.telefono.accendi()
            except OSError:
                log.exception("porta per il telefono")
                raise Errore(500, "Non riesco ad aprire la strada per il telefono: chiudi e riapri Incastro.") from None
        else:
            await self.telefono.spegni()
        self.eventi.manda("stato", {})
        puzzle = c.get("puzzle")
        if not isinstance(puzzle, str) or not re.fullmatch(r"\w{4,20}", puzzle, re.ASCII):
            puzzle = None
        return _json(r, self._rete(True, puzzle))

    async def mostra_finestra(self, r: Request) -> Response:
        """La chiama la seconda copia di Incastro, che poi si chiude."""
        if not da_qui(r.scope):
            raise Errore(403, "Si può solo dal computer.")
        if self.finestra:
            await run_in_threadpool(self.finestra)
        return _json(r, {"finestra": self.finestra is not None})

    # --- rotte: puzzle ----------------------------------------------------------------------------------------
    async def nuovo(self, r: Request) -> Response:
        nome = (await _oggetto(r)).get("nome")
        p = await run_in_threadpool(self.archivio.nuovo, _nome(nome) or "Puzzle nuovo")
        self.eventi.manda("elenco", {})
        return await self._fuori(r, p)

    async def esempio(self, r: Request) -> Response:
        if not esempio.disponibile():
            raise Errore(404, "In questa versione di Incastro il puzzle di esempio non c'è.")
        p = await anyio.to_thread.run_sync(esempio.crea, self.archivio, limiter=self._una)
        self.motore.chiedi(p, FOTO)
        self.eventi.manda("elenco", {})
        return await self._fuori(r, p)

    async def puzzle(self, r: Request) -> Response:
        return await self._fuori(r, self._p(r))

    async def rinomina(self, r: Request) -> Response:
        p, nome = self._p(r), _nome((await _oggetto(r)).get("nome"))
        if not nome:
            raise Errore(400, "Scrivi un nome per il puzzle.")

        def fai():
            with p as d:
                d["nome"] = nome
        await run_in_threadpool(fai)
        self._avvisa(p, elenco=True)
        return await self._fuori(r, p)

    async def elimina(self, r: Request) -> Response:
        p = self._p(r)

        def fai():
            self.aiutante.ferma(p)
            self.motore.dimentica(p)
            self.archivio.elimina(p.id)
            self._caselle.pop(p.id, None)
        try:
            await run_in_threadpool(fai)
        except PermissionError as e:
            raise Errore(409, str(e)) from None
        self.eventi.manda("elenco", {})
        return _json(r, {"ok": True})

    # --- rotte: figura ------------------------------------------------------------------------------------------
    async def metti_figura(self, r: Request) -> Response:
        p = self._p(r)
        async with self._immagine(r) as file:
            self.motore.ferma(p, SOLUZIONE)         # quella in corso era per la figura di prima
            await anyio.to_thread.run_sync(p.metti_figura, file, limiter=self._poche)
        await run_in_threadpool(self.aiutante.figura_cambiata, p)
        self._avvisa(p, elenco=True)
        return await self._fuori(r, p)

    async def ritocca_figura(self, r: Request) -> Response:
        p, c = self._p(r), await _oggetto(r)
        if not p.dati["figura"]:
            raise NonPronto("Manca la figura del puzzle finito: carica una foto della scatola.")
        nuove: dict[str, Any] = {}
        if "angoli" in c:
            nuove |= {"angoli": _angoli(c["angoli"]), "da": "mano"}
        if "dichiarati" in c:
            nuove["dichiarati"] = _numero(c["dichiarati"], 4, 20000, "Il numero di pezzi non torna: controlla sulla scatola.")
        if "righe" in c or "colonne" in c:
            lati = [_numero(c.get(k), 2, 200, "Righe e colonne devono essere numeri fra 2 e 200.") for k in ("righe", "colonne")]
            if (lati[0] is None) != (lati[1] is None):
                raise Errore(400, "Servono tutte e due: le righe e le colonne.")
            nuove |= {"righe": lati[0], "colonne": lati[1]}

        def fai():
            with p as d:
                if d["figura"]:
                    d["figura"] |= nuove
        await run_in_threadpool(fai)
        self._avvisa(p, elenco=True)
        return await self._fuori(r, p)

    async def figura(self, r: Request) -> Response:
        p = self._p(r)
        f = p.dati["figura"]
        if not f:
            raise Errore(404, "La figura non c'è ancora.")
        return await run_in_threadpool(_file, r, p.file(f["file"]), _durata(r))

    async def anteprima(self, r: Request) -> Response:
        p = self._p(r)
        if not p.dati["figura"]:
            raise Errore(404, "La figura non c'è ancora.")
        dati = await anyio.to_thread.run_sync(disegni.anteprima, p, limiter=self._poche)
        return Response(dati, headers={"Cache-Control": _durata(r)}, media_type=TIPI[".jpg"])

    # --- rotte: foto ----------------------------------------------------------------------------------------------
    def _si_puo_cambiare(self, r: Request, p: Puzzle) -> None:
        """Una foto in più o in meno dà numeri nuovi ai pezzi: se si sta già montando, prima si chiede."""
        n = len(p.dati["montaggio"]["messi"])
        if n and r.query_params.get("conferma") != "1":
            raise Errore(409, f"Hai già messo {n} {'pezzo' if n == 1 else 'pezzi'}. Se cambi le foto i pezzi prendono numeri "
                              "nuovi e il montaggio riparte da capo.", conferma=True)

    async def aggiungi_foto(self, r: Request) -> Response:
        p = self._p(r)
        self._si_puo_cambiare(r, p)
        if len(p.dati["foto"]) >= FOTO_MASSIME:
            raise Errore(409, f"Ci sono già {FOTO_MASSIME} foto: togline qualcuna prima di aggiungerne altre.")
        nome = _nome(unquote(r.headers.get("x-nome", ""))) or "Foto"
        async with self._immagine(r) as file:
            voce = await anyio.to_thread.run_sync(p.aggiungi_foto, file, nome, limiter=self._poche)
        self.motore.chiedi(p, FOTO)
        self._avvisa(p)
        d = await run_in_threadpool(self.per_la_pagina, p)
        foto = next((f for f in d["foto"] if f["id"] == voce["id"]), None)
        if foto is None:
            raise Errore(404, "Questa foto non c'è più.")
        return _json(r, {"foto": foto})

    def _voce_foto(self, p: Puzzle, ident: str) -> dict:
        voce = next((f for f in p.copia()["foto"] if f["id"] == ident), None)
        if voce is None:
            raise Errore(404, "Questa foto non c'è più.")
        return voce

    async def togli_foto(self, r: Request) -> Response:
        p = self._p(r)
        self._voce_foto(p, r.path_params["foto"])
        self._si_puo_cambiare(r, p)
        await run_in_threadpool(p.togli_foto, r.path_params["foto"])
        self.motore.chiedi(p, RACCOLTA, CALMA)
        self._avvisa(p)
        return await self._fuori(r, p)

    async def foto(self, r: Request) -> Response:
        p, (ident, _, tipo) = self._p(r), r.path_params["foto"].partition(".")
        voce = self._voce_foto(p, ident)
        if tipo == "json":
            return _json(r, await run_in_threadpool(self._contorni, p, voce))
        if tipo not in ("jpg", "mini.jpg"):
            raise Errore(404, "Questo file non c'è.")
        return await run_in_threadpool(_file, r, p.cartella / "foto" / f"{ident}.{tipo}", PER_SEMPRE)

    @staticmethod
    def _contorni(p: Puzzle, voce: dict) -> dict:
        try:
            trovati = leggi_dati(p.cartella / "foto" / f"{voce['id']}.pkl").trovati
        except OSError:
            trovati = []        # non ancora guardata
        return {"larghezza": voce["larghezza"], "altezza": voce["altezza"], "pezzi": [
            {"p": disegni.sagoma(t.contorno, 1.2), "tagliato": bool(t.bordo_foto), "attaccato": bool(t.attaccato)}
            for t in trovati]}

    # --- rotte: soluzione e montaggio ---------------------------------------------------------------------------------
    async def risolvi(self, r: Request) -> Response:
        p = self._p(r)
        await run_in_threadpool(self.motore.risolvi, p)
        self._avvisa(p)
        return await self._fuori(r, p)

    async def ferma(self, r: Request) -> Response:
        p = self._p(r)
        await run_in_threadpool(self.motore.ferma, p)
        self._avvisa(p)
        return await self._fuori(r, p)

    async def monta(self, r: Request) -> Response:
        p, c = self._p(r), await _oggetto(r)
        casella, caselle = c.get("casella"), c.get("caselle")
        if not (casella is None or _intero(casella)) or not (
                caselle is None or (isinstance(caselle, list) and all(map(_intero, caselle)))):
            raise Errore(400, "Questa casella non esiste.")
        cambiate = await run_in_threadpool(guida.azione, p, self.motore, str(c.get("azione")), casella, caselle, c.get("modo"))
        self._avvisa(p)
        return _json(r, {"puzzle": await run_in_threadpool(self.per_la_pagina, p), "cambiate": cambiate})

    async def riconosci(self, r: Request) -> Response:
        p = self._p(r)
        async with self._immagine(r) as file:
            esito = await anyio.to_thread.run_sync(lambda: riconosci.in_foto(p, self.motore, file.read_bytes()), limiter=self._una)
        return _json(r, esito)

    # --- rotte: immagini del tavolo e del puzzle finito ----------------------------------------------------------------
    def _versione_di(self, p: Puzzle, parte: str) -> float:
        """Quando sono stati fatti il tavolo o la soluzione; 404 se non ci sono ancora."""
        v = (p.dati[parte] or {}).get("versione")
        if not v:
            raise Errore(404, "Il tavolo non c'è ancora: servono le foto dei pezzi." if parte == "raccolta" else
                              "Il puzzle non è ancora risolto.")
        return v

    async def scena(self, r: Request) -> Response:
        p, nome = self._p(r), r.url.path.rpartition("/")[2]
        self._versione_di(p, "raccolta" if nome == "tavolo.json" else "soluzione")
        return await run_in_threadpool(_file, r, p.file(nome))

    async def tessera(self, r: Request) -> Response:
        p, x = self._p(r), r.path_params
        if x["strato"] not in ("tavolo", "montato", "figura") or not re.fullmatch(r"\d{1,3}_\d{1,3}\.jpg", x["tessera"], re.ASCII):
            raise Errore(404, "Questo file non c'è.")
        return await run_in_threadpool(_file, r, p.file(x["strato"]) / str(x["livello"]) / x["tessera"], _durata(r))

    async def pezzo(self, r: Request) -> Response:
        p, n = self._p(r), r.path_params["numero"]
        self._versione_di(p, "raccolta")
        try:
            px = min(1200.0, max(40.0, float(r.query_params.get("px", 300))))
        except ValueError:
            raise Errore(400, "La misura del pezzo dev'essere un numero.") from None

        def fai():
            tutti = self.motore.leggi(p, "raccolta")
            if tutti is None or not 1 <= n <= len(tutti.pezzi):
                raise Errore(404, f"Il pezzo {n} non esiste.")
            return disegni.foto_pezzo(tutti, n - 1, 0.6 * px)       # con gli incastri un pezzo è grande quasi due caselle
        dati = await anyio.to_thread.run_sync(fai, limiter=self._poche)
        return Response(dati, headers={"Cache-Control": _durata(r)}, media_type=TIPI[".png"])

    async def tavolo_intero(self, r: Request) -> Response:
        p = self._p(r)

        def fai() -> Path:
            file = p.file("tavolo.jpg")
            with self._intero:
                for _ in range(3):
                    v = self._versione_di(p, "raccolta")
                    if file.exists():
                        break
                    try:
                        tavolo.intera(p.file("tavolo"), file)
                    except (OSError, AttributeError):       # il tavolo si sta rifacendo proprio adesso
                        time.sleep(0.5)
                    if self._versione_di(p, "raccolta") != v:
                        butta(file)
            return file
        file = await run_in_threadpool(fai)
        return FileResponse(file, media_type=TIPI[".jpg"], headers=_scarica(p, "tavolo.jpg") | {"Cache-Control": DA_RIVEDERE})

    async def mappa(self, r: Request) -> Response:
        p, file = self._p(r), self.arrivi / f"{secrets.token_hex(8)}.pdf"
        try:
            await anyio.to_thread.run_sync(stampa.guida, p, file, limiter=self._una)
        except BaseException:
            butta(file)
            raise
        return FileResponse(file, media_type=TIPI[".pdf"], headers=_scarica(p, "guida.pdf") | {"Cache-Control": "no-store"},
                            background=BackgroundTask(butta, file))

    # --- rotte: Claude ---------------------------------------------------------------------------------------------------
    async def chiedi_a_claude(self, r: Request) -> Response:
        p, c = self._p(r), await _oggetto(r)
        compito, testo = c.get("compito") or "chat", c.get("testo") or ""
        if compito not in ("scatola", "controllo", "chat") or not isinstance(testo, str):
            raise Errore(400, "Claude non sa fare questo compito.")
        if compito == "chat" and not testo.strip():
            raise Errore(400, "Scrivi che cosa vuoi chiedere a Claude.")
        if len(testo) > 8000:
            raise Errore(400, "La domanda è troppo lunga: accorciala.")
        await run_in_threadpool(self.aiutante.chiedi, p, compito, testo.strip())
        return await self._fuori(r, p)

    async def ferma_claude(self, r: Request) -> Response:
        p = self._p(r)
        await run_in_threadpool(self.aiutante.ferma, p)
        return await self._fuori(r, p)

    async def strumenti(self, r: Request) -> Response:
        ident = r.path_params.get("id")
        if ident:
            self._p(r)
        if self.mcp is None:
            raise Errore(503, "Gli strumenti di Claude non ci sono in questa versione.")
        return await self.mcp.gestisci(r, puzzle=ident)

    def rotte(self) -> list[Route]:
        P, v = "/api/puzzle/{id}", self._rotta
        mcp = ("GET", "POST", "DELETE")
        return [
            v("/", self.pagina), v("/t", self.pagina), v("/web/{percorso:path}", self.web),
            Route("/api/eventi", self.eventi, methods=["GET"]),
            v("/api/stato", self.stato), v("/api/impostazioni", self.imposta, "POST"),
            v("/api/telefono", self.apri_telefono, "POST"), v("/api/finestra", self.mostra_finestra, "POST"),
            v("/api/puzzle", self.nuovo, "POST"), v("/api/esempio", self.esempio, "POST"),
            v(P, self.puzzle), v(P, self.rinomina, "PATCH"), v(P, self.elimina, "DELETE"),
            v(P + "/figura", self.metti_figura, "POST"), v(P + "/figura", self.ritocca_figura, "PUT"),
            v(P + "/figura.jpg", self.figura), v(P + "/anteprima.jpg", self.anteprima),
            v(P + "/foto", self.aggiungi_foto, "POST"), v(P + "/foto/{foto}", self.foto),
            v(P + "/foto/{foto}", self.togli_foto, "DELETE"),
            v(P + "/risolvi", self.risolvi, "POST"), v(P + "/ferma", self.ferma, "POST"),
            v(P + "/tavolo.json", self.scena), v(P + "/montato.json", self.scena),
            v(P + "/tavolo.jpg", self.tavolo_intero), v(P + "/mappa.pdf", self.mappa),
            v(P + "/pezzo/{numero:int}.png", self.pezzo),
            v(P + "/montaggio", self.monta, "POST"), v(P + "/riconosci", self.riconosci, "POST"),
            v(P + "/claude", self.chiedi_a_claude, "POST"), v(P + "/claude/ferma", self.ferma_claude, "POST"),
            v(P + "/{strato}/{livello:int}/{tessera}", self.tessera),
            v("/mcp", self.strumenti, *mcp), v("/mcp/{id}", self.strumenti, *mcp),
        ]


def crea(cartella: Path | None = None, *, indirizzo_rete: str | None = None,
         aiutante: Callable[..., Any] | None = None) -> Starlette:
    """L'app completa; tutto quello che c'è dietro sta in `app.state.servizio` (archivio, motore, aiutante, chiave...).

    Nelle prove senza aprire porte:

        app = crea(tmp_path)
        s = app.state.servizio
        with TestClient(app, base_url="http://127.0.0.1:8377", client=("127.0.0.1", 50000),
                        headers={"X-Chiave": s.chiave}) as c:
            c.get("/api/stato")

    Il flusso degli eventi non finisce mai, e TestClient resterebbe ad aspettarlo: per quello c'è `Server`.
    `indirizzo_rete` al posto di quello vero ("127.0.0.2" nelle prove: così Windows non chiede permessi);
    `aiutante`: una classe da usare al posto di `Aiutante`.
    """
    s = Servizio(cartella, aiutante)
    app = Starlette(routes=s.rotte(), lifespan=s.vita, exception_handlers={HTTPException: _niente}, middleware=[
        Middleware(Difese, chiave=s.chiave, chiave_mcp=s.chiave_mcp, indirizzo=lambda: s.telefono.indirizzo)])
    app.router.redirect_slashes = False     # un indirizzo sbagliato è sbagliato e basta
    s.telefono = rete.Telefono(app, congeda=lambda: s.eventi.chiudi(solo_telefoni=True),
                               cambiato=lambda: s.eventi.manda("stato", {}), fisso=indirizzo_rete)
    app.state.servizio = s
    return app


class Server:
    """Incastro in ascolto su questo computer, in un thread suo.

        with Server(crea(cartella), porta=0) as s:      # 0: una porta libera qualsiasi
            httpx.get(s.indirizzo + "/api/stato", headers={"X-Chiave": s.servizio.chiave})
    """

    def __init__(self, app: Starlette, porta: int = rete.PORTA):
        self.servizio: Servizio = app.state.servizio
        presa = rete.ascolta(rete.QUI, porta)
        self.porta = self.servizio.porta = presa.getsockname()[1]
        self._ascolto = rete.Ascolto(app, presa, self.servizio.congeda, principale=True)
        self._filo = threading.Thread(target=lambda: asyncio.run(self._ascolto.gira()), name="server", daemon=True)

    @property
    def indirizzo(self) -> str:
        return f"http://{rete.QUI}:{self.porta}"

    @property
    def apertura(self) -> str:
        """L'indirizzo che apre la pagina, con la chiave."""
        return f"{self.indirizzo}/?k={self.servizio.chiave}"

    def avvia(self) -> Self:
        self._filo.start()
        while not self._ascolto.started:
            if not self._filo.is_alive():
                raise RuntimeError("il server non è partito")
            time.sleep(0.01)
        return self

    def ferma(self, attesa: float = 20.0) -> bool:
        """Chiude le pagine, ferma i conti e Claude. Vero se è finito tutto in tempo."""
        self._ascolto.should_exit = True
        self._filo.join(attesa)
        return not self._filo.is_alive()

    def __enter__(self) -> Self:
        return self.avvia()

    def __exit__(self, *_) -> None:
        self.ferma()


# --- pezzi piccoli ------------------------------------------------------------------------------------------------------

def _voci(d: dict, quali: tuple[str, ...]) -> dict:
    return {k: d.get(k) for k in quali}


def _versione(figura: dict) -> str:
    return figura["file"].removeprefix("figura-").removesuffix(".jpg")


def _nome(testo: Any) -> str:
    """Un nome scritto da qualcuno, senza a capo né segni invisibili."""
    return " ".join("".join(c if c.isprintable() else " " for c in testo).split())[:80] if isinstance(testo, str) else ""


def _intero(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _numero(x: Any, minimo: int, massimo: int, frase: str) -> int | None:
    if x is not None and not (_intero(x) and minimo <= x <= massimo):
        raise Errore(400, frase)
    return x


def _angoli(x: Any) -> list[list[float]]:
    """Quattro angoli buoni: girano in senso orario e chiudono una figura senza rientranze."""
    try:
        a = [[float(p[0]), float(p[1])] for p in x]
        assert len(a) == 4 and all(math.isfinite(v) and abs(v) < 1e6 for p in a for v in p)
    except (TypeError, ValueError, IndexError, KeyError, AssertionError):
        raise Errore(400, "Servono i quattro angoli della figura.") from None
    lati = [(a[(k + 1) % 4][0] - a[k][0], a[(k + 1) % 4][1] - a[k][1]) for k in range(4)]
    if min(u[0] * v[1] - u[1] * v[0] for u, v in zip(lati, lati[1:] + lati[:1], strict=True)) < 200:
        raise Errore(400, "Gli angoli non fanno un rettangolo: mettili sui quattro spigoli della figura, senza incrociarli.")
    return a


def _json(r: Request, dati: Any, stato: int = 200) -> Response:
    corpo = json.dumps(dati, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    intestazioni = {"Cache-Control": DA_RIVEDERE, "Vary": "Accept-Encoding"}
    if _stringe(r, len(corpo)):
        corpo, intestazioni["Content-Encoding"] = gzip.compress(corpo, 5), "gzip"
    return Response(corpo, stato, intestazioni, TIPI[".json"])


def _stringe(r: Request, quanto: int) -> bool:
    return quanto > 1400 and "gzip" in r.headers.get("accept-encoding", "")     # sotto sta già in un pacchetto solo


@lru_cache(maxsize=64)
def _stretto(file: Path, quando: int) -> bytes:
    return gzip.compress(_leggi(file), 6)


def _leggi(file: Path) -> bytes:
    for prova in range(8):
        try:
            return file.read_bytes()
        except PermissionError:         # Windows: lo stanno sostituendo in questo istante
            time.sleep(0.02 * (prova + 1))
    return file.read_bytes()


def _file(r: Request, file: Path, durata: str = DA_RIVEDERE) -> Response:
    """Un file letto tutto insieme; se la pagina ce l'ha già uguale le si dice solo quello."""
    try:
        s = file.stat()
        segno = f'W/"{s.st_mtime_ns:x}-{s.st_size:x}"'
        h = {"ETag": segno, "Cache-Control": durata}
        if segno in r.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=h)
        if file.suffix in DA_STRINGERE:
            h["Vary"] = "Accept-Encoding"
            if _stringe(r, s.st_size):
                return Response(_stretto(file, s.st_mtime_ns), headers=h | {"Content-Encoding": "gzip"}, media_type=TIPI[file.suffix])
        return Response(_leggi(file), headers=h, media_type=TIPI.get(file.suffix, "application/octet-stream"))
    except (FileNotFoundError, PermissionError, NotADirectoryError):        # PermissionError: su Windows è una cartella
        raise Errore(404, "Questo file non c'è.") from None


def _durata(r: Request) -> str:
    """Con la versione nell'indirizzo il contenuto non cambia più: la pagina può tenerselo."""
    return PER_SEMPRE if r.query_params.get("v") else DA_RIVEDERE


def _scarica(p: Puzzle, coda: str) -> dict:
    """Il nome del file fra gli scaricamenti: quello del puzzle, senza i segni che Windows non vuole."""
    nome = re.sub(r'[\\/:*?"<>|\s]+', " ", p.dati["nome"]).strip(" .") or "Puzzle"
    nome = f"{nome[:80]} - {coda}"
    semplice = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return {"Content-Disposition": f"attachment; filename=\"{semplice}\"; filename*=UTF-8''{quote(nome)}"}


async def _oggetto(r: Request) -> dict:
    """Il corpo JSON di una richiesta; vuoto vale {}."""
    corpo = b""
    async for b in r.stream():
        corpo += b
        if len(corpo) > CORPO_MASSIMO:
            raise Errore(413, "Questa richiesta è troppo grande.")
    try:
        dati = json.loads(corpo) if corpo.strip() else {}
    except (ValueError, RecursionError):
        dati = None
    if not isinstance(dati, dict):
        raise Errore(400, "Non capisco questa richiesta.")
    return dati


async def _niente(r: Request, e: HTTPException) -> Response:
    frase = "Qui non c'è niente." if e.status_code == 404 else "Questa richiesta non si può fare così."
    risposta = _json(r, {"errore": frase}, e.status_code)
    risposta.headers.update(e.headers or {})
    return risposta


class _SenzaClaude:
    """Al posto di `Aiutante` finché non c'è."""

    indirizzo_mcp, chiave, da_solo = "", "", True

    def __init__(self, archivio, motore, evento):
        pass

    def stato(self) -> dict:
        return {"trovato": False, "versione": None, "accesso": False, "abbonamento": None, "comando": None,
                "errore": "Claude non è collegato in questa versione."}

    def chiedi(self, puzzle, compito, testo="") -> None:
        raise NonPronto("Claude non è collegato in questa versione.")

    def ferma(self, puzzle) -> None:
        pass

    def figura_cambiata(self, puzzle) -> None:
        pass

    def lavoro_finito(self, puzzle, tipo) -> None:
        pass

    def chiudi(self) -> None:
        pass
