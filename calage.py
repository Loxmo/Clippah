"""Calage des sous-titres sur la voix détectée dans un clip.

Whisper étire souvent un segment sur le silence qui le précède : le texte
s'affiche alors plusieurs secondes avant la parole. Ce module garde le texte
de whisper.cpp et ne change que les horaires : le texte de chaque segment est
réparti sur les seules zones de parole trouvées par Silero VAD (modèle ONNX
local, sur processeur, sans CUDA).

Sans zone de parole dans un segment, son début est conservé et sa durée est
limitée au temps de lecture du texte.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from sous_titres import (
    MAX_CAPTION_CHARS,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    Caption,
    build_captions,
    format_srt,
    segments_from_whisper_json,
    wrap_two_lines,
)

Zone = tuple[float, float]

# Un silence plus long que cela sépare deux sous-titres.
SILENCE_COUPURE_SECONDES = 1.0
# Bout d'une zone de parole qui appartient surtout au segment voisin.
DEBORD_SECONDES = 0.3
# Le texte reste affiché un court instant après la parole.
MAINTIEN_SECONDES = 0.3
CARACTERES_PAR_SECONDE = 15.0


class CalageError(RuntimeError):
    """Erreur lisible pendant le calage des sous-titres."""


def zones_du_segment(debut: float, fin: float, paroles: Sequence[Zone]) -> list[Zone]:
    """Parties des zones de parole qui reviennent au segment [debut, fin]."""
    zones: list[Zone] = []
    for zone_debut, zone_fin in paroles:
        gauche, droite = max(debut, zone_debut), min(fin, zone_fin)
        partie = droite - gauche
        if partie <= 0:
            continue
        if partie < DEBORD_SECONDES and partie < (zone_fin - zone_debut) / 2:
            continue
        zones.append((gauche, droite))
    return zones


def _groupes(zones: Sequence[Zone]) -> list[list[Zone]]:
    """Regroupe les zones séparées par un silence court."""
    groupes: list[list[Zone]] = []
    for zone in zones:
        if groupes and zone[0] - groupes[-1][-1][1] <= SILENCE_COUPURE_SECONDES:
            groupes[-1].append(zone)
        else:
            groupes.append([zone])
    return groupes


def _repartir_mots(texte: str, groupes: Sequence[Sequence[Zone]]) -> list[str]:
    """Partage les mots entre les groupes selon leur durée de parole."""
    mots = texte.split()
    durees = [sum(fin - debut for debut, fin in groupe) for groupe in groupes]
    total_parole = sum(durees)
    total_lettres = sum(len(mot) for mot in mots)
    parts: list[list[str]] = [[] for _ in groupes]
    lues = 0
    for mot in mots:
        # Le milieu du mot, ramené sur la durée de parole, donne son groupe.
        instant = (lues + len(mot) / 2) / total_lettres * total_parole
        lues += len(mot)
        index, cumul = 0, durees[0]
        while instant > cumul and index < len(groupes) - 1:
            index += 1
            cumul += durees[index]
        parts[index].append(mot)
    return [" ".join(part) for part in parts]


def _fusionner_adjacents(captions: Sequence[Caption]) -> list[Caption]:
    """Réunit un sous-titre trop bref avec le précédent s'il le touche."""
    resultat: list[Caption] = []
    for caption in captions:
        if resultat:
            precedent = resultat[-1]
            texte = f"{precedent.text} {caption.text}"
            bref = (
                min(
                    precedent.end - precedent.start,
                    caption.end - caption.start,
                )
                < MIN_DURATION_SECONDS
            )
            if (
                bref
                and caption.start - precedent.end < DEBORD_SECONDES
                and caption.end - precedent.start <= MAX_DURATION_SECONDS
                and len(texte) <= MAX_CAPTION_CHARS
                and len(wrap_two_lines(texte)) <= 2
            ):
                resultat[-1] = Caption(precedent.start, caption.end, texte)
                continue
        resultat.append(caption)
    return resultat


