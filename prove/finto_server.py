"""Un server alla buona per lavorare sulla pagina senza aspettare quello vero.

    python -m prove.finto_server --porta 8520 --cartella <cartella con dentro puzzle/>

Serve la pagina e l'API di docs/contratto.md da puzzle veri. Risolvere, unire le foto e Claude sono
recitati: avanzamenti finti di qualche secondo e risposte preparate. Niente chiavi.
"""
import argparse
import asyncio
import json
import threading
import time
from pathlib import Path

import cv2
import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from incastro import disegni, guida, raccolta, tavolo
from incastro import rete as rete_vera
from incastro.motore import Motore, NonPronto
from incastro.progetto import Archivio, FotoIllegibile, apri_immagine

WEB = Path(__file__).resolve().parents[1] / "incastro" / "web"
code: set[asyncio.Queue] = set()
ciclo: asyncio.AbstractEventLoop | None = None
impostazioni = {"claude_da_solo": True}
claude_vivi: dict[str, dict] = {}
rete = {"acceso": False}


def evento(tipo, dati):
    if ciclo:
        for q in list(code):
            ciclo.call_soon_threadsafe(q.put_nowait, {"tipo": tipo} | dati)


def dopo(secondi, fn, *a):
    t = threading.Timer(secondi, fn, a)
    t.daemon = True
    t.start()


def traduci(p):
    d = p.copia()
    base, f, s, m = f"/api/puzzle/{p.id}", d["figura"], d["soluzione"], d["montaggio"]
    if f:
        f = {k: f.get(k) for k in ("larghezza", "altezza", "angoli", "da", "dichiarati", "titolo", "marca", "righe", "colonne")}
        f["url"] = f"{base}/figura.jpg?v={d['figura']['file']}"
    foto = [{k: x.get(k) for k in ("id", "nome", "larghezza", "altezza", "stato", "pezzi", "tagliati", "lato", "nitidezza", "avviso")}
            | {"mini": f"{base}/foto/{x['id']}.mini.jpg", "url": f"{base}/foto/{x['id']}.jpg"} for x in d["foto"]]
    prossima, seguenti, totale = None, [], 0
    if s and s.get("stato") == "pronta":
        caselle = json.loads(p.file("montato.json").read_text())["caselle"]
        prossima = guida.prossima(d, caselle)
        messi = set(m["messi"])
        ordine = [c for c in guida.passi(d) if c not in messi and caselle[c].get("n")]
        seguenti = [c for c in ordine if c != prossima][:12]
        totale = sum("n" in c for c in caselle)
    return {"id": p.id, "nome": d["nome"], "creato": d["creato"], "aggiornato": d["aggiornato"], "figura": f, "foto": foto,
            "raccolta": d["raccolta"], "soluzione": s,
            "montaggio": {"ordine": m["ordine"], "messi": m["messi"], "saltati": m.get("saltati", []), "prossima": prossima,
                          "seguenti": seguenti, "fatti": len(m["messi"]), "totale": totale},
            "claude": {"stato": "fermo", "compito": None} | claude_vivi.get(p.id, {}) | {"messaggi": d["claude"]["messaggi"]},
            "lavoro": motore.lavori.get(p.id)}


def scheda(p):
    t = traduci(p)
    s, m = t["soluzione"], t["montaggio"]
    fase = ("figura" if not t["figura"] else "foto" if not t["raccolta"] else "soluzione" if not s else
            "finito" if m["prossima"] is None and m["fatti"] else "montaggio")
    return {"id": p.id, "nome": t["nome"], "aggiornato": t["aggiornato"], "figura": t["figura"] and t["figura"]["url"],
            "pezzi": (t["raccolta"] or {}).get("pezzi", 0), "fatti": m["fatti"], "totale": m["totale"], "fase": fase}


def _rete():
    url = "http://192.168.1.50:8377/t?k=esempio"
    return {"acceso": rete["acceso"], "indirizzo": "192.168.1.50", "telefono": url,
            "qr": rete_vera.qr(url), "avviso": None}


