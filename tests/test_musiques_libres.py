"""Tests des musiques libres ; ni Openverse ni aucun site n'est contacté."""

from __future__ import annotations

import io
import json
from pathlib import Path
import socket
import subprocess
from types import SimpleNamespace
import urllib.error

import pytest

from interface import create_app
from media import find_ffmpeg_tools
import musiques_libres
from musiques_libres import MusiqueErreur, MusiquesLibres, fiche, ligne_credit
from parametres import Parametres

IDENT = "0e1622b6-1a67-4868-bce1-1b287d868d73"
AUTRE = "1e1622b6-1a67-4868-bce1-1b287d868d73"
BRUT = {
    "id": IDENT, "title": "Funny &amp; <Piano>", "creator": "Ana", "license": "by",
    "license_version": "3.0", "license_url": "https://creativecommons.org/licenses/by/3.0/",
    "category": "music", "mature": False, "duration": 46000, "source": "jamendo",
    "foreign_landing_url": "https://www.jamendo.com/track/1",
    "url": "https://son.example/1?format=mp32",
}  # fmt: skip


@pytest.fixture(scope="module")
def mp3() -> bytes:
    return subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
         "-f", "mp3", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip


@pytest.fixture
def libres(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mp3: bytes) -> MusiquesLibres:
    """Openverse répond avec ``fiches`` ; ``demandes`` garde ce qui a été appelé."""
    objet = MusiquesLibres(Parametres(tmp_path / "parametres"), tmp_path / "openverse")
    objet.demandes, objet.fiches = [], {IDENT: BRUT}

    def ouvrir(requete, timeout):
        objet.demandes.append(requete)
        chemin = requete.full_url.removeprefix(musiques_libres.URL_API)
        if chemin.startswith("audio/?"):
            donnees = {"results": list(objet.fiches.values()), "page_count": 2}
        elif chemin.startswith("auth"):
            donnees = {"access_token": "jeton-secret", "expires_in": 36000}
        else:
            donnees = objet.fiches[chemin.split("/")[1]]
        reponse = io.BytesIO(json.dumps(donnees).encode())
        reponse.headers = {"x-ratelimit-available-anon_search": "7"}
        return reponse

    monkeypatch.setattr(musiques_libres.urllib.request, "urlopen", ouvrir)
    monkeypatch.setattr(musiques_libres, "_telecharger", lambda adresse: mp3)
    return objet


@pytest.mark.parametrize(
    "change",
    [{"license": nom} for nom in ("by-nc", "by-nd", "by-sa", "by-nc-sa", "sampling+", None, ["by"])]
    + [{"category": "podcast"}, {"mature": True}, {"duration": 3_600_000}, {"id": "../x"},
       {"foreign_landing_url": "javascript:alert(1)"}, {"title": ""}],
)  # fmt: skip
def test_morceaux_refuses(libres: MusiquesLibres, change: dict) -> None:
    if change == {"license": ["by"]}:
        change = {"license": "BY"}
    brut = {**BRUT, **change}
    assert fiche(brut) is None
    libres.fiches = {IDENT: brut}
    assert libres.chercher("funny")["morceaux"] == []
    with pytest.raises(MusiqueErreur):
        libres.ajouter(IDENT)
    assert not libres._parametres.musiques.exists()


def test_recherche_filtree_et_gardee(libres: MusiquesLibres) -> None:
    resultat = libres.chercher("  Funny   cat ")
    assert resultat["restantes"] == 7 and resultat["suite"]
    assert resultat["morceaux"][0]["titre"] == "Funny & Piano"
    requete = libres.demandes[0]
    assert "license=cc0%2Cpdm%2Cby&" in requete.full_url and "category=music" in requete.full_url
    assert requete.headers == {"User-agent": "Clippah", "Accept": "application/json"}
    libres.chercher("funny CAT")
    assert len(libres.demandes) == 1
    libres.chercher("funny cat", 2)
    assert len(libres.demandes) == 2
    for faux in ("a", "x" * 101, None):
        with pytest.raises(ValueError):
            libres.chercher(faux)


@pytest.mark.parametrize(
    ("erreur", "message"),
    [
        (urllib.error.HTTPError("u", 429, "", {}, io.BytesIO()), "limite"),
        (urllib.error.HTTPError("u", 503, "", {}, io.BytesIO()), "plus tard"),
        (OSError("hors ligne"), "Internet"),
    ],
)
def test_erreurs_lisibles(
    libres: MusiquesLibres, monkeypatch: pytest.MonkeyPatch, erreur: Exception, message: str
) -> None:
    def echec(requete, timeout):
        raise erreur

    monkeypatch.setattr(musiques_libres.urllib.request, "urlopen", echec)
    with pytest.raises(MusiqueErreur, match=message):
        libres.chercher("funny")