def caler_segments(
    segments: Sequence[tuple[float, float, str]], paroles: Sequence[Zone]
) -> list[Caption]:
    """Construit les sous-titres en plaçant le texte sur les zones de parole."""
    captions: list[Caption] = []
    for debut, fin, texte in segments:
        zones = zones_du_segment(debut, fin, paroles)
        if not zones:
            lecture = max(MIN_DURATION_SECONDS, len(texte) / CARACTERES_PAR_SECONDE)
            captions.extend(build_captions([(debut, min(fin, debut + lecture), texte)]))
            continue
        groupes = _groupes(zones)
        for groupe, part in zip(groupes, _repartir_mots(texte, groupes)):
            if part:
                captions.extend(build_captions([(groupe[0][0], groupe[-1][1], part)]))

    captions = _fusionner_adjacents(captions)
    resultat: list[Caption] = []
    for index, caption in enumerate(captions):
        fin = max(
            caption.end + MAINTIEN_SECONDES, caption.start + MIN_DURATION_SECONDS
        )
        if index + 1 < len(captions):
            fin = min(fin, captions[index + 1].start)
        resultat.append(Caption(caption.start, max(caption.end, fin), caption.text))
    return resultat


def detecter_parole(wav: str | Path) -> list[Zone]:
    """Zones de parole d'un WAV mono 16 bits à 16 kHz."""
    # Import tardif : numpy et onnxruntime ne servent qu'à la détection.
    import numpy as np

    from media import MediaError
    from vad_diagnostic import SAMPLE_RATE, SileroVad, speech_timestamps_from_probs

    try:
        with wave.open(str(wav), "rb") as fichier:
            format_wav = (
                fichier.getnchannels(),
                fichier.getsampwidth(),
                fichier.getframerate(),
            )
            if format_wav != (1, 2, SAMPLE_RATE):
                raise CalageError(f"WAV mono 16 bits 16 kHz attendu : {wav}")
            donnees = fichier.readframes(fichier.getnframes())
    except (OSError, EOFError, wave.Error) as exc:
        raise CalageError(f"audio illisible : {exc}") from exc
    audio = np.frombuffer(donnees, dtype="<i2").astype(np.float32) / 32768.0
    try:
        probabilites = SileroVad().probabilities(audio)
    except MediaError as exc:
        raise CalageError(str(exc)) from exc
    return speech_timestamps_from_probs(probabilites, audio.size)


def caler_fichiers(json_path: str | Path, wav: str | Path, srt_path: str | Path) -> None:
    """Écrit le SRT calé d'une transcription ; rien n'est écrit en cas d'échec."""
    try:
        donnees = json.loads(Path(json_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CalageError(f"transcription illisible : {exc}") from exc
    captions = caler_segments(
        segments_from_whisper_json(donnees), detecter_parole(wav)
    )
    Path(srt_path).write_text(format_srt(captions), encoding="utf-8", newline="\n")


def recaler_dossier(dossier: str | Path) -> int:
    """Recale les clips déjà transcrits d'un dossier ; renvoie leur nombre.

    Le premier SRT est conservé dans ``clip_XX.origine.srt``. Les vidéos et
    les transcriptions ne sont pas modifiées.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise CalageError("ffmpeg introuvable dans le PATH")
    nombre = 0
    with tempfile.TemporaryDirectory(prefix="clips_calage_") as temporaire:
        for json_path in sorted(Path(dossier).rglob("clip_*.json")):
            video, srt = json_path.with_suffix(".mp4"), json_path.with_suffix(".srt")
            if not video.is_file() or not srt.is_file():
                continue
            wav = Path(temporaire) / "audio.wav"
            resultat = subprocess.run(
                [ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(video)]
                + ["-vn", "-ac", "1", "-ar", "16000", str(wav)],
                capture_output=True,
                check=False,
            )
            if resultat.returncode != 0:
                raise CalageError(f"extraction audio impossible : {video}")
            origine = json_path.with_suffix(".origine.srt")
            if not origine.exists():
                shutil.copyfile(srt, origine)
            caler_fichiers(json_path, wav, srt)
            nombre += 1
    return nombre


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Recale sur la voix les sous-titres de clips déjà transcrits."
    )
    parser.add_argument("dossier", help="dossier de clips, par exemple clips\\vod1")
    args = parser.parse_args(argv)
    if not Path(args.dossier).is_dir():
        print(f"Erreur : dossier introuvable : {args.dossier}", file=sys.stderr)
        return 1
    try:
        nombre = recaler_dossier(args.dossier)
    except CalageError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(f"{nombre} clip(s) recalé(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
