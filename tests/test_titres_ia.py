"""Tests des titres proposés par l'IA locale ; Ollama est toujours simulé."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import threading

import pytest

import accroche
import envoi_youtube
import interface
from media import MediaError, find_ffmpeg_tools
import titres_ia
from sous_titres import Caption

URL = "/api/export/vod1/60.000/90.000/youtube/proposer"
INDICATIONS = {"jeu": " EA FC 27 ", "contexte": ""}
TITRES = [
    "je tire à la 90e minute.",
    "Je tire à la 90e minute !",
    "Putain le penalty",
    "Le joueur rate tout",
    "Tout se joue maintenant #foot",
    "Court",
]


class FauxOllama:
    def __init__(self) -> None:
        self.appels: list[dict] = []
        self.vue: object = {"description": "Un penalty à 3-2.", "genre": "football"}
        self.resume: object = {"resume": "Je tire un penalty à 3-2."}
        self.titres: list[object] = [
            {"titres": TITRES, "description": "Penalty. Vous le mettez ?"}
        ]
        self.choix: object = {"choix": [1, 2, 3, 4, 5]}

    def __call__(self, chemin, corps, delai):
        if chemin == "/api/tags":
            return {"models": [{"name": titres_ia.MODELE_DEFAUT}]}
        self.appels.append(corps)
        etape = next(iter(corps["format"]["properties"]))
        if etape != "titres":
            reponse = {"description": self.vue, "resume": self.resume}.get(etape, self.choix)
        else:
            reponse = self.titres.pop(0) if len(self.titres) > 1 else self.titres[0]
        if isinstance(reponse, Exception):
            raise reponse
        return {"message": {"content": json.dumps(reponse)}}

    def demandes(self, etape: str) -> list[str]:
        """Textes envoyés au modèle pour une étape."""
        return [
            corps["messages"][1]["content"]
            for corps in self.appels
            if etape in corps["format"]["properties"]
        ]


@pytest.fixture
def ollama(monkeypatch) -> FauxOllama:
    faux = FauxOllama()
    monkeypatch.setattr(accroche, "_appeler", faux)
    monkeypatch.setattr(titres_ia, "_images", lambda *args: ["aW1hZ2U="])
    return faux


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    clip = tmp_path / "clips" / "vod1" / "clip_01" / "clip_01.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"clip")
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,90,80,9\n", encoding="utf-8"
    )
    return clip


@pytest.fixture
def client(clip: Path, tmp_path: Path, ollama):
    app = interface.create_app(
        tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube"
    )
    app.extensions["choice_store"].set("vod1", 60, 90, "garder")
    return app.test_client()


def test_propositions_propres_et_rien_d_envoye(client, ollama, clip: Path) -> None:
    donnees = client.post(URL, json=INDICATIONS).get_json()

    # Doublons, insultes, troisième personne et titres trop courts sont écartés.
    assert donnees["titres"] == ["Je tire à la 90e minute", "Tout se joue maintenant"]
    assert donnees["description"] == (
        "Penalty. Vous le mettez ?\n\n#EAFC27 #foot #jeudefoot #gaming #twitchfr"
    )
    assert "Un penalty à 3-2." in ollama.demandes("resume")[0]
    assert ollama.demandes("titres")[0] == (
        "Jeu : EA FC 27\nCe qui arrive : Je tire un penalty à 3-2."
    )
    # Les indications sont gardées, mais ni titre ni vidéo ne sont enregistrés.
    fiche = envoi_youtube.lire(clip)
    assert fiche["jeu"] == "EA FC 27" and fiche["titre"] == ""
    assert fiche["video"] is None
    # Les textes proposés respectent les règles de YouTube.
    for titre in donnees["titres"]:
        envoi_youtube.verifier_textes(titre, donnees["description"])


def test_nouvel_essai_si_tout_est_ecarte(client, ollama) -> None:
    mauvais = {"titres": ["Quelle merde ce jeu"], "description": ""}
    ollama.titres = [mauvais, mauvais, {"titres": ["Il est derrière moi"], "description": ""}]
    assert client.post(URL, json=INDICATIONS).get_json()["titres"] == ["Il est derrière moi"]

    ollama.titres = [mauvais]
    reponse = client.post(URL, json=INDICATIONS)
    assert reponse.status_code == 502 and "réessaie" in reponse.get_json()["erreur"]


def test_les_paroles_n_arrivent_jamais_jusqu_aux_titres(ollama, clip: Path) -> None:
    texte = "Je peux pas fermer la porte / Théo je vais te niquer / Oh non"
    ollama.resume = {"resume": "Je suis devant une porte."}
    ollama.titres = [{"titres": ["La porte reste ouverte"], "description": ""}]
    titres_ia.proposer(clip, 10, 30, texte, "", "")
    # Le résumé lit les paroles sans les insultes ; les titres ne lisent que lui.
    assert "Paroles : Je peux pas fermer la porte / Oh non" in ollama.demandes("resume")[0]
    assert set(ollama.demandes("titres")) == {"Ce qui arrive : Je suis devant une porte."}


def test_l_indication_remplace_le_resume(ollama, clip: Path) -> None:
    titres_ia.proposer(clip, 10, 30, "Allez tire", "", "je rate un penalty")
    assert ollama.demandes("resume") == []
    assert set(ollama.demandes("titres")) == {
        "Ce qui arrive : je rate un penalty\nDécor : Un penalty à 3-2."
    }


@pytest.mark.parametrize(
    ("choix", "attendu"),
    [
        ({"choix": [7, 2, 2, 5, 1]}, [7, 2, 5, 1]),
        ({"choix": [99, "2", 0]}, [1, 2, 3, 4, 5]),
        ({}, [1, 2, 3, 4, 5]),
        (OSError(), [1, 2, 3, 4, 5]),
    ],
)
def test_le_modele_garde_les_meilleurs(ollama, clip: Path, choix, attendu) -> None:
    titres = [f"Un titre numéro {rang}" for rang in range(1, 8)]
    ollama.titres = [
        {"titres": titres[:4], "description": ""},
        {"titres": titres[4:], "description": ""},
    ]
    ollama.choix = choix
    donnees = titres_ia.proposer(clip, 10, 30, "", "", "")
    assert donnees["titres"] == [titres[rang - 1] for rang in attendu]


def test_images_illisibles_les_paroles_suffisent(client, ollama, monkeypatch) -> None:
    def panne(*args):
        raise OSError

    monkeypatch.setattr(titres_ia, "_images", panne)
    corps = {"jeu": "", "contexte": "je rate un penalty"}
    donnees = client.post(URL, json=corps).get_json()
    assert donnees["titres"] and donnees["description"].endswith("#gaming #twitchfr")

    # Sans image, sans parole et sans indication, l'IA inventerait tout.
    reponse = client.post(URL, json={"jeu": "", "contexte": ""})
    assert reponse.status_code == 502 and "ce qui se passe" in reponse.get_json()["erreur"]


@pytest.mark.parametrize("panne", [OSError(), ValueError()])
def test_ollama_absent_ou_en_panne(client, ollama, monkeypatch, panne) -> None:
    ollama.titres = [panne]
    assert client.post(URL, json=INDICATIONS).status_code == 502

    def absent(*args):
        raise panne

    monkeypatch.setattr(accroche, "_appeler", absent)
    reponse = client.post(URL, json=INDICATIONS)
    assert reponse.status_code == 502 and "ouvre Ollama" in reponse.get_json()["erreur"]


def test_une_seule_demande_a_la_fois(client, ollama, monkeypatch) -> None:
    dedans, sortir = threading.Event(), threading.Event()

    def lent(*args):
        dedans.set()
        sortir.wait(10)
        return []

    monkeypatch.setattr(titres_ia, "_images", lent)
    autre = client.application.test_client()
    fil = threading.Thread(target=lambda: autre.post(URL, json=INDICATIONS))
    fil.start()
    assert dedans.wait(10)
    assert client.post(URL, json=INDICATIONS).status_code == 409
    sortir.set()
    fil.join(10)
    monkeypatch.setattr(titres_ia, "_images", lambda *args: ["aW1hZ2U="])
    assert client.post(URL, json=INDICATIONS).status_code == 200


@pytest.mark.parametrize(
    "corps", [None, {}, {"jeu": 1, "contexte": ""}, {"jeu": "a" * 201, "contexte": ""}]
)
def test_mauvaises_indications(client, ollama, corps) -> None:
    assert client.post(URL, json=corps).status_code == 400
    assert ollama.appels == []


def test_paroles_sans_passage_coupe_ni_phrase_inventee() -> None:
    captions = [
        Caption(0, 2, "Coupé"),
        Caption(3, 4, "Il est là"),
        Caption(5, 6, "Sous-titrage Société Radio-Canada"),
        Caption(7, 8, "*Bruit de feu*"),
        Caption(9, 10, "Non !"),
    ]
    assert titres_ia.paroles(captions, [(0, 2.5)]) == "Il est là / Non !"


@pytest.mark.parametrize(
    ("titre", "garde"),
    [
        ("Je suis nul à chier", False),
        ("Quel connard ce gardien", False),
        ("Je vais te niquer", False),
        ("Ce console est en feu", True),
        ("Le contrôle de trop", True),
        ("Sa mère débarque en plein live", True),
    ],
)
def test_filtre_des_mots_vulgaires(titre: str, garde: bool) -> None:
    assert bool(titres_ia.trier_titres([titre])) is garde


@pytest.mark.parametrize(
    ("titre", "garde"),
    [
        ("Je peux pas fermer la porte", False),
        ("Je ne peux pas fermer cette porte", False),
        ("Il faut que j'active les pompes", False),
        ("Bob le bricoleur", False),
        ("La porte reste ouverte", True),
        ("Il y a un homme aux toilettes", True),
        ("Je cherche à rallumer la centrale", True),
    ],
)
def test_aucune_phrase_des_paroles(titre: str, garde: bool) -> None:
    dites = (
        "Il y a un mec là / Je peux pas fermer la porte / Faut que j'active les pompes"
        " / Vu que je suis Bob le bricoleur"
    )
    assert bool(titres_ia.trier_titres([titre], dites)) is garde


def test_titres_sobres() -> None:
    assert titres_ia.trier_titres(["Un mec couvert de sang", "Le pire cauchemar"]) == []
    assert titres_ia.trier_titres(["« Demi-tour » en vitesse !", "La porte s'ouvre…"]) == [
        "Demi-tour en vitesse",
        "La porte s'ouvre",
    ]
    # Le mot reste permis quand il vient de l'utilisateur.
    assert titres_ia.trier_titres(["Encore mort au même saut"], "", "je suis mort") != []


def test_images_prises_dans_le_clip(tmp_path: Path) -> None:
    try:
        tools = find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(str(exc))
    video = tmp_path / "clip.mp4"
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-f", "lavfi"]
        + ["-i", "color=red:size=320x180:rate=10:duration=4"]
        + ["-c:v", "libx264", "-preset", "ultrafast", str(video)],
        check=True,
    )
    # Instants hors du clip ramenés dedans, sans doublon.
    images = titres_ia._images(video, 2, 4)
    assert len(images) == 3  # à 0, 2 et 3,5 s
    assert all(image.startswith("/9j/") for image in images)


def test_consignes_des_stats_ajoutees_aux_titres(clip, ollama) -> None:
    titres_ia.proposer(clip, 20, 30, "", "", "je tombe", ["Aucun titre n'est une question."])
    [systeme, *_] = [
        corps["messages"][0]["content"]
        for corps in ollama.appels
        if "titres" in corps["format"]["properties"]
    ]
    assert systeme.endswith("- Aucun titre n'est une question.")


def test_reaction_d_un_short(ollama, monkeypatch) -> None:
    ollama.choix = {"reaction": "peur"}
    assert titres_ia.classer_reaction({"titre": "Bouh"}, ["peur", "rire"]) == "peur"
    assert "Titre : Bouh" in ollama.demandes("reaction")[0]

    def eteint(*args):
        raise accroche.AccrocheError("éteint")

    monkeypatch.setattr(accroche, "verifier_modele", eteint)
    assert titres_ia.classer_reaction({"titre": "Bouh"}, ["peur"]) is None
