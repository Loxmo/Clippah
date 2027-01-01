"""Ligne de commande : detecte les pics sonores et decoupe des clips.

Usage :
    python clips.py chemin/vers/vod.mp4
    python clips.py vod.mp4 --duree 30 --nombre 10 --piste-audio 0 --sortie clips

Les clips sont ecrits dans le dossier de sortie avec un fichier clips.csv
(nom, debut, fin, score). La VOD d'origine n'est jamais modifiee.
"""

from __future__ import annotations

import argparse
import csv
from functools import cache
from pathlib import Path
import re
import sys

import accroche as choix_texte
from avancement import signaler, suiveur
from commun import format_mmss
from detection import (
    BEFORE_RATIO,
    MIN_EXCESS_ABOVE_MEDIAN_DB,
    Clip,
    find_peaks,
    plan_clips,
    select_clips,
    select_clips_per_slice,
)
from media import (
    MediaError,
    choose_video_encoder,
    cut_clip,
    extract_volume_curve,
    find_ffmpeg_tools,
    probe_media,
    validate_audio_track,
)
from souffle import split_souffle_peaks, volume_et_son

CSV_FILENAME = "clips.csv"
CSV_HEADER = ("nom", "debut", "fin", "pic", "score")


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"valeur numerique attendue : {text!r}"
        ) from exc
    if not value > 0:
        raise argparse.ArgumentTypeError("la valeur doit etre strictement positive")
    return value


def _ratio(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError(f"nombre entre 0 et 1 attendu : {text!r}")
    return value


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"entier attendu : {text!r}"
        ) from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("la valeur doit etre strictement positive")
    return value


def _non_negative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"entier attendu : {text!r}"
        ) from exc
    if value < 0:
        raise argparse.ArgumentTypeError("la valeur doit etre positive ou nulle")
    return value


_MMSS_RE = re.compile(r"^\s*(\d+):([0-5]\d)\s*$")


def _mmss(text: str) -> float:
    """Convertit un horodatage mm:ss en secondes."""
    match = _MMSS_RE.match(text)
    if not match:
        raise argparse.ArgumentTypeError(
            f"format mm:ss attendu (secondes 00-59) : {text!r}"
        )
    minutes, seconds = int(match.group(1)), int(match.group(2))
    return float(minutes * 60 + seconds)


def resolve_analysis_window(
    debut: float | None,
    fin: float | None,
    video_duration: float,
) -> tuple[float, float]:
    """Bornes (debut, fin) de la partie analysee, en secondes dans la VOD."""
    if video_duration <= 0:
        raise MediaError("la duree de la video doit etre strictement positive")
    start = 0.0 if debut is None else float(debut)
    end = video_duration if fin is None else float(fin)
    if start < 0:
        raise MediaError("le debut d'analyse doit etre positif ou nul")
    if start >= video_duration:
        raise MediaError(
            f"le debut d'analyse ({format_mmss(start)}) est au-dela de la "
            f"duree de la VOD ({format_mmss(video_duration)})"
        )
    if end <= start:
        raise MediaError(
            f"la fin d'analyse ({format_mmss(end)}) doit etre posterieure "
            f"au debut ({format_mmss(start)})"
        )
    if end > video_duration + 1e-6:
        raise MediaError(
            f"la fin d'analyse ({format_mmss(end)}) depasse la duree de la "
            f"VOD ({format_mmss(video_duration)})"
        )
    return start, min(end, video_duration)


