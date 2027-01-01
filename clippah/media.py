"""Accès aux médias via FFmpeg et ffprobe.

Ce module centralise tous les appels externes :
  - vérification de FFmpeg et ffprobe ;
  - lecture des informations d'un fichier avec ffprobe ;
  - extraction de la courbe de volume avec FFmpeg ;
  - test réel de l'encodeur h264_amf, avec repli sur libx264 ;
  - découpage des clips avec réencodage image et son.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

_FRAME_TIME_RE = re.compile(r"^frame:\d+\s+pts:\S+\s+pts_time:(\S+)")
# Un clip copié garde le débit de sa source : au-delà, il prendrait trop de place.
DEBIT_COPIE_MAX = 10_000_000
_RMS_RE = re.compile(r"^lavfi\.astats\.Overall\.RMS_level=(\S+)")


class MediaError(RuntimeError):
    """Erreur lisible liée à FFmpeg, ffprobe ou au fichier vidéo."""


@dataclass(frozen=True)
class FFmpegTools:
    """Chemins absolus vers les exécutables FFmpeg et ffprobe."""

    ffmpeg: str
    ffprobe: str


@dataclass(frozen=True)
class AudioStream:
    """Une piste audio du fichier, numérotée parmi les pistes audio."""

    audio_index: int
    stream_index: int
    codec_name: str
    channels: int
    sample_rate: int
    language: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class MediaInfo:
    """Informations utiles d'un fichier vidéo."""

    path: Path
    duration: float
    audio_streams: tuple[AudioStream, ...]
    # Vrai si l'image peut être copiée telle quelle dans un clip.
    image_copiable: bool = False


@dataclass(frozen=True)
class VolumeCurve:
    """Niveaux RMS successifs d'une piste audio, en dBFS."""

    times: tuple[float, ...]
    levels: tuple[float, ...]
    window_seconds: float

    def __len__(self) -> int:
        return len(self.times)


@dataclass(frozen=True)
class EncoderChoice:
    """Encodeur vidéo retenu et explication du choix."""

    name: str
    reason: str


def find_ffmpeg_tools() -> FFmpegTools:
    """Vérifie que FFmpeg et ffprobe sont installés et utilisables."""
    missing: list[str] = []
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None:
        missing.append("ffmpeg")
    if ffprobe is None:
        missing.append("ffprobe")
    if missing:
        names = " et ".join(missing)
        raise MediaError(
            f"Outil(s) introuvable(s) dans le PATH : {names}. "
            "Lance Installer.bat (ou suis docs/installation.md), puis rouvre Clippah."
        )
    assert ffmpeg is not None and ffprobe is not None
    return FFmpegTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


def _last_error_line(stderr: str) -> str:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    return lines[-1] if lines else "erreur sans message"


