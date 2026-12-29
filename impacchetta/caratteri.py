"""I caratteri della guida da stampare, ricavati da quello delle pagine (Rubik, licenza OFL).

    uv run --with fonttools --with brotli python impacchetta/caratteri.py

Un PDF non sa usare i caratteri variabili in woff2: qui se ne fanno tre pesi fissi in TTF, con le cifre
tutte larghe uguali perché i numeri stiano in colonna. Si rilancia solo se cambia il carattere delle pagine.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

INCASTRO = Path(__file__).resolve().parent.parent / "incastro"
PESI = {"normale": 400, "medio": 500, "forte": 700}


def main() -> None:
    uscita = INCASTRO / "caratteri"
    uscita.mkdir(exist_ok=True)
    shutil.copyfile(INCASTRO / "web" / "caratteri" / "OFL.txt", uscita / "OFL.txt")
    for nome, peso in PESI.items():
        f = instantiateVariableFont(TTFont(INCASTRO / "web" / "caratteri" / "rubik.woff2"), {"wght": peso})
        f.flavor = None
        gsub = f["GSUB"].table
        larghe = next(x.Feature.LookupListIndex[0] for x in gsub.FeatureList.FeatureRecord if x.FeatureTag == "tnum")
        cambi = {k: v for s in gsub.LookupList.Lookup[larghe].SubTable for k, v in getattr(s, "ExtSubTable", s).mapping.items()}
        for tabella in f["cmap"].tables:
            tabella.cmap = {k: cambi.get(v, v) if 48 <= k < 58 else v for k, v in tabella.cmap.items()}
        for inutile in ("GSUB", "GPOS", "GDEF", "STAT", "prep", "gasp"):
            if inutile in f:
                del f[inutile]
        for n in f["name"].names:
            if n.nameID in (4, 6):
                n.string = f"Rubik {nome.title()}" if n.nameID == 4 else f"Rubik-{nome.title()}"
        f.save(uscita / f"rubik-{nome}.ttf")


if __name__ == "__main__":
    main()
