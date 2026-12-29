"""Tests de la connexion à YouTube ; Google est toujours simulé."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import interface
import youtube
from youtube import PORTEES, URL_CHAINE, URL_JETON, URL_REVOCATION

SECRETS = ("secret-client", "acces-1", "acces-2", "renouvellement-1")
FICHIER = json.dumps(
    {"installed": {"client_id": "123456-abc.apps.googleusercontent.com", "client_secret": "secret-client"}}
).encode()


class Google:
    """Réponses de Google, et liste des appels reçus."""

    def __init__(self) -> None:
        self.appels: list[tuple[str, dict | None, str | None]] = []
        self.reponses = {
            URL_JETON: {
                "access_token": "acces-1",
                "expires_in": 3600,
                "refresh_token": "renouvellement-1",
                "scope": " ".join(PORTEES),
            },
            URL_CHAINE: {"items": [{"snippet": {"title": "Ma chaîne"}}]},
            URL_REVOCATION: {},
        }

    def __call__(self, url, *, formulaire=None, jeton=None):
        self.appels.append((url, formulaire, jeton))
        reponse = self.reponses[url]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse


@pytest.fixture
def google(monkeypatch) -> Google:
    faux = Google()
    monkeypatch.setattr(youtube, "_appeler", faux)
    monkeypatch.setattr(youtube.webbrowser, "open", lambda url: True)
    return faux


@pytest.fixture
def dossier(tmp_path: Path) -> Path:
    return tmp_path / "youtube"


@pytest.fixture
def client(tmp_path: Path, dossier: Path, google: Google):
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv", dossier)
    app.config["TESTING"] = True
    return app.test_client()


def _demarrer(client) -> dict[str, str]:
    client.post("/api/youtube/identifiants", data=FICHIER)
    url = client.post("/api/youtube/connexion").get_json()["url"]
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def _repondre(demande: dict[str, str], **valeurs: str) -> str:
    adresse = demande["redirect_uri"] + "/?" + urllib.parse.urlencode(valeurs)
    ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with ouvreur.open(adresse, timeout=5) as reponse:
        return reponse.read().decode()


def _connecter(client) -> dict[str, str]:
    demande = _demarrer(client)
    _repondre(demande, state=demande["state"], code="le-code")
    return demande


def test_connexion_complete_sans_montrer_de_secret(client, google, dossier) -> None:
    demande = _demarrer(client)
    assert demande["redirect_uri"].startswith("http://127.0.0.1:")
    assert demande["code_challenge_method"] == "S256"
    assert client.get("/api/youtube").get_json()["en_attente"] is True

    page = _repondre(demande, state=demande["state"], code="le-code")

    assert "YouTube est connecté" in page
    reponse = client.get("/api/youtube")
    assert reponse.get_json() == {
        "identifiants": True,
        "connecte": True,
        "chaine": "Ma chaîne",
        "en_attente": False,
        "erreur": None,
        "activation": None,
    }
    assert not any(secret in page + reponse.text for secret in SECRETS)
    _, formulaire, _ = google.appels[0]
    assert formulaire["code"] == "le-code"
    assert formulaire["redirect_uri"] == demande["redirect_uri"]
    assert len(formulaire["code_verifier"]) >= 43
    # Une nouvelle instance retrouve la connexion.
    assert youtube.Connexion(dossier).etat()["connecte"] is True


def test_reponse_avec_un_mauvais_etat_est_ignoree(client, google) -> None:
    demande = _demarrer(client)

    with pytest.raises(urllib.error.HTTPError) as erreur:
        _repondre(demande, state="faux", code="vol")

    assert erreur.value.code == 404
    assert google.appels == []
    assert client.get("/api/youtube").get_json()["en_attente"] is True
    client.post("/api/youtube/annuler")
    assert client.get("/api/youtube").get_json()["en_attente"] is False


def test_refus_et_autorisation_incomplete(client, google) -> None:
    demande = _demarrer(client)
    assert "impossible" in _repondre(
        demande, state=demande["state"], error="access_denied"
    )
    assert "refusé" in client.get("/api/youtube").get_json()["erreur"]

    google.reponses[URL_JETON]["scope"] = PORTEES[0]
    _connecter(client)
    etat = client.get("/api/youtube").get_json()
    assert etat["connecte"] is False
    assert "deux cases" in etat["erreur"]


def test_compte_sans_chaine(client, google) -> None:
    google.reponses[URL_CHAINE] = {"items": []}
    _connecter(client)

    etat = client.get("/api/youtube").get_json()
    assert etat["connecte"] is False
    assert "Aucune chaîne" in etat["erreur"]


def test_api_pas_activee_garde_l_autorisation(client, google) -> None:
    google.reponses[URL_CHAINE] = youtube.erreur_google(403, b"accessNotConfigured")
    _connecter(client)
    etat = client.get("/api/youtube").get_json()
    assert etat["connecte"] is True and etat["chaine"] is None
    assert "YouTube Data API v3" in etat["erreur"]
    # Le lien ouvre le projet du fichier, pas le dernier projet consulté.
    assert etat["activation"].endswith("/overview?project=123456")

    google.reponses[URL_CHAINE] = {"items": [{"snippet": {"title": "Ma chaîne"}}]}
    etat = client.post("/api/youtube/verifier").get_json()
    assert etat["chaine"] == "Ma chaîne" and etat["erreur"] is None
    assert etat["activation"] is None


def test_jeton_renouvele_puis_autorisation_retiree(client, google, dossier) -> None:
    _connecter(client)
    fichier = dossier / "jeton.json"
    jeton = json.loads(fichier.read_text(encoding="utf-8"))
    fichier.write_text(json.dumps({**jeton, "expire": time.time()}), encoding="utf-8")
    google.reponses[URL_JETON] = {"access_token": "acces-2", "expires_in": 3600}

    connexion = youtube.Connexion(dossier)
    assert connexion.jeton_acces() == "acces-2"
    # Le jeton durable est conservé.
    enregistre = json.loads(fichier.read_text(encoding="utf-8"))
    assert enregistre["renouvellement"] == "renouvellement-1"

    google.reponses[URL_CHAINE] = youtube.erreur_google(401, b"{}")
    etat = client.post("/api/youtube/verifier").get_json()
    assert etat["connecte"] is False
    assert "Reconnecte-toi" in etat["erreur"]


def test_deconnexion_meme_si_google_ne_repond_pas(client, google, dossier) -> None:
    _connecter(client)
    google.reponses[URL_REVOCATION] = youtube.YouTubeErreur("panne")

    reponse = client.post("/api/youtube/deconnexion").get_json()

    assert reponse["connecte"] is False and reponse["avertissement"]
    assert google.appels[-1][1] == {"token": "renouvellement-1"}
    assert not (dossier / "jeton.json").exists()


def test_demande_sans_reponse_expire(client, monkeypatch) -> None:
    monkeypatch.setattr(youtube, "DELAI_AUTORISATION", 0.05)
    _demarrer(client)
    limite = time.monotonic() + 5
    while client.get("/api/youtube").get_json()["en_attente"]:
        assert time.monotonic() < limite
        time.sleep(0.01)

    assert "Recommence" in client.get("/api/youtube").get_json()["erreur"]


@pytest.mark.parametrize(
    "contenu", [b"", b"[]", b"{}", b'{"installed": {}}', b'{"web": {"client_id": "a"}}']
)
def test_mauvais_fichier_refuse(client, dossier, contenu: bytes) -> None:
    reponse = client.post("/api/youtube/identifiants", data=contenu)

    assert reponse.status_code == 400
    assert reponse.get_json()["erreur"]
    assert not dossier.exists()
    assert client.post("/api/youtube/connexion").status_code == 409


def test_routes_protegees_et_dossier_hors_du_projet(client, monkeypatch, tmp_path) -> None:
    refus = client.post(
        "/api/youtube/connexion", headers={"Origin": "http://evil.example"}
    )
    assert refus.status_code == 403

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    projet = Path(interface.__file__).resolve().parent.parent
    assert youtube.dossier_defaut() == tmp_path / "Local" / "Clippah" / "youtube"
    assert projet not in youtube.dossier_defaut().parents


def test_erreur_reseau_ne_cite_pas_le_secret(monkeypatch) -> None:
    def panne(*args, **kwargs):
        raise urllib.error.URLError("secret-client")

    monkeypatch.setattr(youtube.urllib.request, "urlopen", panne)
    with pytest.raises(youtube.YouTubeErreur) as erreur:
        youtube._appeler(URL_JETON, formulaire={"client_secret": "secret-client"})
    assert "secret-client" not in str(erreur.value)


def test_reponse_coupee_est_une_panne(monkeypatch) -> None:
    def coupee(*args, **kwargs):
        raise http.client.IncompleteRead(b"{")

    monkeypatch.setattr(youtube.urllib.request, "urlopen", coupee)
    with pytest.raises(youtube.PanneYouTube):
        youtube._appeler(URL_CHAINE)


@pytest.mark.parametrize("pendant", ["rien", "deconnexion", "autre-compte"])
def test_renouveler_le_jeton_ne_bloque_pas_les_pages(
    client, dossier, monkeypatch, pendant: str
) -> None:
    _connecter(client)
    fichier = dossier / "jeton.json"
    jeton = json.loads(fichier.read_text(encoding="utf-8"))
    fichier.write_text(json.dumps({**jeton, "expire": 0}), encoding="utf-8")
    autre = {**jeton, "acces": "autre", "renouvellement": "autre-durable"}
    connexion = youtube.Connexion(dossier)
    etats: list[dict] = []

    def google_lent(url, **options):
        # Une page demande l'état pendant que Google répond.
        page = threading.Thread(target=lambda: etats.append(connexion.etat()), daemon=True)
        page.start()
        page.join(5)
        if pendant == "deconnexion":
            fichier.unlink()
        elif pendant == "autre-compte":
            fichier.write_text(json.dumps(autre), encoding="utf-8")
        return {"access_token": "acces-2", "expires_in": 3600}

    monkeypatch.setattr(youtube, "_appeler", google_lent)
    if pendant == "rien":
        assert connexion.jeton_acces() == "acces-2"
    else:
        with pytest.raises(youtube.YouTubeErreur):
            connexion.jeton_acces()
    assert len(etats) == 1 and etats[0]["connecte"]
    if pendant == "deconnexion":
        assert not fichier.exists()
    elif pendant == "autre-compte":
        assert json.loads(fichier.read_text(encoding="utf-8")) == autre
