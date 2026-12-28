"""Tests du choix automatique du cadrage."""

from __future__ import annotations

from pathlib import Path
import subprocess

import numpy as np
import pytest

from media import FFmpegTools, MediaError, find_ffmpeg_tools
import montage_auto
from montage_auto import Passage, construire_plans, suivre_etats
from vertical import Plan

FOND = "color=0x101018:size=1920x1080:rate=10:duration="
PETITE = "drawbox=32:470:352:198:gray:fill"
SCENE = "drawbox=0:0:1920:1080:0x961428:fill,drawbox=0:297:1148:630:gray:fill"


def _de(filtre: str, debut: float, fin: float) -> str:
    """Limite les dessins de ``filtre`` à une partie du clip."""
    quand = rf":enable='gte(t\,{debut})*lt(t\,{fin})'"
    return ",".join(dessin + quand for dessin in filtre.split(","))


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


def _signal(*morceaux: tuple[int, float]) -> np.ndarray:
    return np.concatenate([np.full(nombre, valeur) for nombre, valeur in morceaux])


def test_etats_suivis_sans_clignotement() -> None:
    # Petite caméra, deux images ratées, passage douteux, puis grande caméra.
    petite = _signal((20, 0.4), (2, -0.5), (18, 0.4), (10, 0.0), (30, -0.5))
    grande = _signal((50, -0.6), (30, 0.3))

    assert suivre_etats(petite, grande) == [
        Passage(0.0, 5.0, "petite"),
        Passage(5.0, 8.0, "grande"),
    ]


def test_plans_quand_la_petite_camera_va_et_vient() -> None:
    jeu = [Plan(0, "camera-jeu"), Plan(8, "jeu-large"), Plan(20, "camera-jeu")]

    plans = construire_plans([(4, 6), (12, 15)], jeu, 30.0)

    assert [(plan.debut, plan.cadrage) for plan in plans] == [
        (0, "camera-jeu"),
        (4, "camera-seule"),
        (6, "camera-jeu"),
        (8, "jeu-large"),
        (12, "camera-seule"),
        (15, "jeu-large"),
        (20, "camera-jeu"),
    ]
    # Une petite caméra coupée moins d'une seconde ne change rien.
    bref = [Plan(0, "camera-jeu"), Plan(8, "jeu-large"), Plan(8.6, "camera-jeu")]
    assert construire_plans([], bref, 30.0) == (Plan(0, "camera-jeu"),)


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
            f"{FOND}6,{PETITE},{_de(SCENE, 3, 9)}",
            [Plan(0, "camera-jeu"), Plan(3, "camera-seule")],
        ),
        # Aller-retour, puis la petite caméra est coupée.
        (
            f"{FOND}9,{_de(PETITE, 0, 7)},{_de(SCENE, 2, 5)}",
            [
                Plan(0, "camera-jeu"),
                Plan(2, "camera-seule"),
                Plan(5, "camera-jeu"),
                Plan(7, "jeu-large"),
            ],
        ),
        # Grande caméra sur un autre fond que le rouge.
        (
            f"{FOND}3,drawbox=0:297:1148:630:gray:fill",
            [Plan(0, "camera-seule")],
        ),
        # Fond rouge, une vidéo partagée cache le bord haut de la caméra.
        (
            f"{FOND}3,{SCENE},drawbox=560:200:900:300:white:fill",
            [Plan(0, "camera-seule")],
        ),
        # Écran rouge du jeu : aucune caméra.
        (
            "color=0x961428:size=1920x1080:rate=10:duration=3",
            [Plan(0, "jeu-large")],
        ),
        # Webcam en panne : une image noire avec un petit dessin.
        (
            "color=0x406080:size=1920x1080:rate=10:duration=3,"
            "drawbox=32:470:352:198:black:fill,drawbox=195:550:20:30:white:2",
            [Plan(0, "jeu-large")],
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
