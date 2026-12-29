"""Da qui parte il programma impacchettato.

I processi che fanno i conti sono lo stesso programma lanciato di nuovo: `freeze_support` li riconosce e li
mette al lavoro prima che si carichi il resto, se no ognuno aprirebbe un'altra finestra.
"""

import multiprocessing
import os
import sys

if sys.stderr is None:
    # senza console non c'è dove scrivere: uvicorn si ferma, e un processo figlio aprirebbe una finestra d'errore
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")   # noqa: SIM115


def _figlio(n: int) -> tuple[int, int]:
    import time

    import incastro.soluzione  # noqa: F401  le librerie pesanti si devono aprire anche qui
    time.sleep(0.3)             # così tocca a più di un processo
    return n * n, os.getpid()


def controlla(esito: str) -> bool:
    """`Incastro.exe --controlla esito.json`: prova il pacchetto senza aprire finestre, per chi lo costruisce."""
    import io
    import json
    import tempfile
    import traceback
    from importlib import import_module, metadata
    from pathlib import Path

    voci = {}

    def prova(nome, f):
        try:
            voci[nome] = {"bene": True, "che": f()}
        except Exception:       # noqa: BLE001  si vuole l'elenco intero di quello che manca, non solo il primo
            voci[nome] = {"bene": False, "che": traceback.format_exc()[-900:]}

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
        import pillow_heif
        from PIL import Image

        from incastro.progetto import apri_immagine
        img, heic = np.full((64, 96, 3), 200, np.uint8), io.BytesIO()
        pillow_heif.from_pillow(Image.fromarray(img)).save(heic)
        jpeg = cv2.imencode(".jpg", img)[1].tobytes()
        assert apri_immagine(jpeg, 1e6)[0].size == apri_immagine(heic.getvalue(), 1e6)[0].size == (96, 64)
        return "JPEG e HEIC"

    def carta():
        from incastro.stampa import Foglio
        with tempfile.TemporaryDirectory() as c:
            foglio = Foglio(Path(c) / "prova.pdf", "Così è")
            foglio.testo(20, 20, "Perché no", 12)
            foglio.c.save()
            return f"{(Path(c) / 'prova.pdf').stat().st_size} byte"

    def pagine():
        web = Path(import_module("incastro").__file__).parent / "web"
        manca = [n for n in ("index.html", "stile.css", "nucleo.js", "icona.svg", "icona.png",
                             "caratteri/rubik.woff2") if not (web / n).exists()]
        assert not manca, f"mancano {manca}"
        return f"{sum(f.is_file() for f in web.rglob('*'))} file"

    def esempio():
        cartella = Path(import_module("incastro").__file__).parent / "esempio"
        if not cartella.is_dir():
            return "non c'è"
        foto = len(list(cartella.glob("foto_*.jpg")))
        assert foto and (cartella / "figura.jpg").exists() and (cartella / "esempio.json").exists(), "è a metà"
        return f"figura e {foto} foto"

    prova("versione", lambda: metadata.version("incastro"))
    prova("processi", processi)
    prova("foto", foto)
    prova("carta", carta)
    prova("pagine", pagine)
    prova("esempio", esempio)
    prova("finestra", lambda: import_module(
        "webview.platforms.winforms" if sys.platform == "win32" else "webview.platforms.cocoa").__name__)
    prova("server", lambda: import_module("incastro.server").__name__)
    Path(esito).write_text(json.dumps(voci, ensure_ascii=False, indent=1), encoding="utf-8")
    return all(v["bene"] for v in voci.values())


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "--controlla":
        sys.exit(0 if controlla(sys.argv[2]) else 1)
    from incastro.__main__ import main
    main()