def decaler_clips(clips: list[Clip], offset: float) -> list[Clip]:
    """Ramene des clips relatifs a la zone analysee vers la VOD entiere."""
    if offset == 0:
        return list(clips)
    return [
        Clip(
            start=clip.start + offset,
            end=clip.end + offset,
            peak_time=clip.peak_time + offset,
            score=clip.score,
        )
        for clip in clips
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Detecte les pics sonores d'une VOD et decoupe des clips "
            "image et son synchronises."
        )
    )
    parser.add_argument("vod", help="chemin de la VOD a analyser")
    parser.add_argument(
        "--duree",
        type=_positive_float,
        default=30.0,
        metavar="S",
        help="duree de chaque clip en secondes (30 par defaut)",
    )
    parser.add_argument(
        "--nombre",
        type=_positive_int,
        default=10,
        metavar="N",
        help="nombre maximal de clips a produire (10 par defaut)",
    )
    parser.add_argument(
        "--piste-audio",
        type=_non_negative_int,
        default=0,
        metavar="N",
        help="numero de la piste audio a analyser (0 par defaut)",
    )
    parser.add_argument(
        "--passe-haut",
        type=_positive_float,
        default=None,
        metavar="HZ",
        help=(
            "filtre passe-haut (Hz) applique uniquement a l'analyse du volume, "
            "pas au son des clips (desactive par defaut)"
        ),
    )
    parser.add_argument(
        "--repartir",
        action="store_true",
        help=(
            "decoupe la VOD en 5 tranches egales et retient au plus "
            "nombre/5 meilleurs pics par tranche, sans chevauchement "
            "(desactive par defaut)"
        ),
    )
    parser.add_argument(
        "--accroche",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "choisit les clips parmi deux fois plus de candidats, selon leur "
            "volume et l'accroche de leur texte (whisper.cpp et Ollama ; "
            "desactive par defaut, ignore avec --repartir)"
        ),
    )
    parser.add_argument(
        "--filtrer-souffle",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "ecarte les pics dont la fenetre de 0,5 s est un souffle micro "
            "(centroide < 80 Hz et energie >= 250 Hz < 6 %%; actif par defaut, "
            "--no-filtrer-souffle pour desactiver)"
        ),
    )
    parser.add_argument(
        "--avant",
        type=_ratio,
        default=BEFORE_RATIO,
        metavar="0-1",
        help=(
            "part du clip placee avant le moment fort (2/3 par defaut : "
            "20 s avant et 10 s apres pour un clip de 30 s)"
        ),
    )
    parser.add_argument(
        "--ecart-min",
        type=_positive_float,
        default=MIN_EXCESS_ABOVE_MEDIAN_DB,
        metavar="DB",
        help=(
            "ecart minimal entre un moment fort et le volume habituel autour, "
            "en dB (6 par defaut ; plus petit = plus de moments retenus)"
        ),
    )
    parser.add_argument(
        "--debut",
        type=_mmss,
        default=0.0,
        metavar="MM:SS",
        help=(
            "debut de la partie analysee de la VOD, au format mm:ss "
            "(00:00 par defaut)"
        ),
    )
    parser.add_argument(
        "--fin",
        type=_mmss,
        default=None,
        metavar="MM:SS",
        help=(
            "fin de la partie analysee de la VOD, au format mm:ss "
            "(fin de la VOD par defaut)"
        ),
    )
    parser.add_argument(
        "--sortie",
        default="clips",
        metavar="DOSSIER",
        help="dossier de sortie des clips et de clips.csv (clips par defaut)",
    )
    return parser


def write_clips_csv(csv_path: Path, clips: list[Clip]) -> None:
    """Ecrit clips.csv avec les colonnes nom, debut, fin, pic, score."""
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_HEADER)
        for index, clip in enumerate(clips, start=1):
            writer.writerow(
                [
                    clip_filename(index),
                    f"{clip.start:.3f}",
                    f"{clip.end:.3f}",
                    f"{clip.peak_time:.3f}",
                    f"{clip.score:.2f}",
                ]
            )


def clip_filename(index: int) -> str:
    """Nom du fichier du clip numero ``index`` (a partir de 1)."""
    return f"clip_{index:02d}.mp4"


