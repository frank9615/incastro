# Costruisce da zero Incastro per Windows: il programma, lo prova, e ne fa l'installatore da dare agli altri.
#   powershell -ExecutionPolicy Bypass -File impacchetta\windows.ps1 [-Uscita cartella]
# Serve solo uv (https://docs.astral.sh/uv). Lavora in un ambiente suo: la cartella .venv non si tocca.
param([string]$Uscita = "$PSScriptRoot\..\dist")
$ErrorActionPreference = 'Stop'
$inizio = Get-Date
$radice = Split-Path $PSScriptRoot
$Uscita = (New-Item $Uscita -ItemType Directory -Force).FullName

function Fai {
    $programma, $argomenti = $args
    & $programma @argomenti
    if ($LASTEXITCODE) { throw "$programma si è fermato con codice $LASTEXITCODE" }
}

$env:UV_PROJECT_ENVIRONMENT = "$Uscita\ambiente"
$env:PYTHONUTF8 = '1'
Fai uv sync --frozen --project $radice
$python = "$Uscita\ambiente\Scripts\python.exe"
$versione = Fai $python -c "import importlib.metadata as m; print(m.version('incastro'))"
$pacchetto = "$Uscita\Incastro-$versione-windows"
if (Test-Path -LiteralPath $pacchetto) { Remove-Item -LiteralPath $pacchetto -Recurse -Force }
Fai $python -m PyInstaller --noconfirm --clean --log-level WARN --distpath $pacchetto --workpath "$Uscita\lavoro" "$PSScriptRoot\incastro.spec"

# il programma si prova da solo, senza finestre: processi figli, foto, PDF, pagine
$controllo = "$Uscita\controllo.txt"
if (Test-Path -LiteralPath $controllo) { Remove-Item -LiteralPath $controllo }
$p = Start-Process "$pacchetto\Incastro\Incastro.exe" -ArgumentList '--controlla', "`"$controllo`"", "`"$radice\test\dati\iphone.heic`"" -PassThru
[void]$p.Handle     # senza, il codice d'uscita non si legge
if (-not $p.WaitForExit(180000)) { $p.Kill(); throw 'Il controllo del programma non finisce.' }
Get-Content -LiteralPath $controllo -Encoding UTF8
if ($p.ExitCode) { throw 'Il programma impacchettato non è a posto: il perché è qui sopra.' }

# Inno Setup, scaricato una volta sola accanto al resto: chi costruisce non deve installare niente
$inno = "$Uscita\strumenti\inno-7.1.1"
if (-not (Test-Path -LiteralPath "$inno\ISCC.exe")) {
    $scaricato = "$((New-Item "$Uscita\strumenti\scaricati" -ItemType Directory -Force).FullName)\innosetup-7.1.1-x64.exe"
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe -OutFile $scaricato -UseBasicParsing
    if ((Get-FileHash -LiteralPath $scaricato).Hash -ne '8A5A6711C3766A6E5FB74F280BA0E3551E719CE94538D901FDBD1F8F9920B3F0') {
        throw 'Inno Setup scaricato non è quello atteso.'
    }
    Start-Process $scaricato -Wait -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', '/PORTABLE=1', "/DIR=`"$inno`""
}
Fai "$inno\ISCC.exe" /Qp "/DVersione=$versione" "/DOrigine=$pacchetto\Incastro" "/DDestinazione=$Uscita" "$PSScriptRoot\incastro.iss"
$file = "$Uscita\Incastro-$versione-Windows.exe"
$peso = (Get-ChildItem "$pacchetto\Incastro" -Recurse -File | Measure-Object Length -Sum).Sum
'{0}: {1:N0} MB, installato {2:N0} MB, fatto in {3:N0} secondi' -f $file, ((Get-Item -LiteralPath $file).Length / 1MB), ($peso / 1MB),
    ((Get-Date) - $inizio).TotalSeconds
"SHA-256 $((Get-FileHash -LiteralPath $file).Hash.ToLower())"
