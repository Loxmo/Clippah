"""Tests des coupes, titres, musiques et réglages de découpe."""

from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

import clips
import generation
import interface
from media import FFmpegTools, MediaError, find_ffmpeg_tools, probe_media
from parametres import DEFAUTS, Parametres
from sous_titres import Caption
import vertical
from vertical import Montage, Outro, Plan, passages_gardes, temps_monte


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(str(exc))


@pytest.fixture
def client(tmp_path: Path):
    return interface.create_app(
        tmp_path / "clips", tmp_path / "choix.csv"
    ).test_client()


def _musique(chemin: Path, tools: FFmpegTools, frequence: int = 200) -> Path:
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
        + ["-i", f"sine=frequency={frequence}:duration=0.7", str(chemin)],
        check=True,
    )
    return chemin


def _volume(video: Path, debut: float, tools: FFmpegTools) -> float:
    resultat = subprocess.run(
        [tools.ffmpeg, "-hide_banner", "-nostdin", "-ss", str(debut), "-t", "0.3"]
        + ["-i", str(video), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    ligne = next(li for li in resultat.stderr.splitlines() if "mean_volume" in li)
    return float(ligne.split("mean_volume:")[1].split()[0])


@pytest.mark.parametrize(
    ("coupes", "gardes"),
    [
        ((), [(0, 10)]),
        (((0, 2), (9, 10)), [(2, 9)]),
        (((3, 5), (4, 6)), [(0, 3), (6, 10)]),
        (((3, 8), (4, 5)), [(0, 3), (8, 10)]),
        (((0, 10),), []),
    ],
)
def test_passages_gardes(coupes, gardes) -> None:
    assert passages_gardes(coupes, 10) == gardes
    assert temps_monte(10, coupes) == pytest.approx(sum(b - a for a, b in gardes))


def test_textes_suivent_les_coupes() -> None:
    montage = Montage(
        (Plan(0, "jeu-large"),),
        coupes=((2, 4),),
        titres=(Caption(0, 3, "Mon titre"),),
    )
    captions = [Caption(1, 5, "a"), Caption(2.5, 3.5, "retiré"), Caption(6, 7, "b")]

    ass = vertical.construire_ass(captions, montage.plans, montage=montage)

    evenements = [li for li in ass.splitlines() if li.startswith("Dialogue")]
    assert [li.split(",")[1:4] for li in evenements] == [
        ["0:00:01.00", "0:00:03.00", "Texte"],
        ["0:00:04.00", "0:00:05.00", "Texte"],
        ["0:00:00.00", "0:00:02.00", "Titre"],
    ]


@pytest.mark.parametrize("son", [True, False])
def test_video_montee(tmp_path: Path, tools: FFmpegTools, son: bool) -> None:
    clip = tmp_path / "clip.mp4"
    commande = [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
    commande += ["-i", "color=green:size=1920x1080:rate=30:duration=4"]
    if son:
        commande += ["-f", "lavfi", "-i", "sine=frequency=800:duration=4"]
    commande += ["-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(clip)]
    subprocess.run(commande, check=True)

    sortie = vertical.creer_vertical(
        clip,
        tmp_path / "vertical.mp4",
        Montage(
            (Plan(0, "jeu-plein"), Plan(2, "jeu-large")),
            coupes=((0, 0.5), (1.5, 2.5)),
            titres=(Caption(0, 4, "Titre"),),
            musique=_musique(tmp_path / "musique.wav", tools),
            volume_musique=0.5,
        ),
        outro=Outro(texte="Fin", duree=1),
        encodeur="libx264",
        tools=tools,
    )

    # 4 s moins 1,5 s de coupes, plus 1 s d'écran de fin.
    media = probe_media(sortie, tools)
    assert media.duration == pytest.approx(3.5, abs=0.12)
    assert len(media.audio_streams) == 1
    # La musique tourne en boucle jusque sous l'écran de fin.
    assert _volume(sortie, 2.55, tools) > -45


def test_musique_absente(tmp_path: Path, tools: FFmpegTools) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
        + ["-i", "color=green:size=1920x1080:rate=10:duration=1", str(clip)],
        check=True,
    )
    montage = Montage((Plan(0, "jeu-large"),), musique=tmp_path / "perdue.mp3")
    with pytest.raises(MediaError, match="perdue.mp3"):
        vertical.creer_vertical(clip, tmp_path / "v.mp4", montage, tools=tools)


def test_ajouter_une_musique(client, tmp_path: Path, tools: FFmpegTools) -> None:
    contenu = _musique(tmp_path / "essai.wav", tools).read_bytes()

    donnees = client.post("/api/musiques/Mon%20son%20%231.wav", data=contenu).get_json()
    assert donnees["ajoutee"] == "Mon son _1.wav"
    assert client.get("/api/musiques").get_json() == {"musiques": ["Mon son _1.wav"]}
    assert client.get("/media-musique/Mon son _1.wav").data == contenu
    assert client.get("/media-musique/parametres.json").status_code == 404

    for nom, corps in (
        ("Mon%20son%20%231.wav", contenu),
        ("texte.txt", b"a"),
        ("casse.mp3", b"rien"),
    ):
        assert client.post(f"/api/musiques/{nom}", data=corps).status_code == 400
    assert client.get("/api/musiques").get_json()["musiques"] == ["Mon son _1.wav"]


def test_reglages_de_decoupe_transmis_a_clips_py(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path / "parametres")
    manager = generation.GenerationManager(tmp_path, parametres=parametres)

    def options() -> list[str]:
        commande = manager._commande("vod.mp4", tmp_path, 0, None, 10, False)
        return commande[commande.index("--debut") + 2 :]

    assert options() == []
    parametres.enregistrer(
        {
            "decoupe": {
                "duree": 45,
                "avant": 0.5,
                "ecart_min": 4,
                "filtrer_souffle": False,
            }
        }
    )
    attendu = ["--duree", "45", "--avant", "0.5", "--ecart-min", "4"]
    assert options() == [*attendu, "--no-filtrer-souffle"]
    args = clips.build_parser().parse_args(["vod.mp4", *options()])
    assert (args.duree, args.avant, args.ecart_min) == (45, 0.5, 4)
    # Les autres parties n'ont pas bougé.
    assert parametres.lire()["video"] == DEFAUTS["video"]


@pytest.mark.parametrize(
    "partie",
    [
        {"decoupe": {"duree": 500}},
        {"decoupe": {"nombre": 2.5}},
        {"decoupe": {"repartir": "oui"}},
        {"decoupe": []},
        {"video": {"camera": [0, 0, 10, 10]}},
        {"video": {"camera": [1800, 0, 400, 300]}},
        {"video": {"taille_texte": 500}},
    ],
)
def test_reglages_refuses(client, partie: dict) -> None:
    assert client.post("/api/parametres", json=partie).status_code == 400


def test_nouvelle_vod_reprend_les_reglages(client) -> None:
    client.post("/api/parametres", json={"decoupe": {"nombre": 7, "repartir": True}})
    html = client.get("/nouvelle-vod").get_data(as_text=True)
    assert 'value="7"' in html
    assert 'id="repartir" type="checkbox" checked' in html
