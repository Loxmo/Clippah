"""Tests du choix de la police des textes écrits dans les vidéos."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess

import pytest

import ecran_best_of
import montage_best_of
import montage_fichier
from media import find_ffmpeg_tools
from parametres import Parametres
import polices
from polices import POLICES
from sous_titres import Caption
import vertical
from vertical import Montage, Outro, Plan, Reglages

avec_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg absent")
PLANS = (Plan(0, "jeu-large"),)


def _polices_ass(ass: str) -> dict[str, str]:
    styles = [ligne[7:].split(",") for ligne in ass.splitlines() if ligne.startswith("Style: ")]
    return {style[0]: style[1] for style in styles}


def test_chaque_police_a_son_fichier_et_sa_licence() -> None:
    for police in POLICES.values():
        nom = police.libelle.lower().replace(" ", "-")
        assert (polices.DOSSIER / police.fichier).is_file()
        assert (polices.DOSSIER / f"LICENCE-{nom}.txt").is_file()


@avec_ffmpeg
def test_chaque_police_est_vraiment_dessinee(tmp_path: Path) -> None:
    """Une police mal nommée serait remplacée sans bruit par une autre."""
    images = set()
    for cle, police in POLICES.items():
        dossier = tmp_path / cle
        dossier.mkdir()
        polices.copier([cle], dossier)
        montage = Montage(PLANS, Reglages(police=cle))
        ass = vertical.construire_ass([Caption(0, 1, "Déjà vu, ça !")], PLANS, montage=montage)
        (dossier / "texte.ass").write_text(ass, encoding="utf-8")
        resultat = subprocess.run(
            [find_ffmpeg_tools().ffmpeg, "-v", "verbose", "-f", "lavfi"]
            + ["-i", "color=c=gray:s=270x480:d=1", "-vf", "ass=texte.ass:fontsdir=."]
            + ["-frames:v", "1", "image.png"],
            cwd=dossier, capture_output=True, encoding="utf-8", errors="replace", check=True,
        )  # fmt: skip
        choix = [ligne for ligne in resultat.stderr.splitlines() if "fontselect" in ligne]
        assert choix and all(
            police.nom_ass.replace(" ", "").lower()
            in ligne.partition("->")[2].replace("-", "").replace(" ", "").lower()
            for ligne in choix
        )
        images.add(hashlib.sha256((dossier / "image.png").read_bytes()).hexdigest())
    assert len(images) == len(POLICES)


def test_police_du_clip_avant_celle_des_reglages() -> None:
    reglages = Reglages(police="anton", police_titre="bangers")
    outro = Outro(texte="Salut", police="poppins")
    ass = vertical.construire_ass([], PLANS, outro, 5, montage=Montage(PLANS, reglages))
    assert _polices_ass(ass) == {
        "Texte": "Clippah Anton", "Titre": "Clippah Bangers", "Fin": "Clippah Poppins",
    }  # fmt: skip
    ass = vertical.construire_ass(
        [], PLANS, montage=Montage(PLANS, reglages, police="montserrat")
    )
    assert _polices_ass(ass)["Texte"] == "Clippah Montserrat"
    assert _polices_ass(ass)["Titre"] == "Clippah Bangers"


def test_reglages_enregistres_et_anciens(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path)
    parametres.enregistrer({"video": {"taille_texte": 90}, "police": "anton"})
    assert parametres.lire()["video"]["police"] == "inter"
    parametres.enregistrer({"video": {"police": "bangers"}, "active": True, "texte": "Salut"})
    assert parametres.reglages().police == "bangers"
    outro = parametres.outro()
    assert outro is not None and outro.police == "anton"
    for refuse in ({"police": "../x"}, {"video": {"police_titre": ["inter"]}}):
        with pytest.raises(ValueError):
            parametres.enregistrer(refuse)


def test_police_gardee_dans_le_montage_du_clip(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path)
    ancien = {
        "plans": [{"debut": 0, "cadrage": "jeu-large"}], "centre_jeu": 0.5,
        "centre_camera": 0.5, "decalage_texte": 0, "sous_titres": [],
    }  # fmt: skip
    lu = montage_fichier.depuis_dict(ancien, parametres, 10)
    assert lu.montage.police is None and lu.montage.police_titre is None
    lu = montage_fichier.depuis_dict({**ancien, "police": "anton"}, parametres, 10)
    ecrit = montage_fichier.vers_dict(lu)
    assert ecrit["police"] == "anton" and ecrit["police_titre"] is None
    with pytest.raises(ValueError):
        montage_fichier.depuis_dict({**ancien, "police": "comic"}, parametres, 10)


def test_ecran_de_best_of_ancien_puis_avec_une_autre_police(tmp_path: Path) -> None:
    ecran = ecran_best_of.defaut("Salut", 2.0, True)
    ancien = {
        **ecran,
        "elements": [
            {cle: valeur for cle, valeur in element.items() if cle != "police"}
            for element in ecran["elements"]
        ],
    }
    relu = ecran_best_of.valider(ancien, ancien)
    assert relu["elements"][-1]["police"] == "inter"

    logo = tmp_path / "logo.png"
    # Une vidéo créée avant le choix de la police reste à jour.
    assert montage_best_of._contenu_ecran(relu, logo) == [ancien, None]
    relu["elements"][-1]["police"] = "anton"
    assert montage_best_of._contenu_ecran(relu, logo) != [ancien, None]
    assert _polices_ass(ecran_best_of.construire_ass(relu["elements"][-1])) == {
        "Texte": "Clippah Anton"
    }
    relu["elements"][-1]["police"] = "comic"
    with pytest.raises(ecran_best_of.MontageErreur):
        ecran_best_of.valider(relu, relu)
