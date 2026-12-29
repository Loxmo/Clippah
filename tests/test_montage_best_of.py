"""Tests de la vidéo du best of : intro, outro, création, chapitres et envoi."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import threading
import time

import pytest

import best_of
import envoi_youtube
import interface
import media
import montage_best_of as montage
import test_envoi_youtube
from test_envoi_youtube import faux  # noqa: F401 (faux YouTube local)

AUCUN = {"type": "aucun", "texte": "", "duree": 2.0, "chemin": "", "duree_video": 0.0}
TEXTES = {"titre": "Mon best of", "description": "Le live", "chapitres": True}
REGLAGES = {"intro": AUCUN, "outro": AUCUN, "youtube": TEXTES}

avec_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg absent")


def passage(debut: float, fin: float, titre: str = "") -> dict:
    return {"id": f"p{debut:g}", "debut": debut, "fin": fin, "garde": False, "titre": titre}


def test_chapitres_a_partir_de_zero_avec_l_intro() -> None:
    passages = [passage(0, 30), passage(50, 80, "Le pont"), passage(90, 95, "Trop court"),
                passage(100, 130, "Caché"), passage(200, 260, "La fin")]  # fmt: skip
    reglages = {**REGLAGES, "intro": {**AUCUN, "type": "ecran", "duree": 3.0}}
    # « Caché » commence 5 s après « Trop court » : YouTube refuserait la liste.
    assert montage.chapitres(passages, reglages) == (
        "0:00 Début\n0:33 Le pont\n1:03 Trop court\n1:38 La fin"
    )
    assert montage.description_complete(passages, reglages).startswith("Le live\n\n0:00")
    sans = {**reglages, "youtube": {**TEXTES, "chapitres": False}}
    assert montage.description_complete(passages, sans) == "Le live"


def test_pas_de_chapitres_sous_trois() -> None:
    assert montage.chapitres([passage(0, 30, "A"), passage(50, 80, "B")], REGLAGES) == ""


def test_la_video_est_a_refaire_apres_un_changement_visible(tmp_path: Path) -> None:
    logo = tmp_path / "logo.png"
    fiche = {"passages": [passage(0, 30), passage(50, 80)]}
    depart = montage.signature(fiche, REGLAGES, logo)
    ecran = {**REGLAGES, "outro": {**AUCUN, "type": "ecran", "texte": "Salut"}}
    avec_outro = montage.signature(fiche, ecran, logo)
    assert avec_outro != depart
    logo.write_bytes(b"logo")
    assert montage.signature(fiche, ecran, logo) != avec_outro
    assert montage.signature({"passages": fiche["passages"][::-1]}, REGLAGES, logo) != depart
    # Un nom de passage ou un texte YouTube ne change pas l'image.
    nommes = {"passages": [passage(0, 30, "A"), passage(50, 80)]}
    autres = {**REGLAGES, "youtube": {**TEXTES, "titre": "Autre"}}
    assert montage.signature(nommes, autres, logo) == depart


@pytest.mark.parametrize(
    "donnees",
    [
        None,
        {"intro": None},
        {"intro": {**AUCUN, "type": "autre"}},
        {"intro": {**AUCUN, "texte": "x" * 61}},
        {"intro": {**AUCUN, "duree": 0}},
        {"intro": {**AUCUN, "duree": 11}},
        {"outro": {**AUCUN, "type": "video"}},
        {"outro": {**AUCUN, "type": "video", "chemin": "absente.mp4"}},
        {"youtube": {**TEXTES, "titre": "a < b"}},
        {"youtube": {**TEXTES, "chapitres": 1}},
    ],
)
def test_reglages_faux_refuses(donnees) -> None:
    with pytest.raises(montage.MontageErreur):
        montage.valider_reglages(donnees, REGLAGES)


def test_un_ecran_sans_logo_ni_texte_est_refuse(tmp_path: Path) -> None:
    fiche = {"chemin": "vod.mp4", "passages": [passage(0, 30)]}
    with pytest.raises(montage.MontageErreur, match="vide"):
        montage.morceaux(
            fiche, {**REGLAGES, "intro": {**AUCUN, "type": "ecran"}}, tmp_path / "logo.png"
        )


def test_reglages_abimes_remplaces_par_ceux_des_clips() -> None:
    clips = {"active": True, "texte": "En live", "duree": 2.0}
    for abime in ({"intro": 3}, [], {}):
        reglages = montage.lire_reglages({"montage": abime}, clips)
        assert reglages["intro"]["type"] == "aucun"
        assert (reglages["outro"]["type"], reglages["outro"]["texte"]) == ("ecran", "En live")


def _ffmpeg(*options: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *options], check=True)


@pytest.fixture
def vod(tmp_path: Path) -> Path:
    """12 s, avec un flash et un bip au début de chaque seconde."""
    chemin = tmp_path / "live.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i",
        "color=black:s=640x360:r=30:d=12,drawbox=c=white:t=fill:enable='lt(mod(t,1),0.1)'",
        "-f", "lavfi", "-i",
        "aevalsrc='if(lt(mod(t,1),0.1),sin(6283*t),0)':d=12:s=48000",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(chemin),
    )  # fmt: skip
    return chemin


def _allumages(video: Path) -> tuple[list[int], list[int]]:
    """Images où commence chaque flash et chaque bip, à 30 images par seconde."""
    np = pytest.importorskip("numpy")

    def lire(*options: str) -> bytes:
        commande = ["ffmpeg", "-v", "error", "-i", str(video), *options, "-"]
        return subprocess.run(commande, check=True, capture_output=True).stdout

    image = np.frombuffer(
        lire("-vf", "scale=1:1,format=gray", "-f", "rawvideo"), np.uint8
    ) > 150
    son = np.frombuffer(lire("-ac", "1", "-ar", "48000", "-f", "s16le"), np.int16)
    son = np.abs(son.astype(float))[: len(son) // 1600 * 1600].reshape(-1, 1600).max(1) > 3000
    return tuple(
        [i for i in range(1, len(serie)) if serie[i] and not serie[i - 1]]
        for serie in (image, son)
    )


@avec_ffmpeg
def test_image_et_son_restent_ensemble_apres_chaque_coupe(vod: Path, tmp_path: Path) -> None:
    fiche = {
        "chemin": str(vod),
        "passages": [passage(6.4, 8.517), passage(1.3, 3.45), passage(9.61, 11.9)],
    }
    reglages = {**REGLAGES, "intro": {**AUCUN, "type": "ecran", "texte": "Mon {live}"}}
    logo, sortie = tmp_path / "logo.png", tmp_path / "best_of" / "v.mp4"
    parts: list[float] = []
    liste = montage.morceaux(fiche, reglages, logo)
    montage.creer(
        vod, liste, sortie, logo, parts.append, threading.Event(), encodeur="libx264"
    )
    infos = media.probe_media(sortie)
    assert infos.duration == pytest.approx(sum(m.duree for m in liste), abs=0.1)
    flashs, bips = _allumages(sortie)
    assert len(flashs) == len(bips) >= 6
    assert all(abs(flash - bip) <= 1 for flash, bip in zip(flashs, bips))
    assert parts == sorted(parts) and parts[-1] == pytest.approx(1, abs=0.02)
    assert [f.name for f in sortie.parent.iterdir()] == ["v.mp4"]


@avec_ffmpeg
def test_annuler_ne_laisse_rien(vod: Path, tmp_path: Path) -> None:
    arret = threading.Event()
    arret.set()
    sortie = tmp_path / "best_of" / "v.mp4"
    with pytest.raises(montage.CreationAnnulee):
        montage.creer(
            vod, [montage.Morceau(vod, 0, 10)], sortie, tmp_path / "logo.png",
            lambda _: None, arret, encodeur="libx264",
        )  # fmt: skip
    assert list(sortie.parent.iterdir()) == []


@pytest.fixture
def client(tmp_path: Path, vod: Path, faux, monkeypatch):  # noqa: F811
    """Best of déjà préparé de deux passages, chaîne YouTube connectée."""
    monkeypatch.setattr(
        montage, "encodeur_verifie", lambda _: media.EncoderChoice("libx264", "test")
    )
    dossier = tmp_path / "youtube"
    dossier.mkdir()
    (dossier / "jeton.json").write_text(
        json.dumps({"acces": "a", "expire": time.time() + 3600, "renouvellement": "r"}),
        encoding="utf-8",
    )
    ident = best_of.identifiant("v")
    fiche = {
        "vod": "v", "nom": "VOD du 26/12", "chemin": str(vod), "duree_vod": 12.0,
        "minutes": 3, "suivant": 2, "retires": [], "candidats": [],
        "passages": [passage(1, 4), passage(6, 9)],
    }  # fmt: skip
    fichier = tmp_path / "parametres" / "best_of" / f"{ident}.json"
    fichier.parent.mkdir(parents=True)
    fichier.write_text(json.dumps(fiche), encoding="utf-8")
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv", dossier)
    client = app.test_client()
    client.url = f"/api/best-of/{ident}"
    return client


def _attendre(client, partie: str) -> dict:
    limite = time.monotonic() + 60
    while (etat := client.get(client.url).get_json())[partie]["en_cours"]:
        assert time.monotonic() < limite
        time.sleep(0.05)
    return etat


@avec_ffmpeg
def test_de_l_intro_a_l_envoi_prive(client, faux, tmp_path, monkeypatch) -> None:  # noqa: F811
    etat = client.get(client.url).get_json()
    assert etat["video"] is None and etat["montage"]["intro"]["type"] == "aucun"
    assert client.post(f"{client.url}/youtube", json={}).status_code == 409

    ecran = {**AUCUN, "type": "ecran", "texte": "Salut"}
    etat = client.put(
        f"{client.url}/montage", json={"outro": ecran, "youtube": TEXTES}
    ).get_json()
    assert etat["duree_outro"] == 2
    image = client.get(f"{client.url}/ecran/outro")
    assert image.mimetype == "image/jpeg" and image.data.startswith(b"\xff\xd8")
    assert client.get(f"{client.url}/ecran/intro").status_code == 404

    assert client.post(f"{client.url}/creer").status_code == 200
    etat = _attendre(client, "creation")
    assert etat["creation"]["erreur"] is None and etat["video"]["actuelle"]
    video = client.get(f"{etat['video']['url']}&telecharger=1")
    assert "Best of VOD du 26_12.mp4" in video.headers["Content-Disposition"]

    # Une grosse vidéo part sans être chargée en mémoire.
    monkeypatch.setattr(test_envoi_youtube, "TAILLE", len(video.data))
    monkeypatch.setattr(envoi_youtube, "MORCEAU", 20_000)
    monkeypatch.setattr(envoi_youtube, "GROSSE_VIDEO", 1000)
    assert client.post(f"{client.url}/youtube", json={}).status_code == 200
    etat = _attendre(client, "youtube")
    assert etat["youtube"]["erreur"] is None and etat["youtube"]["video"]["actuelle"]
    assert faux.recu == video.data
    assert faux.ouvertures[0]["status"]["privacyStatus"] == "private"
    assert faux.ouvertures[0]["snippet"]["title"] == "Mon best of"
    assert client.post(f"{client.url}/youtube", json={}).status_code == 409

    # Un changement demande de refaire la vidéo ; l'ancienne est alors effacée.
    etat = client.put(client.url, json={"passages": etat["passages"][:1]}).get_json()
    assert not etat["video"]["actuelle"]
    assert client.post(f"{client.url}/youtube", json={"renvoyer": True}).status_code == 409
    client.post(f"{client.url}/creer")
    etat = _attendre(client, "creation")
    assert etat["video"]["actuelle"] and not etat["youtube"]["video"]["actuelle"]
    assert len(list((tmp_path / "best_of").glob("*.mp4"))) == 1


def test_creation_refusee_si_la_vod_a_disparu(client, vod: Path) -> None:
    vod.unlink()
    reponse = client.post(f"{client.url}/creer")
    assert reponse.status_code == 409 and "place" in reponse.get_json()["erreur"]


def test_nom_de_passage_garde_ou_refuse(client) -> None:
    passages = client.get(client.url).get_json()["passages"]
    passages[0]["titre"] = "  Le   pont "
    etat = client.put(client.url, json={"passages": passages}).get_json()
    assert etat["passages"][0]["titre"] == "Le pont"
    for faux_titre in ("a < b", "x" * 81, 3):
        passages[0]["titre"] = faux_titre
        assert client.put(client.url, json={"passages": passages}).status_code == 409
