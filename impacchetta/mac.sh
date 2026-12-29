#!/bin/zsh
# Costruisce da zero Incastro.app per Mac e lo zip che la contiene. MAI PROVATO: scritto da Windows.
#   zsh impacchetta/mac.sh [cartella di uscita]
# Serve solo uv (https://docs.astral.sh/uv). Lavora in un ambiente suo: la cartella .venv non si tocca.
# L'app non ha la firma di Apple: al primo avvio va permessa da Impostazioni, Privacy e sicurezza, «Apri comunque».
set -euo pipefail
qui=${0:A:h}
radice=${qui:h}
uscita=${1:-$radice/dist}
mkdir -p "$uscita"
uscita=${uscita:A}

export UV_PROJECT_ENVIRONMENT="$uscita/ambiente" PYTHONUTF8=1
uv sync --frozen --project "$radice"
python="$uscita/ambiente/bin/python"
versione=$("$python" -c "import importlib.metadata as m; print(m.version('incastro'))")
"$python" -m PyInstaller --noconfirm --clean --log-level WARN --distpath "$uscita" --workpath "$uscita/lavoro" "$qui/incastro.spec"

# il programma si prova da solo, senza finestre: processi figli, foto, PDF, pagine
controllo="$uscita/controllo.json"
bene=0
"$uscita/Incastro.app/Contents/MacOS/Incastro" --controlla "$controllo" || bene=$?
cat "$controllo"
if (( bene )); then
  echo "Il programma impacchettato non è a posto: il perché è qui sopra." >&2
  exit 1
fi

zip="$uscita/Incastro-$versione-mac-$(uname -m).zip"
rm -f "$zip"
ditto -c -k --keepParent "$uscita/Incastro.app" "$zip"
du -sh "$uscita/Incastro.app" "$zip"
