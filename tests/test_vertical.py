"""Tests des vidéos verticales."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from media import FFmpegTools, MediaError, find_ffmpeg_tools
from sous_titres import Caption
import vertical
from vertical import Montage, Plan, Reglages, Zone

REGLAGES = Reglages(
    camera=Zone(32, 470, 352, 198), grande_camera=Zone(0, 297, 1148, 630)
)


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(f"FFmpeg indisponible : {exc}")


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory, tools: FFmpegTools) -> Path:
    chemin = tmp_path_factory.mktemp("vertical") / "clip_01.mp4"
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y"]
        + ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=2"]
        + ["-f", "lavfi", "-i", "sine=sample_rate=48000:duration=2"]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        + ["-c:a", "aac", str(chemin)],
        check=True,
    )
    return chemin


def test_video_verticale_avec_changement_de_cadrage(
    clip: Path, tmp_path: Path, tools: FFmpegTools
) -> None:
    avant = clip.read_bytes()
    plans = tuple(
        Plan(index * 0.4, cadrage) for index, cadrage in enumerate(vertical.CADRAGES)
    )
    sortie = vertical.creer_vertical(
        clip,
        tmp_path / "clip_01_vertical.mp4",
        Montage(plans, REGLAGES),
        [Caption(0.2, 1.8, "Bonjour {tout} le monde")],
        encodeur="libx264",
        tools=tools,
    )

    resultat = subprocess.run(
        [tools.ffprobe, "-v", "error", "-show_streams", "-of", "json", str(sortie)],
        capture_output=True,
        check=True,
    )
    video, audio = json.loads(resultat.stdout)["streams"]
    assert (video["width"], video["height"]) == (1080, 1920)
    assert int(video["nb_frames"]) == 60
    assert audio["codec_type"] == "audio"
    assert clip.read_bytes() == avant
    assert [fichier.name for fichier in tmp_path.iterdir()] == [sortie.name]


def test_echec_conserve_la_video_precedente(
    clip: Path, tmp_path: Path, tools: FFmpegTools
) -> None:
    sortie = tmp_path / "clip_01_vertical.mp4"
    sortie.write_bytes(b"ANCIENNE")

    with pytest.raises(MediaError, match="Échec"):
        vertical.creer_vertical(
            clip,
            sortie,
            Montage((Plan(0, "jeu-plein"),)),
            encodeur="encodeur-absent",
            tools=tools,
        )
    assert sortie.read_bytes() == b"ANCIENNE"
    with pytest.raises(MediaError, match="remplacer le clip"):
        vertical.creer_vertical(
            clip, clip, Montage((Plan(0, "jeu-plein"),)), tools=tools
        )


@pytest.mark.parametrize(
    ("plans", "message"),
    [
        ((Plan(1, "jeu-large"),), "commencer à 0"),
        ((Plan(0, "jeu-large"), Plan(0, "jeu-plein")), "se suivre"),
        ((Plan(0, "autre"),), "inconnu"),
        ((Plan(0, "camera-jeu"),), "caméra manquante"),
        ((Plan(0, "camera-seule"),), "grande caméra manquante"),
    ],
)
def test_montage_invalide(plans: tuple[Plan, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Montage(plans)


def test_zone_hors_de_l_image() -> None:
    with pytest.raises(ValueError, match="hors de l'image"):
        Zone(1800, 0, 352, 198)


def test_textes_courts_sans_perte_de_mot() -> None:
    texte = "Oh vas-y, j'ai eu autant de joueurs de la surface gros."

    captions = vertical.decouper_captions([Caption(1.0, 5.0, texte)])

    assert " ".join(caption.text for caption in captions).split() == texte.split()
    for caption in captions:
        lignes = caption.text.split("\n")
        assert len(lignes) <= 2
        assert all(len(ligne) <= vertical.CARACTERES_PAR_LIGNE for ligne in lignes)
    assert captions[0].start == 1.0
    assert captions[-1].end == pytest.approx(5.0)


def test_texte_suit_le_cadrage_et_ne_contient_pas_de_commande() -> None:
    plans = (Plan(0, "camera-jeu"), Plan(2, "camera-seule"))

    ass = vertical.construire_ass([Caption(1, 3, r"a{\b1}")], plans)

    evenements = [ligne for ligne in ass.splitlines() if ligne.startswith("Dialogue")]
    assert len(evenements) == 2
    assert "0:00:01.00,0:00:02.00" in evenements[0]
    assert str(vertical.HAUTEUR_TEXTE["camera-seule"]) in evenements[1]
    assert all(ligne.endswith("a(/b1)") for ligne in evenements)


def test_lire_srt(tmp_path: Path) -> None:
    srt = tmp_path / "clip.srt"
    srt.write_bytes(
        b"1\r\n00:00:01,500 --> 00:00:02,000\r\nun\r\ndeux\r\n\r\n"
        b"2\r\n00:00:03,000 --> 00:00:03,000\r\nvide\r\n"
    )

    assert vertical.lire_srt(srt) == [Caption(1.5, 2.0, "un deux")]


def test_sous_titres_absents_signales(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"VIDEO")

    assert vertical.main([str(clip)]) == 1
    assert "Sous-titres introuvables" in capsys.readouterr().err


@pytest.mark.parametrize(
    "taille", ["1280x720", "3840x2160", "640x480", "608x1080", "2560x1080"]
)
def test_autre_taille_que_1080p_tient_entiere(
    tmp_path: Path, tools: FFmpegTools, taille: str
) -> None:
    source = tmp_path / "clip_01.mp4"
    subprocess.run(
        # Rouge à gauche, bleu à droite : les deux doivent rester visibles.
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
        + ["-i", f"color=red:s={taille}:r=10:d=1,drawbox=iw/2:0:iw/2:ih:blue:fill"]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        + [str(source)],
        check=True,
    )
    sortie = vertical.creer_vertical(
        source,
        tmp_path / "vertical.mp4",
        Montage((Plan(0, "jeu-large"),), REGLAGES),
        encodeur="libx264",
        tools=tools,
    )
    image = subprocess.run(
        [tools.ffmpeg, "-v", "error", "-i", str(sortie), "-frames:v", "1"]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    assert len(image) == 1080 * 1920 * 3
    ligne = (vertical.HAUT_JEU_LARGE + 405) * 1080
    gauche, droite = (image[(ligne + x) * 3 :][:3] for x in (480, 600))
    assert gauche[0] > 150 and gauche[2] < 100
    assert droite[2] > 150 and droite[0] < 100
