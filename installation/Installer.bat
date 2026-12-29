<# :
@echo off
rem Fichier double : cmd lit ces lignes, puis PowerShell relit tout le fichier.
rem Le bloc entre parentheses est lu d'un coup : une mise a jour peut remplacer ce fichier.
setlocal
title Installation de Clippah
chcp 65001 >nul
set "CLIPPAH_FICHIER=%~f0"
set "CLIPPAH_OPTIONS=%*"
(
  "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "$bloc = [ScriptBlock]::Create([IO.File]::ReadAllText($env:CLIPPAH_FICHIER, [Text.Encoding]::UTF8)); Invoke-Expression ('& $bloc ' + $env:CLIPPAH_OPTIONS); exit 1"
  if not errorlevel 1 (
    if not defined CLIPPAH_OPTIONS "%SystemRoot%\System32\timeout.exe" /t 15
    exit /b 0
  )
  if not defined CLIPPAH_OPTIONS pause
  exit /b 1
)
#>
<#
Installe Clippah et ce qu'il lui faut, sans poser de question : FFmpeg, WebView2 et un
modèle de sous-titres. Double-clique dessus. Tu peux le relancer quand tu veux : il ne
refait que ce qui manque, et met Clippah à jour.

À côté de Clippah.exe, il complète ce dossier. Seul, il télécharge la dernière version
de Clippah et l'installe dans %USERPROFILE%\Clippah.

Options, depuis PowerShell ou cmd :
  -Choisir                          demande quel modèle de sous-titres prendre
  -Modele Qualite|Equilibre|Leger   impose le modèle
  -AvecOllama                       installe aussi Ollama (3 à 4 Go)
  -SansRaccourci                    ne crée pas de raccourci sur le bureau
  -SansLancer                       n'ouvre pas Clippah à la fin
  -Dossier CHEMIN                   autre dossier d'installation

Pour les essais :
  -Simuler                          montre ce qui serait fait, sans rien changer
  -Absents FFmpeg,WebView2,Ollama   avec -Simuler : fait comme s'ils manquaient
  -MemoireVideoGo N                 avec -Simuler : fait comme si la carte avait N Go
  -Miroir ADRESSE                   prend tous les fichiers à cette adresse
