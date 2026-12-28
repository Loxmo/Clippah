"""Transcription des clips avec whisper.cpp (Vulkan) et sous_titres.py.

Mêmes réglages que le parcours manuel documenté dans le README :
- extraction audio WAV mono 16 kHz par FFmpeg ;
- whisper-cli Vulkan avec le modèle large-v3-turbo, en français, sorties JSON
  complète (``-ojf``) et texte (``-otxt``) ;
- ajustement du JSON en SRT par ``sous_titres.py`` (2 lignes de 42 caractères
  maximum, durée de 0,8 à 6 s) ;
- calage des horaires sur la voix par ``calage.py``.
"""

from __future__ import annotations

from collections.abc import Callable
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from calage import CalageError, caler_fichiers

MODELE_FILENAME = "ggml-large-v3-turbo.bin"


class TranscriptionError(RuntimeError):
    """Erreur lisible pendant la transcription d'un clip."""


def _chemin_whisper_cli() -> Path:
    candidats: list[Path] = []
    if os.environ.get("WHISPER_CLI"):
        candidats.append(Path(os.environ["WHISPER_CLI"]))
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
        "whisper-cli introuvable (attendu : "
        "tools/whisper.cpp/build-vulkan/bin/whisper-cli.exe sous le dossier "
        "utilisateur, ou variable WHISPER_CLI)"
    )


def _chemin_modele() -> Path:
    candidats: list[Path] = []
    if os.environ.get("WHISPER_MODEL"):
        candidats.append(Path(os.environ["WHISPER_MODEL"]))
    candidats.append(Path(__file__).resolve().parent.parent / "models" / MODELE_FILENAME)
    for candidat in candidats:
        if candidat.is_file():
            return candidat
    raise TranscriptionError(
        f"modèle whisper introuvable : models/{MODELE_FILENAME} "
        "(ou variable WHISPER_MODEL)"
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
) -> None:
    """Extrait l'audio, transcrit un clip et écrit son SRT ajusté."""
    video_path = Path(video)
    dossier = Path(dossier_clip)
    wav = Path(dossier_temporaire) / f"{clip_id}.wav"
    base = dossier / clip_id
    json_path = dossier / f"{clip_id}.json"
    txt_path = dossier / f"{clip_id}.txt"
    srt_path = dossier / f"{clip_id}.srt"

    _executer(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(wav),
        ],
        env=env,
        etape=f"Extraction audio de {clip_id}",
    )
    if not wav.is_file():
        raise TranscriptionError(
            f"Extraction audio de {clip_id} : fichier WAV absent"
        )

    _executer(
        [
            str(whisper_cli),
            "-m",
            str(modele),
            "-f",
            str(wav),
            "-l",
            "fr",
            "-ojf",
            "-otxt",
            "-of",
            str(base),
        ],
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


def _lister_clips(dossier: Path) -> list[tuple[str, Path]]:
    csv_path = dossier / "clips.csv"
    if not csv_path.is_file():
        raise TranscriptionError("clips.csv introuvable dans le dossier généré")
    try:
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            lignes = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        raise TranscriptionError(f"clips.csv illisible : {exc}") from exc
    clips: list[tuple[str, Path]] = []
    for ligne in lignes:
        if not ligne:
            continue
        nom_brut = (ligne.get("nom") or "").strip()
        if not nom_brut:
            continue
        nom = Path(nom_brut.replace("\\", "/")).name
        if not nom:
            continue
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
    with tempfile.TemporaryDirectory(prefix="clips_transcription_") as tmp:
        for index, (clip_id, video) in enumerate(clips, start=1):
            if progression:
                progression(index, len(clips))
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
            )
    return len(clips)
