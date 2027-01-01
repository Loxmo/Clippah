"""Détection des souffles micro dans la fenêtre sonore d'un pic.

Critère validé sur VODtest et VODtest2 : sur les 0,5 s qui suivent l'instant
du pic, après retrait de la moyenne, le centroïde spectral est inférieur à
80 Hz ET la part d'énergie au-dessus de 250 Hz est inférieure à 6 %.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from detection import Peak
from media import (
    FFmpegTools,
    MediaError,
    VolumeCurve,
    filtres_volume,
    find_ffmpeg_tools,
    lire_courbe,
)

SAMPLE_RATE = 16000
WINDOW_SECONDS = 0.5
WINDOW_SAMPLES = int(SAMPLE_RATE * WINDOW_SECONDS)
SOUFFLE_MAX_CENTROID_HZ = 80.0
SOUFFLE_MAX_HIGH_ENERGY_RATIO = 0.06
HIGH_ENERGY_FROM_HZ = 250.0


def decode_analysis_audio(
    video_path: str | Path,
    audio_index: int = 0,
    *,
    tools: FFmpegTools | None = None,
    start: float = 0.0,
    duration: float | None = None,
    progression: Callable[[float], None] | None = None,
) -> np.ndarray:
    """Décode la piste audio en mono 16 kHz float32 via FFmpeg.

    Si ``start`` ou ``duration`` sont fournis, seule cette partie est décodée
    et l'échantillon 0 correspond à ``start``. ``progression`` reçoit la part
    déjà lue, de 0 à 1, quand ``duration`` est connue.
    """
    if start < 0:
        raise ValueError("start doit être positif ou nul")
    if duration is not None and duration <= 0:
        raise ValueError("duration doit être strictement positive")
    tools = tools or find_ffmpeg_tools()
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
    command.extend(["-i", str(Path(video_path).resolve())])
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
            f"aresample={SAMPLE_RATE},aformat=channel_layouts=mono",
            "-f",
            "f32le",
            "-",
        ]
    )
    return _lire_flottants(command, duration, progression, Path(video_path).name)


def volume_et_son(
    video_path: str | Path,
    audio_index: int = 0,
    *,
    tools: FFmpegTools | None = None,
    highpass_hz: float | None = None,
    start: float = 0.0,
    duration: float,
    progression: Callable[[float], None] | None = None,
) -> tuple[VolumeCurve, np.ndarray]:
    """``extract_volume_curve`` et ``decode_analysis_audio`` en une seule lecture.

    Une VOD de plusieurs Go est longue à lire sur un disque dur : une fois suffit.
    """
    tools = tools or find_ffmpeg_tools()
    volume = ",".join(filtres_volume(0.5, SAMPLE_RATE, highpass_hz, "volume.txt"))
    # Conversion faite à part pour chaque sortie : FFmpeg y choisit son propre format,
    # ce qui change le niveau mesuré de 3 dB.
    mono = f"aresample={SAMPLE_RATE},aformat=channel_layouts=mono"
    filtre = (
        f"[0:a:{audio_index}]asplit[a][b];[a]{mono}[son];[b]{mono},{volume}[niveaux]"
    )
    fin = ["-t", f"{duration:.3f}"]
    command = [tools.ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-nostdin"]
    if start > 0:
        command += ["-ss", f"{start:.3f}"]
    command += ["-i", str(Path(video_path).resolve()), "-filter_complex", filtre]
    command += ["-map", "[son]", *fin, "-f", "f32le", "-"]
    command += ["-map", "[niveaux]", *fin, "-f", "null", "-"]
    # FFmpeg tourne dans ce dossier : aucun chemin Windows à échapper.
    with tempfile.TemporaryDirectory(prefix="clips_son_") as dossier:
        audio = _lire_flottants(
            command, duration, progression, Path(video_path).name, dossier
        )
        texte = Path(dossier, "volume.txt").read_text(encoding="utf-8")
    return lire_courbe(texte, 0.5, duration), audio


def _lire_flottants(
    command: list[str],
    duration: float | None,
    progression: Callable[[float], None] | None,
    nom: str,
    dossier: str | None = None,
) -> np.ndarray:
    """Échantillons float32 écrits par FFmpeg sur sa sortie standard."""
    attendu = 4 * SAMPLE_RATE * duration if duration is not None else 0
    # La place est réservée d'un coup : assembler des morceaux la doublerait.
    audio = np.empty(int(attendu) // 4 + SAMPLE_RATE, dtype="<f4")
    lus = 0
    # Les erreurs vont dans un fichier : un tuyau plein bloquerait FFmpeg.
    with tempfile.TemporaryFile() as erreurs:
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=erreurs, cwd=dossier
            )
        except OSError as exc:
            raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
        with process:
            assert process.stdout is not None
            while True:
                if lus == audio.nbytes:
                    # Durée inconnue ou dépassée : on agrandit sur place.
                    place = None
                    audio.resize(audio.size * 5 // 4, refcheck=False)
                place = memoryview(audio).cast("B")[lus : lus + (1 << 20)]
                nombre = process.stdout.readinto(place)
                if not nombre:
                    break
                lus += nombre
                if progression and attendu:
                    progression(lus / attendu)
        if process.returncode != 0:
            erreurs.seek(0)
            error = erreurs.read().decode("utf-8", "replace").strip()
            raise MediaError(
                f"Échec du décodage audio de {nom} : {error}"
            )
    if lus % 4 != 0:
        raise MediaError(
            f"Flux PCM invalide pour {nom} : "
            f"{lus} octets"
        )
    return audio[: lus // 4]


def _normalise_window(window: np.ndarray) -> np.ndarray:
    samples = np.asarray(window, dtype=np.float64)
    if samples.ndim != 1:
        samples = samples.reshape(-1)
    if samples.size < WINDOW_SAMPLES:
        samples = np.pad(samples, (0, WINDOW_SAMPLES - samples.size))
    elif samples.size > WINDOW_SAMPLES:
        samples = samples[:WINDOW_SAMPLES]
    return samples - samples.mean()


def window_metrics(window: np.ndarray) -> tuple[float, float, float]:
    """Retourne (centroïde Hz, part d'énergie >= 250 Hz, énergie totale)."""
    samples = _normalise_window(window)
    if not np.any(samples):
        return 0.0, 0.0, 0.0
    spectrum = (
        np.abs(np.fft.rfft(samples * np.hanning(samples.size))) ** 2
    )
    total = float(spectrum.sum())
    if total <= 0.0:
        return 0.0, 0.0, 0.0
    frequencies = np.fft.rfftfreq(samples.size, 1.0 / SAMPLE_RATE)
    centroid = float((frequencies * spectrum).sum() / total)
    high_ratio = float(
        spectrum[frequencies >= HIGH_ENERGY_FROM_HZ].sum() / total
    )
    return centroid, high_ratio, total


def is_souffle_window(window: np.ndarray) -> bool:
    """Indique si une fenêtre audio correspond au critère de souffle."""
    centroid, high_ratio, total = window_metrics(window)
    return (
        total > 0.0
        and centroid < SOUFFLE_MAX_CENTROID_HZ
        and high_ratio < SOUFFLE_MAX_HIGH_ENERGY_RATIO
    )


def split_souffle_peaks(
    peaks: Sequence[Peak], audio: np.ndarray
) -> tuple[list[Peak], list[Peak]]:
    """Sépare les pics en (pics conservés, pics souffle écartés)."""
    kept: list[Peak] = []
    removed: list[Peak] = []
    for peak in peaks:
        start = max(0, int(round(peak.time * SAMPLE_RATE)))
        window = audio[start : start + WINDOW_SAMPLES]
        if is_souffle_window(window):
            removed.append(peak)
        else:
            kept.append(peak)
    return kept, removed