def run(
    vod: str | Path,
    *,
    duree: float = 30.0,
    nombre: int = 10,
    piste_audio: int = 0,
    sortie: str | Path = "clips",
    passe_haut: float | None = None,
    repartir: bool = False,
    filtrer_souffle: bool = True,
    debut: float = 0.0,
    fin: float | None = None,
    avant: float = BEFORE_RATIO,
    ecart_min: float = MIN_EXCESS_ABOVE_MEDIAN_DB,
    accroche: bool = False,
) -> list[Path]:
    """Execute le pipeline complet et renvoie les clips crees."""
    tools = find_ffmpeg_tools()
    media = probe_media(vod, tools)
    track = validate_audio_track(media, piste_audio)
    print(
        f"Fichier : {media.path.name} ({format_mmss(media.duration)}, "
        f"{media.duration:.2f} s)"
    )
    print(
        f"Piste audio : {track.audio_index} "
        f"(flux #{track.stream_index}, {track.codec_name}, "
        f"{track.channels} canal/canaux, {track.sample_rate} Hz)"
    )
    window_start, window_end = resolve_analysis_window(
        debut, fin, media.duration
    )
    window_duration = window_end - window_start
    print(
        f"Zone analysee : {format_mmss(window_start)}-{format_mmss(window_end)} "
        f"({window_duration:.2f} s)"
    )

    if accroche and repartir:
        print(
            "Choix selon le texte ignore : il ne fonctionne pas avec la "
            "repartition sur 5 tranches."
        )
        accroche = False
    max_candidats = nombre * choix_texte.FACTEUR_CANDIDATS if accroche else nombre

    signaler("son", part=0, minutes=window_duration / 60)
    if passe_haut is None:
        print("Analyse du volume...")
    else:
        print(
            f"Analyse du volume avec filtre passe-haut {passe_haut:g} Hz "
            "(analyse seulement, pas le son des clips)..."
        )
    # Avec le filtre souffle, le son sert deux fois : la VOD n'est lue qu'une fois.
    lire = volume_et_son if filtrer_souffle else extract_volume_curve
    lu = lire(
        media.path,
        piste_audio,
        tools=tools,
        highpass_hz=passe_haut,
        start=window_start,
        duration=window_duration,
        progression=suiveur("son"),
    )
    curve, audio = lu if filtrer_souffle else (lu, None)
    signaler("moments", part=0)
    print(f"Fenetres analysees : {len(curve)} ({curve.window_seconds:.1f} s)")

    if filtrer_souffle:
        peaks = find_peaks(
            curve.times, curve.levels, min_excess_db=ecart_min
        )
        kept_peaks, souffle_peaks = split_souffle_peaks(peaks, audio)
        del audio, lu  # plusieurs centaines de Mo pour une longue VOD
        print(
            f"Filtre souffle : {len(souffle_peaks)} pic(s) ecarte(s) "
            f"sur {len(peaks)}"
        )
        if repartir:
            clips = select_clips_per_slice(
                kept_peaks,
                video_duration=window_duration,
                clip_duration=duree,
                max_clips=nombre,
                before_ratio=avant,
            )
        else:
            clips = select_clips(
                kept_peaks,
                video_duration=window_duration,
                clip_duration=duree,
                max_clips=max_candidats,
                before_ratio=avant,
            )
    else:
        clips = plan_clips(
            curve.times,
            curve.levels,
            video_duration=window_duration,
            clip_duration=duree,
            max_clips=max_candidats,
            repartir=repartir,
            before_ratio=avant,
            min_excess_db=ecart_min,
        )
    clips = decaler_clips(clips, window_start)
    if accroche:
        clips = choix_texte.choisir(
            media.path, clips, nombre, piste_audio=piste_audio, tools=tools
        )
    output_dir = Path(sortie)
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / CSV_FILENAME

    if not clips:
        write_clips_csv(csv_path, clips)
        print("Aucun pic detecte : aucun clip produit.")
        print(f"Tableau ecrit : {csv_path}")
        return []

    @cache
    def encodeur() -> str:
        """Essayé seulement si l'image de la VOD ne peut pas être copiée."""
        choix = choose_video_encoder(tools)
        print(f"Encodeur video : {choix.name} ({choix.reason})")
        return choix.name

    print(f"{len(clips)} clip(s) a produire dans {output_dir} :")

    created: list[Path] = []
    for index, clip in enumerate(clips, start=1):
        output_path = output_dir / clip_filename(index)
        print(
            f"  [{index}/{len(clips)}] {output_path.name} "
            f"{format_mmss(clip.start)}-{format_mmss(clip.end)} "
            f"(pic {format_mmss(clip.peak_time)}, score {clip.score:.2f})"
        )
        signaler("decoupe", index=index, total=len(clips))
        cut_clip(
            media.path,
            output_path,
            clip.start,
            clip.duration,
            audio_index=piste_audio,
            encoder=encodeur,
            tools=tools,
        )
        created.append(output_path)

    signaler("decoupe", part=1)
    write_clips_csv(csv_path, clips)
    print(f"Tableau ecrit : {csv_path}")
    print(f"Termine : {len(created)} clip(s) cree(s).")
    return created


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run(
            args.vod,
            duree=args.duree,
            nombre=args.nombre,
            piste_audio=args.piste_audio,
            sortie=args.sortie,
            passe_haut=args.passe_haut,
            repartir=args.repartir,
            filtrer_souffle=args.filtrer_souffle,
            debut=args.debut,
            fin=args.fin,
            avant=args.avant,
            ecart_min=args.ecart_min,
            accroche=args.accroche,
        )
    except MediaError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Erreur disque : {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
