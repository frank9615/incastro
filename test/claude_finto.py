"""Un Claude Code per finta: stesse opzioni, stesse righe JSON in uscita, ma fa solo quello che dice il copione.

Si lancia con davanti la sua cartella, dove trova `copione.json` e scrive un diario per ogni sessione:

    python claude_finto.py cartella -p --output-format stream-json ...

Le chiamate agli strumenti sono vere: passano da HTTP come quelle di Claude. Chi lo prepara è `attrezzi.ClaudeFinto`.
"""

import http.client
import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

CASA, ARGOMENTI = Path(sys.argv[1]), sys.argv[2:]
COPIONE = json.loads((CASA / "copione.json").read_text(encoding="utf-8"))


def opzione(nome: str) -> str | None:
    return ARGOMENTI[ARGOMENTI.index(nome) + 1] if nome in ARGOMENTI else None


def di(**evento) -> None:
    sys.stdout.write(json.dumps(evento, ensure_ascii=False) + "\n")
    sys.stdout.flush()


class Mcp:
    """Il filo con l'app, preso dal file di impostazioni come fa Claude Code."""

    def __init__(self, file: str):
        s = json.loads(Path(file).read_text(encoding="utf-8"))["mcpServers"]["incastro"]
        self.dove, self.intestazioni, self.numero = urllib.parse.urlsplit(s["url"]), s["headers"], 0

    def chiedi(self, metodo: str, parametri: dict) -> dict:
        self.numero += 1
        filo = http.client.HTTPConnection(self.dove.hostname, self.dove.port, timeout=60)
        filo.request("POST", self.dove.path, json.dumps({"jsonrpc": "2.0", "id": self.numero, "method": metodo, "params": parametri}),
                     {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **self.intestazioni})
        r = filo.getresponse()
        corpo = r.read()
        filo.close()
        if r.status != 200:
            raise OSError(f"{r.status}: {corpo[:200]!r}")
        return json.loads(corpo)["result"]


def main() -> int:
    if "--version" in ARGOMENTI:
        print(f"{COPIONE['versione']} (Claude Code)")
        return 0
    if ARGOMENTI[:2] == ["auth", "status"]:
        print(json.dumps(COPIONE["accesso"]) if isinstance(COPIONE["accesso"], dict) else COPIONE["accesso"])
        return 0

    numero = len(list(CASA.glob("diario-*.json")))
    passi = COPIONE["sessioni"][min(numero, len(COPIONE["sessioni"]) - 1)]
    diario = {"argomenti": ARGOMENTI, "richiesta": sys.stdin.read(), "pid": os.getpid(), "cartella": os.getcwd(),
              "istruzioni": Path(opzione("--system-prompt-file")).read_text(encoding="utf-8"), "risposte": [],
              "ambiente": sorted(k for k in os.environ if k.startswith(("ANTHROPIC", "CLAUDE")))}

    def scrivi() -> None:
        provvisorio = CASA / f"diario-{numero}.tmp"
        provvisorio.write_text(json.dumps(diario, ensure_ascii=False), encoding="utf-8")
        provvisorio.replace(CASA / f"diario-{numero}.json")

    server, stato = None, "failed"
    if opzione("--mcp-config"):
        server = Mcp(opzione("--mcp-config"))
        try:
            server.chiedi("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
            diario["strumenti"] = [s["name"] for s in server.chiedi("tools/list", {})["tools"]]
            stato = "connected"
        except OSError as e:
            diario["strumenti"] = str(e)
    scrivi()
    di(type="system", subtype="init", model=opzione("--model"), tools=[],
       mcp_servers=[{"name": "incastro", "status": stato}] if server else [])
    inizio = time.time()
    for turni, p in enumerate(passi, 1):
        if "pensa" in p:
            di(type="assistant", message={"content": [{"type": "thinking", "thinking": p["pensa"]}]})
        elif "dice" in p:
            di(type="assistant", message={"content": [{"type": "text", "text": p["dice"]}]})
        elif "usa" in p:
            di(type="assistant", message={"content": [
                {"type": "tool_use", "id": f"t{turni}", "name": f"mcp__incastro__{p['usa']}", "input": p.get("con", {})}]})
            r = server.chiedi("tools/call", {"name": p["usa"], "arguments": p.get("con", {})})
            diario["risposte"].append(r)
            scrivi()
            di(type="user", message={"content": [{"type": "tool_result", "tool_use_id": f"t{turni}", **r}]})
        elif "scrive" in p:
            print(p["scrive"], flush=True)
        elif "aspetta" in p:        # finché chi prova non dice di andare avanti
            while not (CASA / p["aspetta"]).exists():
                time.sleep(0.01)
        elif "limite" in p:
            di(type="rate_limit_event", rate_limit_info={"status": "rejected", "resetsAt": p["limite"]})
        elif "esce" in p:
            sys.stderr.write(p.get("errore", ""))
            return p["esce"]
        else:
            testo, male = p.get("finisce"), "sbaglia" in p
            di(type="result", subtype=p.get("come", "error_during_execution" if male else "success"), is_error=male,
               result=p["sbaglia"] if male else testo, num_turns=turni, duration_ms=int(1000 * (time.time() - inizio)),
               usage={"input_tokens": 12, "cache_read_input_tokens": 3400, "cache_creation_input_tokens": 560, "output_tokens": 78})
            return int(male)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    sys.exit(main())
