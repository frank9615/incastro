# Incastro impacchettato, uguale per Windows e Mac. Lo lanciano windows.ps1 e mac.sh: a mano non serve.
import re
import sys
import tomllib
from importlib import metadata
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

RADICE = Path(SPECPATH).parent
ICONE = RADICE / "impacchetta" / "icona"
VERSIONE = tomllib.loads((RADICE / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"


def dati():
    """Tutto quello che accanto ai moduli non è codice: pagine, caratteri, esempio e quello che verrà."""
    return [(str(f), str(f.parent.relative_to(RADICE))) for f in (RADICE / "incastro").rglob("*")
            if f.is_file() and f.suffix not in (".py", ".pyc") and not f.name.startswith(".")]


def licenze():
    """I testi delle licenze delle librerie dentro il pacchetto: chi lo dà ad altri li deve allegare."""
    file, viste, da_vedere = [], set(), ["incastro"]
    while da_vedere:
        nome = da_vedere.pop().lower().replace("_", "-")
        try:
            libreria = metadata.distribution(nome)
        except metadata.PackageNotFoundError:
            continue        # serve solo su un altro sistema
        if nome in viste:
            continue
        viste.add(nome)
        da_vedere += [re.match(r"[\w.-]+", r)[0] for r in libreria.requires or [] if "extra ==" not in r]
        for f in libreria.files or []:
            testo = f.suffix in ("", ".txt", ".md", ".rst") and "fonts" not in f.parts
            if testo and re.search("licen[sc]e|copying|notice", f.name, re.IGNORECASE):
                file.append((str(libreria.locate_file(f)), "/".join(["licenze", nome, *f.parts[1:-1]])))
    python = Path(sys.base_prefix)      # su Windows la licenza sta qui, sul Mac accanto alle librerie di Python
    return file + [(str(f), "licenze/python") for dove in ("LICENSE*", "lib/python3*/LICENSE*") for f in python.glob(dove)]


a = Analysis(
    [str(RADICE / "impacchetta" / "avvio.py")],
    pathex=[str(RADICE)],
    datas=dati() + copy_metadata("incastro") + licenze(),
    # strumenti di sviluppo, e pezzi che le librerie nominano ma qui non servono
    excludes=["tkinter", "PIL.ImageTk", "matplotlib", "IPython", "pytest", "_pytest", "pygments", "setuptools",
              "PyInstaller", "httpx", "httpcore", "certifi", "reportlab.graphics", "reportlab.platypus"],
)

# quello che apre i filmati e gira su Android qui è solo peso, e direct_url.json dice in che cartella si è costruito
VIA = re.compile(r"opencv_videoio|pywebview-android|\.dist-info[\\/](direct_url\.json|RECORD|INSTALLER|REQUESTED|uv_)")
a.binaries = [x for x in a.binaries if not VIA.search(x[0])]
a.datas = [x for x in a.datas if not VIA.search(x[0])]
if MAC:
    sys.path.insert(0, str(RADICE / "impacchetta" / "mac"))
    from binari import macos_minimo, senza_filmati
    a.binaries, a.datas = (senza_filmati(voci, Path(workpath)) for voci in (a.binaries, a.datas))

informazioni = None
if WINDOWS:
    # il nome che Windows mostra quando chiede il permesso per la rete e in Gestione attività
    from PyInstaller.utils.win32 import versioninfo as v
    numeri = tuple(int(n) for n in (VERSIONE.split(".") + ["0"] * 4)[:4])
    voci = {"FileDescription": "Incastro", "ProductName": "Incastro", "CompanyName": "Diluxon",
            "InternalName": "Incastro", "OriginalFilename": "Incastro.exe", "FileVersion": VERSIONE,
            "ProductVersion": VERSIONE}
    informazioni = v.VSVersionInfo(ffi=v.FixedFileInfo(filevers=numeri, prodvers=numeri), kids=[
        v.StringFileInfo([v.StringTable("041004B0", [v.StringStruct(*x) for x in voci.items()])]),
        v.VarFileInfo([v.VarStruct("Translation", [0x0410, 1200])])])

icona = str(ICONE / ("incastro.icns" if MAC else "incastro.ico"))
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Incastro", console=False, upx=False, icon=icona,
          version=informazioni)
tutto = COLLECT(exe, a.binaries, a.datas, upx=False, name="Incastro")

if MAC:
    app = BUNDLE(tutto, name="Incastro.app", icon=icona, version=VERSIONE,
                 bundle_identifier="it.diluxon.incastro", info_plist={
                     "CFBundleDisplayName": "Incastro",
                     "CFBundleDevelopmentRegion": "it",
                     "CFBundleVersion": VERSIONE,
                     "LSApplicationCategoryType": "public.app-category.entertainment",
                     "LSMinimumSystemVersion": macos_minimo([x[1] for x in a.binaries if x[2] != "SYMLINK"]),
                     "NSHighResolutionCapable": True,
                     "NSLocalNetworkUsageDescription":
                         "Serve a collegare il telefono con cui fotografi e monti il puzzle.",
                 })