#>
[CmdletBinding()]
param(
    [switch]$Choisir,
    [string]$Modele = '',
    [switch]$AvecOllama,
    [switch]$SansRaccourci,
    [switch]$SansLancer,
    [string]$Dossier = '',
    [switch]$Simuler,
    [string[]]$Absents = @(),
    [double]$MemoireVideoGo = -1,
    [string]$Miroir = ''
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$DEPOT = 'Loxmo/Clippah'
$SYSTEME = [Environment]::SystemDirectory
$CURL = Join-Path $SYSTEME 'curl.exe'
$TAR = Join-Path $SYSTEME 'tar.exe'

# Tailles et SHA-256 publiés sur https://huggingface.co/ggerganov/whisper.cpp.
# Les noms de fichiers sont ceux de MODELES, dans clippah/transcription.py.
$SOURCE_MODELES = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main'
$MODELES = @(
    [pscustomobject]@{
        Cle = 'Qualite'; Nom = 'Qualité'; Fichier = 'ggml-large-v3-turbo.bin'
        Octets = 1624555275
        Sha256 = '1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69'
        Aide = 'les meilleurs sous-titres, pour une carte graphique de 4 Go ou plus'
    },
    [pscustomobject]@{
        Cle = 'Equilibre'; Nom = 'Équilibré'; Fichier = 'ggml-large-v3-turbo-q5_0.bin'
        Octets = 574041195
        Sha256 = '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2'
        Aide = 'un peu plus de fautes, pour une petite carte graphique'
    },
    [pscustomobject]@{
        Cle = 'Leger'; Nom = 'Léger'; Fichier = 'ggml-small.bin'
        Octets = 487601967
        Sha256 = '1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b'
        Aide = 'plus de fautes, mais va plus vite sans carte graphique'
    }
)

# FFmpeg 9.1 « essentials » de gyan.dev, depuis son miroir officiel, où une version
# reste en ligne. SHA-256 publiés sur https://www.gyan.dev/ffmpeg/builds/.
$SOURCE_FFMPEG = 'https://github.com/GyanD/codexffmpeg/releases/download/9.1'
$FFMPEG_7Z = [pscustomobject]@{
    Fichier = 'ffmpeg-9.1-essentials_build.7z'; Octets = 36671021
    Sha256 = '835b9a733445ba7a56a37a26cf7bde84e2f3ce7da2a8ec984276bb2abb1b922c'
}
$FFMPEG_ZIP = [pscustomobject]@{   # pour un Windows qui n'ouvre pas les 7z
    Fichier = 'ffmpeg-9.1-essentials_build.zip'; Octets = 119467219
    Sha256 = 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd'
}
$FFMPEG_ENCODEURS = 'libx264', 'aac', 'png', 'mjpeg'
$FFMPEG_FILTRES = 'ass', 'gblur', 'overlay', 'lutyuv', 'astats', 'amix', 'tpad', 'extractplanes'

$SOURCE_WEBVIEW2 = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'   # lien fixe de Microsoft
$MODELE_OLLAMA = 'qwen3.5:4b'   # le même que dans clippah/accroche.py
$OCTETS_OLLAMA = 6GB            # modèle et programme, avec de la marge
$SEUIL_QUALITE = 3.5GB          # une carte vendue pour 4 Go en annonce un peu moins
$SEUIL_CARTE = 1GB              # en dessous : puce intégrée au processeur
$OCTETS_FFMPEG = 230MB          # une fois extrait
$OCTETS_CLIPPAH = 250MB
$MARGE_DISQUE = 1GB
$ESSAIS = 5                     # essais de suite sans rien recevoir

# Ce que le zip remplace. Tout le reste du dossier appartient à la personne.
$ELEMENTS = 'Clippah.exe', 'Clippah-fichiers', 'whisper', 'installation', 'LISEZMOI.txt',
    'version.txt', 'Installer.bat'

class ArretClippah : System.Exception {
    ArretClippah([string]$message) : base($message) {}
}

# --- Affichage -------------------------------------------------------------

function Stop-Installation([string]$Message) { throw [ArretClippah]::new($Message) }
function Write-Bien([string]$Texte) { Clear-Avancement; Write-Host "  OK  $Texte" -ForegroundColor Green }
function Write-Attention([string]$Texte) { Clear-Avancement; Write-Host "  !   $Texte" -ForegroundColor Yellow }
function Write-Info([string]$Texte) { Clear-Avancement; Write-Host "      $Texte" }
function Write-Simulation([string]$Texte) { Write-Host "  (simulation) $Texte" -ForegroundColor Magenta }

$script:avancementAffiche = $false
function Clear-Avancement {
    if ($script:avancementAffiche) { Write-Host ("`r" + ' ' * 78 + "`r") -NoNewline }
    $script:avancementAffiche = $false
}

function Write-Avancement([string]$Texte) {
    if ([Console]::IsOutputRedirected) { return }
    Write-Host ("`r      " + $Texte.PadRight(72)) -NoNewline
    $script:avancementAffiche = $true
}

function Format-Taille([double]$Octets) {
    # En Go et Mo comme sur les pages de téléchargement (1 Go = 1000 Mo).
    $culture = [Globalization.CultureInfo]::GetCultureInfo('fr-FR')
    if ($Octets -ge 1e9) { return ($Octets / 1e9).ToString('0.0', $culture) + ' Go' }
    return ($Octets / 1e6).ToString('0', $culture) + ' Mo'
}

function Format-Duree([double]$Secondes) {
    if ($Secondes -lt 60) { return "$([Math]::Ceiling($Secondes)) s" }
    return "$([Math]::Ceiling($Secondes / 60)) min"
}

# --- Outils ----------------------------------------------------------------

function Test-Absent([string]$Nom) { return $Simuler -and (($Absents -split '[,; ]+') -contains $Nom) }

function Start-Programme([string]$Programme, [string]$Arguments, [string]$Ou) {
    $infos = [Diagnostics.ProcessStartInfo]::new($Programme, $Arguments)
    $infos.WorkingDirectory = $Ou
    $infos.UseShellExecute = $false
    # Même console que nous : fermer la fenêtre arrête aussi le programme.
    $infos.CreateNoWindow = $false
    $infos.RedirectStandardOutput = $true
    $infos.RedirectStandardError = $true
    $infos.StandardOutputEncoding = [Text.Encoding]::UTF8
    $infos.StandardErrorEncoding = [Text.Encoding]::UTF8
    $processus = [Diagnostics.Process]::Start($infos)
    # Lus en continu : un tuyau plein bloquerait le programme.
    return [pscustomobject]@{
        Processus = $processus
        Sortie = $processus.StandardOutput.ReadToEndAsync()
        Erreurs = $processus.StandardError.ReadToEndAsync()
    }
}

function Invoke-Programme([string]$Programme, [string]$Arguments, [string]$Ou, [int]$Secondes = 300) {
    $lance = Start-Programme $Programme $Arguments $Ou
    if (-not $lance.Processus.WaitForExit($Secondes * 1000)) {
        $lance.Processus.Kill()
        return [pscustomobject]@{ Code = -1; Sortie = ''; Erreurs = "trop lent (plus de $Secondes s)" }
    }
    $lance.Processus.WaitForExit()
    return [pscustomobject]@{
        Code = $lance.Processus.ExitCode; Sortie = $lance.Sortie.Result; Erreurs = $lance.Erreurs.Result
    }
}

function Find-Programme([string]$Nom) {
    $trouve = Get-Command $Nom -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($trouve) { return $trouve.Source }
    return $null
}

function Get-Sha256([string]$Chemin) {
    # Bien plus rapide que Get-FileHash dans PowerShell 5.1.
    $calcul = [Security.Cryptography.SHA256Cng]::new()
    $flux = [IO.FileStream]::new($Chemin, 'Open', 'Read', 'Read', 4MB)
    try { return [BitConverter]::ToString($calcul.ComputeHash($flux)).Replace('-', '').ToLowerInvariant() }
    finally { $flux.Dispose(); $calcul.Dispose() }
}

function Get-Taille([string]$Chemin) {
    # Par FileInfo : la taille d'un fichier en cours d'écriture est à jour.
    $fichier = [IO.FileInfo]::new($Chemin)
    if ($fichier.Exists) { return $fichier.Length }
    return 0L
}

function Remove-Dossier([string]$Chemin) {
    if (Test-Path -LiteralPath $Chemin) { Remove-Item -LiteralPath $Chemin -Recurse -Force }
}

# --- Mémoire de l'installation ---------------------------------------------

function Read-Etat {
    $etat = @{ Modele = ''; Essai = '' }
    try {
        $lu = [IO.File]::ReadAllText($script:fichierEtat) | ConvertFrom-Json
        foreach ($cle in @($etat.Keys)) { $etat[$cle] = "$($lu.$cle)" }
    } catch { }   # absent ou illisible : on vérifie tout
    return $etat
}

function Save-Etat {
    if (-not $Simuler) { [IO.File]::WriteAllText($script:fichierEtat, ($script:etat | ConvertTo-Json)) }
}

function Get-Signature([string]$Chemin) {
    $fichier = [IO.FileInfo]::new($Chemin)
    if (-not $fichier.Exists) { return '' }
    return "$($fichier.Name)|$($fichier.Length)|$($fichier.LastWriteTimeUtc.Ticks)"
}

# --- Ce que contient ce PC -------------------------------------------------

function Get-CartesGraphiques {
    # Win32_VideoController plafonne à 4 Go : la vraie mémoire est dans le registre.
    $classe = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    $presentes = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue |
        Where-Object { "$($_.PNPDeviceID)" -like 'PCI\*' } | ForEach-Object { $_.Name })
    foreach ($cle in Get-ChildItem $classe -ErrorAction SilentlyContinue) {
        if ($cle.PSChildName -notmatch '^\d{4}$') { continue }
        $nom = "$($cle.GetValue('DriverDesc'))"
        # Le registre garde aussi les cartes retirées et les écrans virtuels.
        if ($presentes -notcontains $nom) { continue }
        $octets = $cle.GetValue('HardwareInformation.qwMemorySize')
        if ($null -eq $octets) { $octets = $cle.GetValue('HardwareInformation.MemorySize') }
        if ($octets -is [byte[]]) {
            $octets = if ($octets.Length -ge 8) { [BitConverter]::ToUInt64($octets, 0) }
                elseif ($octets.Length -ge 4) { [BitConverter]::ToUInt32($octets, 0) } else { 0 }
        }
        [pscustomobject]@{ Nom = $nom; Octets = [double]$octets; Integree = (Test-PuceIntegree $nom) }
    }
}

