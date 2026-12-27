"""Tests du rangement des transcriptions en un dossier par clip."""

from __future__ import annotations

from pathlib import Path

import pytest

from organiser_transcripts import (
    organize_folder,
    organize_transcripts,
    organize_videos,
)


def test_range_srt_txt_et_json_dans_un_dossier_par_clip(tmp_path: Path) -> None:
    folder = tmp_path / "clips_filtre"
    folder.mkdir()
    (folder / "clip_01.srt").write_text("srt 1", encoding="utf-8")
    (folder / "clip_01.txt").write_text("txt 1", encoding="utf-8")
    (folder / "clip_01.json").write_text("{}", encoding="utf-8")
    (folder / "clip_02.srt").write_text("srt 2", encoding="utf-8")
    (folder / "clip_02.txt").write_text("txt 2", encoding="utf-8")
    (folder / "notes.md").write_text("a garder", encoding="utf-8")

    moved = organize_folder(folder)

    assert moved == 5
    assert (folder / "clip_01" / "clip_01.srt").read_text(encoding="utf-8") == "srt 1"
    assert (folder / "clip_01" / "clip_01.txt").read_text(encoding="utf-8") == "txt 1"
    assert (folder / "clip_01" / "clip_01.json").read_text(encoding="utf-8") == "{}"
    assert (folder / "clip_02" / "clip_02.srt").is_file()
    assert (folder / "clip_02" / "clip_02.txt").is_file()
    assert (folder / "notes.md").is_file()
    assert list(folder.glob("clip_*.*")) == []


def test_parcours_tous_les_dossiers_de_vod(tmp_path: Path) -> None:
    for name in ("clips_filtre", "clips_vod2_filtre"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "clip_01.srt").write_text("srt", encoding="utf-8")
        (folder / "clip_01.txt").write_text("txt", encoding="utf-8")

    moved = organize_transcripts(tmp_path)

    assert moved == 4
    assert (tmp_path / "clips_filtre" / "clip_01" / "clip_01.srt").is_file()
    assert (tmp_path / "clips_vod2_filtre" / "clip_01" / "clip_01.txt").is_file()


def test_relancer_l_organisation_ne_change_rien(tmp_path: Path) -> None:
    folder = tmp_path / "clips_filtre"
    folder.mkdir()
    (folder / "clip_01.srt").write_text("srt", encoding="utf-8")
    (folder / "clip_01.txt").write_text("txt", encoding="utf-8")
    organize_folder(folder)

    moved = organize_folder(folder)

    assert moved == 0
    assert (folder / "clip_01" / "clip_01.srt").is_file()
    assert (folder / "clip_01" / "clip_01.txt").is_file()


def test_refuse_d_ecraser_un_fichier_deja_present(tmp_path: Path) -> None:
    folder = tmp_path / "clips_filtre"
    folder.mkdir()
    (folder / "clip_01.srt").write_text("nouveau", encoding="utf-8")
    target_dir = folder / "clip_01"
    target_dir.mkdir()
    (target_dir / "clip_01.srt").write_text("ancien", encoding="utf-8")

    with pytest.raises(FileExistsError):
        organize_folder(folder)

    assert (folder / "clip_01.srt").read_text(encoding="utf-8") == "nouveau"


def test_dossier_racine_absent(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        organize_transcripts(tmp_path / "absent")


def _preparer_clip_avec_transcriptions(
    tmp_path: Path, nom_dossier: str = "clips_filtre", clip: str = "clip_01"
) -> Path:
    transcripts_root = tmp_path / "transcripts"
    transcript_dir = transcripts_root / nom_dossier / clip
    transcript_dir.mkdir(parents=True)
    (transcript_dir / f"{clip}.srt").write_text("srt", encoding="utf-8")
    (transcript_dir / f"{clip}.txt").write_text("txt", encoding="utf-8")
    clips_dir = tmp_path / nom_dossier
    clips_dir.mkdir()
    (clips_dir / f"{clip}.mp4").write_bytes(b"video")
    return transcripts_root


def test_range_le_mp4_dans_le_dossier_du_clip(tmp_path: Path) -> None:
    transcripts_root = _preparer_clip_avec_transcriptions(tmp_path)

    moved = organize_videos(transcripts_root, tmp_path)

    assert moved == 1
    target = transcripts_root / "clips_filtre" / "clip_01" / "clip_01.mp4"
    assert target.read_bytes() == b"video"
    assert (target.parent / "clip_01.srt").is_file()
    assert (target.parent / "clip_01.txt").is_file()
    assert not (tmp_path / "clips_filtre" / "clip_01.mp4").exists()


def test_mp4_sans_dossier_de_transcription_est_ignore(tmp_path: Path) -> None:
    transcripts_root = tmp_path / "transcripts"
    (transcripts_root / "clips_filtre").mkdir(parents=True)
    clips_dir = tmp_path / "clips_filtre"
    clips_dir.mkdir()
    (clips_dir / "clip_01.mp4").write_bytes(b"video")
    (clips_dir / "clip_02.mp4").write_bytes(b"video")

    moved = organize_videos(transcripts_root, tmp_path)

    assert moved == 0
    assert (clips_dir / "clip_01.mp4").is_file()
    assert (clips_dir / "clip_02.mp4").is_file()


def test_dossier_de_vod_sans_clips_mp4_est_ignore(tmp_path: Path) -> None:
    transcripts_root = tmp_path / "transcripts"
    transcript_dir = transcripts_root / "clips_filtre_large_v3_turbo" / "clip_01"
    transcript_dir.mkdir(parents=True)
    (transcript_dir / "clip_01.srt").write_text("srt", encoding="utf-8")
    clips_dir = tmp_path / "clips_filtre"
    clips_dir.mkdir()
    (clips_dir / "clip_01.mp4").write_bytes(b"video")

    moved = organize_videos(transcripts_root, tmp_path)

    assert moved == 0
    assert (clips_dir / "clip_01.mp4").is_file()


def test_relancer_le_rangement_des_mp4_ne_change_rien(tmp_path: Path) -> None:
    transcripts_root = _preparer_clip_avec_transcriptions(tmp_path)
    organize_videos(transcripts_root, tmp_path)

    moved = organize_videos(transcripts_root, tmp_path)

    assert moved == 0
    assert (transcripts_root / "clips_filtre" / "clip_01" / "clip_01.mp4").is_file()


def test_refuse_d_ecraser_un_mp4_deja_present(tmp_path: Path) -> None:
    transcripts_root = _preparer_clip_avec_transcriptions(tmp_path)
    target = transcripts_root / "clips_filtre" / "clip_01" / "clip_01.mp4"
    target.write_bytes(b"ancien")

    with pytest.raises(FileExistsError):
        organize_videos(transcripts_root, tmp_path)

    assert target.read_bytes() == b"ancien"
    assert (tmp_path / "clips_filtre" / "clip_01.mp4").read_bytes() == b"video"


def test_dossier_clips_absent(tmp_path: Path) -> None:
    transcripts_root = _preparer_clip_avec_transcriptions(tmp_path)

    with pytest.raises(FileNotFoundError):
        organize_videos(transcripts_root, tmp_path / "absent")
