"""Tests des clips ajoutés à un montage : ordre, zooms, sons et vidéo créée."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import subprocess

import pytest

import bande
import effets
from effets import Effet
from interface import create_app
from media import FFmpegTools, MediaError, find_ffmpeg_tools, probe_media
import montage_fichier
import ordre
from parametres import Parametres
from sous_titres import Caption
from vertical import Montage, Plan, creer_vertical
import voix

URL = "/api/export/vod1/60.000/62.000"


def test_coupes_et_place_d_un_element() -> None:
    passages = ((4.0, 6.0), (0.0, 2.0))
    assert ordre.duree_totale(passages) == 4
    assert ordre.coupes_de(passages, 8) == ((2.0, 4.0), (6.0, 8))
    assert ordre.placer(passages, 5, 5.5) == 1
    assert ordre.placer(passages, 0.5, 1) == 2.5
    # Le début est coupé : l'élément commence avec la suite qu'il recouvre.
    assert ordre.placer(passages, 3, 5) == 0
    assert ordre.placer(passages, 2.5, 3) is None


def test_montage_ancien_garde_ses_coupes() -> None:
    assert ordre.passages_actuels(None, ((1.0, 2.0),), 5.0) == ((0.0, 1.0), (2.0, 5.0))
    assert ordre.passages_actuels(((3.0, 4.0),), (), 5.0) == ((3.0, 4.0),)


def test_assembler_deplace_tout_avec_les_clips() -> None:
    montage = Montage(
        (Plan(0, "jeu-large"), Plan(4, "jeu-plein")),
        titres=(Caption(4.5, 5.5, "Titre"),),
        zooms=(Effet("coup", 1, 0.5),),
        sons=(Effet("ding", 7, 1),),
        passages=((4.0, 6.0), (0.0, 2.0)),
    )
    monte, captions = ordre.assembler(
        montage, (Caption(0.5, 3, "coupé à 2"), Caption(5, 5.5, "premier"))
    )
    assert monte.plans == (Plan(0, "jeu-plein"), Plan(2, "jeu-large"))
    assert monte.titres == (Caption(0.5, 1.5, "Titre"),)
    assert monte.zooms == (Effet("coup", 3, 0.5),)
    assert monte.sons == ()  # son moment n'est plus dans la vidéo
    assert captions == (Caption(1, 1.5, "premier"), Caption(2.5, 4, "coupé à 2"))


def test_voix_du_debut_reste_au_debut() -> None:
    montage = Montage((Plan(0, "jeu-large"),), passages=((4.0, 6.0), (0.0, 2.0)))
    for debut, attendu in ((0.0, 0.0), (1.0, 3.0), (5.0, 1.0)):
        suivie = replace(montage, voix=voix.Voix("Regarde", debut=debut))
        assert ordre.assembler(suivie, ())[0].voix.debut == attendu


@pytest.mark.parametrize("sorte", effets.SONS)
def test_sons_calcules(sorte: str) -> None:
    son = effets.son_wav(sorte)
    assert son[:4] == b"RIFF"
    assert len(son) == 44 + 2 * int(effets.DUREES_SONS[sorte] * 48000)


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(str(exc))


def _video(
    tools: FFmpegTools, sortie: Path, couleur: str, taille: str, duree: float, son: int
) -> Path:
    commande = [
        tools.ffmpeg, "-v", "error", "-y",
        "-f", "lavfi", "-i", f"color={couleur}:size={taille}:rate=30:duration={duree}",
    ]  # fmt: skip
    if son:
        commande += ["-f", "lavfi", "-i", f"sine=frequency={son}:duration={duree}"]
    subprocess.run(
        [*commande, "-c:v", "libx264", "-preset", "ultrafast", str(sortie)], check=True
    )
    return sortie


def _couleur(tools: FFmpegTools, video: Path, instant: float) -> tuple[int, ...]:
    pixel = subprocess.run(
        [
            tools.ffmpeg, "-v", "error", "-ss", str(instant), "-i", str(video),
            "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return tuple(pixel)


def _volume(tools: FFmpegTools, video: Path, debut: float, duree: float) -> float:
    sortie = subprocess.run(
        [
            tools.ffmpeg, "-hide_banner", "-ss", str(debut), "-t", str(duree),
            "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-",
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stderr  # fmt: skip
    return float(sortie.split("mean_volume: ")[1].split(" dB")[0])


def _durees(tools: FFmpegTools, video: Path) -> tuple[float, float]:
    sortie = subprocess.run(
        [tools.ffprobe, "-v", "error", "-show_entries", "stream=codec_type,duration",
         "-of", "json", str(video)],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    durees = {f["codec_type"]: float(f["duration"]) for f in json.loads(sortie)["streams"]}
    return durees["video"], durees["audio"]


@pytest.mark.parametrize("son", [440, 0])
def test_video_creee_dans_l_ordre_choisi(
    tools: FFmpegTools, tmp_path: Path, son: int
) -> None:
    rouge = _video(tools, tmp_path / "rouge.mp4", "red", "1920x1080", 3, son)
    bleu = _video(tools, tmp_path / "bleu.mp4", "blue", "1920x1080", 3, son)
    tout = tmp_path / "tout.mp4"
    bande._assembler((rouge, bleu), tout, tools)
    sortie = creer_vertical(
        tout,
        tmp_path / "sortie.mp4",
        Montage(
            (Plan(0, "jeu-plein"),),
            zooms=tuple(
                Effet(sorte, debut, 0.5)
                for debut, sorte in ((3.5, "coup"), (4.2, "lent"), (0.3, "secousse"))
            ),
            sons=(Effet("bip", 3.0, 0.5),),
            passages=((3.0, 5.0), (0.0, 1.0), (4.5, 5.0)),
        ),
        (Caption(0.1, 0.9, "Bonjour"),),
        encodeur="libx264",
        tools=tools,
    )
    image, audio = _durees(tools, sortie)
    assert image == pytest.approx(3.5, abs=0.04)
    assert audio == pytest.approx(3.5, abs=0.06)
    bleus = [_couleur(tools, sortie, instant) for instant in (0.1, 1.0, 1.9, 3.1)]
    assert all(b > 150 and r < 60 for r, _, b in bleus)
    assert _couleur(tools, sortie, 2.1)[0] > 150
    if not son:
        assert _volume(tools, sortie, 0, 0.4) > -35
        assert _volume(tools, sortie, 1, 1) < -80


@pytest.fixture
def client(tmp_path: Path, tools: FFmpegTools):
    dossier = tmp_path / "clips" / "vod1"
    for nom, couleur in (("clip_01", "red"), ("clip_02", "blue")):
        (dossier / nom).mkdir(parents=True)
        _video(tools, dossier / nom / f"{nom}.mp4", couleur, "1920x1080", 2, 440)
        (dossier / nom / f"{nom}.srt").write_text(
            f"1\n00:00:00,100 --> 00:00:01,000\n{nom}\n", encoding="utf-8"
        )
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,62,61,9\nclip_02.mp4,70,72,71,8\n",
        encoding="utf-8",
    )
    app = create_app(tmp_path / "clips", tmp_path / "choix.csv")
    app.extensions["choice_store"].set("vod1", 60, 62, "garder")
    app.extensions["choice_store"].set("vod1", 70, 72, "garder")
    return app.test_client()


def test_ajouter_des_clips_puis_enregistrer(
    client, tmp_path: Path, tools: FFmpegTools
) -> None:
    clip = tmp_path / "clips" / "vod1" / "clip_01" / "clip_01.mp4"
    autre = tmp_path / "clips" / "vod1" / "clip_02" / "clip_02.mp4"
    avant = clip.read_bytes(), autre.read_bytes()
    depart = client.get(URL).get_json()
    assert [p["fin"] for p in depart["passages"]] == [depart["duree"]]
    cles = [c["cle"] for c in client.get("/api/export").get_json()["clips"]]

    reponse = client.post(f"{URL}/clips", json={"cle": cles[1]})
    assert reponse.status_code == 200, reponse.get_json()
    montage = reponse.get_json()
    assert montage["duree"] == pytest.approx(4, abs=0.1)
    assert [a["nom"] for a in montage["ajouts"]] == ["clip_02"]
    # Le clip attend d'être glissé dans la vidéo : elle n'a pas changé.
    assert len(montage["passages"]) == 1
    assert montage["passages"][0]["fin"] == pytest.approx(2, abs=0.05)
    assert [t["texte"] for t in montage["sous_titres"]] == ["clip_01", "clip_02"]
    assert montage["sous_titres"][1]["debut"] == pytest.approx(2.1, abs=0.05)
    assert client.get(montage["source_url"]).status_code == 200

    portrait = _video(tools, tmp_path / "moi.mp4", "green", "720x1280", 1.5, 0)
    reponse = client.post(f"{URL}/fichiers/moi.mp4", data=portrait.read_bytes())
    assert reponse.status_code == 200, reponse.get_json()
    montage = reponse.get_json()
    assert [a["nom"] for a in montage["ajouts"]] == ["clip_02", "moi"]
    assert montage["plans"][-1]["cadrage"] == "plein-centre"
    assert {f.name for f in clip.parent.iterdir()} == {
        "clip_01.mp4",
        "clip_01.srt",
        "clip_01.bande2.mp4",
        montage_fichier.chemin(clip).name,
    }

    vert, bleu = montage["ajouts"][1], montage["ajouts"][0]
    montage["passages"] = [
        {"debut": vert["debut"], "fin": vert["fin"]},
        {"debut": bleu["debut"], "fin": bleu["debut"] + 1},
        {"debut": 0, "fin": 1},
    ]
    montage["zooms"] = [{"sorte": "coup", "debut": 0.2, "duree": 0.5}]
    # La page ne choisit ni les fichiers ni les clips ajoutés.
    montage |= {"bande": "clip_99.bande1.mp4", "ajouts": []}
    assert client.put(URL, json=montage).status_code == 200
    relu = client.get(URL).get_json()
    assert relu["passages"] == [
        {cle: round(v, 3) for cle, v in p.items()} for p in montage["passages"]
    ]
    assert len(relu["ajouts"]) == 2
    assert relu["zooms"] == montage["zooms"]

    import montage_auto

    sortie = montage_auto.encoder(
        clip, Parametres(), encodeur="libx264", tools=tools
    )
    assert probe_media(sortie, tools).duration == pytest.approx(3.5, abs=0.1)
    assert _couleur(tools, sortie, 0.7)[1] > 90
    assert _couleur(tools, sortie, 2.0)[2] > 150
    assert _couleur(tools, sortie, 3.0)[0] > 150
    assert (clip.read_bytes(), autre.read_bytes()) == avant

    auto = client.get(f"{URL}?automatique=1").get_json()
    assert len(auto["ajouts"]) == 2
    assert [p["fin"] for p in auto["passages"]] == [pytest.approx(2, abs=0.05)]


def test_clip_twitch_ajoute_sous_son_titre(client, tmp_path: Path) -> None:
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score,titre\n"
        "clip_01.mp4,60,62,61,9,\nclip_02.mp4,70,72,71,8,Le gros fail\n",
        encoding="utf-8",
    )
    client.get(URL)
    cles = [c["cle"] for c in client.get("/api/export").get_json()["clips"]]
    reponse = client.post(f"{URL}/clips", json={"cle": cles[1]})
    assert reponse.status_code == 200, reponse.get_json()
    montage = reponse.get_json()
    assert [a["nom"] for a in montage["ajouts"]] == ["Le gros fail"]


def test_ajouts_refuses(client) -> None:
    client.get(URL)
    assert client.post(f"{URL}/clips", json={"cle": "absent"}).status_code == 400
    assert client.post(f"{URL}/clips", json=[]).status_code == 400
    assert client.post(f"{URL}/fichiers/notes.txt", data=b"x").status_code == 400
    assert client.post(f"{URL}/fichiers/faux.mp4", data=b"x").status_code == 500
    assert client.post(f"{URL}/fichiers/vide.mp4").status_code == 413
    lien = "/media-bande/vod1/60.000/62.000/"
    assert client.get(lien + "clip_01.mp4").status_code == 404
    assert client.get("/media-effet/ding").status_code == 200
    assert client.get("/media-effet/autre").status_code == 404


@pytest.mark.parametrize(
    "changement",
    [
        {"passages": []},
        {"passages": [{"debut": 0, "fin": 0.5}]},
        {"passages": [{"debut": 1, "fin": 1}]},
        {"passages": [{"debut": 0, "fin": 99}]},
        {"zooms": [{"sorte": "autre", "debut": 0, "duree": 1}]},
        {"sons": [{"sorte": "ding", "debut": 0, "duree": -1}]},
    ],
)
def test_montage_invalide(client, changement: dict) -> None:
    montage = client.get(URL).get_json() | changement
    assert client.put(URL, json=montage).status_code == 400


def test_intro_avec_la_premiere_image_du_montage(
    tools: FFmpegTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def dire(_, sortie: Path) -> None:
        commande = [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
        subprocess.run(
            [*commande, "-i", "sine=frequency=900:duration=1", str(sortie)], check=True
        )

    monkeypatch.setattr(voix, "dire", dire)
    rouge = _video(tools, tmp_path / "rouge.mp4", "red", "1920x1080", 2, 440)
    bleu = _video(tools, tmp_path / "bleu.mp4", "blue", "1920x1080", 2, 440)
    tout = tmp_path / "clip_01.bande1.mp4"
    bande._assembler((rouge, bleu), tout, tools)
    montage = Montage(
        (Plan(0, "jeu-plein"),),
        sons=(Effet("boum", 2.5, 1),),
        voix=voix.Voix("Regarde", mode=voix.INTRO),
        passages=((2.0, 3.5), (0.0, 1.0)),
    )
    sortie = creer_vertical(
        tout, tmp_path / "sortie.mp4", montage, encodeur="libx264", tools=tools
    )
    image, audio = _durees(tools, sortie)
    assert image == pytest.approx(audio, abs=0.07)
    assert image > 3.4
    # Le clip bleu ouvre la vidéo : c'est lui qu'on voit derrière l'intro.
    rouge_vu, _, bleu_vu = _couleur(tools, sortie, 0.4)
    assert bleu_vu > rouge_vu

    image_choisie = tmp_path / "choisie.png"
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:size=400x400",
         "-frames:v", "1", str(image_choisie)],
        check=True,
    )  # fmt: skip
    montage = replace(montage, voix=replace(montage.voix, image=True))
    creer_vertical(
        tout, sortie, montage, image_intro=image_choisie, encodeur="libx264", tools=tools
    )
    rouge_vu, _, bleu_vu = _couleur(tools, sortie, 0.4)
    assert rouge_vu > bleu_vu
