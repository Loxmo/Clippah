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
import ecran_best_of as ecrans
import envoi_youtube
import interface
import media
import montage_best_of as montage
import test_envoi_youtube
from test_envoi_youtube import faux  # noqa: F401 (faux YouTube local)

AUCUN = ecrans.defaut("", 2.0, False)
AVEC = ecrans.defaut("Salut", 2.0, True)
TEXTES = {"titre": "Mon best of", "description": "Le live", "chapitres": True}
MINIATURE = {**ecrans.miniature_defaut(), "actif": True}
REGLAGES = {
    "intro": AUCUN, "outro": AUCUN, "youtube": TEXTES,
    "miniature": ecrans.miniature_defaut(),
}  # fmt: skip

avec_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg absent")


def passage(debut: float, fin: float, titre: str = "") -> dict:
    return {"id": f"p{debut:g}", "debut": debut, "fin": fin, "garde": False, "titre": titre}


def avec_element(**autres) -> dict:
    """Écran d'un seul élément."""
    return {**AVEC, "elements": [{**AVEC["elements"][-1], **autres}]}


def avec_fond(**autres) -> dict:
    return {**AVEC, "fond": {**AVEC["fond"], **autres}}


def ressources(dossier: Path) -> ecrans.Ressources:
    return ecrans.Ressources(dossier / "logo.png", dossier / "images", dossier / "musiques")


def test_chapitres_a_partir_de_zero_avec_l_intro() -> None:
    passages = [passage(0, 30), passage(50, 80, "Le pont"), passage(90, 95, "Trop court"),
                passage(100, 130, "Caché"), passage(200, 260, "La fin")]  # fmt: skip
    reglages = {**REGLAGES, "intro": {**AVEC, "duree": 3.0}}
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
    ecran = {**REGLAGES, "outro": AVEC}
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
        {"intro": {**AVEC, "actif": 1}},
        {"intro": {**AVEC, "duree": 0}},
        {"intro": {**AVEC, "duree": 16}},
        {"intro": {**AVEC, "elements": AVEC["elements"] * 7}},
        {"intro": {**AVEC, "musique": "../secret.mp3"}},
        {"intro": avec_element(type="autre")},
        {"intro": avec_element(texte="x" * 201)},
        {"intro": avec_element(x=1.2)},
        {"intro": avec_element(taille=float("nan"))},
        {"intro": avec_element(couleur="red")},
        {"intro": avec_element(animation="autre")},
        {"intro": avec_element(type="image", image="../../logo.png")},
        {"outro": avec_fond(type="autre")},
        {"outro": avec_fond(type="image")},
        {"outro": avec_fond(type="video")},
        {"outro": avec_fond(type="video", chemin="absente.mp4")},
        {"miniature": None},
        {"miniature": {**MINIATURE, "fond": {**MINIATURE["fond"], "type": "video"}}},
        {"miniature": {**MINIATURE, "fond": {**MINIATURE["fond"], "instant": -1}}},
        {"youtube": {**TEXTES, "titre": "a < b"}},
        {"youtube": {**TEXTES, "chapitres": 1}},
    ],
)
def test_reglages_faux_refuses(donnees) -> None:
    with pytest.raises(montage.MontageErreur):
        montage.valider_reglages(donnees, REGLAGES)


def test_reglages_abimes_remplaces_par_ceux_des_clips() -> None:
    clips = {"active": True, "police": "inter", "texte": "En live", "duree": 2.0}
    for abime in ({"intro": 3}, [], {}):
        reglages = montage.lire_reglages({"montage": abime}, clips, {"intro": "abîmé"})
        assert not reglages["intro"]["actif"] and reglages["outro"]["actif"]
        assert reglages["outro"]["elements"][-1]["texte"] == "En live"


def test_reglages_d_avant_l_editeur_repris(tmp_path: Path) -> None:
    ancien = {"type": "ecran", "texte": "Salut", "duree": 4.0, "chemin": "", "duree_video": 0.0}
    film = {**ancien, "type": "video", "chemin": "a.mp4", "duree_video": 8.0}
    fiche = {"montage": {"intro": ancien, "outro": film, "youtube": TEXTES}}
    lus = montage.lire_reglages(fiche, {}, {})
    assert lus["intro"]["duree"] == 4 and lus["intro"]["elements"][-1]["texte"] == "Salut"
    assert lus["outro"]["fond"]["type"] == "video" and lus["outro"]["duree"] == 8
    assert lus["outro"]["elements"] == []


def test_un_ecran_raccourci_raccourcit_ses_elements() -> None:
    ecran = {**avec_element(debut=1.95, fin=2.0), "duree": 1.0}
    element = ecrans.valider(ecran, AVEC)["elements"][0]
    assert (element["debut"], element["fin"]) == (0.8, 1.0)