function Test-PuceIntegree([string]$Nom) {
    # Une puce intégrée peut annoncer plusieurs Go, pris sur la mémoire du PC.
    return $Nom -match 'Radeon(\(TM\))? (\w+ )?Graphics$|Vega \d+ Graphics|Intel.*(U?HD|Iris)|Intel\(R\) Graphics|Arc(\(TM\))? (\w+ )?Graphics|Arc(\(TM\))? 1\d\d[VTU]\b'
}

function Get-MeilleureCarte {
    $aucune = [pscustomobject]@{ Nom = ''; Octets = 0.0; Integree = $false }
    if ($Simuler -and $MemoireVideoGo -ge 0) {
        if ($MemoireVideoGo * 1GB -lt $SEUIL_CARTE) { return $aucune }
        return [pscustomobject]@{ Nom = 'carte simulée'; Octets = $MemoireVideoGo * 1GB; Integree = $false }
    }
    try {
        $carte = Get-CartesGraphiques | Where-Object { -not $_.Integree -and $_.Octets -ge $SEUIL_CARTE } |
            Sort-Object Octets -Descending | Select-Object -First 1
        if ($carte) { return $carte }
    } catch {
        Write-Attention "Carte graphique illisible : $($_.Exception.Message)"
    }
    return $aucune
}

function Get-PlaceLibre([string]$Chemin) {
    try { return [double]([IO.DriveInfo]::new([IO.Path]::GetPathRoot($Chemin))).AvailableFreeSpace }
    catch { return $null }   # dossier réseau
}

function Test-FFmpeg([string]$FFmpeg) {
    # Vrai si ce FFmpeg contient tout ce que Clippah utilise.
    try {
        $ou = Split-Path -Parent $FFmpeg
        $encodeurs = (Invoke-Programme $FFmpeg '-hide_banner -encoders' $ou 30).Sortie
        $filtres = (Invoke-Programme $FFmpeg '-hide_banner -filters' $ou 30).Sortie
    } catch { return $false }
    $voulus = $FFMPEG_ENCODEURS
    if ($script:carte.Nom -match 'AMD|Radeon') { $voulus += 'h264_amf' }
    foreach ($nom in $voulus) { if ($encodeurs -notmatch "(?m)^ \S+ +$nom ") { return $false } }
    foreach ($nom in $FFMPEG_FILTRES) { if ($filtres -notmatch "(?m)^ \S+ +$nom ") { return $false } }
    return $true
}

function Test-FFmpegPresent([string]$Racine) {
    # Même ordre que Clippah : ffmpeg\ à côté de lui, puis le PATH.
    if (Test-Absent 'FFmpeg') { return $false }
    $local = Join-Path $Racine 'ffmpeg\ffmpeg.exe'
    if ((Test-Path -LiteralPath $local) -and (Test-Path -LiteralPath (Join-Path $Racine 'ffmpeg\ffprobe.exe'))) {
        return Test-FFmpeg $local
    }
    $installe = Find-Programme 'ffmpeg.exe'
    return [bool]($installe -and (Find-Programme 'ffprobe.exe') -and (Test-FFmpeg $installe))
}

function Test-WebView2 {
    if (Test-Absent 'WebView2') { return $false }
    $id = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($racine in 'HKLM:\SOFTWARE\WOW6432Node', 'HKLM:\SOFTWARE', 'HKCU:\Software') {
        $cle = Get-Item "$racine\Microsoft\EdgeUpdate\Clients\$id" -ErrorAction SilentlyContinue
        if ($cle) {
            $version = "$($cle.GetValue('pv'))"
            if ($version -and $version -ne '0.0.0.0') { return $true }
        }
    }
    return $false
}

# --- Choix du modèle -------------------------------------------------------

function Select-Modele([string]$Models, [double]$Reserve) {
    if ($Modele) {
        # « Qualité » et « Qualite » sont acceptés.
        $voulu = $Modele.Normalize([Text.NormalizationForm]::FormD) -replace '\p{Mn}', ''
        $choisi = $MODELES | Where-Object { $_.Cle -eq $voulu }
        if (-not $choisi) { Stop-Installation "Modèle inconnu : $Modele. Choisis Qualite, Equilibre ou Leger." }
        return $choisi
    }
    $rang = if ($script:carte.Octets -ge $SEUIL_QUALITE) { 0 } elseif ($script:carte.Octets -gt 0) { 1 } else { 2 }
    if ($Choisir) { return Read-Modele $rang }
    # Un choix déjà fait et déjà téléchargé est gardé.
    try {
        $nom = [IO.File]::ReadAllText((Join-Path $Models 'modele-choisi.txt')).Trim()
        $garde = $MODELES | Where-Object { $_.Fichier -eq $nom }
        if ($garde -and (Get-Taille (Join-Path $Models $nom)) -eq $garde.Octets) { return $garde }
    } catch { }
    $libre = Get-PlaceLibre $Models
    while ($rang -lt 2 -and $null -ne $libre) {
        $chemin = Join-Path $Models $MODELES[$rang].Fichier
        $reste = $MODELES[$rang].Octets - (Get-Taille $chemin) - (Get-Taille (Get-Partiel $MODELES[$rang].Fichier))
        if ($libre -ge $reste + $Reserve) { break }
        Write-Attention "Pas assez de place pour le modèle $($MODELES[$rang].Nom) : j'en prends un plus petit."
        $rang++
    }
    return $MODELES[$rang]
}

function Read-Modele([int]$Conseil) {
    for ($i = 0; $i -lt $MODELES.Count; $i++) {
        $m = $MODELES[$i]
        $marque = if ($i -eq $Conseil) { '  <- conseillé pour ce PC' } else { '' }
        Write-Host ("      {0}. {1} ({2}) : {3}{4}" -f ($i + 1), $m.Nom, (Format-Taille $m.Octets), $m.Aide, $marque)
    }
    while ($true) {
        $reponse = "$(Read-Host "      Ton choix, 1, 2 ou 3 [$($Conseil + 1)]")".Trim()
        if ($reponse -eq '') { return $MODELES[$Conseil] }
        if ($reponse -match '^[123]$') { return $MODELES[[int]$reponse - 1] }
    }
}

function Test-Modele($M, [string]$Models) {
    $chemin = Join-Path $Models $M.Fichier
    if ((Get-Taille $chemin) -ne $M.Octets) { return $false }
    $signature = Get-Signature $chemin
    if ($script:etat.Modele -eq $signature) { return $true }   # déjà vérifié, pas modifié depuis
    if ((Get-Sha256 $chemin) -ne $M.Sha256) { return $false }
    $script:etat.Modele = $signature
    return $true
}

