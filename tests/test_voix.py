"""Tests de la voix de synthèse ; la vraie voix de Windows n'est lue que sous Windows."""

from __future__ import annotations

from array import array
import json
import os
from pathlib import Path
import subprocess
import wave

import pytest

import export
from interface import create_app
from media import MediaError, find_ffmpeg_tools, probe_media
import montage_fichier
from parametres import Parametres
from sous_titres import Caption
import vertical
from vertical import Montage, Plan, creer_vertical
import voix
from voix import Voix, VoixErreur


def _son(sortie: Path, frequence: int, duree: float) -> Path:
    subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
         f"sine=frequency={frequence}:duration={duree}", str(sortie)],
        check=True,
    )  # fmt: skip
    return sortie


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    sortie = tmp_path_factory.mktemp("clip") / "clip_01.mp4"
    subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-y",
         "-f", "lavfi", "-i", "color=size=320x180:rate=10:duration=5",
         "-f", "lavfi", "-i", "sine=frequency=300:duration=5",
         "-pix_fmt", "yuv420p", "-shortest", str(sortie)],
        check=True,
    )  # fmt: skip
    return sortie


def _niveau(video: Path, frequence: int, debut: float, duree: float = 0.5) -> float:
    """Force d'une fréquence dans un passage du son."""
    brut = subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-ss", str(debut), "-t", str(duree),
         "-i", str(video), "-af", f"bandpass=f={frequence}:width_type=h:w=60",
         "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip
    valeurs = array("h", brut)[1600:]
    return (sum(v * v for v in valeurs) / len(valeurs)) ** 0.5


@pytest.mark.parametrize("musique", [False, True])
def test_voix_posee_et_clip_baisse(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch, musique: bool
) -> None:
    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 2000, 1.0))
    # La première seconde du clip est coupée : la voix suit le clip, à 1 s de la vidéo.
    montage = Montage(
        (Plan(0, "jeu-large"),),
        coupes=((0.0, 1.0),),
        musique=_son(tmp_path / "fond.wav", 5000, 1) if musique else None,
        voix=Voix("Bonjour", debut=2.0),
    )
    sortie = creer_vertical(
        clip, tmp_path / "v.mp4", montage, outro=vertical.Outro(texte="Fin", duree=1),
        encodeur="libx264",
    )  # fmt: skip
    assert probe_media(sortie).duration == pytest.approx(5, abs=0.15)
    avant, pendant, apres = (_niveau(sortie, 300, t) for t in (0.3, 1.3, 2.8))
    assert pendant == pytest.approx(avant * vertical.VOLUME_SOUS_VOIX, rel=0.15)
    assert apres == pytest.approx(avant, rel=0.1)
    assert _niveau(sortie, 2000, 1.3) > 20 * max(1, _niveau(sortie, 2000, 0.3))


def test_sans_texte_le_son_ne_change_pas() -> None:
    montage = Montage((Plan(0, "jeu-large"),), voix=Voix(nom="Voix X", volume=0.5))
    assert vertical.construire_son(montage, None, 5, avec_son=True) == []


def _image(video: Path, instant: float) -> bytes:
    """Une image réduite, à ``instant`` secondes."""
    return subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-ss", str(instant), "-i", str(video),
         "-frames:v", "1", "-vf", "scale=54:96", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip


def _ecart(image: bytes, autre: bytes) -> float:
    assert len(image) == len(autre) == 54 * 96
    return sum(abs(a - b) for a, b in zip(image, autre)) / len(image)


@pytest.fixture(scope="module")
def clip_en_deux(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """4 s à 20 images par seconde : noir et muet, puis blanc avec un son à 2 s."""
    sortie = tmp_path_factory.mktemp("deux") / "clip_01.mp4"
    subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-y",
         "-f", "lavfi", "-i", "color=black:size=320x180:rate=20:duration=2",
         "-f", "lavfi", "-i", "color=white:size=320x180:rate=20:duration=2",
         "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=2",
         "-filter_complex", "[0:v][1:v]concat=n=2[v];[2:a]aformat=channel_layouts=stereo,adelay=2000:all=1[a]",
         "-map", "[v]", "-map", "[a]", "-pix_fmt", "yuv420p", str(sortie)],
        check=True,
    )  # fmt: skip
    return sortie


