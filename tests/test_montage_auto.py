"""Tests du choix automatique du cadrage."""

from __future__ import annotations

from pathlib import Path
import subprocess

import numpy as np
import pytest

from media import FFmpegTools, MediaError, find_ffmpeg_tools
import montage_auto
from montage_auto import construire_plans, passages_grande_camera
from vertical import Plan

ROUGE, NOIR = (150, 20, 40), (10, 10, 10)


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(f"FFmpeg indisponible : {exc}")


def _video(chemin: Path, tools: FFmpegTools, filtre: str) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", filtre]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        + [str(chemin)],
        check=True,
    )
    return chemin


def test_passages_reperes_par_le_fond_rouge() -> None:
    couleurs = np.array([NOIR] * 20 + [ROUGE] * 30 + [NOIR] * 10, dtype=float)

    assert passages_grande_camera(couleurs) == [(2.0, 5.0)]
    assert passages_grande_camera(couleurs[:50]) == [(2.0, 5.0)]


@pytest.mark.parametrize(
    ("passages", "attendu"),
    [
        ([], [(0, "jeu-large")]),
        ([(5, 9)], [(0, "jeu-large"), (5, "camera-seule"), (9, "jeu-large")]),
        ([(0, 9)], [(0, "camera-seule"), (9, "jeu-large")]),
        ([(5, 30)], [(0, "jeu-large"), (5, "camera-seule")]),
        ([(5, 5.5)], [(0, "jeu-large")]),
        ([(0.4, 29.8)], [(0, "camera-seule")]),
        (
            [(5, 9), (9.3, 12)],
            [(0, "jeu-large"), (5, "camera-seule"), (12, "jeu-large")],
        ),
    ],
)
def test_plans_sans_changement_trop_bref(passages, attendu) -> None:
    plans = construire_plans(passages, "jeu-large", 30.0)

    assert [(plan.debut, plan.cadrage) for plan in plans] == attendu


@pytest.mark.parametrize(
    ("filtre", "attendu"),
    [
        # Terrain de foot, même avec une caméra : cadrage large.
        (
            "color=0x4a8a30:size=1920x1080:rate=10:duration=3,"
            "drawbox=32:470:352:198:gray:fill",
            [Plan(0, "jeu-large")],
        ),
        # Petite caméra sur un jeu sombre.
        (
            "color=0x101018:size=1920x1080:rate=10:duration=3,"
            "drawbox=32:470:352:198:gray:fill",
            [Plan(0, "camera-jeu")],
        ),
        # Ni terrain, ni caméra.
        (
            "color=0x101018:size=1920x1080:rate=10:duration=3",
            [Plan(0, "jeu-large")],
        ),
        # Grande caméra à partir de 3 s.
        (
            "color=0x101018:size=1920x1080:rate=10:duration=6,"
            "drawbox=32:470:352:198:gray:fill,"
            r"drawbox=0:0:1920:1080:0x961428:fill:enable='gte(t\,3)'",
            [Plan(0, "camera-jeu"), Plan(3, "camera-seule")],
        ),
    ],
)
def test_choix_du_cadrage(
    tmp_path: Path, tools: FFmpegTools, filtre: str, attendu: list[Plan]
) -> None:
    video = _video(tmp_path / "clip.mp4", tools, filtre)

    plans = montage_auto.choisir_montage(video, tools=tools).plans

    assert [plan.cadrage for plan in plans] == [plan.cadrage for plan in attendu]
    for plan, voulu in zip(plans, attendu):
        assert plan.debut == pytest.approx(voulu.debut, abs=0.15)


def test_un_clip_en_echec_n_empeche_pas_les_autres(
    tmp_path: Path, tools: FFmpegTools
) -> None:
    (tmp_path / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,0,3,1,1\nclip_02.mp4,3,6,4,1\n",
        encoding="utf-8",
    )
    casse = tmp_path / "clip_01" / "clip_01.mp4"
    casse.parent.mkdir()
    casse.write_bytes(b"CASSE")
    _video(
        tmp_path / "clip_02" / "clip_02.mp4",
        tools,
        "color=0x101018:size=1920x1080:rate=10:duration=1",
    )
    vus: list[tuple[int, int]] = []

    with pytest.raises(MediaError, match="1 vidéo.*sur 2 en échec.*clip_01"):
        montage_auto.creer_verticales(tmp_path, lambda *etat: vus.append(etat))

    assert vus == [(1, 2), (2, 2)]
    assert casse.read_bytes() == b"CASSE"
    assert (tmp_path / "clip_02" / "clip_02_vertical.mp4").is_file()
