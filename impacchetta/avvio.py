"""Da qui parte il programma impacchettato.

I processi che fanno i conti sono lo stesso programma lanciato di nuovo: `freeze_support` li riconosce e li
mette al lavoro prima che si carichi il resto, se no ognuno aprirebbe un'altra finestra.
"""

import multiprocessing
import os
import sys

if sys.stderr is None:
    # senza console non c'è dove scrivere: uvicorn si ferma, e un figlio che cade apre una finestra d'errore
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")   # noqa: SIM115


def _figlio(n: int) -> tuple[int, int]:
    import time

    import incastro.soluzione  # noqa: F401  le librerie pesanti si devono aprire anche qui
    time.sleep(0.3)             # così tocca a più di un processo
    return n * n, os.getpid()


def controlla(esito: str, heic: str | None = None) -> bool:
    """`Incastro.exe --controlla esito.txt [foto.heic]`: prova il pacchetto senza finestre, per chi lo costruisce."""
    import re
    import tempfile
    import traceback
    from importlib import import_module, metadata
    from pathlib import Path

    righe, tutto = [], True

    def prova(nome, f):
        nonlocal tutto
        try:
            righe.append(f"bene  {nome}: {f()}")
        except Exception:       # noqa: BLE001  serve l'elenco intero di quello che manca, non il primo
            tutto = False
            righe.append(f"NO    {nome}: {traceback.format_exc()}")

    def processi():
        from incastro import lavoro
        risposte = lavoro.mappa(_figlio, range(12))
        lavoro.chiudi()
        figli = {chi for _, chi in risposte} - {os.getpid()}
        assert figli and [r for r, _ in risposte] == [n * n for n in range(12)], risposte
        return f"{len(figli)} al lavoro"

    def foto():
        import cv2
        import numpy as np

        from incastro.progetto import apri_immagine
        jpeg = cv2.imencode(".jpg", np.full((64, 96, 3), 200, np.uint8))[1].tobytes()
        assert apri_immagine(jpeg, 1e6)[0].size == (96, 64)
        if not heic:
            return "JPEG"
        im, scatto = apri_immagine(Path(heic), 1e6)
        return f"JPEG, e HEIC di {im.width}x{im.height} con focale {scatto['focale35']}"

    def carta():
        from incastro.stampa import Foglio
        with tempfile.TemporaryDirectory() as c:
            foglio = Foglio(Path(c) / "prova.pdf", "Così è")
            foglio.testo(20, 20, "Perché no", 12)
            foglio.c.save()
            return f"PDF di {(Path(c) / 'prova.pdf').stat().st_size} byte"

    dati = Path(import_module("incastro").__file__).resolve().parent

    def pagine():
        # basta un file nominato e non preso, e la finestra resta vuota
        nominati, quanti = set(), 0
        for f in (dati / "web").rglob("*.*"):
            quanti += 1
            if f.suffix in (".html", ".js", ".css"):
                testo = f.read_text(encoding="utf-8")
                nominati |= {dati / n for n in re.findall(r"""["']/(web/[^"'$]+)["']""", testo)}
                nominati |= {(f.parent / n).resolve() for n in re.findall(
                    r"""(?:from |import\(|url\()["'](\.[^"'$]+|[\w/-]+\.\w+)["']""", testo)}
        manca = sorted(str(n.relative_to(dati)) for n in nominati if not n.exists())
        assert nominati and not manca, f"mancano {manca}"
        return f"{quanti} file, {len(nominati)} nominati da altri e tutti presenti"

    def esempio():
        if not (dati / "esempio").is_dir():
            return "non c'è"
        foto = len(list((dati / "esempio").glob("foto_*.jpg")))
        assert foto and all((dati / "esempio" / n).exists() for n in ("figura.jpg", "esempio.json")), "è a metà"
        return f"figura e {foto} foto"

    def pezzi():
        # chi cerca i pezzi legge un file di dati suo: deve partire davvero, anche se l'esempio non c'è
        import cv2
        import numpy as np

        from incastro.pezzi import trova
        foto, almeno = dati / "esempio" / "foto_01.jpg", 20
        if foto.exists():
            tavolo = cv2.imdecode(np.fromfile(foto, np.uint8), cv2.IMREAD_COLOR)
        else:
            tavolo, almeno = np.full((600, 800, 3), 90, np.uint8), 1
            for x, y in np.ndindex(5, 4):
                cv2.rectangle(tavolo, (100 + 150 * x, 60 + 140 * y, 60, 60), (60, 160, 220), -1)
        quanti = len(trova(tavolo)[0])
        assert quanti >= almeno, f"{quanti} trovati"
        return f"{quanti} trovati in {foto.name if foto.exists() else 'un disegno'}"

    def rete():
        # i certificati: senza, il pacchetto non saprebbe mai che è uscita una versione nuova
        import urllib.error

        from incastro import uscite
        try:
            return f"il sito dice {uscite._uscita()}"
        except urllib.error.HTTPError as e:
            return f"il sito risponde {e.code}"

    prova("versione", lambda: metadata.version("incastro"))
    prova("processi", processi)
    prova("foto", foto)
    prova("carta", carta)
    prova("pagine", pagine)
    prova("esempio", esempio)
    prova("pezzi", pezzi)
    prova("finestra", lambda: import_module(
        "webview.platforms.winforms" if sys.platform == "win32" else "webview.platforms.cocoa").__name__)
    prova("server", lambda: import_module("incastro.server").__name__)
    prova("rete", rete)
    Path(esito).write_text("\n".join(righe) + "\n", encoding="utf-8")
    return tutto


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) > 2 and sys.argv[1] == "--controlla":
        sys.exit(0 if controlla(*sys.argv[2:4]) else 1)
    from incastro.__main__ import main
    main()
