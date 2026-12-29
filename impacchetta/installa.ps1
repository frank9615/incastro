# Installa Incastro per chi sta usando il computer: non servono i diritti di amministratore.
# Con -Togli lo disinstalla: è quello che chiama Windows da «App installate».
param(
    [switch]$Togli,
    [switch]$Zitto,     # niente domande e niente finestre; togliendo il programma i puzzle restano
    [string]$Prova      # una cartella dove fare per finta: Desktop, menu Start, programma e puzzle stanno lì
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()

if ($Prova) {
    $programmi, $scrivania, $menu, $dati = 'Programmi', 'Desktop', 'Menu', 'Dati' | ForEach-Object { "$Prova\$_" }
    $registro = 'HKCU:\Software\Incastro di prova'
} else {
    $programmi, $dati = "$env:LOCALAPPDATA\Programs", "$env:LOCALAPPDATA\Incastro"
    $scrivania, $menu = [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')
    $registro = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Incastro'
}
$cartella = "$programmi\Incastro"
$exe = "$cartella\Incastro.exe"
$sulDesktop, $nelMenu = "$scrivania\Incastro.lnk", "$menu\Incastro.lnk"

function Chiedi([string]$testo, [string]$bottoni = 'OK', [string]$segno = 'Information', [string]$pronto = 'Button1') {
    $davanti = New-Object Windows.Forms.Form -Property @{ TopMost = $true }     # se no la domanda resta dietro
    try { [string][Windows.Forms.MessageBox]::Show($davanti, $testo, 'Incastro', $bottoni, $segno, $pronto) }
    finally { $davanti.Dispose() }
}

function Ferma([string]$perche) {
    if ($Zitto) { [Console]::Error.WriteLine($perche) } else { [void](Chiedi $perche 'OK' 'Error') }
    exit 1
}

trap { Ferma "Non ci sono riuscito.`n`n$_`n`nRiavvia il computer e riprova." }

function Aspetta-Chiuso {
    while (Get-Process Incastro -ErrorAction SilentlyContinue |
            Where-Object { "$($_.Path)".StartsWith("$cartella\", 'OrdinalIgnoreCase') }) {
        if ($Zitto) { Ferma 'Incastro è aperto. Chiudilo e riprova.' }
        if ((Chiedi 'Incastro è aperto. Chiudilo, poi premi Riprova.' 'RetryCancel' 'Warning') -ne 'Retry') { exit 1 }
    }
}

function Insisti([scriptblock]$cosa) {
    # la finestra appena chiusa, o l'antivirus, può tenere un file ancora per un attimo
    for ($volta = 1; ; $volta++) {
        try { & $cosa; return } catch { if ($volta -ge 20) { throw } else { Start-Sleep -Milliseconds 500 } }
    }
}

function Cancella([string]$che) {
    Insisti { if (Test-Path -LiteralPath $che) { Remove-Item -LiteralPath $che -Recurse -Force } }
}

function Sposta([string]$da, [string]$a) { Insisti { [IO.Directory]::Move($da, $a) } }

if ($Togli) {
    Set-Location -LiteralPath $env:TEMP      # una cartella in cui si sta lavorando non si può cancellare
    $puzzle = @(Get-ChildItem -LiteralPath "$dati\puzzle" -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path -LiteralPath "$($_.FullName)\puzzle.json" })
    $anchePuzzle = $puzzle.Count -eq 0
    if (-not $Zitto) {
        if ($puzzle) {
            $peso = '{0:N0} MB' -f (($puzzle | Get-ChildItem -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
            $quali = if ($puzzle.Count -eq 1) { "il puzzle salvato? Occupa $peso." }
                else { "i $($puzzle.Count) puzzle salvati? Occupano $peso." }
            $scelta = Chiedi ("Tolgo Incastro da questo computer.`n`nVuoi cancellare anche $quali`n`n" +
                "Sì: cancello tutto, foto comprese.`nNo: tolgo solo il programma. Se lo reinstalli ritrovi i puzzle.`n" +
                'Annulla: non tolgo niente.') 'YesNoCancel' 'Question' 'Button2'
            if ($scelta -eq 'Cancel') { exit 2 }
            $anchePuzzle = $scelta -eq 'Yes'
        } elseif ((Chiedi 'Tolgo Incastro da questo computer?' 'OKCancel' 'Question') -ne 'OK') { exit 2 }
    }
    Aspetta-Chiuso
    Cancella $sulDesktop
    Cancella $nelMenu
    '', '.nuovo', '.vecchio' | ForEach-Object { Cancella "$cartella$_" }
    if ($anchePuzzle) { Cancella $dati }
    else { 'finestra', 'arrivi', 'in-corso.json', 'incastro.log', 'incastro.log.1' | ForEach-Object { Cancella "$dati\$_" } }
    Cancella $registro
    if (-not $Zitto) { [void](Chiedi 'Fatto: Incastro non è più su questo computer.') }
    exit 0
}

$sorgente = "$PSScriptRoot\Incastro"
if (-not (Test-Path -LiteralPath "$sorgente\Incastro.exe")) {
    Ferma 'Prima estrai tutto lo zip, poi apri «Installa Incastro» dalla cartella estratta.'
}
Aspetta-Chiuso
Write-Host 'Installo Incastro, ci vuole meno di un minuto...'
$aggiorna = Test-Path -LiteralPath $exe
foreach ($c in $programmi, $scrivania, $menu) { [void](New-Item $c -ItemType Directory -Force) }

# prima la copia intera di fianco, poi lo scambio: se si ferma a metà il programma di prima funziona ancora
Cancella "$cartella.nuovo"
Copy-Item -LiteralPath $sorgente "$cartella.nuovo" -Recurse
Copy-Item -LiteralPath $PSCommandPath "$cartella.nuovo\installa.ps1"
Get-ChildItem -LiteralPath "$cartella.nuovo" -Recurse -File | Unblock-File
Cancella "$cartella.vecchio"
try {
    if (Test-Path -LiteralPath $cartella) { Sposta $cartella "$cartella.vecchio" }
    Sposta "$cartella.nuovo" $cartella
} catch {
    if (Test-Path -LiteralPath "$cartella.vecchio") { Sposta "$cartella.vecchio" $cartella }
    Cancella "$cartella.nuovo"
    throw
}
Cancella "$cartella.vecchio"

$guscio = New-Object -ComObject WScript.Shell
foreach ($file in $sulDesktop, $nelMenu) {
    if ($aggiorna -and $file -eq $sulDesktop -and -not (Test-Path -LiteralPath $file)) { continue }    # l'ha tolto lui
    $c = $guscio.CreateShortcut($file)
    $c.TargetPath, $c.WorkingDirectory, $c.Description = $exe, $cartella, 'Risolve i puzzle dalle foto dei pezzi'
    $c.Save()
}

$comando = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$cartella\installa.ps1`" -Togli"
if ($Prova) { $comando += " -Prova `"$Prova`"" }
$peso = (Get-ChildItem -LiteralPath $cartella -Recurse -File | Measure-Object Length -Sum).Sum
[void](New-Item $registro -Force)
$voci = @{
    DisplayName = 'Incastro'; DisplayVersion = (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion; DisplayIcon = $exe
    Publisher = 'Incastro'; InstallLocation = $cartella; InstallDate = Get-Date -Format yyyyMMdd
    UninstallString = $comando; QuietUninstallString = "$comando -Zitto"
    EstimatedSize = [int]($peso / 1KB); NoModify = 1; NoRepair = 1
}
foreach ($v in $voci.GetEnumerator()) { Set-ItemProperty $registro $v.Key $v.Value }
Write-Host 'Fatto.'
if ($Zitto) { exit 0 }

$webview = 'HKLM:\SOFTWARE\WOW6432Node', 'HKLM:\SOFTWARE', 'HKCU:\Software' | Where-Object {
    (Get-ItemProperty "$_\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" -ErrorAction SilentlyContinue).pv }
if (-not $webview) {
    if ((Chiedi ("Incastro è installato, ma a questo computer manca WebView2, un componente gratuito di Microsoft che serve " +
            "per la finestra.`n`nVuoi scaricarlo adesso? Installalo, poi apri Incastro dal Desktop.") 'YesNo' 'Warning') -eq 'Yes') {
        Start-Process 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
    }
} elseif ((Chiedi "Incastro è installato: lo trovi sul Desktop e nel menu Start.`n`nVuoi aprirlo adesso?" 'YesNo' 'Question') -eq 'Yes') {
    Start-Process $exe -WorkingDirectory $cartella
}