# --- Téléchargements -------------------------------------------------------

function Get-Partiel([string]$Fichier) { return Join-Path $script:travail "$Fichier.partiel" }

function Get-Adresse([string]$Adresse, [string]$Fichier) {
    if ($Miroir) { return "$($Miroir.TrimEnd('/'))/$Fichier" }
    return $Adresse
}

function New-Telechargement([string]$Nom, [string]$Adresse, [string]$Fichier, [double]$Octets, [string]$Sha256, [scriptblock]$Apres) {
    # Octets = 0 : taille inconnue ; c'est alors à $Apres de contrôler le fichier.
    return [pscustomobject]@{
        Nom = $Nom; Adresse = (Get-Adresse $Adresse $Fichier); Fichier = $Fichier
        Octets = $Octets; Sha256 = $Sha256; Apres = $Apres
        Curl = $null; Fini = $false; Vides = 0; Depart = 0L; Reprise = [DateTime]::MinValue; Abimes = 0
    }
}

function Start-Curl($T) {
    $partiel = Get-Partiel $T.Fichier
    try { [IO.FileStream]::new($partiel, 'OpenOrCreate', 'ReadWrite', 'None').Dispose() }
    catch {
        Stop-Installation ("$($T.Nom) est déjà en cours de téléchargement, ou ton antivirus le bloque. " +
            'Attends la fin de l''autre installation, ou redémarre le PC, puis relance Installer.bat.')
    }
    # Sans taille connue, on ne sait pas si un reste est complet.
    if ((Get-Taille $partiel) -gt $T.Octets -or $T.Octets -eq 0) { Remove-Item -LiteralPath $partiel -ErrorAction SilentlyContinue }
    $T.Depart = Get-Taille $partiel
    if ($T.Octets -gt 0 -and $T.Depart -eq $T.Octets) { Complete-Telechargement $T; return }
    # Nom sans dossier : curl gère mal un chemin avec des accents.
    $arguments = '--fail --location --silent --show-error --user-agent Clippah-Installer ' +
        '--connect-timeout 20 --speed-limit 1000 --speed-time 30 ' +
        "--continue-at - --output `"$($T.Fichier).partiel`" `"$($T.Adresse)`""
    $T.Curl = Start-Programme $CURL $arguments $script:travail
}

function Get-RaisonCurl([int]$Code, [string]$Erreurs) {
    switch ($Code) {
        5 { return 'le proxy est introuvable' }
        6 { return "pas d'accès à Internet, ou site introuvable" }
        7 { return 'le site ne répond pas' }
        18 { return 'la connexion a été coupée' }
        23 { return "impossible d'écrire sur le disque" }
        28 { return 'la connexion est trop lente ou ne répond plus' }
        56 { return 'la connexion a été coupée' }
        22 { return "le site refuse ($(if ($Erreurs -match 'error: (\d+)') { "erreur $($Matches[1])" } else { 'erreur HTTP' }))" }
        default { return "erreur $Code de curl" }
    }
}

function Complete-Curl($T) {
    # Appelé quand curl s'arrête : suite, nouvel essai ou abandon.
    $code = $T.Curl.Processus.ExitCode
    $erreurs = $T.Curl.Erreurs.Result
    $T.Curl = $null
    $partiel = Get-Partiel $T.Fichier
    $taille = Get-Taille $partiel
    if ($code -eq 0 -and ($T.Octets -eq 0 -or $taille -ge $T.Octets)) { Complete-Telechargement $T; return }
    if ($code -eq 0) { $code = 18 }
    $raison = Get-RaisonCurl $code $erreurs
    if ($code -eq 33 -or $erreurs -match 'error: 416') {
        # Le serveur ne sait pas reprendre : on repart de zéro.
        Remove-Item -LiteralPath $partiel -ErrorAction SilentlyContinue
        $raison = 'le site ne sait pas reprendre un téléchargement'
    }
    if ($taille -gt $T.Depart) { $T.Vides = 0 } else { $T.Vides++ }
    $definitif = $code -eq 23 -or ($code -eq 22 -and $erreurs -match 'error: 4(03|04|10)')
    if ($definitif -or $T.Vides -ge $ESSAIS) {
        $conseil = switch ($code) {
            22 { 'Relance Installer.bat plus tard' }
            23 { 'Vérifie la place libre et ton antivirus, puis relance Installer.bat' }
            default { 'Vérifie ta connexion, puis relance Installer.bat' }
        }
        Stop-Installation "$($T.Nom) n'a pas pu être téléchargé : $raison. $conseil : il reprendra où il en était."
    }
    $attente = [Math]::Max(1, 2 * $T.Vides)
    Write-Attention "$($T.Nom) : $raison. Je reprends dans $attente s, à $(Format-Taille (Get-Taille $partiel))."
    $T.Reprise = [DateTime]::UtcNow.AddSeconds($attente)
}

function Complete-Telechargement($T) {
    $partiel = Get-Partiel $T.Fichier
    if ($T.Sha256 -and (Get-Sha256 $partiel) -ne $T.Sha256) {
        # Un fichier faux ne se répare pas : on repart de zéro, une seule fois.
        Remove-Item -LiteralPath $partiel
        $T.Abimes++
        if ($T.Abimes -ge 2) {
            Stop-Installation ("$($T.Nom) : le fichier reçu n'est pas le bon (SHA-256 différent), deux fois " +
                "de suite. Je l'ai supprimé. Relance Installer.bat plus tard.")
        }
        Write-Attention "$($T.Nom) : le fichier reçu est abîmé, je recommence."
        return
    }
    & $T.Apres $partiel
    $T.Fini = $true
}

function Get-TotalRecu($Liste) {
    $total = 0.0
    foreach ($t in $Liste) {
        if ($t.Fini) { $total += $t.Octets } else { $total += [Math]::Min($t.Octets, (Get-Taille (Get-Partiel $t.Fichier))) }
    }
    return $total
}

