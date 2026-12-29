"""Tests des alertes musique et de l'option « Monétisable sur YouTube Shorts »."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np
import pytest

from bibliotheque import CLE_TIKTOK, CLE_YOUTUBE
import generation
from interface import create_app
import musique
from parametres import Parametres


def _attendre(lire) -> dict:
    limite = time.monotonic() + 10
    while (etat := lire())["en_cours"]:
        assert time.monotonic() < limite
        time.sleep(0.01)
    return etat


def _serie(racine: Path, nom: str, **source) -> Path:
    dossier = racine / nom / "clip_01"
    dossier.mkdir(parents=True)
    (dossier / "clip_01.mp4").write_bytes(b"video")
    (racine / nom / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,0.000,30.000,20.000,9.00\n",
        encoding="utf-8",
    )
    if source:
        fiche = {"chemin": f"C:\\{nom}.mp4", "taille": 1, "date_ns": 1, **source}
        (racine / nom / "source.json").write_text(json.dumps(fiche), encoding="utf-8")
    return dossier / "clip_01.mp4"


def test_passages_ignore_un_bruit_isole_et_reunit_les_voisins() -> None:
    assert musique.passages([]) == []
    assert musique.passages([0, 0.9, 0, 0, 0]) == []
    assert musique.passages([0, 0.9, 0.9, 0]) == [[0.5, 1.9]]
    # Une écoute plus faible au milieu ne coupe pas le passage en deux.
    assert musique.passages([0.9, 0.9, 0.1, 0.9]) == [[0.0, 2.4]]
    assert musique.passages([musique.SEUIL] * 5) == []


def test_le_modele_reconnait_un_accord_et_pas_le_silence() -> None:
    pytest.importorskip("onnxruntime")
    detecteur = musique.Detecteur()
    t = np.arange(3 * musique.SAMPLE_RATE) / musique.SAMPLE_RATE
    accord = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.2, 329.6)) / 6
    accord = (accord * np.exp(-3 * (t % 0.5))).astype(np.float32)

    assert musique.passages(detecteur.scores(accord))
    assert not musique.passages(detecteur.scores(np.zeros_like(accord)))
    assert detecteur.scores(accord[:100]) == []


def test_analyses_garde_les_resultats_et_reecoute_une_video_changee(
    tmp_path: Path,
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"1")
    clip = SimpleNamespace(cle="a", video=video)
    illisible = SimpleNamespace(cle="b", video=tmp_path / "b.mp4")
    illisible.video.write_bytes(b"1")
    ecoutes: list[Path] = []

    class Faux:
        def analyser(self, chemin: Path) -> list[list[float]]:
            ecoutes.append(chemin)
            if chemin == illisible.video:
                raise RuntimeError("illisible")
            return [[1.0, 3.0]]

    fichier = tmp_path / "parametres" / "musique.json"
    clips = [clip, illisible, SimpleNamespace(cle="c", video=tmp_path / "absent.mp4")]
    analyses = musique.Analyses(fichier, Faux)
    etat = _attendre(lambda: analyses.etat(clips))
    assert etat == {
        "clips": {"a": [[1.0, 3.0]], "b": None}, "en_cours": False, "erreur": None
    }

    relues = musique.Analyses(fichier, Faux)
    assert relues.etat(clips) == etat
    assert len(ecoutes) == 2

    video.write_bytes(b"22")
    os.utime(video, ns=(1, 1))
    _attendre(lambda: relues.etat(clips))
    assert ecoutes[2:] == [video]

    fichier.write_text("[]", encoding="utf-8")
    assert musique.Analyses(fichier, Faux)._resultats == {}


def test_les_resultats_sont_gardes_meme_si_l_analyse_est_coupee(tmp_path: Path) -> None:
    fichier = tmp_path / "musique.json"
    gardes: list[list[str]] = []

    class Faux:
        def analyser(self, chemin: Path) -> list[list[float]]:
            gardes.append(sorted(musique.Analyses(fichier, Faux)._resultats))
            return []

    clips = []
    for nom in ("a", "b", "c"):
        (tmp_path / f"{nom}.mp4").write_bytes(b"1")
        clips.append(SimpleNamespace(cle=nom, video=tmp_path / f"{nom}.mp4"))
    analyses = musique.Analyses(fichier, Faux)
    _attendre(lambda: analyses.etat(clips))
    assert gardes == [[], ["a"], ["a", "b"]]


def test_modele_absent_est_dit_sans_relancer_sans_fin(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"1")
    essais: list[int] = []

    def fabrique():
        essais.append(1)
        raise OSError("modèle absent")

    analyses = musique.Analyses(tmp_path / "m.json", fabrique)
    clips = [SimpleNamespace(cle="a", video=video)]
    assert "ne marche pas" in _attendre(lambda: analyses.etat(clips))["erreur"]
    analyses.etat(clips)
    assert essais == [1]


def test_api_ecoute_seulement_les_clips_a_monetiser(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    oui = _serie(racine, "oui", **{CLE_YOUTUBE: True})
    _serie(racine, "non", **{CLE_YOUTUBE: False})
    tiktok = _serie(racine, "tiktok", **{CLE_YOUTUBE: False, CLE_TIKTOK: True})
    ancien = _serie(racine, "ancien")
    app = create_app(racine, tmp_path / "choix.csv")
    demandes: list[set[Path]] = []
    app.extensions["analyses_musique"].etat = lambda clips: (
        demandes.append({clip.video for clip in clips}) or {}
    )
    client = app.test_client()

    client.get("/api/musique")
    client.post("/api/parametres", json={"decoupe": {"youtube": False}})
    client.get("/api/musique")

    assert demandes == [
        {oui.resolve(), tiktok.resolve(), ancien.resolve()},
        {oui.resolve(), tiktok.resolve()},
    ]


def test_option_youtube_limite_la_duree_avec_l_ecran_de_fin(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path)
    assert parametres.lire()["decoupe"]["youtube"] is True
    assert parametres.duree_clip(True) == 30
    parametres.enregistrer({"decoupe": {"duree": 90}})
    manager = generation.GenerationManager(tmp_path / "clips", parametres=parametres)

    def duree(youtube: bool) -> str:
        commande = manager._commande("v.mp4", tmp_path, 0, None, 10, False, False, youtube)
        return commande[commande.index("--duree") + 1]

    assert (duree(True), duree(False)) == ("59", "90")
    parametres.enregistrer({"active": True, "texte": "Abonne-toi", "duree": 2.5})
    assert duree(True) == "56.5"


def test_option_youtube_validee_et_cochee_par_defaut(tmp_path: Path) -> None:
    valider = generation._valider_generation
    assert valider({"vod": "v.mp4"})[-2:] == (True, False)
    assert valider({"vod": "v.mp4", "youtube": False})[-2:] == (False, False)
    with pytest.raises(ValueError, match="youtube"):
        valider({"vod": "v.mp4", "youtube": "oui"})

    client = create_app(tmp_path / "clips", tmp_path / "choix.csv").test_client()
    assert 'id="youtube" type="checkbox" checked>' in client.get("/nouvelle-vod").text
    client.post("/api/parametres", json={"decoupe": {"youtube": False}})
    assert 'id="youtube" type="checkbox">' in client.get("/nouvelle-vod").text
    for page in ("/tri", "/export"):
        assert "musique.js" in client.get(page).text


def test_option_tiktok_depasse_une_minute(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path / "parametres")
    assert parametres.lire()["decoupe"]["tiktok"] is False
    assert parametres.duree_clip(False, True) == 65
    parametres.enregistrer({"decoupe": {"duree": 80}})
    assert parametres.duree_clip(False, True) == 80
    manager = generation.GenerationManager(tmp_path / "clips", parametres=parametres)
    commande = manager._commande(
        "v.mp4", tmp_path, 0, None, 10, False, False, False, True
    )
    assert commande[commande.index("--duree") + 1] == "80"


def test_youtube_et_tiktok_ne_vont_pas_ensemble(tmp_path: Path) -> None:
    valider = generation._valider_generation
    assert valider({"vod": "v.mp4", "youtube": False, "tiktok": True})[-2:] == (False, True)
    with pytest.raises(ValueError, match="YouTube ou TikTok"):
        valider({"vod": "v.mp4", "youtube": True, "tiktok": True})
    with pytest.raises(ValueError, match="YouTube ou TikTok"):
        Parametres(tmp_path).enregistrer({"decoupe": {"youtube": True, "tiktok": True}})

    client = create_app(tmp_path / "clips", tmp_path / "choix.csv").test_client()
    assert 'id="tiktok" type="checkbox">' in client.get("/nouvelle-vod").text
    client.post("/api/parametres", json={"decoupe": {"youtube": False, "tiktok": True}})
    page = client.get("/nouvelle-vod").text
    assert 'id="tiktok" type="checkbox" checked>' in page
    assert 'data-tiktok="65">65</span>' in page
