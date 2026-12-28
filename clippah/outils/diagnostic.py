"""Diagnostic de la detection des pics sur une VOD.

Affiche la repartition des niveaux, applique le filtre des fenetres actives
(> P90 - 20 dB), puis compare quatre depassements de la mediane locale
(+6, +9, +12 et +15 dB), sans seuil de quartiles.

Pour chaque seuil : part de fenetres chaudes, nombre de pics et 10 clips
retenus sans chevauchement. Le script ne modifie pas la VOD et ne produit
aucun clip.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from detection import (  # noqa: E402
    LOCAL_HALF_WINDOW_SECONDS,
    Clip,
    Peak,
    find_peaks,
    hot_windows,
    select_clips,
)
from media import (  # noqa: E402
    MediaError,
    extract_volume_curve,
    find_ffmpeg_tools,
    probe_media,
    validate_audio_track,
)

ACTIVE_FILTER_MARGIN_DB = 20.0
"""Une fenetre est active si son niveau depasse P90 - 20 dB."""

MEDIAN_THRESHOLDS_DB = (6.0, 9.0, 12.0, 15.0)
"""Ecarts au-dessus de la mediane locale testes par le diagnostic."""

DIAGNOSTIC_CLIP_DURATION_SECONDS = 30.0
DIAGNOSTIC_CLIP_COUNT = 10

DISPLAY_QUANTILES = (
    ("P10", 0.10),
    ("P25", 0.25),
    ("P50", 0.50),
    ("P75", 0.75),
    ("P90", 0.90),
    ("P99", 0.99),
)


def format_mmss(seconds: float) -> str:
    """Convertit des secondes en mm:ss (partie entiere)."""
    total = max(0, int(seconds))
    minutes, remaining = divmod(total, 60)
    return f"{minutes:02d}:{remaining:02d}"


def percentile_linear(sorted_values: list[float], fraction: float) -> float:
    """Quantile d'une liste triee, par interpolation lineaire."""
    if not sorted_values:
        raise ValueError("liste vide")
    position = (len(sorted_values) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return (
        sorted_values[lower] * (1.0 - weight)
        + sorted_values[upper] * weight
    )


def print_distribution(levels: tuple[float, ...]) -> tuple[float, int]:
    """Affiche les quantiles et la part de fenetres tres faibles.

    Renvoie le seuil actif et le nombre de fenetres actives.
    """
    finite = sorted(level for level in levels if math.isfinite(level))
    if not finite:
        raise MediaError("Aucune valeur de volume finie a analyser.")

    total = len(levels)
    non_finite = total - len(finite)
    p90 = percentile_linear(finite, 0.90)
    active_threshold = p90 - ACTIVE_FILTER_MARGIN_DB
    very_low = sum(1 for level in finite if level <= active_threshold)
    active = sum(1 for level in finite if level > active_threshold)

    print()
    print("=== Repartition des niveaux (dBFS) ===")
    print(f"Fenetres : {total} (dont {non_finite} non finies / -inf)")
    quantile_text = "  ".join(
        f"{name}={percentile_linear(finite, fraction):.2f}"
        for name, fraction in DISPLAY_QUANTILES
    )
    print(f"{quantile_text}")
    print(f"Minimum={finite[0]:.2f}  Maximum={finite[-1]:.2f}")
    print(
        f"Seuil actif (P90 - {ACTIVE_FILTER_MARGIN_DB:.0f} dB) : "
        f"{active_threshold:.2f} dBFS"
    )
    print(
        f"Fenetres tres faibles (<= seuil actif) : "
        f"{very_low} / {total} ({100.0 * very_low / total:.2f} %)"
    )
    print(
        f"Fenetres actives (> seuil actif) : "
        f"{active} / {total} ({100.0 * active / total:.2f} %)"
    )
    return active_threshold, active


def print_rule_report(
    threshold_db: float,
    times: tuple[float, ...],
    levels: tuple[float, ...],
    active_count: int,
    video_duration: float,
) -> None:
    hot = hot_windows(
        times,
        levels,
        min_excess_db=threshold_db,
    )
    peaks: list[Peak] = find_peaks(
        times,
        levels,
        min_excess_db=threshold_db,
    )
    clips: list[Clip] = select_clips(
        peaks,
        video_duration=video_duration,
        clip_duration=DIAGNOSTIC_CLIP_DURATION_SECONDS,
        max_clips=DIAGNOSTIC_CLIP_COUNT,
    )
    total = len(times)
    hot_count = sum(hot)

    print()
    print(
        f"=== Mediane locale + {threshold_db:.0f} dB "
        "(sans seuil de quartiles, filtre actif P90 - 20 dB) ==="
    )
    print(
        f"Fenetres chaudes : {hot_count} / {total} "
        f"({100.0 * hot_count / total:.2f} % du total, "
        f"{100.0 * hot_count / active_count:.2f} % des actives)"
    )
    print(f"Pics : {len(peaks)}")
    print(
        f"{len(clips)} clip(s) retenu(s) "
        f"(duree {DIAGNOSTIC_CLIP_DURATION_SECONDS:.0f} s, "
        "sans chevauchement, tries par debut) :"
    )
    if not clips:
        print("  (aucun clip)")
        return

    print("  #  debut   fin     pic     score")
    for index, clip in enumerate(clips, start=1):
        print(
            f"  {index:>2}  {format_mmss(clip.start)}  "
            f"{format_mmss(clip.end)}  {format_mmss(clip.peak_time)}  "
            f"{clip.score:>6.2f}"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Affiche la repartition des niveaux et compare plusieurs "
            "depassements de la mediane locale apres filtre des fenetres "
            "actives."
        )
    )
    parser.add_argument("vod", help="chemin de la VOD a analyser")
    parser.add_argument(
        "--piste-audio",
        type=int,
        default=0,
        metavar="N",
        help="numero de la piste audio a analyser (0 par defaut)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        tools = find_ffmpeg_tools()
        media = probe_media(args.vod, tools)
        track = validate_audio_track(media, args.piste_audio)
        print(f"Fichier : {media.path.name}")
        print(
            f"Duree : {format_mmss(media.duration)} "
            f"({media.duration:.2f} s)"
        )
        print(
            f"Piste audio analysee : {track.audio_index} "
            f"(flux #{track.stream_index}, {track.codec_name}, "
            f"{track.channels} canal/canaux, {track.sample_rate} Hz)"
        )
        print("Analyse du volume en cours...")
        curve = extract_volume_curve(
            media.path,
            audio_index=args.piste_audio,
            tools=tools,
        )
        print(
            f"Fenetres analysees : {len(curve)} "
            f"(fenetre {curve.window_seconds:.1f} s, "
            f"contexte +/- {LOCAL_HALF_WINDOW_SECONDS:.0f} s)"
        )

        _active_threshold, active_count = print_distribution(curve.levels)
        if active_count == 0:
            raise MediaError("Aucune fenetre active a analyser.")

        for threshold_db in MEDIAN_THRESHOLDS_DB:
            print_rule_report(
                threshold_db,
                curve.times,
                curve.levels,
                active_count,
                media.duration,
            )
    except MediaError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