function Invoke-Telechargements($Liste) {
    # Tous en même temps ; chacun est vérifié et mis en place dès qu'il est complet.
    $total = ($Liste | Measure-Object Octets -Sum).Sum
    $noms = ($Liste | ForEach-Object { if ($_.Octets) { "$($_.Nom) ($(Format-Taille $_.Octets))" } else { $_.Nom } }) -join ', '
    Write-Info "Je télécharge : $noms."
    $deja = Get-TotalRecu $Liste
    if ($deja -gt 0) { Write-Info "Je reprends : $(Format-Taille $deja) sont déjà là." }
    $chrono = [Diagnostics.Stopwatch]::StartNew()
    $mesures = [Collections.Generic.Queue[object]]::new()
    try {
        while ($Liste | Where-Object { -not $_.Fini }) {
            foreach ($t in $Liste) {
                if ($t.Fini) { continue }
                if ($t.Curl) { if ($t.Curl.Processus.HasExited) { Complete-Curl $t } }
                elseif ([DateTime]::UtcNow -ge $t.Reprise) { Start-Curl $t }
            }
            # Débit des dernières secondes : le temps restant suit la connexion.
            $recu = Get-TotalRecu $Liste
            $mesures.Enqueue(@($chrono.Elapsed.TotalSeconds, $recu))
            while ($mesures.Count -gt 25) { [void]$mesures.Dequeue() }
            $avant = $mesures.Peek()
            $debit = ($recu - $avant[1]) / [Math]::Max(0.2, $chrono.Elapsed.TotalSeconds - $avant[0])
            $texte = '{0,3} %  {1} sur {2}' -f [Math]::Floor(100 * $recu / [Math]::Max(1, $total)), (Format-Taille $recu), (Format-Taille $total)
            if ($debit -gt 1e4) { $texte += ", $(Format-Taille $debit)/s, reste $(Format-Duree (($total - $recu) / $debit))" }
            Write-Avancement $texte
            Start-Sleep -Milliseconds 200
        }
    } finally {
        foreach ($t in $Liste) {
            if ($t.Curl -and -not $t.Curl.Processus.HasExited) { $t.Curl.Processus.Kill() }
        }
        Clear-Avancement
    }
    $script:octetsRecus = $total - $deja
}

# --- Clippah ---------------------------------------------------------------

function ConvertTo-Version([string]$Texte) {
    # « v3.1 », « 3.1 » ou « v4 ».
    if ($Texte -notmatch '^\s*v?(\d+)(?:\.(\d+))?') { return [version]'0.0' }
    return [version]"$($Matches[1]).$(if ($Matches[2]) { $Matches[2] } else { 0 })"
}

function Get-Version([string]$Racine) {
    try { return ConvertTo-Version ([IO.File]::ReadAllText((Join-Path $Racine 'version.txt'))) }
    catch { return [version]'0.0' }
}

function Get-DerniereVersion {
    # $null sans Internet.
    $adresse = Get-Adresse "https://api.github.com/repos/$DEPOT/releases/latest" 'latest.json'
    $reponse = Invoke-Programme $CURL "--fail --location --silent --max-time 15 --user-agent Clippah-Installer `"$adresse`"" $SYSTEME 30
    if ($reponse.Code -ne 0) { return $null }
    try {
        $release = $reponse.Sortie | ConvertFrom-Json
        $numero = ConvertTo-Version $release.tag_name
        $zip = $release.assets | Where-Object { $_.name -match '^Clippah.*windows\.zip$' } | Select-Object -First 1
        # Installer.bat est publié à côté du zip : sans lui, le zip est d'avant cette méthode.
        $installeur = $release.assets | Where-Object { $_.name -eq 'Installer.bat' }
        $empreinte = if ($zip -and "$($zip.digest)" -match '^sha256:([0-9a-f]{64})$') { $Matches[1] } else { '' }
        return [pscustomobject]@{
            Nom = $release.tag_name; Numero = $numero; Zip = $zip; Sha256 = $empreinte
            Complete = [bool]($zip -and $installeur -and $empreinte)
        }
    } catch { return $null }
}

function Test-ClippahPresent([string]$Racine) {
    foreach ($nom in 'Clippah.exe', 'Clippah-fichiers', 'whisper\whisper-cli.exe', 'models\silero_vad.onnx') {
        if (-not (Test-Path -LiteralPath (Join-Path $Racine $nom))) { return $false }
    }
    return $true
}

function Assert-ClippahFerme([string]$Racine) {
    $exe = Join-Path $Racine 'Clippah.exe'
    if (Get-Process Clippah -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
        Stop-Installation 'Clippah est ouvert. Ferme-le, puis relance Installer.bat pour le mettre à jour.'
    }
}

function Install-Clippah([string]$Archive, [string]$Racine) {
    $nouveau = Join-Path $script:travail 'nouveau'
    $ancien = Join-Path $script:travail 'ancien'
    Remove-Dossier $nouveau
    Remove-Dossier $ancien
    [void][IO.Directory]::CreateDirectory($nouveau)
    [void][IO.Directory]::CreateDirectory($ancien)
    $extrait = Invoke-Programme $TAR "-xf `"..\$([IO.Path]::GetFileName($Archive))`" --strip-components 1" $nouveau
    if ($extrait.Code -ne 0 -or -not (Test-ClippahPresent $nouveau)) {
        Stop-Installation "Le zip de Clippah est incomplet. Relance Installer.bat plus tard. $($extrait.Erreurs)"
    }
    Assert-ClippahFerme $Racine
    $faits = @()
    try {
        foreach ($nom in $ELEMENTS) {
            $ici = Join-Path $Racine $nom
            $source = Join-Path $nouveau $nom
            if (-not (Test-Path -LiteralPath $source)) { continue }
            $faits += $nom
            if (Test-Path -LiteralPath $ici) { Move-Item -LiteralPath $ici -Destination (Join-Path $ancien $nom) }
            Move-Item -LiteralPath $source -Destination $ici
        }
    } catch {
        # On remet tout comme avant : mieux vaut l'ancienne version qu'un mélange.
        $raison = $_.Exception.Message
        foreach ($nom in $faits) {
            $garde = Join-Path $ancien $nom
            if (Test-Path -LiteralPath $garde) {
                Remove-Dossier (Join-Path $Racine $nom)
                Move-Item -LiteralPath $garde -Destination (Join-Path $Racine $nom)
            }
        }
        Stop-Installation "Clippah n'a pas pu être mis en place : $raison. Ferme Clippah, puis relance Installer.bat."
    }
    # models\ peut contenir des modèles déjà téléchargés : on complète sans remplacer.
    $models = Join-Path $Racine 'models'
    [void][IO.Directory]::CreateDirectory($models)
    foreach ($fichier in Get-ChildItem -LiteralPath (Join-Path $nouveau 'models') -File) {
        $cible = Join-Path $models $fichier.Name
        if (-not (Test-Path -LiteralPath $cible)) { Move-Item -LiteralPath $fichier.FullName -Destination $cible }
    }
    Remove-Dossier $nouveau
    Remove-Dossier $ancien
    Remove-Item -LiteralPath $Archive
}

