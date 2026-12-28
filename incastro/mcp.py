"""Server MCP minimo (trasporto "streamable HTTP", risposte JSON).

È il filo diretto fra Claude Code e il puzzle: Claude chiama gli strumenti registrati qui e
riceve testo e immagini. Lo usa sia il Claude Code lanciato dall'app, sia una sessione
qualsiasi a cui l'utente aggiunge il server.
"""

from __future__ import annotations

import base64
import inspect
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

log = logging.getLogger("incastro.mcp")

VERSIONI = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class ErroreStrumento(Exception):
    """Errore da mostrare a Claude così com'è: dice che cosa correggere."""


@dataclass
class Immagine:
    dati: bytes
    tipo: str = "image/jpeg"


@dataclass
class Strumento:
    nome: str
    descrizione: str
    schema: dict
    funzione: Callable[..., Any]
    solo_lettura: bool = True


@dataclass
class ServerMCP:
    nome: str
    versione: str
    istruzioni: str = ""
    strumenti: dict[str, Strumento] = field(default_factory=dict)
    al_termine: Callable[[str, dict, bool], None] | None = None

    def strumento(self, nome: str, descrizione: str, proprieta: dict | None = None,
                  obbligatori: list[str] | None = None, solo_lettura: bool = True):
        schema = {"type": "object", "properties": proprieta or {}, "required": obbligatori or [],
                  "additionalProperties": False}

        def registra(funzione):
            self.strumenti[nome] = Strumento(nome, descrizione, schema, funzione, solo_lettura)
            return funzione

        return registra

    async def gestisci(self, richiesta: Request) -> Response:
        if richiesta.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST"})
        try:
            corpo = await richiesta.json()
        except (ValueError, UnicodeDecodeError):
            return JSONResponse(_errore(None, -32700, "JSON non valido"), status_code=400)
        if isinstance(corpo, list):
            risposte = [r for r in [await self._messaggio(m) for m in corpo] if r is not None]
            return JSONResponse(risposte) if risposte else Response(status_code=202)
        risposta = await self._messaggio(corpo)
        return JSONResponse(risposta) if risposta is not None else Response(status_code=202)

    async def _messaggio(self, m: Any) -> dict | None:
        if not isinstance(m, dict) or "method" not in m:
            return None
        ident, metodo, parametri = m.get("id"), m["method"], m.get("params") or {}
        if ident is None:
            return None
        if metodo == "initialize":
            chiesta = parametri.get("protocolVersion")
            return _esito(ident, {
                "protocolVersion": chiesta if chiesta in VERSIONI else VERSIONI[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.nome, "version": self.versione},
                "instructions": self.istruzioni,
            })
        if metodo == "ping":
            return _esito(ident, {})
        if metodo == "tools/list":
            return _esito(ident, {"tools": [
                {"name": s.nome, "description": s.descrizione, "inputSchema": s.schema,
                 "annotations": {"readOnlyHint": s.solo_lettura}}
                for s in self.strumenti.values()]})
        if metodo == "tools/call":
            return _esito(ident, await self._chiama(parametri))
        return _errore(ident, -32601, f"Metodo sconosciuto: {metodo}")

    async def _chiama(self, parametri: dict) -> dict:
        nome, argomenti = parametri.get("name", ""), parametri.get("arguments") or {}
        strumento = self.strumenti.get(nome)
        if strumento is None:
            return _testo_errore(f"Strumento sconosciuto: {nome}")
        ammessi = strumento.schema["properties"]
        ignoti = [k for k in argomenti if k not in ammessi]
        mancanti = [k for k in strumento.schema["required"] if k not in argomenti]
        if ignoti or mancanti:
            return _testo_errore(f"Argomenti non validi. Mancanti: {mancanti}. Sconosciuti: {ignoti}.")
        riuscito = True
        try:
            if inspect.iscoroutinefunction(strumento.funzione):
                esito = await strumento.funzione(**argomenti)
            else:
                esito = await run_in_threadpool(strumento.funzione, **argomenti)
            risposta = {"content": _contenuto(esito), "isError": False}
        except ErroreStrumento as e:
            riuscito, risposta = False, _testo_errore(str(e))
        except Exception as e:  # noqa: BLE001 - Claude deve sapere che lo strumento si è rotto
            log.exception("strumento %s", nome)
            riuscito, risposta = False, _testo_errore(f"Errore interno in {nome}: {type(e).__name__}: {e}")
        if self.al_termine:
            self.al_termine(nome, argomenti, riuscito)
        return risposta


def _contenuto(esito: Any) -> list[dict]:
    parti = esito if isinstance(esito, (list, tuple)) else [esito]
    contenuto = []
    for p in parti:
        if isinstance(p, Immagine):
            contenuto.append({"type": "image", "mimeType": p.tipo,
                              "data": base64.b64encode(p.dati).decode("ascii")})
        elif isinstance(p, str):
            contenuto.append({"type": "text", "text": p})
        else:
            contenuto.append({"type": "text", "text": json.dumps(p, ensure_ascii=False)})
    return contenuto


def _esito(ident, esito) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "result": esito}


def _errore(ident, codice: int, testo: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": codice, "message": testo}}


def _testo_errore(testo: str) -> dict:
    return {"content": [{"type": "text", "text": testo}], "isError": True}