def probe_media(
    video_path: str | Path,
    tools: FFmpegTools | None = None,
) -> MediaInfo:
    """Lit la durée et les pistes audio d'un fichier avec ffprobe."""
    tools = tools or find_ffmpeg_tools()
    path = Path(video_path)

    if not path.exists():
        raise MediaError(f"Fichier video introuvable : {path}")
    if not path.is_file():
        raise MediaError(f"Le chemin n'est pas un fichier : {path}")

    command = [
        tools.ffprobe,
        "-v",
        "error",
        "-show_entries",
        (
            "format=duration,bit_rate:"
            "stream=index,codec_type,codec_name,channels,sample_rate,"
            "pix_fmt,bit_rate:"
            "stream_tags=language,title"
        ),
        "-of",
        "json",
        str(path),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise MediaError(f"Impossible de lancer ffprobe : {exc}") from exc

    if result.returncode != 0:
        raise MediaError(
            f"Impossible de lire le fichier video {path.name} : "
            f"{_last_error_line(result.stderr)}"
        )

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError(f"Reponse illisible de ffprobe : {exc}") from exc

    format_info = data.get("format") or {}
    try:
        duration = float(format_info["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MediaError(
            f"Duree introuvable dans le fichier video {path.name}."
        ) from exc
    if not math.isfinite(duration) or duration <= 0:
        raise MediaError(
            f"Duree invalide dans le fichier video {path.name} : {duration}."
        )

    audio_streams: list[AudioStream] = []
    for stream in data.get("streams") or []:
        if stream.get("codec_type") != "audio":
            continue
        tags = stream.get("tags") or {}
        audio_streams.append(
            AudioStream(
                audio_index=len(audio_streams),
                stream_index=int(stream.get("index", -1)),
                codec_name=str(stream.get("codec_name") or "inconnu"),
                channels=int(stream.get("channels") or 0),
                sample_rate=int(stream.get("sample_rate") or 0),
                language=tags.get("language"),
                title=tags.get("title"),
            )
        )

    return MediaInfo(
        path=path,
        duration=duration,
        audio_streams=tuple(audio_streams),
        image_copiable=_image_copiable(data),
    )


def _image_copiable(data: dict[str, Any]) -> bool:
    """H.264 lisible partout et de débit raisonnable, comme une VOD Twitch."""
    image = next(
        (s for s in data.get("streams") or [] if s.get("codec_type") == "video"), {}
    )
    try:
        debit = int(image.get("bit_rate") or data["format"]["bit_rate"])
    except (KeyError, TypeError, ValueError):
        return False
    return (
        image.get("codec_name") == "h264"
        and image.get("pix_fmt") == "yuv420p"
        and debit <= DEBIT_COPIE_MAX
    )


def validate_audio_track(media: MediaInfo, audio_index: int) -> AudioStream:
    """Vérifie que la piste audio demandée existe et la renvoie."""
    if audio_index < 0 or audio_index >= len(media.audio_streams):
        available = ", ".join(
            str(stream.audio_index) for stream in media.audio_streams
        )
        if not available:
            available = "aucune"
        raise MediaError(
            f"Piste audio {audio_index} inexistante dans {media.path.name} "
            f"(pistes audio disponibles : {available})."
        )
    return media.audio_streams[audio_index]


def _parse_volume_output(output: str) -> tuple[list[float], list[float]]:
    """Extrait les couples (temps, niveau RMS) de la sortie d'ametadata."""
    times: list[float] = []
    levels: list[float] = []
    pending_time: float | None = None

    for line in output.splitlines():
        stripped = line.strip()
        time_match = _FRAME_TIME_RE.match(stripped)
        if time_match:
            try:
                pending_time = float(time_match.group(1))
            except ValueError:
                pending_time = None
            continue

        rms_match = _RMS_RE.match(stripped)
        if rms_match and pending_time is not None:
            try:
                level = float(rms_match.group(1))
            except ValueError:
                pending_time = None
                continue
            times.append(pending_time)
            levels.append(level)
            pending_time = None

    return times, levels


def _temps_lu(ligne: str) -> float | None:
    try:
        return float(ligne.rsplit("pts_time:", 1)[1].split()[0])
    except (IndexError, ValueError):
        return None


def filtres_volume(
    window_seconds: float = 0.5,
    sample_rate: int = 16000,
    highpass_hz: float | None = None,
    fichier: str = "-",
) -> list[str]:
    """Filtres FFmpeg qui écrivent le niveau RMS de chaque fenêtre dans ``fichier``."""
    samples_per_window = max(1, int(round(window_seconds * sample_rate)))
    passe_haut = [] if highpass_hz is None else [f"highpass=f={highpass_hz:g}"]
    return [
        *passe_haut,
        f"asetnsamples=n={samples_per_window}:p=0",
        "astats=metadata=1:reset=1",
        "ametadata=print:key=lavfi.astats.Overall.RMS_level"
        f":file={fichier}:direct=1",
    ]


def lire_courbe(
    texte: str, window_seconds: float = 0.5, duration: float | None = None
) -> VolumeCurve:
    """Courbe écrite par ``filtres_volume``, sans ce qui dépasse ``duration``."""
    times, levels = _parse_volume_output(texte)
    if duration is not None:
        kept = [
            (time, level)
            for time, level in zip(times, levels)
            if time < duration - 1e-6
        ]
        times = [time for time, _ in kept]
        levels = [level for _, level in kept]
    if not times:
        raise MediaError(
            "Aucune donnee de volume n'a ete produite pour cette piste audio."
        )

    return VolumeCurve(
        times=tuple(times),
        levels=tuple(levels),
        window_seconds=window_seconds,
    )


def extract_volume_curve(
    video_path: str | Path,
    audio_index: int = 0,
    *,
    tools: FFmpegTools | None = None,
    window_seconds: float = 0.5,
    sample_rate: int = 16000,
    highpass_hz: float | None = None,
    start: float = 0.0,
    duration: float | None = None,
    progression: Callable[[float], None] | None = None,
) -> VolumeCurve:
    """Mesure le niveau RMS de la piste audio par fenêtres successives.

    FFmpeg convertit l'audio en mono à ``sample_rate`` Hz, le découpe en
    fenêtres de ``window_seconds`` secondes, puis ``astats`` fournit le RMS
    de chaque fenêtre. Si ``highpass_hz`` est fourni, un filtre passe-haut
    FFmpeg de cette fréquence est appliqué uniquement à cette analyse. Si
    ``start`` ou ``duration`` sont fournis, seule cette partie de la piste
    est analysée et les temps renvoyés repartent de 0. Le résultat est lu
    sur la sortie standard : aucun fichier temporaire n'est créé et la VOD
    n'est jamais modifiée. ``progression`` reçoit la part déjà lue, de 0 à 1.
    """
    if window_seconds <= 0:
        raise ValueError("window_seconds doit être strictement positif")
    if sample_rate <= 0:
        raise ValueError("sample_rate doit être strictement positif")
    if highpass_hz is not None:
        if not math.isfinite(highpass_hz) or highpass_hz <= 0:
            raise ValueError("highpass_hz doit être strictement positif")
    if not math.isfinite(start) or start < 0:
        raise ValueError("start doit être positif ou nul")
    if duration is not None and (
        not math.isfinite(duration) or duration <= 0
    ):
        raise ValueError("duration doit être strictement positive")

    tools = tools or find_ffmpeg_tools()
    media = probe_media(video_path, tools)
    validate_audio_track(media, audio_index)

    filter_parts = [
        f"aresample={sample_rate}",
        "aformat=channel_layouts=mono",
        *filtres_volume(window_seconds, sample_rate, highpass_hz),
    ]
    filter_chain = ",".join(filter_parts)
    command = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-nostdin",
    ]
    if start > 0:
        command.extend(["-ss", f"{start:.3f}"])
    command.extend(["-i", str(media.path)])
    if duration is not None:
        command.extend(["-t", f"{duration:.3f}"])
    command.extend(
        [
            "-map",
            f"0:a:{audio_index}",
            "-vn",
            "-sn",
            "-dn",
            "-af",
            filter_chain,
            "-f",
            "null",
            "-",
        ]
    )
    total = duration if duration is not None else media.duration - start
    lignes: list[str] = []
    # Les erreurs vont dans un fichier : un tuyau plein bloquerait FFmpeg.
    with tempfile.TemporaryFile() as erreurs:
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=erreurs,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
        with process:
            assert process.stdout is not None
            for ligne in process.stdout:
                lignes.append(ligne)
                if progression and total > 0 and "pts_time:" in ligne:
                    temps = _temps_lu(ligne)
                    if temps is not None:
                        progression(temps / total)
        if process.returncode != 0:
            erreurs.seek(0)
            texte = erreurs.read().decode("utf-8", "replace")
            raise MediaError(
                f"Echec de l'analyse du volume : {_last_error_line(texte)}"
            )

    return lire_courbe("".join(lignes), window_seconds, duration)


def _copier_clip(
    media: MediaInfo,
    output: Path,
    start: float,
    duration: float,
    audio_index: int,
    tools: FFmpegTools,
) -> bool:
    """Découpe sans réencoder l'image ; faux si le résultat n'est pas exact.

    La copie part de l'image clé d'avant ``start``. Le MP4 note où commencer :
    lecteurs et FFmpeg montrent exactement les images de la VOD, sans perte.
    """
    command = [
        tools.ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-nostdin",
        "-y", "-ss", f"{start:.3f}", "-i", str(media.path.resolve()),
        "-t", f"{duration:.3f}", "-map", "0:v:0", "-map", f"0:a:{audio_index}",
        "-sn", "-dn", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(output),
    ]  # fmt: skip
    verification = [
        tools.ffprobe, "-v", "error", "-show_entries", "stream=start_time,duration",
        "-of", "json", str(output),
    ]  # fmt: skip
    try:
        for commande in (command, verification):
            resultat = subprocess.run(
                commande,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if resultat.returncode != 0:
                return False
        pistes = json.loads(resultat.stdout)["streams"]
        # Près de la fin de la VOD, le clip est plus court que demandé.
        attendue = min(duration, media.duration - start)
        return len(pistes) == 2 and all(
            abs(float(piste["start_time"])) <= 0.05
            and abs(float(piste["duration"]) - attendue) <= 0.25
            for piste in pistes
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _verifier_encodeur(encoder: str) -> None:
    if encoder not in {"h264_amf", "libx264"}:
        raise ValueError(f"Encodeur vidéo non pris en charge : {encoder}")


def cut_clip(
    video_path: str | Path,
    output_path: str | Path,
    start: float,
    duration: float,
    audio_index: int = 0,
    encoder: str | Callable[[], str] = "h264_amf",
    *,
    tools: FFmpegTools | None = None,
) -> Path:
    """Découpe un clip aux bornes précises, image et son commençant à 0.

    L'image est copiée telle quelle quand c'est possible : plus rapide, et sans
    perte. Sinon, les deux flux sont réencodés ensemble. ``encoder`` peut être une
    fonction, appelée seulement dans ce cas. La VOD source n'est jamais ouverte
    en écriture.
    """
    if isinstance(encoder, str):
        _verifier_encodeur(encoder)
    if start < 0:
        raise ValueError("start doit être positif ou nul")
    if duration <= 0:
        raise ValueError("duration doit être strictement positive")

    tools = tools or find_ffmpeg_tools()
    media = probe_media(video_path, tools)
    validate_audio_track(media, audio_index)

    source = media.path.resolve()
    output = Path(output_path)
    destination = output.resolve()
    if destination == source:
        raise MediaError(
            "Le fichier de sortie ne peut pas être la VOD d'origine."
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    if media.image_copiable and _copier_clip(
        media, output, start, duration, audio_index, tools
    ):
        return output
    if not isinstance(encoder, str):
        encoder = encoder()
        _verifier_encodeur(encoder)

    command = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-map",
        "0:v:0",
        "-map",
        f"0:a:{audio_index}",
        "-sn",
        "-dn",
        "-c:v",
        encoder,
    ]
    if encoder == "h264_amf":
        command.extend(
            [
                "-b:v",
                "6M",
                "-maxrate",
                "8M",
                "-bufsize",
                "12M",
                "-quality",
                "quality",
            ]
        )
    else:
        command.extend(["-preset", "medium", "-crf", "18"])
    command.extend(
        [
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
    if result.returncode != 0:
        raise MediaError(
            f"Echec du decoupage de {output.name} : "
            f"{_last_error_line(result.stderr)}"
        )
    if not output.is_file() or output.stat().st_size == 0:
        raise MediaError(
            f"Le clip {output.name} n'a pas ete cree ou est vide."
        )
    return output


def _test_encoder(
    tools: FFmpegTools,
    encoder: str,
    test_directory: Path,
) -> tuple[bool, str]:
    """Encode une courte vidéo de test, puis vérifie le fichier obtenu."""
    output = test_directory / f"test_{encoder}.mp4"
    command = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=30:duration=2",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000:duration=2",
        "-c:v",
        encoder,
    ]
    if encoder == "libx264":
        command.extend(["-preset", "veryfast", "-crf", "23"])
    else:
        command.extend(["-b:v", "4M"])
    command.extend(
        [
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(output),
        ]
    )

    try:
        encode_result = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return False, f"lancement impossible : {exc}"

    if encode_result.returncode != 0:
        return (
            False,
            f"encodage en echec : {_last_error_line(encode_result.stderr)}",
        )
    if not output.is_file() or output.stat().st_size == 0:
        return False, "fichier de test absent ou vide"

    probe_command = [
        tools.ffprobe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(output),
    ]
    try:
        probe_result = subprocess.run(
            probe_command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return False, f"ffprobe impossible : {exc}"

    if probe_result.returncode != 0:
        return (
            False,
            "verification ffprobe en echec : "
            f"{_last_error_line(probe_result.stderr)}",
        )
    codec_name = probe_result.stdout.strip()
    if codec_name != "h264":
        return False, f"codec obtenu inattendu : {codec_name or 'aucun'}"

    decode_command = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        str(output),
        "-f",
        "null",
        "-",
    ]
    try:
        decode_result = subprocess.run(
            decode_command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return False, f"decodage impossible : {exc}"
    if decode_result.returncode != 0:
        return (
            False,
            "decodage du fichier de test en echec : "
            f"{_last_error_line(decode_result.stderr)}",
        )

    return True, "test reel d'encodage et de decodage reussi"


_encodeurs_verifies: dict[FFmpegTools, EncoderChoice] = {}


def encodeur_verifie(tools: FFmpegTools) -> EncoderChoice:
    """Comme ``choose_video_encoder``, sans refaire un essai déjà réussi.

    Seul ``h264_amf`` est retenu : un repli sur ``libx264`` peut venir d'une
    carte graphique occupée, il est donc vérifié à nouveau la fois suivante.
    """
    choix = _encodeurs_verifies.get(tools)
    if choix is None:
        choix = choose_video_encoder(tools)
        if choix.name == "h264_amf":
            _encodeurs_verifies[tools] = choix
    return choix


def oublier_encodeur(tools: FFmpegTools) -> None:
    """À appeler après un échec : le prochain encodage refera l'essai."""
    _encodeurs_verifies.pop(tools, None)


def choose_video_encoder(
    tools: FFmpegTools | None = None,
) -> EncoderChoice:
    """Teste réellement h264_amf, puis libx264 en repli."""
    tools = tools or find_ffmpeg_tools()

    with tempfile.TemporaryDirectory(prefix="clips_encodeur_") as temp_dir:
        test_directory = Path(temp_dir)
        amf_ok, amf_detail = _test_encoder(tools, "h264_amf", test_directory)
        if amf_ok:
            return EncoderChoice(
                name="h264_amf",
                reason=f"h264_amf : {amf_detail}",
            )

        x264_ok, x264_detail = _test_encoder(tools, "libx264", test_directory)
        if x264_ok:
            return EncoderChoice(
                name="libx264",
                reason=(
                    f"h264_amf en echec ({amf_detail}) ; "
                    f"repli sur libx264 ({x264_detail})"
                ),
            )

    raise MediaError(
        "Aucun encodeur H.264 utilisable : "
        f"h264_amf ({amf_detail}) et libx264 ({x264_detail}) ont echoue."
    )
