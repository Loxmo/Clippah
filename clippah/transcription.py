"""Transcription des clips avec whisper.cpp (Vulkan) et sous_titres.py.

Mêmes réglages que le parcours manuel documenté dans docs/technique.md :
- extraction audio WAV mono 16 kHz par FFmpeg ;
- whisper-cli Vulkan avec le modèle choisi à l'installation (``MODELES``), en
  français, sorties JSON complète (``-ojf``) et texte (``-otxt``), par lots de clips ;
- ajustement du JSON en SRT par ``sous_titres.py`` (2 lignes de 42 caractères
  maximum, durée de 0,8 à 6 s) ;
- calage des horaires sur la voix par ``calage.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from calage import CalageError, caler_fichiers
from commun import noms_des_clips

# Dossier de Clippah.exe, ou du projet quand Clippah tourne depuis le code.
RACINE = Path(__file__).resolve().parent.parent

# Du meilleur au plus léger. installation/Installer.bat propose les mêmes.
MODELES = {
    "ggml-large-v3-turbo.bin": "Qualité",
    "ggml-large-v3-turbo-q5_0.bin": "Équilibré",
    "ggml-small.bin": "Léger",
}
# Écrit par le script d'installation : le nom d'un des fichiers ci-dessus.
CHOIX_FILENAME = "modele-choisi.txt"
# Clips transcrits par un même whisper-cli : charger le modèle prend plus de temps
# qu'écouter un clip. Un petit lot laisse l'avancement bouger.
LOT = 10
# Petits travaux du processeur (son, horaires) faits en même temps.
TACHES = 4


class TranscriptionError(RuntimeError):
    """Erreur lisible pendant la transcription d'un clip."""


def _chemin_whisper_cli() -> Path:
    candidats: list[Path] = []
    if os.environ.get("WHISPER_CLI"):
        candidats.append(Path(os.environ["WHISPER_CLI"]))
    candidats.append(RACINE / "whisper" / "whisper-cli.exe")
    which = shutil.which("whisper-cli") or shutil.which("whisper-cli.exe")
    if which:
        candidats.append(Path(which))
    candidats.append(
        Path.home()
        / "tools"
        / "whisper.cpp"
        / "build-vulkan"
        / "bin"
        / "whisper-cli.exe"
    )
    for candidat in candidats:
        if candidat.is_file():
            return candidat
    raise TranscriptionError(
        "whisper-cli introuvable (attendu : whisper/whisper-cli.exe à côté de "
        "Clippah, tools/whisper.cpp/build-vulkan/bin/whisper-cli.exe sous le "
        "dossier utilisateur, ou variable WHISPER_CLI)"
    )


def _modele_choisi() -> str | None:
    """Modèle retenu à l'installation, ou ``None`` s'il est absent ou inconnu."""
    try:
        # PowerShell peut placer une marque d'encodage au début du fichier.
        nom = (RACINE / "models" / CHOIX_FILENAME).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return nom.strip() if nom.strip() in MODELES else None


def _chemin_modele() -> Path:
    """``WHISPER_MODEL``, puis le modèle choisi, puis le meilleur présent."""
    candidats: list[Path] = []
    if os.environ.get("WHISPER_MODEL"):
        candidats.append(Path(os.environ["WHISPER_MODEL"]))
    choisi = _modele_choisi()
    noms = [choisi] if choisi else []
    candidats += [RACINE / "models" / nom for nom in [*noms, *MODELES]]
    for candidat in candidats:
        if candidat.is_file():
            return candidat
    raise TranscriptionError(
        "modèle whisper introuvable dans models/ "
        f"(attendu : {', '.join(MODELES)}, ou variable WHISPER_MODEL)"
    )


def _chemin_ffmpeg() -> str:
    chemin = shutil.which("ffmpeg")
    if not chemin:
        raise TranscriptionError("ffmpeg introuvable dans le PATH")
    return chemin


def _derniere_ligne(texte: str | None) -> str:
    lignes = [ligne.strip() for ligne in (texte or "").splitlines() if ligne.strip()]
    return lignes[-1] if lignes else ""


