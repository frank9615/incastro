#!/bin/zsh
# Firma Incastro.app, che mac.sh ha già costruito, e ne fa Incastro-<versione>.dmg. Dura meno di un minuto.
#   zsh impacchetta/mac/firma.sh [cartella di uscita di mac.sh]
# SIGN_WITH è il nome del certificato «Developer ID Application»: lo dà with-certificate.sh, della repo dello store.
# Senza, è una prova: la firma vale solo per provare, e il file si chiama Incastro-<versione>-prova.dmg.
# L'immagine disco resta senza firma apposta: finché Apple non ha controllato l'app, macOS bloccherebbe anche quella.
set -euo pipefail
no() { print -ru2 -- "$@"; exit 1 }
qui=${0:A:h}
uscita=${1:-${qui:h:h}/dist}
uscita=${uscita:A}
[[ -d "$uscita/Incastro.app" ]] || no "Non c'è $uscita/Incastro.app: prima «zsh impacchetta/mac.sh»."
versione=$(plutil -extract CFBundleShortVersionString raw "$uscita/Incastro.app/Contents/Info.plist")

chi=${SIGN_WITH:--}
case "$chi" in
  "Developer ID Application"*) ora=--timestamp permessi=() dmg="$uscita/Incastro-$versione.dmg" ;;
  # senza un certificato macOS non sa che le librerie dentro sono nostre: solo la prova gli dice di non guardarci
  -) ora=--timestamp=none permessi=(--entitlements "$qui/prova.entitlements") dmg="$uscita/Incastro-$versione-prova.dmg" ;;
  *) no "Con questo certificato macOS non lascia aprire l'app a chi la scarica: $chi" ;;
esac

lavoro=$(mktemp -d)
aperto="$lavoro/aperto"
trap '{ hdiutil detach -quiet "$aperto" || true } 2> /dev/null; rm -rf "$lavoro"' EXIT
mkdir "$aperto" "$lavoro/disco"
app="$lavoro/disco/Incastro.app"
ditto "$uscita/Incastro.app" "$app"

# prima quello che c'è dentro, poi l'app che lo contiene
programmi() { find "$app" -type f -exec file --mime-type {} + | sed -nE 's/: +application\/x-mach-binary$//p' }
dentro=(${(f)"$(programmi | grep -v /MacOS/)"})
firma=(codesign --force --options runtime $ora --sign "$chi")
for giro in 1 2 3; do       # l'orologio di Apple, che mette l'ora su ogni firma, a volte non risponde
  print -rN -- $dentro | xargs -0 -n 10 -P 4 $firma 2> "$lavoro/firma" && break
  (( giro < 3 )) || no "$(< "$lavoro/firma")"
  sleep 5
done
$firma $permessi "$app" 2> "$lavoro/firma" || no "$(< "$lavoro/firma")"

# ogni programma deve avere la stessa firma, con le protezioni che chiede Apple
for f in $dentro "$app"; do
  come=$(codesign -dvv "$f" 2>&1)
  [[ "$come" == *"flags="*runtime* ]] || no "$f non ha le protezioni di macOS."
  [[ "$chi" == - || ("$come" == *"Authority=$chi"* && "$come" == *$'\nTimestamp='*) ]] || no "$f non ha la firma giusta: $come"
done
# firmato deve ancora funzionare, e provarlo non deve averlo cambiato
"$app/Contents/MacOS/Incastro" --controlla "$lavoro/controllo" "${qui:h:h}/test/dati/iphone-girata.heic" || no "$(< "$lavoro/controllo")"
codesign --verify --deep --strict "$app"

ln -s /Applications "$lavoro/disco/Applications"
hdiutil create -quiet -ov -volname Incastro -srcfolder "$lavoro/disco" -format UDZO "$dmg"
# se il Mac ha molto da fare hdiutil dice di aver finito e la lascia aperta: poi non la aprirebbe più nessuno
rimasta() { hdiutil info | awk -v file="$dmg" '/^image-path/ { sua = index($0, file) } sua && /^\/dev\/disk/ { print $1; sua = 0 }' }
rimasta | xargs -n 1 hdiutil detach -quiet -force || [[ -z "$(rimasta)" ]]
# quello che c'è nel file è quello che si è provato, fino all'ultimo byte
hdiutil attach -quiet -nobrowse -noautoopen -readonly -mountpoint "$aperto" "$dmg"
diff -r --no-dereference "$app" "$aperto/Incastro.app"
[[ "$(ls "$aperto")" == $'Applications\nIncastro.app' ]]
hdiutil detach -quiet "$aperto"
print -r -- "$dmg, $(du -h "$dmg" | cut -f1 | tr -d ' '), ${#dentro} programmi dentro l'app"
print -r -- "SHA-256 $(shasum -a 256 "$dmg" | cut -d' ' -f1)"
