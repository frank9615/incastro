; L'installatore per Windows. Lo compila windows.ps1, che gli dà versione, cartella del programma e destinazione.
; Installa solo per chi lo apre: niente amministratore. In silenzio: /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
#ifndef Versione
  #error Si compila con impacchetta\windows.ps1
#endif

[Setup]
; Non cambia mai: è quello che lega un aggiornamento alla copia già installata.
AppId={{7782762F-EF42-48A3-AE4E-8F95FDD7FD3F}
AppName=Incastro
AppVersion={#Versione}
AppVerName=Incastro {#Versione}
AppPublisher=Diluxon
AppPublisherURL=https://apps.diluxon.it/incastro/
AppSupportURL=https://github.com/frank9615/incastro/issues
VersionInfoVersion={#Versione}
OutputDir={#Destinazione}
OutputBaseFilename=Incastro-{#Versione}-Windows
; I puzzle stanno in {localappdata}\Incastro: il programma va in un'altra cartella.
DefaultDirName={localappdata}\Programs\Incastro
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyMemo=yes
ShowLanguageDialog=no
PrivilegesRequired=lowest
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupArchitecture=x64
; Lo tiene l'app finché è aperta: chi installa o toglie viene avvisato di chiuderla.
AppMutex=it.diluxon.incastro
CloseApplications=no
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=2
SetupIconFile=icona\incastro.ico
UninstallDisplayIcon={app}\Incastro.exe
UninstallDisplayName=Incastro
WizardStyle=modern dynamic windows11
WizardImageFile=icona\installatore.png
WizardImageFileDynamicDark=icona\installatore.png
WizardSmallImageFile=icona\incastro.png
WizardSmallImageFileDynamicDark=icona\incastro.png

[Languages]
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[Messages]
SetupWindowTitle=Installa %1
WizardReady=Installa Incastro
ReadyLabel1=Fotografi i pezzi di un puzzle e ti dice dove vanno.
ReadyLabel2b=Va nella tua cartella personale, quindi non serve l'amministratore. Lo troverai nel menu Start.
FinishedHeadingLabel=Incastro è pronto
FinishedLabelNoIcons=Se vuoi solo vedere come funziona, dentro c'è un puzzle di esempio da 1000 pezzi già fotografato.
FinishedLabel=Se vuoi solo vedere come funziona, dentro c'è un puzzle di esempio da 1000 pezzi già fotografato.
ClickFinish=
ConfirmUninstall=Vuoi togliere %1 da questo computer?
UninstalledAll=%1 non è più su questo computer.

[InstallDelete]
; una versione nuova non deve trovare i file di quella vecchia
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Origine}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Incastro"; Filename: "{app}\Incastro.exe"; Comment: "Risolve i puzzle dalle foto dei pezzi"
Name: "{autodesktop}\Incastro"; Filename: "{app}\Incastro.exe"; Comment: "Risolve i puzzle dalle foto dei pezzi"; Check: SulDesktop

[Run]
Filename: "{app}\Incastro.exe"; Description: "Apri Incastro"; Flags: nowait postinstall skipifsilent

[Code]
var
  Desktop: TNewCheckBox;
  AnchePuzzle: Boolean;

{ L'unica scelta sta nella prima e unica pagina. Un aggiornamento in silenzio non la cambia: l'icona che c'è resta. }
procedure InitializeWizard;
begin
  Desktop := TNewCheckBox.Create(WizardForm);
  Desktop.Parent := WizardForm.ReadyPage;
  Desktop.Caption := 'Metti l''icona anche sul desktop';
  Desktop.Checked := not WizardSilent;
  Desktop.Top := WizardForm.ReadyMemo.Top + ScaleY(24);
  Desktop.Width := WizardForm.ReadyPage.Width;
  Desktop.Height := ScaleY(24);
end;

function SulDesktop: Boolean;
begin
  Result := Desktop.Checked;
end;

{ La finestra è una pagina web: la mostra WebView2, che in Windows 11 c'è sempre e in Windows 10 quasi. }
function WebView2: Boolean;
var
  Versione: String;
begin
  Versione := '\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := RegValueExists(HKLM32, 'SOFTWARE' + Versione, 'pv') or RegValueExists(HKCU, 'Software' + Versione, 'pv');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Esito: Integer;
begin
  if (CurStep = ssPostInstall) and not WebView2 then
    if SuppressibleMsgBox('A questo computer manca WebView2, un componente gratuito di Microsoft che serve per la finestra di Incastro.' + #13#10#13#10 + 'Vuoi scaricarlo adesso?', mbConfirmation, MB_YESNO, IDNO) = IDYES then
      ShellExec('open', 'https://go.microsoft.com/fwlink/p/?LinkId=2124703', '', '', SW_SHOWNORMAL, ewNoWait, Esito);
end;

function Puzzle: Integer;
var
  Trovato: TFindRec;
  Cartella: String;
begin
  Result := 0;
  Cartella := ExpandConstant('{localappdata}\Incastro\puzzle\');
  if FindFirst(Cartella + '*', Trovato) then
  try
    repeat
      if FileExists(Cartella + Trovato.Name + '\puzzle.json') then
        Result := Result + 1;
    until not FindNext(Trovato);
  finally
    FindClose(Trovato);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dati, Quanti: String;
begin
  Dati := ExpandConstant('{localappdata}\Incastro');
  if (CurUninstallStep = usUninstall) and (Puzzle > 0) then begin
    Quanti := 'i ' + IntToStr(Puzzle) + ' puzzle salvati';
    if Puzzle = 1 then
      Quanti := 'il puzzle salvato';
    AnchePuzzle := SuppressibleMsgBox('Vuoi cancellare anche ' + Quanti + ', con le foto?' + #13#10#13#10 + 'Scegli No se pensi di installare di nuovo Incastro: li ritrovi dove sono.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
  end;
  if CurUninstallStep = usPostUninstall then begin
    if AnchePuzzle or (Puzzle = 0) then
      DelTree(Dati, True, True, True)
    else begin
      DelTree(Dati + '\finestra', True, True, True);
      DelTree(Dati + '\arrivi', True, True, True);
      DeleteFile(Dati + '\incastro.log');
      DeleteFile(Dati + '\incastro.log.1');
    end;
  end;
end;