def test_ajout_une_seule_fois_avec_son_credit(libres: MusiquesLibres) -> None:
    nom = libres.ajouter(IDENT)
    assert nom == "Funny & Piano - Ana.mp3"
    demandes = len(libres.demandes)
    assert libres.ajouter(IDENT) == nom
    assert len(libres.demandes) == demandes
    assert libres._parametres.liste_musiques() == [nom]
    garde = json.loads((libres._parametres.musiques / f"{nom}.credit.json").read_text("utf-8"))
    assert garde["licence"] == "CC BY 3.0" and garde["ajoute_le"] and garde["page"] == BRUT["foreign_landing_url"]
    credit = libres.credits()[nom]
    assert credit["obligatoire"]
    assert credit["ligne"] == (
        "Musique : « Funny & Piano » de Ana (CC BY 3.0, "
        "https://creativecommons.org/licenses/by/3.0/), extrait monté. https://www.jamendo.com/track/1"
    )
    assert libres.chercher("funny")["morceaux"][0]["ajoute"] == nom
    # Un autre morceau du même nom ne remplace pas le premier.
    libres.fiches[AUTRE] = {**BRUT, "id": AUTRE, "license": "cc0"}
    autre = libres.ajouter(AUTRE)
    assert autre == "Funny & Piano - Ana (2).mp3"
    assert not libres.credits()[autre]["obligatoire"]


def test_credit_sans_signe_refuse_par_youtube() -> None:
    morceau = fiche({**BRUT, "creator": "<b>Zoé</b>\n"})
    assert not set("<>\n") & set(ligne_credit(morceau))


@pytest.mark.parametrize("contenu", [b"<html>", b"", b"ID3" + b"x" * 500])
def test_fichier_qui_n_est_pas_une_musique(
    libres: MusiquesLibres, monkeypatch: pytest.MonkeyPatch, contenu: bytes
) -> None:
    monkeypatch.setattr(musiques_libres, "_telecharger", lambda adresse: contenu)
    with pytest.raises(MusiqueErreur):
        libres.ajouter(IDENT)
    dossier = libres._parametres.musiques
    assert not dossier.exists() or not list(dossier.iterdir())