async def stato(r):
    return JSONResponse({"versione": "0.1.0", "puzzle": await run_in_threadpool(lambda: [scheda(p) for p in archivio.elenco()]),
                         "claude": {"trovato": True, "versione": "2.1.358", "accesso": True, "abbonamento": "max", "errore": None,
                                    "comando": "claude mcp add --transport http incastro http://127.0.0.1:8377/mcp --header \"Authorization: Bearer esempio\""},
                         "rete": _rete(), "impostazioni": impostazioni, "telefoni": 0, "esempio": True})


async def imposta(r):
    impostazioni.update(await r.json())
    return await stato(r)


async def telefono(r):
    rete["acceso"] = (await r.json()).get("acceso", True)
    dopo(6, evento, "telefoni", {"collegati": 1})
    return JSONResponse(_rete())


async def nuovo(r):
    p = archivio.nuovo(((await r.json()) or {}).get("nome") or "Puzzle nuovo")
    evento("elenco", {})
    return JSONResponse(traduci(p))


async def esempio(r):
    await asyncio.sleep(3)      # quello vero copia le foto
    return JSONResponse(await run_in_threadpool(lambda: traduci(next(p for p in archivio.elenco() if p.dati["foto"]))))


def _p(r):
    return archivio.apri(r.path_params["id"])


async def puzzle(r):
    p = _p(r)
    if r.method == "PATCH":
        with p as d:
            d["nome"] = (await r.json())["nome"][:80]
        evento("elenco", {})
    elif r.method == "DELETE":
        archivio.elimina(p.id)
        evento("elenco", {})
        return JSONResponse({"ok": True})
    return JSONResponse(await run_in_threadpool(traduci, p))


def _claude(p, compito, testo):
    recita = {"scatola": ["Guarda la foto della scatola", "Cerca i quattro angoli della figura", "Legge titolo e numero di pezzi"],
              "controllo": ["Apre l'elenco dei dubbi", "Guarda la zona riga 3, colonna 12", "Confronta i pezzi 231 e 744", "Conferma 6 caselle"],
              "chat": ["Cerca il pezzo sul tavolo", "Guarda la zona riga 5, colonna 8"]}[compito]
    claude_vivi[p.id] = {"stato": "al lavoro", "compito": compito}
    evento("puzzle", {"puzzle": p.id})
    evento("claude", {"puzzle": p.id, "evento": "avvio", "testo": ""})
    for i, x in enumerate(recita):
        dopo(1.2 * (i + 1), evento, "claude", {"puzzle": p.id, "evento": "azione", "testo": x})

    def fine():
        if claude_vivi.get(p.id, {}).get("stato") != "al lavoro":
            return
        risposta = {"scatola": "Ho letto la scatola: 1000 pezzi, Ravensburger. Ho messo gli angoli sulla figura.",
                    "controllo": "Ho guardato 59 dubbi: 57 sono giusti e li ho confermati. I pezzi 231 e 744 erano scambiati, li ho "
                                 "rimessi al loro posto.\n\nResta da provare con le mani il pezzo 905, a riga 14, colonna 20: il cielo lì è tutto uguale.",
                    "chat": "Il pezzo 231 sta sul tavolo in alto a destra e va a riga 3, colonna 12, girato di un quarto in senso orario."}[compito]
        with p as d:
            d["claude"]["messaggi"].append({"id": str(time.time()), "da": "claude", "testo": risposta, "quando": time.time(),
                                            "azioni": recita, "pezzi": [231, 744] if compito != "scatola" else []})
        claude_vivi.pop(p.id, None)
        evento("claude", {"puzzle": p.id, "evento": "fine", "testo": ""})
        evento("puzzle", {"puzzle": p.id})
    dopo(1.2 * len(recita) + 1.5, fine)


