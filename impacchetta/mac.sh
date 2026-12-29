#!/bin/zsh
# Costruisce da zero Incastro.app per Mac con chip Apple. Poi mac/firma.sh la firma e ne fa il file da dare in giro.
#   zsh impacchetta/mac.sh [cartella di uscita]
# Serve solo uv (https://docs.astral.sh/uv). Lavora in un ambiente suo: la cartella .venv non si tocca.
set -euo pipefail
qui=${0:A:h}
radice=${qui:h}
uscita=${1:-$radice/dist}
mkdir -p "$uscita"
uscita=${uscita:A}

export UV_PROJECT_ENVIRONMENT="$uscita/ambiente" PYTHONUTF8=1
uv sync --frozen --project "$radice"
"$uscita/ambiente/bin/python" -m PyInstaller --noconfirm --clean --log-level WARN --distpath "$uscita" --workpath "$uscita/lavoro" "$qui/incastro.spec"
rm -rf "$uscita/Incastro"        # la stessa cosa, ma non ancora in forma di app

# il programma si prova da solo, senza finestre: processi figli, foto, PDF, pagine
controllo="$uscita/controllo.txt"
bene=0
"$uscita/Incastro.app/Contents/MacOS/Incastro" --controlla "$controllo" "$radice/test/dati/iphone-girata.heic" || bene=$?
cat "$controllo"
if (( bene )); then
  echo "Il programma impacchettato non è a posto: il perché è qui sopra." >&2
  exit 1
fi
du -sh "$uscita/Incastro.app"
echo "Serve macOS $(plutil -extract LSMinimumSystemVersion raw "$uscita/Incastro.app/Contents/Info.plist") o successivo."