function Unblock-Fenetre([string]$Racine) {
    # L'Explorateur marque ce qu'il extrait d'un zip téléchargé, et .NET refuse alors les
    # DLL de la fenêtre : Clippah ne démarre pas. Clippah.exe garde sa marque, et Windows
    # son avertissement.
    foreach ($nom in 'pythonnet', 'webview') {
        Get-ChildItem -LiteralPath (Join-Path $Racine "Clippah-fichiers\$nom") -Recurse -Filter *.dll |
            Unblock-File
    }
}

# --- FFmpeg, WebView2, modèle ----------------------------------------------

function Get-ArchiveFFmpeg {
    # Le tar de Windows 11 ouvre les 7z ; celui de Windows 10, seulement les zip.
    if ((Invoke-Programme $TAR '--version' $SYSTEME 10).Sortie -match 'liblzma') { return $FFMPEG_7Z }
    return $FFMPEG_ZIP
}

function Install-FFmpeg([string]$Archive, [string]$Racine) {
    $nouveau = Join-Path $script:travail 'ffmpeg'
    Remove-Dossier $nouveau
    [void][IO.Directory]::CreateDirectory($nouveau)
    $nom = [IO.Path]::GetFileName($Archive)
    $extrait = Invoke-Programme $TAR "-xf `"..\$nom`" --strip-components 1 `"*/bin/ffmpeg.exe`" `"*/bin/ffprobe.exe`" `"*/LICENSE`"" $nouveau
    foreach ($exe in 'ffmpeg.exe', 'ffprobe.exe') {
        $source = Join-Path $nouveau "bin\$exe"
        if (Test-Path -LiteralPath $source) { Move-Item -LiteralPath $source -Destination $nouveau }
    }
    Remove-Dossier (Join-Path $nouveau 'bin')
    if (-not (Test-Path -LiteralPath (Join-Path $nouveau 'ffprobe.exe')) -or -not (Test-FFmpeg (Join-Path $nouveau 'ffmpeg.exe'))) {
        Stop-Installation "FFmpeg ne démarre pas sur ce PC. Vérifie ton antivirus, puis relance Installer.bat. $($extrait.Erreurs)"
    }
    $final = Join-Path $Racine 'ffmpeg'
    Remove-Dossier $final
    Move-Item -LiteralPath $nouveau -Destination $final
    Remove-Item -LiteralPath $Archive
}

function Install-WebView2([string]$Fichier) {
    # Taille et empreinte changent souvent : c'est la signature de Microsoft qui compte.
    $exe = $Fichier -replace '\.partiel$', ''
    Move-Item -LiteralPath $Fichier -Destination $exe -Force
    $signature = Get-AuthenticodeSignature -LiteralPath $exe
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        Remove-Item -LiteralPath $exe
        Stop-Installation "WebView2 : le fichier reçu n'est pas signé par Microsoft. Je l'ai supprimé. Relance Installer.bat plus tard."
    }
    $pose = Invoke-Programme $exe '/silent /install' $script:travail 600
    Remove-Item -LiteralPath $exe -ErrorAction SilentlyContinue
    if (Test-WebView2) { Write-Bien 'WebView2 : installé.'; return }
    Write-Attention "WebView2 n'a pas pu être installé (code $($pose.Code)). Installe « Evergreen Bootstrapper » depuis"
    Write-Info 'https://developer.microsoft.com/microsoft-edge/webview2/, puis relance Installer.bat.'
    $script:complet = $false
}

function Install-Modele([string]$Fichier, $M, [string]$Models) {
    $final = Join-Path $Models $M.Fichier
    if (Test-Path -LiteralPath $final) { Remove-Item -LiteralPath $final }
    Move-Item -LiteralPath $Fichier -Destination $final
    $script:etat.Modele = Get-Signature $final
    Save-Etat
}

# --- Essai des sous-titres -------------------------------------------------

function Invoke-Whisper([string]$Racine, $M, [string]$Plus) {
    $arguments = "-m `"$(Join-Path $Racine "models\$($M.Fichier)")`" -f `"$(Join-Path $Racine 'installation\essai.wav')`" -l en -nt $Plus"
    $chrono = [Diagnostics.Stopwatch]::StartNew()
    $essai = Invoke-Programme (Join-Path $Racine 'whisper\whisper-cli.exe') $arguments $Racine
    return [pscustomobject]@{
        Bon = $essai.Code -eq 0 -and $essai.Sortie -match 'country'
        Code = $essai.Code
        Carte = $essai.Erreurs -match 'using Vulkan\d+ backend'
        Secondes = [Math]::Round($chrono.Elapsed.TotalSeconds, 1)
    }
}

function Test-SousTitres($M, [string]$Racine) {
    $signature = (Get-Signature (Join-Path $Racine 'whisper\whisper-cli.exe')) + '|' + $M.Fichier
    if ($script:etat.Essai -eq $signature) { Write-Bien 'Sous-titres : déjà essayés, ils marchent.'; return }
    Write-Avancement "J'essaie les sous-titres sur un son de 11 secondes."
    $essai = Invoke-Whisper $Racine $M ''
    if (-not $essai.Bon) {
        Write-Attention "Les sous-titres échouent avec la carte graphique (code $($essai.Code)). J'essaie sans."
        $vulkan = Join-Path $Racine 'whisper\ggml-vulkan.dll'
        if (Test-Path -LiteralPath $vulkan) {
            $essai = Invoke-Whisper $Racine $M '-ng'
            # Sans cette DLL, whisper-cli passe tout seul sur le processeur.
            if ($essai.Bon) { Move-Item -LiteralPath $vulkan -Destination "$vulkan.desactive" -Force }
        }
    }
    if (-not $essai.Bon) {
        Write-Attention 'Les sous-titres ne marchent pas sur ce PC. Clippah fera les vidéos sans eux.'
        Write-Info 'Mets à jour les pilotes de ta carte graphique, puis relance Installer.bat.'
        $script:complet = $false
        return
    }
    $avec = if ($essai.Carte) { 'la carte graphique' } else { 'le processeur' }
    Write-Bien "Sous-titres : ils marchent, avec $avec ($($essai.Secondes) s)."
    if (-not $essai.Carte -and $M.Cle -ne 'Leger' -and $essai.Secondes -gt 15) {
        Write-Info "C'est lent sur ce PC. Pour un modèle plus rapide : Installer.bat -Modele Leger"
    }
    $script:etat.Essai = $signature
    Save-Etat
}

