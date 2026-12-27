"""Regroupe chaque clip (vidéo et transcriptions) dans son propre dossier.

Pour chaque dossier de VOD sous ``transcripts`` (par exemple
``transcripts/clips_filtre``), les fichiers ``clip_01.srt``, ``clip_01.txt``
et éventuellement ``clip_01.json`` sont déplacés dans
``transcripts/clips_filtre/clip_01/`` en conservant leur nom.

Le clip vidéo ``clips_filtre/clip_01.mp4`` est ensuite déplacé lui aussi dans
``transcripts/clips_filtre/clip_01/`` pour regrouper vidéo et transcriptions.
"""

from __future__ import annotations

from pathlib import Path

TRANSCRIPT_EXTENSIONS = ("srt", "txt", "json")
VIDEO_EXTENSION = "mp4"


def organize_folder(folder: Path) -> int:
    """Déplace les fichiers de transcription dans un dossier par clip."""
    moved = 0
    for extension in TRANSCRIPT_EXTENSIONS:
        for source in sorted(folder.glob(f"*.{extension}")):
            if not source.is_file():
                continue
            target_dir = folder / source.stem
            target_dir.mkdir(exist_ok=True)
            target = target_dir / source.name
            if target.exists():
                raise FileExistsError(f"Fichier déjà présent : {target}")
            source.replace(target)
            moved += 1
    return moved


def organize_transcripts(root: Path) -> int:
    """Range tous les dossiers de VOD sous ``root`` et renvoie le total déplacé."""
    if not root.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {root}")
    moved = 0
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        # Un dossier de clip déjà organisé contient des sous-dossiers, pas de
        # fichiers clip_*.srt directement : le parcours est donc sans effet.
        moved += organize_folder(folder)
    return moved


def organize_videos(transcripts_root: Path, clips_root: Path) -> int:
    """Déplace les clips ``.mp4`` dans le dossier du clip correspondant.

    Le dossier source est ``clips_root/<nom du dossier de VOD>`` : par exemple
    ``clips_filtre/clip_01.mp4`` va dans ``transcripts/clips_filtre/clip_01/``.
    Les dossiers de VOD sans dossier source ou sans transcription sont ignorés.
    """
    if not transcripts_root.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {transcripts_root}")
    if not clips_root.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {clips_root}")
    moved = 0
    for folder in sorted(path for path in transcripts_root.iterdir() if path.is_dir()):
        source_dir = clips_root / folder.name
        if not source_dir.is_dir():
            continue
        for source in sorted(source_dir.glob(f"clip_*.{VIDEO_EXTENSION}")):
            if not source.is_file():
                continue
            target_dir = folder / source.stem
            if not target_dir.is_dir():
                continue
            target = target_dir / source.name
            if target.exists():
                raise FileExistsError(f"Fichier déjà présent : {target}")
            source.replace(target)
            moved += 1
    return moved


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "Regroupe chaque clip (mp4, srt, txt, json) dans un dossier par clip "
            "(clip_01/clip_01.mp4, clip_01/clip_01.srt, ...)."
        )
    )
    parser.add_argument(
        "dossier",
        nargs="?",
        default="transcripts",
        help="dossier racine des transcriptions (transcripts par défaut)",
    )
    parser.add_argument(
        "--clips",
        default=None,
        help=(
            "dossier racine contenant les clips mp4 (par défaut le dossier "
            "parent du dossier des transcriptions)"
        ),
    )
    args = parser.parse_args(argv)
    transcripts_root = Path(args.dossier)
    clips_root = (
        Path(args.clips)
        if args.clips is not None
        else transcripts_root.resolve().parent
    )
    moved_transcripts = organize_transcripts(transcripts_root)
    moved_videos = organize_videos(transcripts_root, clips_root)
    print(
        f"{moved_transcripts} fichier(s) de transcription et "
        f"{moved_videos} clip(s) video range(s) dans un dossier par clip."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
