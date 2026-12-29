"""Chi può parlare con Incastro.

L'app è un piccolo sito che gira sul computer di casa. Tre cose non devono succedere: che un sito qualsiasi,
aperto nel browser, la comandi di nascosto; che dalla rete di casa entri chi non ha inquadrato il codice; che
qualcuno arrivi agli strumenti di Claude da fuori.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from urllib.parse import parse_qsl, quote, urlencode

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketClose

BISCOTTO = "incastro"
ANNO = 365 * 24 * 3600
_QUI = ("127.0.0.1", "localhost")
_INNOCUI = ("GET", "HEAD", "OPTIONS")

INTESTAZIONI = {
    # niente da fuori: né programmi, né immagini, né caratteri. Gli stili scritti negli elementi servono alla pagina;
    # `blob:` sono le foto appena scattate, che si guardano prima ancora che arrivino al server
    "Content-Security-Policy": "default-src 'self'; connect-src 'self' blob:; img-src 'self' blob: data:; "
                               "style-src 'self' 'unsafe-inline'; "
                               "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",       # con «no-referrer» i browser nascondono anche Origin, che serve qui sotto
    "Cross-Origin-Resource-Policy": "same-origin",
}

SENZA_CHIAVE = ("Non riconosco questa pagina. Chiudi e riapri Incastro sul computer; dal telefono inquadra di nuovo "
                "il codice.")


def da_qui(scope: Scope) -> bool:
    """La richiesta è entrata dalla porta che sente solo questo computer?"""
    return (scope.get("server") or ("",))[0] in _QUI


class Difese:
    """Sta davanti a tutta l'app: controlla nome, chiave e provenienza, e mette le intestazioni di sicurezza."""

    def __init__(self, app: ASGIApp, chiave: str, chiave_mcp: str, indirizzo: Callable[[], str | None]):
        self.app, self.indirizzo = app, indirizzo       # `indirizzo()`: quello dato al telefono, se la porta è aperta
        self._chiave, self._chiave_mcp = chiave.encode(), chiave_mcp.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await WebSocketClose(1008)(scope, receive, send)
            return

        async def manda(m: Message) -> None:
            if m["type"] == "http.response.start":
                h = MutableHeaders(scope=m)
                for nome, valore in INTESTAZIONI.items():
                    h.setdefault(nome, valore)
            await send(m)

        await (self._ferma(scope) or self.app)(scope, receive, manda)

    def _ferma(self, scope: Scope) -> Response | None:
        """La risposta per chi non può passare; None per chi può."""
        h, qui = Headers(scope=scope), da_qui(scope)
        ospite = h.get("host", "").lower()
        # un sito può far puntare il suo nome a questo computer, ma il nome resta il suo e qui si vede
        if ospite.partition(":")[0] not in (_QUI if qui else (self.indirizzo(),)):
            return JSONResponse({"errore": "Indirizzo sconosciuto: apri Incastro dal computer o inquadra il codice."}, 403)
        origine = h.get("origin")
        if scope["method"] not in _INNOCUI and origine is not None and origine.lower() != f"http://{ospite}":
            return JSONResponse({"errore": "Questa richiesta arriva da un altro sito."}, 403)
        percorso = scope["path"]
        if percorso == "/mcp" or percorso.startswith("/mcp/"):
            return self._mcp(scope, h, qui)
        return self._pagina(scope, h, qui)

    def _mcp(self, scope: Scope, h: Headers, qui: bool) -> Response | None:
        if not qui or (scope.get("client") or ("",))[0] != "127.0.0.1":
            return JSONResponse({"errore": "Gli strumenti di Claude rispondono solo a questo computer."}, 403)
        tipo, _, data = h.get("authorization", "").partition(" ")
        if tipo.lower() != "bearer" or not hmac.compare_digest(data.strip().encode(), self._chiave_mcp):
            return JSONResponse({"errore": "Chiave sbagliata: copia di nuovo il comando da Incastro."}, 401)
        return None

    def _pagina(self, scope: Scope, h: Headers, qui: bool) -> Response | None:
        richiesta = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        data = next((v for k, v in richiesta if k == "k"), None)
        gia_nota = any(self._giusta(v) for v in (*_biscotti(h), h.get("x-chiave", "")))
        buona = data is not None and self._giusta(data)
        if not gia_nota and not buona:
            if scope["path"].startswith("/api/") or "text/html" not in h.get("accept", "text/html"):
                return JSONResponse({"errore": SENZA_CHIAVE}, 401)
            return HTMLResponse(_porta_chiusa(qui), 401, {"Cache-Control": "no-store"})
        if data is None or scope["method"] not in _INNOCUI or scope["path"].startswith("/api/"):
            return None
        # la chiave passa nel biscotto e sparisce dall'indirizzo, che resta nella cronologia e si vede sullo schermo
        resto = urlencode([(k, v) for k, v in richiesta if k != "k"])
        pulito = "/" + quote(scope["path"].lstrip("/\\")) + (f"?{resto}" if resto else "")
        risposta = Response(status_code=303, headers={"Location": pulito, "Cache-Control": "no-store"})
        if buona:
            risposta.set_cookie(BISCOTTO, self._chiave.decode(), max_age=ANNO, httponly=True, samesite="lax")
        return risposta

    def _giusta(self, chiave: str) -> bool:
        return hmac.compare_digest(chiave.encode(), self._chiave)


def _biscotti(h: Headers) -> list[str]:
    """Tutti i valori del nostro biscotto: due copie di Incastro su porte diverse se lo dividono."""
    voci = (v.strip().partition("=") for riga in h.getlist("cookie") for v in riga.split(";"))
    return [valore.strip('"') for nome, _, valore in voci if nome == BISCOTTO]


def _porta_chiusa(qui: bool) -> str:
    che_fare = ("Chiudi questa pagina e apri Incastro dal suo programma: la pagina giusta si apre da sola." if qui else
                "Apri Incastro sul computer, premi «Telefono» in alto a destra e inquadra il codice con la fotocamera.")
    return f"""<!doctype html>
<html lang="it">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Incastro</title>
<style>
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #dde3e4; color: #18242b;
    font: 18px/1.5 system-ui, sans-serif; }}
  main {{ max-width: 24em; margin: 24px; padding: 28px; background: #f5f7f6; border-radius: 14px; }}
  h1 {{ margin: 0 0 8px; font-size: 24px; }}
  p {{ margin: 0; }}
</style>
<main><h1>{"Da qui non si entra" if qui else "Serve il codice"}</h1><p>{che_fare}</p></main>
</html>
"""