async def claude(r):
    p, c = _p(r), await r.json()
    if c.get("testo"):
        with p as d:
            d["claude"]["messaggi"].append({"id": str(time.time()), "da": "tu", "testo": c["testo"], "quando": time.time(), "azioni": [], "pezzi": []})
    _claude(p, c.get("compito") or "chat", c.get("testo", ""))
    return JSONResponse(await run_in_threadpool(traduci, p))


async def claude_ferma(r):
    p = _p(r)
    claude_vivi.pop(p.id, None)
    evento("claude", {"puzzle": p.id, "evento": "fine", "testo": "Fermato"})
    evento("puzzle", {"puzzle": p.id})
    return JSONResponse(await run_in_threadpool(traduci, p))


async def figura(r):
    p = _p(r)
    if r.method == "GET":
        return FileResponse(p.file(p.dati["figura"]["file"]))
    if r.method == "POST":
        dati = await r.body()
        await run_in_threadpool(p.metti_figura, dati)
        _claude(p, "scatola", "")
    else:
        c = await r.json()
        with p as d:
            d["figura"].update({k: v for k, v in c.items() if k in ("angoli", "dichiarati", "righe", "colonne")})
            if "angoli" in c:
                d["figura"]["da"] = "mano"
    evento("puzzle", {"puzzle": p.id})
    return JSONResponse(await run_in_threadpool(traduci, p))