class _Reponse:
    def __init__(self, statut: int, contenu: bytes = b"", **entetes: str) -> None:
        self.status, self._flux, self._entetes = statut, io.BytesIO(contenu), entetes

    def read(self, taille: int) -> bytes:
        return self._flux.read(taille)

    def getheader(self, nom: str, defaut: str = "") -> str:
        return self._entetes.get(nom.replace("-", "_"), defaut)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Faux sites : adresses IP par nom, et réponses par hôte."""
    faux = SimpleNamespace(ips={"a.example": ["93.184.216.34"]}, reponses={}, vus=[])

    def resoudre(hote, port, **options):
        if hote not in faux.ips:
            raise socket.gaierror("inconnu")
        return [(0, 0, 0, "", (ip, port)) for ip in faux.ips[hote]]

    def relier(connexion) -> None:
        musiques_libres._adresses_publiques(connexion.host)

    monkeypatch.setattr(musiques_libres.socket, "getaddrinfo", resoudre)
    monkeypatch.setattr(musiques_libres._Connexion, "connect", relier)

    def demander(connexion, methode, chemin, headers):
        connexion.connect()
        faux.vus.append((connexion.host, chemin, headers))

    monkeypatch.setattr(musiques_libres._Connexion, "request", demander)
    monkeypatch.setattr(
        musiques_libres._Connexion, "getresponse", lambda connexion: faux.reponses[connexion.host]
    )
    return faux


def test_telechargement_suit_une_redirection_publique(web: SimpleNamespace) -> None:
    web.ips["b.example"] = ["8.8.8.8"]
    web.reponses = {
        "a.example": _Reponse(302, Location="https://b.example/x y?q=1"),
        "b.example": _Reponse(200, b"son"),
    }
    assert musiques_libres._telecharger("https://a.example/1") == b"son"
    assert web.vus[1][:2] == ("b.example", "/x%20y?q=1")
    assert web.vus[1][2] == {"User-Agent": "Clippah"}


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "192.168.1.10", "10.0.0.1", "169.254.169.254", "::1", "fd00::1", "0.0.0.0",
     "::ffff:192.168.1.1", "100.64.0.1", "224.0.0.1"],
)  # fmt: skip
def test_adresse_privee_refusee_meme_apres_redirection(web: SimpleNamespace, ip: str) -> None:
    web.ips["interne.example"] = ["8.8.8.8", ip]
    web.reponses = {"a.example": _Reponse(301, Location="https://interne.example/")}
    for adresse in ("https://interne.example/", "https://a.example/"):
        with pytest.raises(MusiqueErreur, match="refusée"):
            musiques_libres._telecharger(adresse)
    assert [hote for hote, *_ in web.vus] == ["a.example"]


@pytest.mark.parametrize(
    "adresse",
    ["http://a.example/", "file:///C:/a.mp3", "https://moi:mdp@a.example/", "https://a.example:8443/",
     "https://a.example:x/", ""],
)  # fmt: skip
def test_adresse_non_https_refusee(web: SimpleNamespace, adresse: str) -> None:
    web.reponses = {"a.example": _Reponse(302, Location=adresse)}
    with pytest.raises(MusiqueErreur, match="refusée"):
        musiques_libres._telecharger(adresse)
    with pytest.raises(MusiqueErreur, match="refusée"):
        musiques_libres._telecharger("https://a.example/")


def test_boucle_taille_et_coupure(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    web.reponses = {"a.example": _Reponse(302, Location="/encore")}
    with pytest.raises(MusiqueErreur, match="refusée"):
        musiques_libres._telecharger("https://a.example/")
    assert len(web.vus) == musiques_libres.REDIRECTIONS_MAX + 1
    monkeypatch.setattr(musiques_libres, "TAILLE_MAX", 1000)
    web.reponses = {"a.example": _Reponse(200, b"x" * 1001)}
    with pytest.raises(MusiqueErreur, match="trop lourd"):
        musiques_libres._telecharger("https://a.example/")
    web.reponses = {"a.example": _Reponse(200, b"x" * 10, Content_Length="500")}
    with pytest.raises(MusiqueErreur, match="coupé"):
        musiques_libres._telecharger("https://a.example/")


def test_cle_rangee_hors_du_projet_et_jamais_montree(
    libres: MusiquesLibres, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cle = {"client_id": "identifiant-prive", "client_secret": "mot-de-passe-prive"}
    libres.enregistrer_cle(cle)
    assert json.loads((tmp_path / "openverse" / "identifiants.json").read_text()) == cle
    assert libres.etat()["cle"] is True
    assert libres.chercher("funny")["restantes"] is None
    assert libres.demandes[-1].headers["Authorization"] == "Bearer jeton-secret"
    assert "prive" not in libres.demandes[-1].full_url

    def refus(requete, timeout):
        raise urllib.error.HTTPError("u", 401, "prive", {}, io.BytesIO(b"prive"))

    monkeypatch.setattr(musiques_libres.urllib.request, "urlopen", refus)
    with pytest.raises(MusiqueErreur) as erreur:
        libres.enregistrer_cle({**cle, "client_id": "autre-identifiant"})
    assert "prive" not in str(erreur.value)
    # Une clé refusée ne remplace pas la bonne.
    assert json.loads((tmp_path / "openverse" / "identifiants.json").read_text()) == cle
    libres.retirer_cle()
    assert libres.etat()["cle"] is False


def test_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mp3: bytes) -> None:
    client = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube").test_client()

    def ouvrir(requete, timeout):
        seul = f"audio/{IDENT}/" in requete.full_url
        reponse = io.BytesIO(json.dumps(BRUT if seul else {"results": [BRUT]}).encode())
        reponse.headers = {}
        return reponse

    adresses = []
    monkeypatch.setattr(musiques_libres.urllib.request, "urlopen", ouvrir)
    monkeypatch.setattr(musiques_libres, "_telecharger", lambda a: adresses.append(a) or mp3)
    assert client.get("/api/musiques-libres?q=").status_code == 400
    trouve = client.get("/api/musiques-libres?q=funny").get_json()["morceaux"][0]
    assert "url" not in trouve
    ecoute = client.get(f"/api/musiques-libres/{IDENT}/ecoute")
    assert ecoute.data == mp3 and ecoute.mimetype.startswith("audio/")
    # L'adresse donnée par la page est ignorée : celle d'Openverse est utilisée.
    ajout = client.post(f"/api/musiques-libres/{IDENT}", json={"url": "https://mal.example/"})
    donnees = ajout.get_json()
    assert adresses == [BRUT["url"]]
    assert donnees["ajoutee"] in donnees["musiques"] and donnees["ajoutee"] in donnees["credits"]
    assert client.get("/api/musiques-libres/credits").get_json()["credits"] == donnees["credits"]
    assert client.post("/api/musiques-libres/..%2f..%2fx").status_code in (400, 404)
    assert client.get("/api/openverse").get_json()["cle"] is False
    assert client.put("/api/openverse", json={"client_id": "x"}).status_code == 400