@pytest.mark.parametrize("musique", [False, True])
@pytest.mark.parametrize("outro", [False, True])
def test_voix_avant_le_clip_sur_une_image_figee(
    tmp_path: Path,
    clip_en_deux: Path,
    monkeypatch: pytest.MonkeyPatch,
    musique: bool,
    outro: bool,
) -> None:
    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 2000, 1.5))
    # Le début du clip est coupé : il ne reste qu'une seconde de noir.
    montage = Montage(
        (Plan(0, "jeu-large"),),
        coupes=((0.0, 1.0),),
        musique=_son(tmp_path / "fond.wav", 5000, 1) if musique else None,
        voix=Voix("Bonjour", debut=3.0, mode="avant"),
    )
    sortie = creer_vertical(
        clip_en_deux, tmp_path / "v.mp4", montage, encodeur="libx264",
        outro=vertical.Outro(texte="Fin", duree=1) if outro else None,
    )  # fmt: skip
    # 1,5 s de voix, puis les 3 s gardées ; le blanc et le son arrivent ensemble à 2,5 s.
    assert probe_media(sortie).duration == pytest.approx(5.5 if outro else 4.5, abs=0.1)
    noir = _image(sortie, 0.1)
    assert _ecart(noir, _image(sortie, 1.4)) < 1
    assert _ecart(noir, _image(sortie, 2.4)) < 1
    assert _ecart(noir, _image(sortie, 2.6)) > 20
    clip_seul = _niveau(clip_en_deux, 300, 2.5)
    assert _niveau(sortie, 300, 1.7) < clip_seul / 50
    assert _niveau(sortie, 300, 2.55) == pytest.approx(clip_seul, rel=0.1)
    # La voix a fini quand le clip démarre.
    assert _niveau(sortie, 2000, 0.5) > 1000 > 20 * _niveau(sortie, 2000, 1.6)
    if musique:
        pendant, apres = _niveau(sortie, 5000, 0.5), _niveau(sortie, 5000, 2.1, 0.4)
        assert pendant == pytest.approx(apres * vertical.VOLUME_SOUS_VOIX, rel=0.15)


def test_voix_avant_un_clip_sans_son(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    muet = tmp_path / "muet.mp4"
    subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-i", str(clip), "-an", "-c", "copy",
         str(muet)],
        check=True,
    )  # fmt: skip
    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 2000, 1.0))
    montage = Montage((Plan(0, "jeu-large"),), voix=Voix("Bonjour", mode="avant"))
    sortie = creer_vertical(muet, tmp_path / "v.mp4", montage, encodeur="libx264")
    media = probe_media(sortie)
    assert media.duration == pytest.approx(6, abs=0.15)
    assert media.audio_streams
    assert _niveau(sortie, 2000, 0.3) > 1000 > 20 * _niveau(sortie, 2000, 1.2)


def test_textes_retardes_par_l_image_figee() -> None:
    montage = Montage(
        (Plan(0, "jeu-large"),), coupes=((0.0, 1.0),), titres=(Caption(1, 2, "Titre"),)
    )
    ass = vertical.construire_ass(
        [Caption(2, 3, "Bonjour")], montage.plans, vertical.Outro(texte="Fin", duree=1), 5,
        montage=montage, figee=1.5,
    )  # fmt: skip
    temps = [ligne.split(",")[1:4] for ligne in ass.splitlines() if ligne.startswith("Dial")]
    assert temps == [
        ["0:00:02.50", "0:00:03.50", "Texte"],
        ["0:00:01.50", "0:00:02.50", "Titre"],
        ["0:00:05.50", "0:00:06.50", "Fin"],
    ]


