"""Tests des stats des shorts, sans jamais joindre YouTube ni l'IA."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import time

import pytest

import interface
import statistiques
from statistiques import comparer, consignes, lecons, Statistiques, StatsRefus
import youtube

# Mardi : la dernière semaine finie va du 21 au 27 décembre.
DEPART = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def video(titre: str = "Un titre", jours: float = 5, vues: int = 100, **autres) -> dict:
    return {
        "titre": titre,
        "description": "",
        "publiee": (DEPART - timedelta(days=jours)).isoformat(),
        "publique": True,
        "duree": 31,
        "vues": vues,
        "likes": 2,
        "commentaires": 0,
        **autres,
    }


def mesures(vues: float, **autres) -> dict[str, float]:
    return {
        "views": vues, "likes": 1, "comments": 0, "shares": 3,
        "subscribersGained": 1, "averageViewPercentage": 80, **autres,
    }  # fmt: skip


class FausseConnexion:
    def __init__(self) -> None:
        self.connecte = True
        self.chaine: str | None = "Ma chaîne"
        self.sur_youtube: dict[str, dict] = {"a": video()}
        self.rapports: dict[str, dict] = {}
        self.erreur: Exception | None = None
        self.lectures = 0
        self.tableaux: list[tuple] = []
        self.pannes: set[str] = set()
        self.demandes: list[tuple[str, str]] = []

    def etat(self) -> dict:
        return {"connecte": self.connecte, "chaine": self.chaine if self.connecte else None}

    def mesures(self) -> dict:
        self.lectures += 1
        return {ident: dict(v) for ident, v in self.sur_youtube.items()}

    def rapport(self, debut: str, fin: str, idents: list[str]) -> dict:
        self.demandes.append((debut, fin))
        if self.erreur:
            raise self.erreur
        return self.rapports.get(debut, {})

    def compte(self) -> dict:
        return {"abonnes": 7, "vues": 300}

    def tableau(self, debut, fin, mesures, dimensions="", **options) -> list[dict]:
        self.tableaux.append((str(debut), str(fin), dimensions, options))
        if dimensions in self.pannes:
            raise youtube.PanneYouTube("panne")
        if dimensions == "day":
            jour, dernier = date.fromisoformat(str(debut)), date(2026, 12, 26)
            return [
                {"day": str(jour + timedelta(days=n)), **dict.fromkeys(mesures, 1.0)}
                for n in range((dernier - jour).days + 1)
            ]
        return [dict.fromkeys(mesures, 5.0)]

    def activation_stats(self) -> str:
        return "https://exemple"


@pytest.fixture
def connexion() -> FausseConnexion:
    return FausseConnexion()


def creer(tmp_path: Path, connexion, **options) -> Statistiques:
    options.setdefault("horloge", lambda: DEPART)
    return Statistiques(tmp_path / "stats.json", connexion, dict, **options)


def short(titre: str, vues: int, **autres) -> dict:
    return {**video(titre, vues=vues), "reaction": None, **autres}


def test_une_difference_nette_devient_une_consigne() -> None:
    questions = [short("Tu ferais quoi ?", 1000 + n) for n in range(5)]
    autres = [short("La porte est ouverte", 100 + n) for n in range(5)]

    tableaux = comparer(questions + autres)

    question = next(t for t in tableaux if t["critere"] == "titre_question")
    assert question["plus_vu"] == "Avec"
    assert [g["nom"] for g in question["groupes"]] == ["Avec", "Sans"]
    assert question["groupes"][0]["vues"] == 1002
    assert "Question dans le titre : « Avec » fait plus de vues." in lecons(tableaux)
    assert consignes(tableaux) == ["Au moins trois titres sont des questions."]


@pytest.mark.parametrize(
    ("hauts", "bas"),
    [
        ([1000] * 4, [100] * 20),  # pas assez de shorts
        ([110] * 5, [100] * 5),  # écart trop faible
        ([1, 1, 200, 200, 200], [2, 2, 100, 300, 300]),  # un coup de chance
    ],
)
def test_pas_de_conclusion_sans_difference_nette(hauts, bas) -> None:
    shorts = [short("Quoi ?", v) for v in hauts] + [short("Porte", v) for v in bas]
    tableaux = comparer(shorts)
    question = next(t for t in tableaux if t["critere"] == "titre_question")
    assert question["plus_vu"] is None
    assert consignes(tableaux) == []


def test_groupes_des_titres_et_des_descriptions() -> None:
    def groupes(un_short: dict) -> dict:
        return {t["critere"]: [g["nom"] for g in t["groupes"]] for t in comparer([un_short])}

    trouves = groupes(short("TU OUVRE LA PORTE #horreur", 1, description="#a #b"))
    assert trouves["titre_majuscules"] == ["Majuscules"]
    assert trouves["titre_hashtags"] == ["Avec"]
    assert trouves["description"] == ["Vide ou hashtags seuls"]
    assert trouves["reaction"] == trouves["jeu"] == []
    trouves = groupes(short("Je tombe", 1, description="Et vous ?\n#a", reaction="peur"))
    assert trouves["titre_je"] == ["Avec « je »"]
    assert trouves["description"] == ["Avec une question"]
    assert trouves["reaction"] == ["Peur ou sursaut"]


def test_lecture_garde_les_shorts_publics_et_les_details(tmp_path, connexion) -> None:
    connexion.sur_youtube = {
        "a": video("Vu", 5, 200),
        "neuf": video("Neuf", 1),
        "prive": video(publique=False),
        "long": video(duree=700),
    }
    connexion.rapports = {
        "2026-12-23": {"a": mesures(200)},
        "2026-12-21": {"a": mesures(150)},
    }
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    etat = stats.etat()

    assert [v["id"] for v in etat["videos"]] == ["a", "neuf", "long"]
    # Une vidéo longue a ses stats, mais ne se compare pas aux shorts.
    assert etat["nombre_shorts"] == 2 and etat["videos"].pop(2)["short"] is False
    assert etat["videos"][0]["retention"] == 80 and etat["videos"][0]["partages"] == 3
    # (2 likes + 3 partages) pour 200 vues.
    assert etat["videos"][0]["engagement"] == 2.5
    assert [s["recent"] for s in etat["videos"]] == [False, True]
    assert etat["comparables"] == 1
    assert etat["compte"]["abonnes"] == 7 and etat["direct"]["points"][0]["vues"] == 400
    assert etat["detail"] == "ok" and etat["a_relire"] is False
    [semaine] = etat["semaines"]
    assert semaine["debut"] == "2026-12-21" and semaine["vues"] == 150
    # Le dimanche date de deux jours : YouTube peut encore ajouter des vues.
    assert semaine["exact"] and semaine["provisoire"]
    assert semaine["meilleur"] == {"titre": "Vu", "vues": 150}
    # Une autre instance retrouve tout, sans relire la chaîne.
    autre = creer(tmp_path, connexion)
    autre.actualiser()
    assert autre.etat() == stats.etat() and connexion.lectures == 1
    autre.actualiser(forcer=True)
    assert connexion.lectures == 2


def test_une_semaine_finie_n_est_lue_qu_une_fois(tmp_path, connexion) -> None:
    connexion.sur_youtube = {"a": video(jours=12)}
    connexion.rapports = {
        "2026-12-14": {"a": mesures(100)}, "2026-12-21": {"a": mesures(150)}
    }  # fmt: skip
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    connexion.demandes.clear()
    stats.actualiser(forcer=True)

    assert [debut for debut, _ in connexion.demandes] == ["2026-12-16", "2026-12-21"]
    derniere, avant = stats.etat()["semaines"]
    assert derniere["evolution"] == 50 and not avant["provisoire"]


@pytest.mark.parametrize(
    ("erreur", "detail"),
    [
        (youtube.StatsInactives("x"), "inactive"),
        (youtube.StatsNonAutorisees("x"), "autorisation"),
        (youtube.PanneYouTube("x"), "panne"),
    ],
)
def test_sans_analytics_les_vues_suffisent(tmp_path, connexion, erreur, detail) -> None:
    connexion.erreur = erreur
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    etat = stats.etat()
    assert etat["detail"] == detail
    assert etat["videos"][0]["vues"] == 100 and etat["videos"][0]["retention"] is None
    assert etat["semaines"][0]["vues"] == 100 and not etat["semaines"][0]["exact"]


def test_autorisation_expiree_ne_detruit_rien(tmp_path, connexion) -> None:
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    connexion.erreur = youtube.ConnexionExpiree("expirée")
    with pytest.raises(youtube.ConnexionExpiree):
        stats.actualiser(forcer=True)
    assert len(stats.etat()["videos"]) == 1
    connexion.connecte = False
    with pytest.raises(StatsRefus):
        stats.actualiser()


def test_une_autre_chaine_n_affiche_pas_les_anciens_shorts(tmp_path, connexion) -> None:
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    connexion.chaine = "Autre"
    assert stats.etat()["videos"] == [] and stats.etat()["a_relire"] is True


def test_reaction_devinee_puis_corrigee(tmp_path, connexion) -> None:
    vus = []

    def deviner(un_short):
        vus.append(un_short["titre"])
        return "peur"

    stats = creer(tmp_path, connexion, deviner=deviner)
    stats.actualiser()
    limite = time.monotonic() + 5
    while stats.etat()["classement"] and time.monotonic() < limite:
        time.sleep(0.01)
    [lu] = stats.etat()["videos"]
    assert (lu["reaction"], lu["reaction_auto"]) == ("peur", True)

    stats.choisir_reaction("a", "rire")
    stats.actualiser(forcer=True)
    [lu] = stats.etat()["videos"]
    assert (lu["reaction"], lu["reaction_auto"]) == ("rire", False)
    assert vus == ["Un titre"]
    for ident, reaction in (("inconnu", "rire"), ("a", "inventée"), ("a", [])):
        with pytest.raises(StatsRefus):
            stats.choisir_reaction(ident, reaction)


def test_fichier_abime_mis_de_cote(tmp_path, connexion) -> None:
    (tmp_path / "stats.json").write_text("{", encoding="utf-8")
    assert creer(tmp_path, connexion).etat()["videos"] == []
    assert (tmp_path / "stats.json.abime").read_text(encoding="utf-8") == "{"


def test_nouveau_resume_jusqu_a_l_ouverture(tmp_path, connexion) -> None:
    stats = creer(tmp_path, connexion)
    assert stats.nouveau_resume() is False
    stats.actualiser()
    assert stats.nouveau_resume() is True
    stats.noter_vue()
    assert stats.nouveau_resume() is False


def test_page_et_api(tmp_path) -> None:
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "yt")
    client = app.test_client()
    assert "Ce qui marche" in client.get("/stats").text
    assert client.get("/api/stats").get_json()["connecte"] is False
    assert client.post("/api/stats/actualiser", json={}).status_code == 409
    assert client.post("/api/stats/reaction", json={"id": []}).status_code == 409
    assert client.post("/api/stats/inconnue", json={}).status_code == 404


def test_rapport_et_mesures_de_youtube(tmp_path, monkeypatch) -> None:
    dossier = tmp_path / "youtube"
    dossier.mkdir()
    (dossier / "jeton.json").write_text(
        json.dumps({"acces": "x", "expire": time.time() + 999, "renouvellement": "y"})
    )
    urls = []

    def appeler(url, *, formulaire=None, jeton=None):
        urls.append(url)
        if url.startswith(youtube.URL_RAPPORT):
            return {
                "columnHeaders": [{"name": "video"}, {"name": "views"}],
                "rows": [["a", 12]],
            }
        if "/channels?" in url:
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "U"}}}]}
        if "/playlistItems?" in url:
            return {"items": [{"contentDetails": {"videoId": "a"}}]}
        return {
            "items": [
                {
                    "id": "a",
                    "snippet": {"title": "T", "publishedAt": "2026-12-01T00:00:00Z"},
                    "status": {"privacyStatus": "public"},
                    "statistics": {"viewCount": "7"},
                    "contentDetails": {"duration": "PT1M3S"},
                }
            ]
        }

    monkeypatch.setattr(youtube, "_appeler", appeler)
    connexion = youtube.Connexion(dossier)
    lue = connexion.mesures()["a"]
    assert (lue["vues"], lue["likes"], lue["duree"], lue["publique"]) == (7, None, 63, True)
    assert connexion.rapport("2026-12-01", "2026-12-07", ["a"]) == {"a": {"views": 12.0}}
    assert "yt-analytics" not in urls[-1] and "video%3D%3Da" in urls[-1]


def test_erreurs_d_analytics_reconnues() -> None:
    inactive = b'{"reason": "SERVICE_DISABLED", "service": "youtubeanalytics.googleapis.com"}'
    assert isinstance(youtube.erreur_google(403, inactive), youtube.StatsInactives)
    portee = b'{"reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}'
    assert isinstance(youtube.erreur_google(403, portee), youtube.StatsNonAutorisees)
    # L'API principale garde son propre message.
    autre = b'{"reason": "SERVICE_DISABLED", "service": "youtube.googleapis.com"}'
    assert str(youtube.erreur_google(403, autre)) == youtube.API_INACTIVE


def test_detail_finit_au_dernier_jour_compte(tmp_path, connexion) -> None:
    connexion.sur_youtube = {"a": video(jours=60), "b": video(jours=0)}
    stats = creer(tmp_path, connexion)
    stats.actualiser()

    recu = stats.detail("7")
    assert (recu["du"], recu["jusqu_au"]) == ("2026-12-20", "2026-12-26")
    assert len(recu["jours"]) == 7 and recu["total"]["views"] == 5 and recu["avant"]
    avant = [t for t in connexion.tableaux if t[:2] == ("2026-12-13", "2026-12-19")]
    assert len(avant) == 1 and "retention" not in recu
    appels = len(connexion.tableaux)
    stats.detail("7")
    assert len(connexion.tableaux) == appels

    fiche = stats.detail("tout", "a")
    assert fiche["retention"] and fiche["avant"] is None and "videos" not in fiche
    recherches = connexion.tableaux[-1:] and [
        t[3]["filtres"] for t in connexion.tableaux if t[2] == "insightTrafficSourceDetail"
    ]
    assert recherches[-1] == "insightTrafficSourceType==YT_SEARCH;video==a"
    # Une vidéo toute neuve n'a encore aucun jour compté.
    assert stats.detail("28", "b")["jours"] == []
    for periode, ident in (("12", None), ("7", "inconnue"), (None, None)):
        with pytest.raises(StatsRefus):
            stats.detail(periode, ident)


def test_un_rapport_en_panne_ne_cache_pas_les_autres(tmp_path, connexion) -> None:
    connexion.pannes = {"country"}
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    recu = stats.detail("28")
    assert recu["pays"] is None and recu["sources"] and recu["manquants"] == ["pays"]
    # Rien n'est gardé : le prochain essai redemande tout.
    connexion.pannes = set()
    assert stats.detail("28")["pays"]


def test_vues_gagnees_depuis_un_jour(tmp_path, connexion) -> None:
    heure = [DEPART]
    stats = creer(tmp_path, connexion, horloge=lambda: heure[0])
    for ecart, vues in ((0, 100), (10, 130), (30, 190)):
        heure[0] = DEPART + timedelta(hours=ecart)
        connexion.sur_youtube["a"]["vues"] = vues
        stats.actualiser(forcer=True)
    direct = stats.resume()["direct"]
    # Le relevé d'il y a 30 heures est le plus récent qui ait au moins un jour.
    assert direct["gagnees"] == 90 and len(direct["points"]) == 3
    heure[0] = DEPART + timedelta(days=10)
    stats.actualiser(forcer=True)
    # Anciens : un seul relevé par jour.
    assert [p["vues"] for p in stats.resume()["direct"]["points"]] == [130, 190, 190]


def test_fichier_d_une_ancienne_version(tmp_path, connexion) -> None:
    stats = creer(tmp_path, connexion)
    stats.actualiser()
    stats.choisir_reaction("a", "peur")
    fichier = tmp_path / "stats.json"
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    del donnees["releves"], donnees["compte"], donnees["videos"]["a"]["short"]
    fichier.write_text(json.dumps(donnees), encoding="utf-8")
    [lue] = creer(tmp_path, connexion).etat()["videos"]
    assert lue["reaction"] == "peur" and lue["short"] is True


def test_accueil_compte_ce_qui_reste_a_faire(tmp_path) -> None:
    dossier = tmp_path / "clips" / "vod1"
    lignes = ["nom,debut,fin,pic,score"]
    for rang in (1, 2, 3):
        clip = dossier / f"clip_0{rang}" / f"clip_0{rang}.mp4"
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b"clip")
        lignes.append(f"clip_0{rang}.mp4,{rang * 100},{rang * 100 + 30},{rang * 100 + 20},9")
    (dossier / "clips.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "yt")
    app.extensions["choice_store"].set("vod1", 100, 130, "garder")
    app.extensions["choice_store"].set("vod1", 200, 230, "jeter")
    donnees = app.test_client().get("/api/accueil").get_json()
    assert (donnees["a_trier"], donnees["a_creer"], donnees["a_publier"]) == (1, 1, 0)
    [live] = donnees["lives"]
    assert (live["total"], live["tries"], live["gardes"], live["publies"]) == (3, 2, 1, 0)
    assert donnees["connecte"] is False and donnees["prochaines"] == []


def test_fichier_bloque_un_instant_n_est_pas_mis_de_cote(
    tmp_path, connexion, monkeypatch
) -> None:
    creer(tmp_path, connexion).actualiser()
    lire, pannes = Path.read_text, [PermissionError("bloqué")]

    def bloque(self: Path, *args, **kwargs) -> str:
        if self.name == "stats.json" and pannes:
            raise pannes.pop()
        return lire(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", bloque)
    assert creer(tmp_path, connexion).etat()["videos"]
    assert not (tmp_path / "stats.json.abime").exists()