def test_image_ou_musique_disparue_annoncee(tmp_path: Path) -> None:
    fiche = {"chemin": "vod.mp4", "passages": [passage(0, 30)]}
    for ecran, message in (
        (avec_element(type="image", image="0" * 16 + ".png"), "image"),
        ({**AVEC, "musique": "a.mp3"}, "a.mp3"),
        (avec_fond(type="video", chemin=str(tmp_path / "a.mp4")), "vidéo"),
    ):
        with pytest.raises(montage.MontageErreur, match=message):
            montage.morceaux(fiche, {**REGLAGES, "intro": ecran}, ressources(tmp_path))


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
    reglages = {**REGLAGES, "intro": avec_element(texte="Mon {live}")}
    sortie, fichiers = tmp_path / "best_of" / "v.mp4", ressources(tmp_path)
    parts: list[float] = []
    liste = montage.morceaux(fiche, reglages, fichiers)
    montage.creer(
        vod, liste, sortie, fichiers, parts.append, threading.Event(), encodeur="libx264"
    )
    infos = media.probe_media(sortie)
    assert infos.duration == pytest.approx(sum(m.duree for m in liste), abs=0.1)
    flashs, bips = _allumages(sortie)
    assert len(flashs) == len(bips) >= 6
    assert all(abs(flash - bip) <= 1 for flash, bip in zip(flashs, bips))
    assert parts == sorted(parts) and parts[-1] == pytest.approx(1, abs=0.02)
    assert [f.name for f in sortie.parent.iterdir()] == ["v.mp4"]


def _creer_ecran(ecran: dict, vod: Path, dossier: Path) -> Path:
    fiche = {"chemin": str(vod), "passages": [passage(0.2, 0.9)]}
    liste = montage.morceaux(fiche, {**REGLAGES, "intro": ecran}, ressources(dossier))
    sortie = dossier / "sortie" / "v.mp4"
    montage.creer(vod, liste[:1], sortie, ressources(dossier), lambda _: None,
                  threading.Event(), encodeur="libx264")  # fmt: skip
    return sortie


def _pixels(video: Path, instant: float, *points: tuple[int, int]) -> list[tuple[int, ...]]:
    """Couleurs aux points donnés, sur l'image 1920 x 1080."""
    commande = ["ffmpeg", "-v", "error", "-ss", str(instant), "-i", str(video)]
    commande += ["-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    image = subprocess.run(commande, check=True, capture_output=True).stdout
    return [tuple(image[(y * 1920 + x) * 3 :][:3]) for x, y in points]


def _proche(couleur: tuple[int, ...], voulue: tuple[int, ...]) -> bool:
    return all(abs(a - b) <= 25 for a, b in zip(couleur, voulue))


@avec_ffmpeg
def test_elements_poses_au_bon_endroit_et_au_bon_moment(vod: Path, tmp_path: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", "color=red:s=100x100", "-frames:v", "1",
            str(tmp_path / "brute.png"))  # fmt: skip
    image = ecrans.ajouter_image((tmp_path / "brute.png").read_bytes(), tmp_path / "images")
    base = {**AVEC["elements"][-1], "type": "image", "image": image, "taille": 200}
    bande = {**base, "type": "texte", "texte": "MMM", "style": "bande", "couleur2": "#00ff00"}
    ecran = {
        **avec_fond(type="couleur", couleur="#0000ff"),
        "elements": [
            {**base, "x": 0.25, "y": 0.25, "animation": "glisse"},
            {**base, "x": 0.75, "y": 0.25, "animation": "zoom", "debut": 1.0},
            {**bande, "x": 0.5, "y": 0.75, "taille": 100, "animation": "monte", "fin": 1.2},
        ],
    }
    video = _creer_ecran(ecran, vod, tmp_path)
    # Coin de la première image, centre de la deuxième, bord de la bande.
    points = [(570, 360), (1440, 270), (960, 742)]
    rouge, vert, bleu = (255, 0, 0), (0, 255, 0), (0, 0, 255)
    pendant, apres = _pixels(video, 0.8, *points), _pixels(video, 1.5, *points)
    assert all(map(_proche, pendant, (rouge, bleu, vert))), pendant
    assert all(map(_proche, apres, (rouge, rouge, bleu))), apres
    # L'image glisse depuis la gauche.
    assert _proche(_pixels(video, 0.05, (570, 270))[0], bleu)


@avec_ffmpeg
def test_video_de_fond_musique_et_fondu_au_noir(vod: Path, tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")
    (tmp_path / "musiques").mkdir()
    _ffmpeg("-f", "lavfi", "-i", "sine=440:d=0.5", str(tmp_path / "musiques" / "a.wav"))
    muette = tmp_path / "muette.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=white:s=320x180:r=25:d=3", "-c:v", "libx264", str(muette))
    ecran = {
        **avec_fond(type="video", chemin=str(muette), flou=False, sombre=0.0, duree_video=3.0),
        "elements": [], "musique": "a.wav", "volume": 1.0, "fondu_noir": True,
    }  # fmt: skip
    video = _creer_ecran(ecran, vod, tmp_path)
    assert _proche(_pixels(video, 0, (960, 540))[0], (0, 0, 0))
    assert _proche(_pixels(video, 1, (960, 540))[0], (255, 255, 255))
    son = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "1", "-t", "0.2", "-i", str(video),
         "-ac", "1", "-f", "s16le", "-"], check=True, capture_output=True,
    ).stdout  # fmt: skip
    assert np.abs(np.frombuffer(son, np.int16)).max() > 1000  # la musique recommence