# --- Ollama ----------------------------------------------------------------

function Find-Ollama {
    if (Test-Absent 'Ollama') { return $null }
    $trouve = Find-Programme 'ollama.exe'
    if ($trouve) { return $trouve }
    $habituel = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (Test-Path -LiteralPath $habituel) { return $habituel }
    return $null
}

function Install-Ollama([string]$Racine) {
    $ollama = Find-Ollama
    if (-not $AvecOllama) {
        if (-not $ollama) {
            Write-Info 'Facultatif : Ollama propose des titres pour tes vidéos (3 à 4 Go).'
            Write-Info 'Pour l''ajouter, dans PowerShell depuis ce dossier : .\Installer.bat -AvecOllama'
        }
        return
    }
    if ($ollama) {
        $liste = Invoke-Programme $ollama 'list' $Racine 60
        if ($liste.Code -eq 0 -and $liste.Sortie -match [regex]::Escape($MODELE_OLLAMA)) {
            Write-Bien 'Ollama : déjà installé, avec son modèle.'
            return
        }
    }
    if ($Simuler) { Write-Simulation "installer Ollama avec winget, puis ollama pull $MODELE_OLLAMA"; return }
    $libre = Get-PlaceLibre $(if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { $env:USERPROFILE })
    if ($null -ne $libre -and $libre -lt $OCTETS_OLLAMA + $MARGE_DISQUE) {
        Write-Attention "Pas assez de place pour Ollama : il faut $(Format-Taille ($OCTETS_OLLAMA + $MARGE_DISQUE))."
        $script:complet = $false
        return
    }
    if (-not $ollama) {
        $winget = Find-Programme 'winget.exe'
        if ($winget) {
            & $winget install --id Ollama.Ollama --exact --source winget --accept-source-agreements --accept-package-agreements | Out-Host
        }
        $ollama = Find-Ollama
        if (-not $ollama) {
            Write-Attention "Ollama n'a pas pu être installé. Prends-le sur https://ollama.com, puis recommence."
            $script:complet = $false
            return
        }
    }
    for ($i = 0; $i -lt 15 -and (Invoke-Programme $ollama 'list' $Racine 60).Code -ne 0; $i++) { Start-Sleep -Seconds 2 }
    & $ollama pull $MODELE_OLLAMA | Out-Host
    if ($LASTEXITCODE -eq 0) { Write-Bien 'Ollama : prêt.' }
    else { Write-Attention "Le modèle d'Ollama n'a pas pu être téléchargé. Ouvre Ollama, puis recommence."; $script:complet = $false }
}

# --- Raccourci -------------------------------------------------------------

function New-Raccourci([string]$Racine) {
    if ($SansRaccourci) { return }
    $lien = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Clippah.lnk'
    if ($Simuler) { Write-Simulation "mettre un raccourci sur le bureau : $lien"; return }
    try {
        $raccourci = (New-Object -ComObject WScript.Shell).CreateShortcut($lien)
        if ($raccourci.TargetPath -and (Test-Path -LiteralPath $raccourci.TargetPath)) {
            Write-Bien 'Raccourci : il y en a déjà un sur le bureau.'
            return
        }
        $raccourci.TargetPath = Join-Path $Racine 'Clippah.exe'
        $raccourci.WorkingDirectory = $Racine
        $raccourci.Save()
        Write-Bien 'Raccourci : créé sur le bureau.'
    } catch {
        Write-Attention "Raccourci impossible : $($_.Exception.Message)"
    }
}

# --- Déroulé ---------------------------------------------------------------

