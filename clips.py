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
from pathlib import Path
import sys

from detection import (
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
from souffle import decode_analysis_audio, split_souffle_peaks

CSV_FILENAME = "clips.csv"
CSV_HEADER = ("nom", "debut", "fin", "score")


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
        "--sortie",
        default="clips",
        metavar="DOSSIER",
        help="dossier de sortie des clips et de clips.csv (clips par defaut)",
    )
    return parser


def write_clips_csv(csv_path: Path, clips: list[Clip]) -> None:
    """Ecrit clips.csv avec les colonnes nom, debut, fin, score."""
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_HEADER)
        for index, clip in enumerate(clips, start=1):
            writer.writerow(
                [
                    clip_filename(index),
                    f"{clip.start:.3f}",
                    f"{clip.end:.3f}",
                    f"{clip.score:.2f}",
                ]
            )


def clip_filename(index: int) -> str:
    """Nom du fichier du clip numero ``index`` (a partir de 1)."""
    return f"clip_{index:02d}.mp4"


def format_mmss(seconds: float) -> str:
    """Convertit des secondes en mm:ss."""
    total = max(0, int(seconds))
    minutes, remaining = divmod(total, 60)
    return f"{minutes:02d}:{remaining:02d}"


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

    if passe_haut is None:
        print("Analyse du volume...")
    else:
        print(
            f"Analyse du volume avec filtre passe-haut {passe_haut:g} Hz "
            "(analyse seulement, pas le son des clips)..."
        )
    curve = extract_volume_curve(
        media.path,
        piste_audio,
        tools=tools,
        highpass_hz=passe_haut,
    )
    print(f"Fenetres analysees : {len(curve)} ({curve.window_seconds:.1f} s)")

    if filtrer_souffle:
        peaks = find_peaks(curve.times, curve.levels)
        audio = decode_analysis_audio(
            media.path, piste_audio, tools=tools
        )
        kept_peaks, souffle_peaks = split_souffle_peaks(peaks, audio)
        print(
            f"Filtre souffle : {len(souffle_peaks)} pic(s) ecarte(s) "
            f"sur {len(peaks)}"
        )
        if repartir:
            clips = select_clips_per_slice(
                kept_peaks,
                video_duration=media.duration,
                clip_duration=duree,
                max_clips=nombre,
            )
        else:
            clips = select_clips(
                kept_peaks,
                video_duration=media.duration,
                clip_duration=duree,
                max_clips=nombre,
            )
    else:
        clips = plan_clips(
            curve.times,
            curve.levels,
            video_duration=media.duration,
            clip_duration=duree,
            max_clips=nombre,
            repartir=repartir,
        )
    output_dir = Path(sortie)
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / CSV_FILENAME

    if not clips:
        write_clips_csv(csv_path, clips)
        print("Aucun pic detecte : aucun clip produit.")
        print(f"Tableau ecrit : {csv_path}")
        return []

    encoder = choose_video_encoder(tools)
    print(f"Encodeur video : {encoder.name} ({encoder.reason})")
    print(f"{len(clips)} clip(s) a produire dans {output_dir} :")

    created: list[Path] = []
    for index, clip in enumerate(clips, start=1):
        output_path = output_dir / clip_filename(index)
        print(
            f"  [{index}/{len(clips)}] {output_path.name} "
            f"{format_mmss(clip.start)}-{format_mmss(clip.end)} "
            f"(pic {format_mmss(clip.peak_time)}, score {clip.score:.2f})"
        )
        cut_clip(
            media.path,
            output_path,
            clip.start,
            clip.duration,
            audio_index=piste_audio,
            encoder=encoder.name,
            tools=tools,
        )
        created.append(output_path)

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
