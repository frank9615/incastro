# Costruisce da zero Incastro per Windows: il programma, l'installatore e lo zip che li contiene.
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
$controllo = "$Uscita\controllo.json"
if (Test-Path -LiteralPath $controllo) { Remove-Item -LiteralPath $controllo }
$p = Start-Process "$pacchetto\Incastro\Incastro.exe" -ArgumentList '--controlla', "`"$controllo`"" -PassThru
[void]$p.Handle     # senza, il codice d'uscita non si legge
if (-not $p.WaitForExit(180000)) { $p.Kill(); throw 'Il controllo del programma non finisce.' }
Get-Content -LiteralPath $controllo -Encoding UTF8
if ($p.ExitCode) { throw 'Il programma impacchettato non è a posto: il perché è qui sopra.' }

Copy-Item "$PSScriptRoot\installa.ps1" $pacchetto
$avvio = '@echo off', 'if not exist "%~dp0installa.ps1" (',
    '  echo Prima estrai tutto lo zip: tasto destro, Estrai tutto. Poi apri questo file dalla cartella estratta.',
    '  pause', '  exit /b 1', ')', 'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installa.ps1"'
[IO.File]::WriteAllLines("$pacchetto\Installa Incastro.cmd", [string[]]$avvio, [Text.Encoding]::ASCII)

$zip = "$pacchetto.zip"
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($pacchetto, $zip, 'Optimal', $true)
$peso = (Get-ChildItem "$pacchetto\Incastro" -Recurse -File | Measure-Object Length -Sum).Sum
'{0}: {1:N0} MB, zip {2:N0} MB, fatto in {3:N0} secondi' -f $zip, ($peso / 1MB), ((Get-Item -LiteralPath $zip).Length / 1MB),
    ((Get-Date) - $inizio).TotalSeconds
