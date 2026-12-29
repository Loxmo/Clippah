"""Tests de la connexion à TikTok ; TikTok est toujours simulé."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import interface
import tiktok

CLE = {"client_key": " cle-1 ", "client_secret": "secret-client"}
SECRETS = ("secret-client", "acces-1", "acces-2", "durable-1", "durable-2")


class TikTok:
    def __init__(self) -> None:
        self.appels: list[tuple[str, dict | None, str | None]] = []
        self.reponses = {
            tiktok.URL_JETON: {
                "access_token": "acces-1",
                "expires_in": 86400,
                "refresh_token": "durable-1",
                "scope": "user.info.basic,video.upload",
            },
            tiktok.URL_COMPTE: {"data": {"user": {"display_name": "Mon compte"}}},
            tiktok.URL_REVOCATION: {},
        }

    def __call__(self, url, *, formulaire=None, donnees=None, jeton=None):
        self.appels.append((url, formulaire, jeton))
        reponse = self.reponses[url]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse


@pytest.fixture
def site(monkeypatch) -> TikTok:
    faux = TikTok()
    monkeypatch.setattr(tiktok, "appeler", faux)
    monkeypatch.setattr(tiktok.webbrowser, "open", lambda url: True)
    return faux


@pytest.fixture
def client(tmp_path: Path, site):
    app = interface.create_app(
        tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube"
    )
    return app.test_client()


def _repondre(url: str, **valeurs: str) -> int:
    demande = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    valeurs = {"state": demande["state"], **valeurs}
    adresse = f"{demande['redirect_uri']}?{urllib.parse.urlencode(valeurs)}"
    ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with ouvreur.open(adresse, timeout=5) as reponse:
            return reponse.status
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code


def _connecter(client) -> str:
    assert client.post("/api/tiktok/identifiants", json=CLE).status_code == 200
    url = client.post("/api/tiktok/connexion").get_json()["url"]
    assert _repondre(url, code="code-1") == 200
    return url


def test_connexion_complete_sans_montrer_de_secret(client, site, tmp_path: Path) -> None:
    url = _connecter(client)
    demande = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert demande["client_key"] == "cle-1"
    assert demande["scope"] == "user.info.basic,video.upload"
    assert demande["redirect_uri"].endswith("/callback/")
    echange = site.appels[0][1]
    assert echange["redirect_uri"] == demande["redirect_uri"]
    empreinte = hashlib.sha256(echange["code_verifier"].encode()).hexdigest()
    assert demande["code_challenge"] == empreinte

    texte = client.get("/api/tiktok").text
    assert json.loads(texte)["compte"] == "Mon compte"
    assert not any(secret in texte + url for secret in SECRETS)
    # Rien n'est écrit dans le dossier de YouTube.
    assert (tmp_path / "tiktok" / "jeton.json").is_file()
    assert not (tmp_path / "youtube").exists()


def test_etat_faux_ou_refus(client) -> None:
    client.post("/api/tiktok/identifiants", json=CLE)
    url = client.post("/api/tiktok/connexion").get_json()["url"]
    assert _repondre(url, state="faux", code="x") == 404
    assert _repondre(url, error="access_denied") == 200
    etat = client.get("/api/tiktok").get_json()
    assert "refusé" in etat["erreur"] and not etat["connecte"] and not etat["en_attente"]


def test_autorisation_manquante(client, site) -> None:
    site.reponses[tiktok.URL_JETON]["scope"] = "user.info.basic"
    _connecter(client)
    etat = client.get("/api/tiktok").get_json()
    assert "autorisation" in etat["erreur"] and not etat["connecte"]


def test_renouvellement_garde_le_nouveau_jeton(client, site, tmp_path: Path) -> None:
    _connecter(client)
    fichier = tmp_path / "tiktok" / "jeton.json"
    ancien = json.loads(fichier.read_text(encoding="utf-8"))
    fichier.write_text(json.dumps({**ancien, "expire": time.time()}), encoding="utf-8")
    site.reponses[tiktok.URL_JETON] = {
        "access_token": "acces-2", "expires_in": 86400, "refresh_token": "durable-2",
    }  # fmt: skip
    assert client.post("/api/tiktok/verifier").get_json()["connecte"]
    nouveau = json.loads(fichier.read_text(encoding="utf-8"))
    assert (nouveau["acces"], nouveau["renouvellement"]) == ("acces-2", "durable-2")


def test_expiration_et_deconnexion(client, site) -> None:
    _connecter(client)
    site.reponses[tiktok.URL_COMPTE] = tiktok.ConnexionExpiree("Reconnecte-toi.")
    assert client.post("/api/tiktok/verifier").get_json()["connecte"] is False
    site.reponses[tiktok.URL_COMPTE] = {"data": {}}
    _connecter(client)
    site.reponses[tiktok.URL_REVOCATION] = tiktok.PanneTikTok("panne")
    reponse = client.post("/api/tiktok/deconnexion").get_json()
    assert reponse["avertissement"] and not reponse["connecte"]
    assert client.post("/api/tiktok/inconnue").status_code == 404


@pytest.mark.parametrize("donnees", [None, {}, {"client_key": "a", "client_secret": "b c"}])
def test_cle_mal_copiee(client, donnees) -> None:
    assert client.post("/api/tiktok/identifiants", json=donnees).status_code == 400


def test_erreurs_traduites() -> None:
    assert tiktok._erreur(200, {"error": {"code": "ok"}}) is None
    assert tiktok._erreur(200, {"access_token": "a"}) is None
    expiree = tiktok._erreur(401, {"error": {"code": "access_token_invalid"}})
    assert isinstance(expiree, tiktok.ConnexionExpiree)
    assert isinstance(tiktok._erreur(200, {"error": "invalid_grant"}), tiktok.ConnexionExpiree)
    trop = tiktok._erreur(403, {"error": {"code": "spam_risk_too_many_pending_share"}})
    assert "5 brouillons" in str(trop)
    assert isinstance(tiktok._erreur(502, {}), tiktok.PanneTikTok)