def _recita(p, tipo, passi, durata, fine):
    inizio, n = time.time(), 40

    def passo(i):
        if p.id not in motore.lavori and i:
            return
        if i > n:
            motore.lavori.pop(p.id, None)
            fine()
            evento("lavoro", {"puzzle": p.id, "lavoro": None})
            evento("puzzle", {"puzzle": p.id})
            return
        motore.lavori[p.id] = {"tipo": tipo, "testo": passi[min(i * len(passi) // n, len(passi) - 1)], "quota": i / n, "iniziato": inizio}
        evento("lavoro", {"puzzle": p.id, "lavoro": motore.lavori[p.id]})
        dopo(durata / n, passo, i + 1)
    passo(0)


async def foto(r):
    p = _p(r)
    dati = await r.body()
    voce = await run_in_threadpool(p.aggiungi_foto, dati, r.headers.get("x-nome", "foto"))

    def pronta():
        with p as d:
            for f in d["foto"]:
                if f["id"] == voce["id"]:
                    n = len(d["foto"])
                    f.update({"stato": "pronta", "pezzi": 96 + n, "tagliati": 9, "lato": 131.0, "nitidezza": 0.8,
                              "avviso": "14 pezzi si toccano: allargali un po' e rifai la foto." if n % 4 == 0 else None})
        evento("puzzle", {"puzzle": p.id})
    dopo(3, pronta)
    return JSONResponse({"foto": next(f for f in traduci(p)["foto"] if f["id"] == voce["id"])})


async def foto_una(r):
    p, nome = _p(r), r.path_params["nome"]
    ident = nome.split(".")[0]
    if r.method == "DELETE":
        p.togli_foto(ident)
        evento("puzzle", {"puzzle": p.id})
        return JSONResponse(traduci(p))
    if nome.endswith(".json"):
        from incastro.progetto import leggi_dati
        f = p.cartella / "foto" / f"{ident}.pkl"
        x = next(v for v in p.dati["foto"] if v["id"] == ident)
        trovati = leggi_dati(f).trovati if f.exists() else []
        return JSONResponse({"larghezza": x["larghezza"], "altezza": x["altezza"], "pezzi": [
            {"p": disegni.sagoma(t.contorno, 1.2), "tagliato": bool(t.bordo_foto), "attaccato": bool(t.attaccato)} for t in trovati]})
    return FileResponse(p.cartella / "foto" / nome)


async def risolvi(r):
    p = _p(r)
    if not p.file("montato.json").exists():
        raise NonPronto("Mancano le foto dei pezzi.")
    with p as d:
        prima = dict(d["soluzione"] or {"righe": 28, "colonne": 36, "messi": 1008, "sicuri": 949, "probabili": 0, "dubbi": 59, "vuote": 0,
                                        "avanzati": 0})
        d["soluzione"] = prima | {"stato": "in corso"}

    def fine():
        with p as d:
            d["soluzione"] = prima | {"stato": "pronta", "versione": time.time()}
    _recita(p, "soluzione", ["Cerco la griglia della figura", "Confronto i pezzi con la figura", "Confronto i lati fra loro",
                             "Metto i pezzi al loro posto", "Controllo le zone difficili", "Ricompongo la figura"], 8, fine)
    return JSONResponse(await run_in_threadpool(traduci, p))


async def ferma(r):
    p = _p(r)
    motore.lavori.pop(p.id, None)
    with p as d:
        if (d["soluzione"] or {}).get("stato") == "in corso":
            d["soluzione"]["stato"] = "fermato"
    evento("lavoro", {"puzzle": p.id, "lavoro": None})
    return JSONResponse(await run_in_threadpool(traduci, p))


async def montaggio(r):
    p, c = _p(r), await r.json()

    def fai():
        if c["azione"] == "non_entra":      # niente conti veri: due secondi e si scambiano due caselle dubbie
            guida.azione(p, motore, "tolto", c.get("casella"), c.get("caselle"))
            time.sleep(2.5)
            scena = json.loads(p.file("montato.json").read_text())
            dubbi = [i for i, x in enumerate(scena["caselle"]) if x.get("s") == 1][:1]
            return [c.get("casella"), *dubbi]
        return guida.azione(p, motore, c["azione"], c.get("casella"), c.get("caselle"), c.get("modo"))
    cambiate = await run_in_threadpool(fai)
    evento("puzzle", {"puzzle": p.id})
    return JSONResponse({"puzzle": await run_in_threadpool(traduci, p), "cambiate": cambiate})


# «Che pezzo è?» recitato: qualunque foto arrivi, risponde coi pezzi di questa zona del tavolo girata di un quarto
# a destra. La foto che torna davvero la fa `python -m prove.finto_server --foto uscita.jpg --cartella ...`.
ZONA = (3900, 2500, 1500, 1125)


async def riconosci(r):
    p, dati = _p(r), await r.body()

    def fai():
        im, _ = apri_immagine(dati, 24.5e6)
        time.sleep(2.5)
        t, m = (json.loads(p.file(f"{n}.json").read_text()) for n in ("tavolo", "montato"))
        x, y, w, h = ZONA
        k = im.width / h
        posto = {c["n"]: (i, c["g"]) for i, c in enumerate(m["caselle"]) if c.get("n") and "g" in c}
        dentro = [q for q in t["pezzi"] if all(x < a < x + w for a in q["p"][::2]) and all(y < b < y + h for b in q["p"][1::2])]
        fuori = []
        for i, q in enumerate(dentro):
            # un quarto di giro a destra: (a, b) -> (h - b, a)
            sagoma = [round(v * k) for a, b in zip(q["p"][::2], q["p"][1::2], strict=True) for v in (h - (b - y), a - x)]
            centro = [round((h - (q["c"][1] - y)) * k), round((q["c"][0] - x) * k)]
            casella, g = posto.get(q["n"], (None, None))
            voce = {"p": sagoma, "c": centro, "n": q["n"], "s": 1 if i == 3 else 3, "casella": casella,
                    "g": None if g is None else round((g - 90 + 180) % 360 - 180, 1)}
            if i == 1:
                voce |= {"n": None, "s": 1, "casella": None, "g": None}
            fuori.append(voce)
        return {"larghezza": im.width, "altezza": im.height, "pezzi": fuori}
    return JSONResponse(await run_in_threadpool(fai))


def foto_di_prova(p, uscita):
    t = json.loads(p.file("tavolo.json").read_text())
    im, _ = tavolo.leggi_zona(p.file("tavolo"), (t["larghezza"], t["altezza"]), *ZONA, 4000)
    uscita.write_bytes(cv2.imencode(".jpg", cv2.rotate(im, cv2.ROTATE_90_CLOCKWISE), [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes())


async def file(r):
    return FileResponse(_p(r).file(r.path_params["nome"] + ".json"))


async def tessera(r):
    x = r.path_params
    return FileResponse(_p(r).file(x["strato"]) / str(x["livello"]) / x["nome"])


async def pezzo(r):
    p, n = _p(r), int(r.path_params["n"])
    px = float(r.query_params.get("px", 300))
    return Response(await run_in_threadpool(lambda: disegni.foto_pezzo(motore.caldo(p).raccolta, n - 1, px * 0.6)), media_type="image/png")


async def anteprima(r):
    p = _p(r)
    return FileResponse(p.file(p.dati["figura"]["file"])) if p.dati["figura"] else Response(status_code=404)


async def eventi(r: Request):
    q: asyncio.Queue = asyncio.Queue()
    code.add(q)

    async def righe():
        try:
            yield ": ok\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), 15))}\n\n"
                except TimeoutError:
                    yield ": battito\n\n"
        finally:
            code.discard(q)
    return StreamingResponse(righe(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def _errore(stato):
    async def f(r, e):
        return JSONResponse({"errore": str(e) if stato != 404 else "Questo puzzle non c'è più."}, status_code=stato)
    return f


async def _avvio(app):
    global ciclo
    ciclo = asyncio.get_running_loop()


class Vita:
    def __init__(self, app):
        pass

    async def __aenter__(self):
        await _avvio(None)

    async def __aexit__(self, *a):
        pass


P = "/api/puzzle/{id}"
rotte = [
    Route("/", lambda r: FileResponse(WEB / "index.html")), Route("/t", lambda r: FileResponse(WEB / "telefono.html")),
    Route("/api/stato", stato), Route("/api/impostazioni", imposta, methods=["POST"]), Route("/api/telefono", telefono, methods=["POST"]),
    Route("/api/eventi", eventi), Route("/api/puzzle", nuovo, methods=["POST"]), Route("/api/esempio", esempio, methods=["POST"]),
    Route(P, puzzle, methods=["GET", "PATCH", "DELETE"]), Route(P + "/figura", figura, methods=["POST", "PUT"]), Route(P + "/figura.jpg", figura),
    Route(P + "/foto", foto, methods=["POST"]), Route(P + "/foto/{nome}", foto_una, methods=["GET", "DELETE"]),
    Route(P + "/risolvi", risolvi, methods=["POST"]), Route(P + "/ferma", ferma, methods=["POST"]),
    Route(P + "/montaggio", montaggio, methods=["POST"]), Route(P + "/riconosci", riconosci, methods=["POST"]),
    Route(P + "/claude", claude, methods=["POST"]),
    Route(P + "/claude/ferma", claude_ferma, methods=["POST"]), Route(P + "/anteprima.jpg", anteprima), Route(P + "/pezzo/{n:int}.png", pezzo),
    Route(P + "/{nome:str}.json", file), Route(P + "/{strato}/{livello:int}/{nome}", tessera),
    Mount("/web", StaticFiles(directory=WEB)),
]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--porta", type=int, default=8520)
    ap.add_argument("--cartella", type=Path, required=True)
    ap.add_argument("--foto", type=Path, help="scrive la foto da dare a riconosci, ed esce")
    o = ap.parse_args()
    raccolta.analizza_foto = None       # niente conti veri qui dentro
    archivio = Archivio(o.cartella)
    if o.foto:
        foto_di_prova(next(p for p in archivio.elenco() if p.file("montato.json").exists()), o.foto)
        raise SystemExit
    motore = Motore(archivio, evento)
    app = Starlette(routes=rotte, lifespan=Vita, exception_handlers={
        KeyError: _errore(404), NonPronto: _errore(409), FotoIllegibile: _errore(415), FileNotFoundError: _errore(404)})
    uvicorn.run(app, host="127.0.0.1", port=o.porta, log_level="warning")
