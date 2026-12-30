"""Tests de la voix de synthèse ; la vraie voix de Windows n'est lue que sous Windows."""

from __future__ import annotations

from array import array
import json
import os
from pathlib import Path
import subprocess

import pytest

import export
from interface import create_app
from media import MediaError, find_ffmpeg_tools, probe_media
import montage_fichier
from parametres import Parametres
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

    for faux in (
        3, {"texte": 1}, {"texte": "a" * 301}, {"debut": 60}, {"volume": 2},
        {"vitesse": 9}, {"debut": True}, {"nom": "n" * 201},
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