function Get-Racine {
    $ici = Split-Path -Parent $env:CLIPPAH_FICHIER
    if ($Dossier) { return [IO.Path]::GetFullPath($Dossier).TrimEnd('\') }
    if (Test-Path -LiteralPath (Join-Path $ici 'Clippah.exe')) { return $ici }
    return Join-Path $env:USERPROFILE 'Clippah'
}

function Assert-Racine([string]$Racine) {
    if (Test-Path -LiteralPath (Join-Path $Racine 'clippah\application.py')) {
        Stop-Installation "$Racine contient le code de Clippah : je n'y touche pas. Suis plutôt docs/installation.md."
    }
    $connu = 'Clippah.exe', 'version.txt', '.installation.json' | Where-Object { Test-Path -LiteralPath (Join-Path $Racine $_) }
    $genants = $ELEMENTS | Where-Object { Test-Path -LiteralPath (Join-Path $Racine $_) }
    if (-not $connu -and $genants) {
        Stop-Installation "$Racine contient déjà autre chose ($($genants -join ', ')). Choisis un autre dossier avec -Dossier."
    }
    if ($Simuler) { return }
    try {
        [void][IO.Directory]::CreateDirectory((Join-Path $Racine 'models'))
        [void][IO.Directory]::CreateDirectory($script:travail)
        $temoin = Join-Path $script:travail '.essai-ecriture'
        [IO.File]::WriteAllText($temoin, '')
        [IO.File]::Delete($temoin)
    } catch {
        Stop-Installation "Je ne peux pas écrire dans $Racine. Déplace le dossier Clippah dans Documents, par exemple, puis relance Installer.bat."
    }
}

function Start-Installation {
    $chrono = [Diagnostics.Stopwatch]::StartNew()
    if (-not $Simuler -and ($Absents.Count -or $MemoireVideoGo -ge 0)) {
        Stop-Installation '-Absents et -MemoireVideoGo ne servent qu''avec -Simuler.'
    }
    foreach ($outil in $CURL, $TAR) {
        if (-not (Test-Path -LiteralPath $outil)) {
            Stop-Installation 'Ton Windows est trop ancien. Mets-le à jour (Windows 10 version 1803 au moins), puis recommence.'
        }
    }
    $racine = Get-Racine
    $models = Join-Path $racine 'models'
    $script:travail = Join-Path $racine '.telechargement'
    $script:fichierEtat = Join-Path $racine '.installation.json'
    $script:complet = $true
    $script:octetsRecus = 0
    Write-Host 'Installation de Clippah' -ForegroundColor Cyan
    Write-Info $racine
    if ($Simuler) { Write-Simulation 'rien ne sera installé ni téléchargé.' }
    Assert-Racine $racine
    $script:etat = Read-Etat
    $script:carte = Get-MeilleureCarte
    if ($script:carte.Octets) { Write-Bien "Carte graphique : $($script:carte.Nom), $([Math]::Round($script:carte.Octets / 1GB)) Go." }
    else { Write-Bien 'Pas de vraie carte graphique : le processeur fera le travail.' }

    # Ce qui manque, d'abord ; tout est téléchargé ensemble après.
    $liste = @()
    $reserve = [double]$MARGE_DISQUE
    $present = Test-ClippahPresent $racine
    $version = Get-Version $racine
    $derniere = Get-DerniereVersion
    if (-not $present -and -not $derniere) {
        Stop-Installation "Je n'arrive pas à joindre GitHub pour prendre Clippah. Vérifie ta connexion, puis relance Installer.bat."
    }
    if (-not $present -and -not $derniere.Complete) {
        Stop-Installation ("La dernière version publiée ($($derniere.Nom)) ne contient pas encore tout ce qu'il faut pour " +
            "s'installer toute seule. Attends la prochaine, ou suis https://github.com/$DEPOT/blob/main/docs/installation.md")
    }
    if (-not $present -or ($derniere -and $derniere.Complete -and $derniere.Numero -gt $version)) {
        Assert-ClippahFerme $racine
        $reserve += $OCTETS_CLIPPAH + $derniere.Zip.size
        $liste += New-Telechargement "Clippah $($derniere.Nom)" $derniere.Zip.browser_download_url $derniere.Zip.name $derniere.Zip.size $derniere.Sha256 {
            param($fichier)
            Install-Clippah $fichier $racine
            [IO.File]::WriteAllText((Join-Path $racine 'version.txt'), "$($derniere.Numero)`r`n")
            Write-Bien "Clippah $($derniere.Nom) : en place."
        }
    } elseif (-not $derniere) { Write-Bien 'Clippah : déjà là (pas de connexion, je n''ai pas cherché de mise à jour).' }
    elseif ($derniere.Numero -gt $version) { Write-Bien 'Clippah : déjà là.' }
    else { Write-Bien 'Clippah : déjà là et à jour.' }

    if (Test-FFmpegPresent $racine) { Write-Bien 'FFmpeg : déjà là.' }
    else {
        $archive = Get-ArchiveFFmpeg
        $reserve += $OCTETS_FFMPEG + $archive.Octets
        $liste += New-Telechargement 'FFmpeg' "$SOURCE_FFMPEG/$($archive.Fichier)" $archive.Fichier $archive.Octets $archive.Sha256 {
            param($fichier)
            Install-FFmpeg $fichier $racine
            Write-Bien 'FFmpeg : installé à côté de Clippah.'
        }
    }
    if (Test-WebView2) { Write-Bien 'WebView2 : déjà là.' }
    else {
        $reserve += 500MB
        $liste += New-Telechargement 'WebView2' $SOURCE_WEBVIEW2 'MicrosoftEdgeWebview2Setup.exe' 0 '' {
            param($fichier)
            Install-WebView2 $fichier
        }
    }
    $choisi = Select-Modele $models $reserve
    if (Test-Modele $choisi $models) { Write-Bien "Modèle de sous-titres $($choisi.Nom) : déjà là." }
    else {
        if (Test-Path -LiteralPath (Join-Path $models $choisi.Fichier)) {
            Write-Attention "Le modèle $($choisi.Nom) présent est abîmé : je le remplace."
        }
        $reserve += $choisi.Octets
        $liste += New-Telechargement "Modèle $($choisi.Nom)" "$SOURCE_MODELES/$($choisi.Fichier)" $choisi.Fichier $choisi.Octets $choisi.Sha256 {
            param($fichier)
            Install-Modele $fichier $choisi $models
            Write-Bien "Modèle de sous-titres $($choisi.Nom) : prêt."
        }
    }

    if ($Simuler) {
        foreach ($t in $liste) { Write-Simulation "télécharger $($t.Nom) ($(if ($t.Octets) { Format-Taille $t.Octets } else { 'environ 2 Mo' })) : $($t.Adresse)" }
        Write-Simulation 'essayer les sous-titres'
    } else {
        if ($liste) {
            $libre = Get-PlaceLibre $racine
            $besoin = $reserve - (Get-TotalRecu $liste)
            if ($null -ne $libre -and $libre -lt $besoin) {
                Stop-Installation "Pas assez de place : il faut environ $(Format-Taille $besoin), il reste $(Format-Taille $libre). Libère de la place, puis relance Installer.bat."
            }
            Invoke-Telechargements $liste
        }
        [IO.File]::WriteAllText((Join-Path $models 'modele-choisi.txt'), $choisi.Fichier + "`r`n")
        Save-Etat
        Remove-Dossier $script:travail
        Unblock-Fenetre $racine
        Test-SousTitres $choisi $racine
    }
    New-Raccourci $racine
    Install-Ollama $racine

    Write-Host ''
    if ($Simuler) { Write-Host 'Fin de la simulation : rien n''a été changé.' -ForegroundColor Green; return 0 }
    $bilan = "en $(Format-Duree $chrono.Elapsed.TotalSeconds)"
    if ($script:octetsRecus) { $bilan += ", $(Format-Taille $script:octetsRecus) téléchargés" }
    if (-not $SansLancer -and (Test-WebView2)) {
        Start-Process -FilePath (Join-Path $racine 'Clippah.exe') -WorkingDirectory $racine
        $bilan += ". Clippah s'ouvre"
    }
    if ($script:complet) { Write-Host "Tout est prêt $bilan." -ForegroundColor Green; return 0 }
    Write-Host "Terminé $bilan. Il reste quelque chose à régler : lis les lignes marquées « ! »." -ForegroundColor Yellow
    return 1
}

try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch { }
try {
    exit (Start-Installation)
} catch [ArretClippah] {
    Clear-Avancement
    Write-Host "Installation arrêtée. $($_.Exception.Message)" -ForegroundColor Red
} catch {
    Clear-Avancement
    Write-Host "Erreur inattendue : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Tu peux relancer Installer.bat : ce qui est fait ne sera pas refait.'
    Write-Host $_.InvocationInfo.PositionMessage -ForegroundColor DarkGray
}
exit 1
