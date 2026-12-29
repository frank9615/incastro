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
    racconto: Callable[[dict], str] | str = ""      # che cosa sta facendo, detto a chi guarda l'app


@dataclass
class ServerMCP:
    """`apri` dice su che cosa lavorare: riceve l'id che sta nell'indirizzo (o None) e quello che restituisce
    è il primo argomento di ogni strumento. `prima` viene avvisata appena uno strumento sta per partire."""
    nome: str
    versione: str
    istruzioni: str = ""
    strumenti: dict[str, Strumento] = field(default_factory=dict)
    apri: Callable[[str | None], Any] | None = None
    prima: Callable[[Any, Strumento, dict], None] | None = None

    def strumento(self, nome: str, descrizione: str = "", proprieta: dict | None = None,
                  obbligatori: list[str] | None = None, *, solo_lettura: bool = True,
                  racconto: Callable[[dict], str] | str = ""):
        """Registra una funzione come strumento. Senza descrizione, Claude legge la docstring della
        funzione."""
        schema = {"type": "object", "properties": proprieta or {}, "required": obbligatori or [],
                  "additionalProperties": False}

        def registra(funzione):
            detto = " ".join((descrizione or funzione.__doc__ or nome).split())
            self.strumenti[nome] = Strumento(nome, detto, schema, funzione, solo_lettura, racconto)
            return funzione

        return registra

    async def gestisci(self, richiesta: Request, puzzle: str | None = None) -> Response:
        if richiesta.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST"})
        try:
            corpo = await richiesta.json()
        except (ValueError, UnicodeDecodeError):
            return JSONResponse(_errore(None, -32700, "JSON non valido"), status_code=400)
        if isinstance(corpo, list):
            risposte = [r for r in [await self._messaggio(m, puzzle) for m in corpo] if r is not None]
            return JSONResponse(risposte) if risposte else Response(status_code=202)
        risposta = await self._messaggio(corpo, puzzle)
        return JSONResponse(risposta) if risposta is not None else Response(status_code=202)

    async def _messaggio(self, m: Any, puzzle: str | None) -> dict | None:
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
                 "annotations": {"readOnlyHint": s.solo_lettura, "destructiveHint": False, "openWorldHint": False}}
                for s in self.strumenti.values()]})
        if metodo == "tools/call":
            return _esito(ident, await self.chiama(parametri.get("name", ""), parametri.get("arguments") or {}, puzzle))
        return _errore(ident, -32601, f"Metodo sconosciuto: {metodo}")

    async def chiama(self, nome: str, argomenti: dict, puzzle: str | None = None) -> dict:
        """Esegue uno strumento. Restituisce sempre una risposta che Claude sa leggere, anche quando va male."""
        strumento = self.strumenti.get(nome)
        if strumento is None:
            return _testo_errore(f"Lo strumento «{nome}» non esiste. Ci sono: {', '.join(self.strumenti)}.")
        try:
            argomenti = _sistema(argomenti, strumento.schema, "")
            davanti = [self.apri(puzzle)] if self.apri else []
            if self.prima:
                self.prima(*(davanti or [None]), strumento, argomenti)
            if inspect.iscoroutinefunction(strumento.funzione):
                esito = await strumento.funzione(*davanti, **argomenti)
            else:
                esito = await run_in_threadpool(strumento.funzione, *davanti, **argomenti)
            return {"content": _contenuto(esito), "isError": False}
        except ErroreStrumento as e:
            return _testo_errore(str(e))
        except Exception as e:
            log.exception("strumento %s", nome)
            return _testo_errore(f"Errore interno in {nome} ({type(e).__name__}: {e}). Non dipende da te: prova "
                                 "un'altra strada.")


_TIPI = {"integer": "un numero intero", "number": "un numero", "string": "un testo", "boolean": "true o false",
         "array": "una lista", "object": "un oggetto"}
_CLASSI = {"integer": int, "number": (int, float), "string": str, "boolean": bool, "array": list, "object": dict}


def _sistema(v: Any, schema: dict, dove: str) -> Any:
    """Controlla un argomento e lo raddrizza quando si capisce lo stesso (un numero solo al posto di una
    lista, un numero scritto fra virgolette). Se non si capisce, dice che cosa serviva."""
    tipo, nome = schema.get("type"), f"«{dove}»" if dove else "Gli argomenti"
    if tipo == "array" and not isinstance(v, list):
        v = [v]
    elif tipo in ("integer", "number") and isinstance(v, (str, float)):
        try:
            n = float(v)
            v = int(n) if tipo == "integer" and n == int(n) else n
        except (ValueError, OverflowError):
            pass
    if tipo and (not isinstance(v, _CLASSI[tipo]) or (tipo in ("integer", "number") and isinstance(v, bool))):
        esempio = schema.get("examples", [""])[0]
        raise ErroreStrumento(f"{nome} deve essere {_TIPI[tipo]}, non {json.dumps(v, ensure_ascii=False)[:80]}."
                              + (f" Per esempio: {json.dumps(esempio, ensure_ascii=False)}." if esempio else ""))
    if "enum" in schema and v not in schema["enum"]:
        raise ErroreStrumento(f"{nome} può essere solo: {', '.join(map(str, schema['enum']))}.")
    if tipo in ("integer", "number"):
        if v < schema.get("minimum", v):
            raise ErroreStrumento(f"{nome} parte da {schema['minimum']}, non {v}.")
        if v > schema.get("maximum", v):
            raise ErroreStrumento(f"{nome} arriva al massimo a {schema['maximum']}, non {v}.")
    if tipo == "array":
        minimo, massimo = schema.get("minItems", 0), schema.get("maxItems", len(v))
        if not minimo <= len(v) <= massimo:
            quante = f"da {minimo} a {massimo}" if "maxItems" in schema else f"almeno {minimo}"
            raise ErroreStrumento(f"{nome} deve avere {quante} voci, qui sono {len(v)}."
                                  + (" Dividi in più chiamate." if len(v) > massimo else ""))
        v = [_sistema(x, schema.get("items", {}), f"{dove}[{k + 1}]") for k, x in enumerate(v)]
    if tipo == "object" and "properties" in schema:
        voci = schema["properties"]
        guai = [f"manca {k}" for k in schema.get("required", []) if v.get(k) is None]
        guai += [f"non conosco {k}" for k in v if k not in voci]
        if guai:
            raise ErroreStrumento(f"{nome}: {', '.join(guai)}. Le voci sono: {', '.join(voci) or 'nessuna'}.")
        v = {k: _sistema(x, voci[k], f"{dove}.{k}" if dove else k) for k, x in v.items() if x is not None}
    return v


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