def test_erreur_de_voix_lisible(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def echec(demande, sortie):
        raise VoixErreur("cette voix n'est plus installée dans Windows")

    monkeypatch.setattr(voix, "dire", echec)
    montage = Montage((Plan(0, "jeu-large"),), voix=Voix("Bonjour"))
    with pytest.raises(MediaError, match="Voix de synthèse : cette voix"):
        creer_vertical(clip, tmp_path / "v.mp4", montage, encodeur="libx264")
    assert not (tmp_path / "v.mp4").exists()


def test_reglages_enregistres_et_anciens_montages_lisibles(
    tmp_path: Path, clip: Path
) -> None:
    parametres = Parametres(tmp_path / "parametres")
    copie = tmp_path / "clip_01.mp4"
    copie.write_bytes(clip.read_bytes())
    base = {
        "plans": [{"debut": 0, "cadrage": "jeu-large"}], "centre_jeu": 0.5,
        "centre_camera": 0.5, "decalage_texte": 0, "sous_titres": [],
    }  # fmt: skip
    export.enregistrer(copie, parametres, base)
    assert montage_fichier.lire(copie, parametres).montage.voix == Voix()

    reglages = {"texte": " Regarde  ça ", "nom": "Paul", "debut": 1.5, "volume": 0.8, "vitesse": 1.2}
    export.enregistrer(copie, parametres, {**base, "voix": reglages})
    lu = montage_fichier.lire(copie, parametres)
    assert lu.montage.voix == Voix("Regarde ça", "Paul", 1.5, 0.8, 1.2)
    assert montage_fichier.vers_dict(lu)["voix"]["texte"] == "Regarde ça"

    export.enregistrer(copie, parametres, {**base, "voix": {**reglages, "mode": "avant"}})
    assert montage_fichier.lire(copie, parametres).montage.voix.mode == "avant"

    for faux in (
        3, {"texte": 1}, {"texte": "a" * 301}, {"debut": 60}, {"volume": 2},
        {"vitesse": 9}, {"mode": "apres"}, {"mode": 1}, {"mode": ["avant"]}, {"debut": True}, {"nom": "n" * 201},
    ):  # fmt: skip
        with pytest.raises(ValueError):
            export.enregistrer(copie, parametres, {**base, "voix": faux})


def test_texte_jamais_dans_la_commande(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un texte ne doit rien pouvoir exécuter dans PowerShell."""
    texte = '"; Remove-Item C:\\ -Recurse #'
    vues = []

    def lancer(commande, **options):
        demande = json.loads(Path(options["env"]["CLIPPAH_VOIX_DEMANDE"]).read_text("utf-8"))
        vues.append((commande, demande))
        Path(demande["sortie"]).write_bytes(b"x" * 200)
        return subprocess.CompletedProcess(commande, 0, "", "")

    monkeypatch.setattr(voix.shutil, "which", lambda nom: "powershell.exe")
    monkeypatch.setattr(voix.subprocess, "run", lancer)
    voix.dire(Voix(texte, "Paul"), tmp_path / "essai.wav")
    commande, demande = vues[0]
    assert demande["texte"] == texte
    assert not any("Remove-Item" in morceau for morceau in commande)


def _wav(sortie: Path, *morceaux: tuple[float, int], canaux: int = 1) -> Path:
    """WAV à 16 kHz fait de morceaux (durée, niveau) ; niveau 0 : silence."""
    sons = array("h")
    for duree, niveau in morceaux:
        for rang in range(round(duree * 16000)):
            sons.extend([niveau if rang % 20 < 10 else -niveau] * canaux)
    with wave.open(str(sortie), "wb") as fichier:
        fichier.setparams((canaux, 2, 16000, 0, "NONE", ""))
        fichier.writeframes(sons.tobytes())
    return sortie


def _lire_wav(fichier: Path) -> tuple[float, array]:
    with wave.open(str(fichier)) as lu:
        return lu.getnframes() / lu.getframerate(), array("h", lu.readframes(lu.getnframes()))


@pytest.mark.parametrize("canaux", [1, 2])
def test_silence_de_fin_coupe_et_pause_gardee(tmp_path: Path, canaux: int) -> None:
    # Un mot, une pause d'une seconde, puis un mot qui s'éteint doucement.
    son = _wav(
        tmp_path / "a.wav", (0.4, 0), (0.5, 9000), (1.0, 0), (0.5, 9000), (0.1, 60),
        (0.05, 4), (0.7, 0), canaux=canaux,
    )  # fmt: skip
    voix._couper_blancs(son)
    duree, sons = _lire_wav(son)
    assert duree == pytest.approx(0.05 + 0.5 + 1.0 + 0.5 + 0.1 + 0.15, abs=0.001)
    assert sum(abs(s) == 60 for s in sons) == 1600 * canaux
    assert sum(abs(s) == 9000 for s in sons) == 16000 * canaux
    assert [f.name for f in tmp_path.iterdir()] == ["a.wav"]
    voix._couper_blancs(son)
    assert _lire_wav(son)[0] == pytest.approx(duree, abs=0.001)


@pytest.mark.parametrize(
    "morceaux", [((1.0, 0),), ((0.5, 0), (0.05, 9000), (0.5, 0)), ((0.1, 0), (0.5, 9000))]
)
def test_son_garde_s_il_n_y_a_rien_a_couper(tmp_path: Path, morceaux) -> None:
    son = _wav(tmp_path / "a.wav", *morceaux)
    voix._couper_blancs(son)
    silencieux_ou_court = sum(d for d, niveau in morceaux if niveau) < voix.VOIX_MIN
    perdu = 0 if silencieux_ou_court else 0.05
    assert _lire_wav(son)[0] == pytest.approx(sum(d for d, _ in morceaux) - perdu, abs=0.001)


def test_fichier_illisible_laisse_tel_quel(tmp_path: Path) -> None:
    son = tmp_path / "a.wav"
    son.write_bytes(b"x" * 200)
    voix._couper_blancs(son)
    assert son.read_bytes() == b"x" * 200
    assert [f.name for f in tmp_path.iterdir()] == ["a.wav"]


def test_video_suit_la_duree_de_la_voix_coupee(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le clip démarre 0,15 s après le dernier mot, avec le vrai ``dire``."""

    def lancer(demande: Path) -> str:
        sortie = Path(json.loads(demande.read_text("utf-8"))["sortie"])
        _wav(sortie, (0.05, 0), (1.0, 9000), (0.7, 0))
        return ""

    monkeypatch.setattr(voix, "_powershell", lancer)
    montage = Montage((Plan(0, "jeu-large"),), voix=Voix("Bonjour", "Paul", mode="avant"))
    sortie = creer_vertical(clip, tmp_path / "v.mp4", montage, encodeur="libx264")
    assert probe_media(sortie).duration == pytest.approx(5 + 1.2, abs=0.11)


def test_routes_de_la_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube").test_client()
    monkeypatch.setattr(voix, "lister", lambda: [{"nom": "Paul", "langue": "fr-FR"}])
    assert client.get("/api/voix").get_json()["voix"][0]["nom"] == "Paul"

    monkeypatch.setattr(
        voix, "dire", lambda demande, sortie: sortie.write_bytes(b"RIFF") and sortie
    )
    reponse = client.post("/api/voix/essai", json={"texte": "Bonjour", "nom": "Paul"})
    assert reponse.status_code == 200
    assert reponse.data == b"RIFF"
    assert client.post("/api/voix/essai", json={"texte": " "}).status_code == 400

    def absente() -> list:
        raise VoixErreur("la voix de synthèse a besoin de Windows")

    monkeypatch.setattr(voix, "lister", absente)
    assert "Windows" in client.get("/api/voix").get_json()["erreur"]


@pytest.mark.skipif(os.name != "nt", reason="voix de Windows")
def test_vraie_voix_de_windows(tmp_path: Path) -> None:
    voix_installees = voix.lister()
    if not voix_installees:
        pytest.skip("aucune voix installée")
    normale = voix.dire(Voix("Bonjour, ceci est un essai. L'été dernier."), tmp_path / "a.wav")
    rapide = voix.dire(
        Voix("Bonjour, ceci est un essai. L'été dernier.", vitesse=1.5), tmp_path / "b.wav"
    )
    assert probe_media(normale).duration > probe_media(rapide).duration > 0.5