def _executer(
    commande: list[str],
    *,
    env: dict[str, str],
    etape: str,
) -> None:
    try:
        resultat = subprocess.run(
            commande,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            env=env,
            check=False,
        )
    except OSError as exc:
        raise TranscriptionError(f"{etape} : impossible de lancer la commande ({exc})") from exc
    if resultat.returncode != 0:
        detail = _derniere_ligne(resultat.stderr) or _derniere_ligne(resultat.stdout)
        if not detail:
            detail = "erreur sans message"
        raise TranscriptionError(
            f"{etape} a échoué (code {resultat.returncode}) : {detail}"
        )


def commande_wav(ffmpeg: str, video: Path, wav: Path) -> list[str]:
    return [
        ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)
    ]  # fmt: skip


def commande_whisper(
    whisper_cli: str | Path,
    modele: str | Path,
    fichiers: Sequence[tuple[Path, Path]],
    *sorties: str,
) -> list[str]:
    """Transcrit chaque ``(wav, base)`` ; ``base`` est le nom des sorties, sans extension."""
    commande = [str(whisper_cli), "-m", str(modele)]
    for wav, _ in fichiers:
        commande += ["-f", str(wav)]
    commande += ["-l", "fr", *sorties]
    for _, base in fichiers:
        commande += ["-of", str(base)]
    return commande


def transcrire_clip(
    video: str | Path,
    dossier_clip: str | Path,
    clip_id: str,
    *,
    whisper_cli: str | Path,
    modele: str | Path,
    ffmpeg: str,
    python: str,
    script_sous_titres: str | Path,
    env: dict[str, str],
    dossier_temporaire: str | Path,
    deja_transcrit: bool = False,
) -> None:
    """Extrait l'audio, transcrit un clip et écrit son SRT ajusté.

    ``deja_transcrit`` : le WAV, le JSON et le texte viennent de ``_transcrire_lot``.
    """
    video_path = Path(video)
    dossier = Path(dossier_clip)
    wav = Path(dossier_temporaire) / f"{clip_id}.wav"
    base = dossier / clip_id
    json_path = dossier / f"{clip_id}.json"
    txt_path = dossier / f"{clip_id}.txt"
    srt_path = dossier / f"{clip_id}.srt"

    if not deja_transcrit:
        _executer(
            commande_wav(ffmpeg, video_path, wav),
            env=env,
            etape=f"Extraction audio de {clip_id}",
        )
        if not wav.is_file():
            raise TranscriptionError(
                f"Extraction audio de {clip_id} : fichier WAV absent"
            )
        _executer(
            commande_whisper(whisper_cli, modele, [(wav, base)], "-ojf", "-otxt"),
            env=env,
            etape=f"Transcription de {clip_id}",
        )
    if not json_path.is_file():
        raise TranscriptionError(
            f"Transcription de {clip_id} : fichier JSON absent ({json_path.name})"
        )
    if not txt_path.is_file():
        raise TranscriptionError(
            f"Transcription de {clip_id} : fichier texte absent ({txt_path.name})"
        )

    _executer(
        [python, str(script_sous_titres), str(json_path), str(srt_path)],
        env=env,
        etape=f"Ajustement des sous-titres de {clip_id}",
    )
    if not srt_path.is_file():
        raise TranscriptionError(
            f"Ajustement des sous-titres de {clip_id} : fichier SRT absent"
        )

    # Le calage est un plus : s'il échoue, le SRT ajusté reste utilisable.
    try:
        caler_fichiers(json_path, wav, srt_path)
    except CalageError as exc:
        print(f"Calage de {clip_id} ignoré : {exc}", file=sys.stderr)


def _transcrire_lot(
    lot: Sequence[tuple[str, Path]],
    *,
    whisper_cli: Path,
    modele: Path,
    ffmpeg: str,
    env: dict[str, str],
    dossier_temporaire: str,
) -> set[str]:
    """Transcrit plusieurs clips en chargeant le modèle une fois.

    Renvoie les clips réussis. Les autres seront repris un par un : c'est là
    qu'une erreur est signalée, avec le nom du bon clip.
    """
    # Un ancien résultat ferait croire à une réussite.
    fichiers = {
        clip_id: (Path(dossier_temporaire) / f"{clip_id}.wav", video.parent / clip_id, video)
        for clip_id, video in lot
        if not any((video.parent / f"{clip_id}.{ext}").exists() for ext in ("json", "txt"))
    }
    if len(fichiers) < 2:
        return set()
    try:
        with ThreadPoolExecutor(TACHES) as taches:
            extractions = [
                taches.submit(
                    _executer,
                    commande_wav(ffmpeg, video, wav),
                    env=env,
                    etape="Extraction audio",
                )
                for wav, _, video in fichiers.values()
            ]
            for extraction in extractions:
                extraction.result()
        _executer(
            commande_whisper(
                whisper_cli,
                modele,
                [(wav, base) for wav, base, _ in fichiers.values()],
                "-ojf",
                "-otxt",
            ),
            env=env,
            etape="Transcription",
        )
    except TranscriptionError:
        return set()
    return {
        clip_id
        for clip_id, (wav, base, _) in fichiers.items()
        if wav.is_file()
        and all(base.with_name(f"{clip_id}.{ext}").is_file() for ext in ("json", "txt"))
    }