@avec_ffmpeg
def test_annuler_ne_laisse_rien(vod: Path, tmp_path: Path) -> None:
    arret = threading.Event()
    arret.set()
    sortie = tmp_path / "best_of" / "v.mp4"
    with pytest.raises(montage.CreationAnnulee):
        montage.creer(
            vod, [montage.Morceau(vod, 0, 10)], sortie, ressources(tmp_path),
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
    client.dossier = tmp_path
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
    assert etat["video"] is None and not etat["montage"]["intro"]["actif"]
    assert client.post(f"{client.url}/youtube", json={}).status_code == 409

    etat = client.put(
        f"{client.url}/montage", json={"outro": AVEC, "youtube": TEXTES}
    ).get_json()
    assert etat["duree_outro"] == 2
    image = client.get(f"{client.url}/ecran/outro/image")
    assert image.mimetype == "image/jpeg" and image.data.startswith(b"\xff\xd8")
    assert client.get(f"{client.url}/ecran/intro/video").status_code == 404

    assert client.post(f"{client.url}/creer").status_code == 200
    etat = _attendre(client, "creation")
    assert etat["creation"]["erreur"] is None and etat["video"]["actuelle"]
    video = client.get(f"{etat['video']['url']}&telecharger=1")
    assert "Best of VOD du 26_12.mp4" in video.headers["Content-Disposition"]
    # Windows ne peut pas effacer une vidéo encore ouverte par ce téléchargement.
    assert video.data
    video.close()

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


@avec_ffmpeg
def test_modele_repris_par_les_prochains_best_of(client) -> None:
    client.put(f"{client.url}/montage", json={"intro": avec_element(texte="Ma chaîne")})
    assert client.post(f"{client.url}/ecran/intro/modele").status_code == 200
    assert client.post(f"{client.url}/ecran/autre/modele").status_code == 404
    fichier = client.dossier / "parametres" / "best_of_modeles.json"
    modeles = json.loads(fichier.read_text(encoding="utf-8"))
    clips = {"active": False, "police": "inter", "texte": "", "duree": 2.0}
    lus = montage.lire_reglages({}, clips, modeles)
    assert lus["intro"]["actif"] and lus["intro"]["elements"][0]["texte"] == "Ma chaîne"


@avec_ffmpeg
def test_image_ajoutee_puis_affichee(client, tmp_path: Path) -> None:
    image = tmp_path / "image.jpg"
    _ffmpeg("-f", "lavfi", "-i", "color=red:s=4000x100", "-frames:v", "1", str(image))
    nom = client.post("/api/best-of-images", data=image.read_bytes()).get_json()["image"]
    recue = client.get(f"/media-best-of-image/{nom}")
    assert recue.mimetype == "image/png" and recue.data.startswith(b"\x89PNG")
    assert client.post("/api/best-of-images", data=b"faux").status_code == 400
    assert client.get("/media-best-of-image/..%2F..%2Fchoix.csv").status_code == 404
    # Le dossier des images n'est pas pris pour un best of.
    assert client.get("/best-of").status_code == 200


def test_un_best_of_d_avant_les_miniatures_garde_son_intro() -> None:
    enregistres = {"intro": AVEC, "outro": AUCUN, "youtube": TEXTES}
    fiche = {"montage": enregistres, "passages": [passage(0, 10), passage(20, 60)]}
    lus = montage.lire_reglages(fiche, {}, {})
    assert lus["intro"]["elements"][-1]["texte"] == "Salut"
    assert not lus["miniature"]["actif"]
    # Au départ, le milieu du passage le plus long.
    assert lus["miniature"]["fond"]["instant"] == 40


@avec_ffmpeg
def test_miniature_dessinee_a_l_instant_choisi(client) -> None:
    assert client.get(f"{client.url}/miniature").status_code == 404
    bande = {**MINIATURE["elements"][0], "style": "bande", "couleur2": "#00ff00", "y": 0.75}
    # La VOD est blanche au début de chaque seconde, noire ensuite.
    for instant, couleur in ((3.05, (255, 255, 255)), (3.5, (0, 0, 0))):
        fond = {**MINIATURE["fond"], "instant": instant}
        ecran = {**MINIATURE, "fond": fond, "elements": [{**bande, "animation": "fondu"}]}
        assert client.put(f"{client.url}/montage", json={"miniature": ecran}).status_code == 200
        reponse = client.get(f"{client.url}/miniature?telecharger=1")
        assert "Miniature VOD du 26_12.jpg" in reponse.headers["Content-Disposition"]
        image = client.dossier / "mini.jpg"
        image.write_bytes(reponse.data)
        haut, bas = _pixels(image, 0, (960, 200), (960, 700))
        assert _proche(haut, couleur) and _proche(bas, (0, 255, 0)), (haut, bas)
        assert len(reponse.data) <= montage.MINIATURE_MAX
    assert client.get(f"{client.url}/image?instant=3.5").mimetype == "image/jpeg"
    assert client.get(f"{client.url}/image?instant=99").status_code == 404
    # Le modèle ne garde pas l'instant : il n'a de sens que dans cette VOD.
    client.post(f"{client.url}/ecran/miniature/modele")
    fichier = client.dossier / "parametres" / "best_of_modeles.json"
    modele = json.loads(fichier.read_text(encoding="utf-8"))["miniature"]
    assert modele["fond"]["instant"] is None and modele["actif"]


@avec_ffmpeg
def test_la_miniature_part_avec_la_video(client, faux, monkeypatch) -> None:  # noqa: F811
    client.put(f"{client.url}/montage", json={"miniature": MINIATURE, "youtube": TEXTES})
    assert client.post(f"{client.url}/youtube/miniature").status_code == 409
    client.post(f"{client.url}/creer")
    video = client.get(_attendre(client, "creation")["video"]["url"]).data
    monkeypatch.setattr(test_envoi_youtube, "TAILLE", len(video))
    monkeypatch.setattr(envoi_youtube, "MORCEAU", 20_000)
    faux.refus_miniatures = [403]
    assert client.post(f"{client.url}/youtube", json={}).status_code == 200
    etat = _attendre(client, "youtube")
    # Un refus de la miniature ne fait pas croire que la vidéo est perdue.
    assert "La vidéo est bien envoyée" in etat["youtube"]["erreur"]
    assert "youtube.com/verify" in etat["youtube"]["erreur"]
    assert etat["youtube"]["video"]["actuelle"] and not etat["youtube"]["a_verifier"]
    assert etat["youtube"]["video"]["miniature"] is None

    # Elle peut repartir seule, même après une panne passagère.
    faux.refus_miniatures = [404, 503]
    assert client.post(f"{client.url}/youtube/miniature").status_code == 200
    etat = _attendre(client, "youtube")
    assert etat["youtube"]["erreur"] is None and len(faux.ouvertures) == 1
    assert etat["youtube"]["video"]["miniature"] == etat["signature_miniature"]
    assert len(faux.miniatures) == 4 and faux.miniatures[-1][0] == "abc"
    assert faux.miniatures[-1][1].startswith(b"\xff\xd8")

    # La changer ne demande pas de refaire la vidéo.
    autre = {**MINIATURE, "elements": []}
    etat = client.put(f"{client.url}/montage", json={"miniature": autre}).get_json()
    assert etat["video"]["actuelle"]
    assert etat["youtube"]["video"]["miniature"] != etat["signature_miniature"]


def test_les_clips_proches_font_un_seul_chapitre() -> None:
    # Heures d'un vrai best of : 22 passages, donc surtout pas 22 chapitres.
    minutes = [13.6, 14.3, 20.8, 23.4, 27.9, 29.6, 33.6, 37.1, 56.7, 64.7, 81.0, 91.8,
               105.2, 106.4, 113.4, 153.9, 159.1, 171.8, 174.8, 175.5, 178.0, 182.7]  # fmt: skip
    passages = [passage(60 * m, 60 * m + (62 if m == 153.9 else 30)) for m in minutes]
    debuts = [passages[rang]["id"] for rang in (0, 8, 12, 15, 17)]
    assert montage.proposer_chapitres(passages) == debuts


def test_pas_de_chapitres_proposes_sans_vrai_besoin() -> None:
    proches = [passage(100 * i, 100 * i + 60) for i in range(12)]
    assert montage.proposer_chapitres(proches) == []
    assert montage.proposer_chapitres([passage(0, 100), passage(5000, 5100)]) == []
    assert montage.proposer_chapitres([]) == []


def test_chapitres_seulement_si_on_les_a_choisis() -> None:
    fiche = {"passages": [passage(0, 30)], "montage": REGLAGES}
    assert not montage.lire_reglages(fiche, {}, {})["youtube"]["chapitres"]
    fiche["passages"] = [passage(0, 30, "Le pont")]
    assert montage.lire_reglages(fiche, {}, {})["youtube"]["chapitres"]
