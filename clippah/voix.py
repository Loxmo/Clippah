"""Voix de synthèse lue dans une vidéo.

Les voix installées dans Windows marchent sans rien ajouter : PowerShell, présent sur
tous les Windows 10 et 11, écrit la lecture dans un fichier WAV. Des voix plus naturelles
peuvent être téléchargées (``voix_naturelles.py``). Le texte n'est jamais envoyé sur Internet.
"""

from __future__ import annotations

from array import array
from dataclasses import asdict, dataclass, replace
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any
import wave

from media import MediaError, find_ffmpeg_tools
import voix_naturelles
from voix_naturelles import VoixErreur

TEXTE_MAX = 300
VITESSE_MIN, VITESSE_MAX = 0.7, 1.6
# Durée minimale d'une intro, en secondes ; une voix plus longue l'allonge.
INTRO_MIN, INTRO_MAX, INTRO_DEFAUT = 2.0, 8.0, 3.0
# Par-dessus le clip, avant lui sur sa première image figée, ou dans une intro.
MODES = DESSUS, AVANT, INTRO = "dessus", "avant", "intro"
AMBIANCES = SOBRE, DROLE = "sobre", "drole"
# Hauteur et rapidité de la voix, multipliées par ces nombres.
EFFETS = {
    "normal": (1.0, 1.0),
    "energique": (1.08, 1.15),
    "ecureuil": (1.5, 1.1),
    "grave": (0.78, 0.95),
}
DELAI = 60
# Les voix de Windows finissent par plus d'une demi-seconde de silence.
SEUIL_SILENCE = 30  # sur 32767 : plus bas que la fin d'un mot, même douce
BLANC_DEBUT, BLANC_FIN = 0.05, 0.15  # secondes gardées
VOIX_MIN = 0.1  # plus court, la mesure n'est pas fiable
# Le texte passe par un fichier, jamais par la commande : il ne peut rien y exécuter.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$synthese = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$toutes = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
if (-not $env:CLIPPAH_VOIX_DEMANDE) {
    $liste = @($toutes | ForEach-Object { @{ nom = $_.DisplayName; langue = $_.Language } })
    ConvertTo-Json -Compress -InputObject $liste
    exit 0
}
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$demande = [IO.File]::ReadAllText($env:CLIPPAH_VOIX_DEMANDE, [Text.Encoding]::UTF8) | ConvertFrom-Json
$voix = $toutes | Where-Object { $_.DisplayName -eq $demande.nom } | Select-Object -First 1
if (-not $voix) { throw 'voix introuvable' }
$synthese.Voice = $voix
$synthese.Options.SpeakingRate = [double]$demande.vitesse
$attendre = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
$type = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$tache = $attendre.MakeGenericMethod($type).Invoke($null, @($synthese.SynthesizeTextToStreamAsync($demande.texte)))
$flux = [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($tache.GetAwaiter().GetResult())
$fichier = [IO.File]::Create($demande.sortie)
try { $flux.CopyTo($fichier) } finally { $fichier.Dispose(); $flux.Dispose() }
"""


@dataclass(frozen=True)
class Voix:
    """Phrase lue dans une vidéo ; sans texte, rien n'est lu.

    ``debut`` est un instant du clip d'origine, comme pour les titres. Il ne sert pas
    quand la voix est lue avant le clip. ``ambiance``, ``image`` et ``duree_intro``
    ne servent qu'à l'intro ; l'image choisie est rangée à côté du clip (``vertical.chemin_image``).
    """

    texte: str = ""
    nom: str = ""
    debut: float = 0.0
    volume: float = 0.7
    vitesse: float = 1.0
    mode: str = DESSUS
    effet: str = "normal"
    ambiance: str = DROLE
    image: bool = False
    duree_intro: float = INTRO_DEFAUT

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


def proposer(reglages: Voix) -> Voix:
    """Réglages montrés dans Export : une intro, si la voix n'a jamais été réglée."""
    return reglages if reglages.texte or reglages.nom else Voix(mode=INTRO)


def _powershell(demande: Path | None = None) -> str:
    programme = shutil.which("powershell")
    if programme is None:
        raise VoixErreur("la voix de synthèse a besoin de Windows")
    env = os.environ.copy()
    env.pop("CLIPPAH_VOIX_DEMANDE", None)
    if demande is not None:
        env["CLIPPAH_VOIX_DEMANDE"] = str(demande)
    options: dict[str, Any] = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        resultat = subprocess.run(
            [programme, "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=DELAI,
            env=env,
            check=False,
            **options,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise VoixErreur("la voix de Windows ne répond pas") from None
    if resultat.returncode != 0:
        if "voix introuvable" in resultat.stderr:
            raise VoixErreur("cette voix n'est plus installée dans Windows")
        raise VoixErreur("Windows n'a pas pu lire ce texte")
    return resultat.stdout


def lister() -> list[dict[str, str]]:
    """Voix utilisables : les naturelles si elles sont là, puis celles de Windows."""
    naturelles = voix_naturelles.lister()
    try:
        return naturelles + _lister_windows()
    except VoixErreur:
        if naturelles:
            return naturelles
        raise


def _premiere() -> str:
    """Voix d'un montage sans nom : la première de la liste, comme à l'écran."""
    voix = voix_naturelles.lister() or _lister_windows()
    if not voix:
        raise VoixErreur("aucune voix n'est installée dans Windows")
    return voix[0]["nom"]


def _lister_windows() -> list[dict[str, str]]:
    """Voix installées dans Windows, les françaises d'abord."""
    try:
        donnees = json.loads(_powershell())
        voix = [{"nom": str(v["nom"]), "langue": str(v["langue"])} for v in donnees]
    except (ValueError, KeyError, TypeError):
        raise VoixErreur("la liste des voix de Windows est illisible") from None
    return sorted(voix, key=lambda v: (not v["langue"].startswith("fr"), v["nom"]))


def _nombre(valeur: Any, nom: str, mini: float, maxi: float) -> float:
    if (
        isinstance(valeur, bool)
        or not isinstance(valeur, (int, float))
        or not math.isfinite(valeur)
        or not mini <= valeur <= maxi
    ):
        raise ValueError(f"{nom} : nombre entre {mini:g} et {maxi:g} attendu")
    return round(float(valeur), 3)


def depuis_dict(donnees: Any, duree: float) -> Voix:
    """Réglages vérifiés ; ``ValueError`` s'ils sont faux, vides si ``None``."""
    if donnees is None:
        return Voix()
    if not isinstance(donnees, dict):
        raise ValueError("voix invalide")
    texte, nom = donnees.get("texte", ""), donnees.get("nom", "")
    if not isinstance(texte, str) or not isinstance(nom, str) or len(nom) > 200:
        raise ValueError("voix invalide")
    texte = " ".join(texte.split())
    if len(texte) > TEXTE_MAX:
        raise ValueError(f"le texte lu fait {TEXTE_MAX} caractères au plus")
    mode = donnees.get("mode", DESSUS)
    if mode not in MODES:
        raise ValueError("place de la voix invalide")
    effet = donnees.get("effet", "normal")
    if not isinstance(effet, str) or effet not in EFFETS:
        raise ValueError("effet de la voix invalide")
    ambiance, image = donnees.get("ambiance", DROLE), donnees.get("image", False)
    if ambiance not in AMBIANCES or not isinstance(image, bool):
        raise ValueError("intro invalide")
    return Voix(
        texte,
        nom.strip(),
        _nombre(donnees.get("debut", 0.0), "début de la voix", 0, duree),
        _nombre(donnees.get("volume", 1.0), "volume de la voix", 0, 1),
        _nombre(donnees.get("vitesse", 1.0), "vitesse", VITESSE_MIN, VITESSE_MAX),
        mode,
        effet,
        ambiance,
        image,
        _nombre(
            donnees.get("duree_intro", INTRO_DEFAUT), "durée de l'intro", INTRO_MIN, INTRO_MAX
        ),
    )


def _couper_blancs(fichier: Path) -> None:
    """Raccourcit le silence des deux bouts d'un WAV ; dans le doute, n'y touche pas."""
    provisoire = fichier.with_name(fichier.name + ".tmp")
    try:
        with wave.open(str(fichier)) as lu:
            format_son = lu.getparams()
            brut = lu.readframes(lu.getnframes())
        if format_son.sampwidth != 2:
            return
        sons = array("h", brut)
        audibles = [rang for rang, son in enumerate(sons) if abs(son) > SEUIL_SILENCE]
        canaux, cadence = format_son.nchannels, format_son.framerate
        if not audibles:
            return
        premier, dernier = audibles[0] // canaux, audibles[-1] // canaux + 1
        if dernier - premier < VOIX_MIN * cadence:
            return
        debut = max(0, premier - round(BLANC_DEBUT * cadence))
        fin = dernier + round(BLANC_FIN * cadence)
        with wave.open(str(provisoire), "wb") as ecrit:
            ecrit.setparams(format_son)
            ecrit.writeframes(sons[debut * canaux : fin * canaux].tobytes())
        os.replace(provisoire, fichier)
    except (wave.Error, EOFError, OSError, ValueError):
        provisoire.unlink(missing_ok=True)


def _transformer(source: Path, sortie: Path, hauteur: float, rapidite: float) -> None:
    """Change la hauteur et la rapidité d'une voix, avec FFmpeg."""
    with wave.open(str(source)) as lu:
        cadence = lu.getframerate()
    # Lue plus vite, la voix monte ; atempo règle ensuite la durée sans toucher au ton.
    filtre = (
        f"asetrate={round(cadence * hauteur)},aresample={cadence},"
        f"atempo={rapidite / hauteur:.4f}"
    )
    commande = [find_ffmpeg_tools().ffmpeg, "-v", "error", "-nostdin", "-y"]
    commande += ["-i", str(source), "-af", filtre, "-c:a", "pcm_s16le", str(sortie)]
    if subprocess.run(commande, capture_output=True, check=False).returncode != 0:
        raise VoixErreur("l'effet n'a pas pu être appliqué à la voix")


def dire(voix_demandee: Voix, sortie: Path) -> Path:
    """Lit un texte dans ``sortie`` (WAV) ; sans nom, prend la première de la liste."""
    hauteur, rapidite = EFFETS[voix_demandee.effet]
    nom = voix_demandee.nom or _premiere()
    voix_demandee = replace(voix_demandee, nom=nom)
    with tempfile.TemporaryDirectory(prefix="clips_voix_") as dossier:
        brut = Path(dossier) / "voix.wav"
        if nom in voix_naturelles.VOIX:
            voix_naturelles.lire(voix_demandee.texte, nom, brut)
            rapidite *= voix_demandee.vitesse  # ce modèle ne règle pas sa vitesse
        else:
            _dire_windows(voix_demandee, brut, Path(dossier) / "demande.json")
        if not brut.is_file() or brut.stat().st_size < 100:
            raise VoixErreur("ce texte n'a pas pu être lu")
        try:
            if (hauteur, rapidite) == (1.0, 1.0):
                shutil.copyfile(brut, sortie)
            else:
                _transformer(brut, sortie, hauteur, rapidite)
        except (wave.Error, EOFError, OSError, MediaError):
            raise VoixErreur("l'effet n'a pas pu être appliqué à la voix") from None
    _couper_blancs(sortie)
    if nom in voix_naturelles.VOIX:
        voix_naturelles.egaliser(sortie)
    return sortie


def _dire_windows(voix_demandee: Voix, sortie: Path, demande: Path) -> None:
    demande.write_text(
        json.dumps(
            {
                # Windows lirait le nom de chaque emoji à voix haute.
                "texte": voix_naturelles.texte_a_lire(voix_demandee.texte)
                or voix_demandee.texte,
                "nom": voix_demandee.nom,
                "vitesse": voix_demandee.vitesse,
                "sortie": str(sortie.resolve()),
            }
        ),
        encoding="utf-8",
    )
    _powershell(demande)