def _lister_clips(dossier: Path) -> list[tuple[str, Path]]:
    csv_path = dossier / "clips.csv"
    if not csv_path.is_file():
        raise TranscriptionError("clips.csv introuvable dans le dossier généré")
    try:
        noms = noms_des_clips(csv_path)
    except (OSError, csv.Error) as exc:
        raise TranscriptionError(f"clips.csv illisible : {exc}") from exc
    clips: list[tuple[str, Path]] = []
    for nom in noms:
        clip_id = Path(nom).stem
        if not clip_id:
            continue
        video = dossier / clip_id / nom
        if not video.is_file():
            raise TranscriptionError(f"clip introuvable : {video}")
        clips.append((clip_id, video))
    return clips


def transcrire_clips(
    dossier: str | Path,
    progression: Callable[[int, int], None] | None = None,
    *,
    whisper_cli: str | Path | None = None,
    modele: str | Path | None = None,
    ffmpeg: str | None = None,
    python: str | None = None,
    script_sous_titres: str | Path | None = None,
) -> int:
    """Transcrit tous les clips rangés d'un dossier ; renvoie leur nombre.

    En cas d'échec, lève ``TranscriptionError`` sans toucher aux vidéos ni
    aux sous-titres déjà produits. Les fichiers temporaires WAV sont isolés
    dans un dossier temporaire supprimé automatiquement. ``progression`` reçoit
    le numéro du clip qui commence et le nombre de clips.
    """
    dossier_path = Path(dossier)
    clips = _lister_clips(dossier_path)
    whisper = Path(whisper_cli) if whisper_cli is not None else _chemin_whisper_cli()
    model = Path(modele) if modele is not None else _chemin_modele()
    if not whisper.is_file():
        raise TranscriptionError(f"whisper-cli introuvable : {whisper}")
    if not model.is_file():
        raise TranscriptionError(f"modèle whisper introuvable : {model}")
    ffmpeg_path = ffmpeg or _chemin_ffmpeg()
    python_path = python or sys.executable
    script = (
        Path(script_sous_titres)
        if script_sous_titres is not None
        else Path(__file__).with_name("sous_titres.py")
    )
    if not script.is_file():
        raise TranscriptionError(f"sous_titres.py introuvable : {script}")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    prets: set[str] = set()
    with (
        tempfile.TemporaryDirectory(prefix="clips_transcription_") as tmp,
        ThreadPoolExecutor(TACHES) as taches,
    ):

        def finir(clip_id: str, video: Path) -> None:
            transcrire_clip(
                video,
                video.parent,
                clip_id,
                whisper_cli=whisper,
                modele=model,
                ffmpeg=ffmpeg_path,
                python=python_path,
                script_sous_titres=script,
                env=env,
                dossier_temporaire=tmp,
                deja_transcrit=clip_id in prets,
            )

        en_avance: dict[str, Future[None]] = {}
        for index, (clip_id, video) in enumerate(clips, start=1):
            if progression:
                progression(index, len(clips))
            if index % LOT == 1:
                lot = clips[index - 1 : index - 1 + LOT]
                prets = _transcrire_lot(
                    lot,
                    whisper_cli=whisper,
                    modele=model,
                    ffmpeg=ffmpeg_path,
                    env=env,
                    dossier_temporaire=tmp,
                )
                # Après un échec, la reprise se fait clip par clip, dans l'ordre.
                en_avance = {
                    autre: taches.submit(finir, autre, sa_video)
                    for autre, sa_video in lot
                    if autre in prets
                }
            if clip_id in en_avance:
                en_avance[clip_id].result()
            else:
                finir(clip_id, video)
    return len(clips)
