"""Connexion de Clippah à la chaîne YouTube de l'utilisateur (OAuth 2.0).

Google ouvre une page dans le navigateur, puis renvoie sa réponse à un petit
serveur local, ouvert sur ``127.0.0.1`` le temps de l'autorisation.

Les identifiants et le jeton restent dans ``%LOCALAPPDATA%\\Clippah\\youtube``,
hors du projet : ils ne peuvent pas partir sur GitHub. Ils ne sont jamais
affichés ni renvoyés à la page.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
from datetime import date
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

URL_AUTORISATION = "https://accounts.google.com/o/oauth2/v2/auth"
URL_JETON = "https://oauth2.googleapis.com/token"
URL_REVOCATION = "https://oauth2.googleapis.com/revoke"
URL_CHAINE = "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true"
URL_API = "https://www.googleapis.com/youtube/v3/"
URL_RAPPORT = "https://youtubeanalytics.googleapis.com/v2/reports"
# Nombre de vidéos que YouTube accepte dans une seule demande.
PAR_APPEL = 50
# YouTube ne liste pas plus de 20 000 vidéos par chaîne.
PAGES_MAX = 400
URL_ACTIVATION = (
    "https://console.developers.google.com/apis/api/youtube.googleapis.com/overview"
)
URL_ACTIVATION_STATS = URL_ACTIVATION.replace("youtube.", "youtubeanalytics.", 1)
API_INACTIVE = (
    "« YouTube Data API v3 » n'est pas encore active dans le projet Google de ton "
    "fichier. Active-la avec le lien, puis laisse cette page ouverte : un nouvel "
    "essai est fait toutes les 20 secondes. Google peut mettre quelques minutes."
)
# Envoyer des vidéos, et lire le nom de la chaîne pour vérifier que c'est la bonne.
PORTEES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
# Page Stats : la lecture de la chaîne suffit, sans autorisation de plus.
MESURES = (
    "views", "likes", "comments", "shares", "subscribersGained", "averageViewPercentage"
)
# Limite de YouTube Analytics pour un rapport par vidéo.
PAR_RAPPORT = 200
DELAI_RESEAU = 30.0
DELAI_AUTORISATION = 300.0
# Un jeton est renouvelé un peu avant sa fin.
MARGE = 60.0
TAILLE_IDENTIFIANTS_MAX = 64 * 1024


class YouTubeErreur(RuntimeError):
    """Connexion à YouTube impossible ; le message est destiné à l'utilisateur."""


class ConnexionExpiree(YouTubeErreur):
    """L'autorisation n'est plus valable : il faut se reconnecter."""


class LimiteAtteinte(YouTubeErreur):
    """Quota ou nombre d'envois du jour dépassé : rien ne passe avant demain."""


class PanneYouTube(YouTubeErreur):
    """Coupure ou panne passagère : il suffit de réessayer plus tard."""


class CompteRefuse(YouTubeErreur):
    """Le compte ou le projet Google bloque toutes les demandes."""


class StatsInactives(YouTubeErreur):
    """« YouTube Analytics API » n'est pas activée dans le projet Google."""


class StatsNonAutorisees(YouTubeErreur):
    """La connexion date d'avant les stats détaillées, ou la case n'était pas cochée."""


def dossier_defaut() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Clippah" / "youtube"
    return Path.home() / ".clippah" / "youtube"


def _appeler(
    url: str, *, formulaire: dict[str, str] | None = None, jeton: str | None = None
) -> dict[str, Any]:
    """Appelle Google et traduit ses erreurs, sans jamais citer un secret."""
    requete = urllib.request.Request(
        url,
        data=None
        if formulaire is None
        else urllib.parse.urlencode(formulaire).encode("ascii"),
        headers={} if jeton is None else {"Authorization": f"Bearer {jeton}"},
    )
    try:
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_RESEAU) as reponse:
                contenu = reponse.read()
        except urllib.error.HTTPError as exc:
            with exc:
                raise erreur_google(exc.code, exc.read()) from None
    except (OSError, http.client.HTTPException):  # Réponse coupée en route comprise.
        raise PanneYouTube(
            "Google ne répond pas. Vérifie ta connexion Internet."
        ) from None
    try:
        donnees = json.loads(contenu or b"{}")
    except ValueError:
        donnees = None
    if not isinstance(donnees, dict):
        raise YouTubeErreur("Réponse de Google illisible.")
    return donnees


def erreur_google(code: int, contenu: bytes) -> YouTubeErreur:
    """Erreur en français ; ``contenu`` est la réponse de Google."""
    texte = contenu.decode("utf-8", errors="replace")
    if "youtubeSignupRequired" in texte:
        return CompteRefuse("Ce compte Google n'a pas de chaîne YouTube.")
    if "invalid_grant" in texte or code == 401 and "invalid_client" not in texte:
        return ConnexionExpiree("L'autorisation YouTube n'est plus valable. Reconnecte-toi.")
    if "invalid_client" in texte or "deleted_client" in texte:
        return CompteRefuse(
            "Google ne reconnaît pas ces identifiants. Télécharge à nouveau le fichier."
        )
    if "youtubeanalytics" in texte and "SERVICE_DISABLED" in texte:
        return StatsInactives("« YouTube Analytics API » n'est pas encore active.")
    if "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in texte or "insufficientPermissions" in texte:
        return StatsNonAutorisees("Il manque une autorisation. Reconnecte ta chaîne.")
    if "accessNotConfigured" in texte or "SERVICE_DISABLED" in texte:
        return CompteRefuse(API_INACTIVE)
    if "quotaExceeded" in texte:
        return LimiteAtteinte("La limite YouTube du jour est atteinte. Réessaie demain.")
    if "uploadLimitExceeded" in texte:
        return LimiteAtteinte(
            "Ta chaîne a atteint sa limite d'envois. Réessaie dans 24 heures."
        )
    if "ateLimitExceeded" in texte or code >= 500:
        return PanneYouTube("YouTube est trop occupé. Réessaie plus tard.")
    # Le motif de Google est un simple mot, utile pour comprendre le problème.
    motif = re.search(r'"reason":\s*"(\w+)"', texte)
    detail = f", {motif[1]}" if motif else ""
    return YouTubeErreur(f"Google a refusé la demande (erreur {code}{detail}).")


def lire_identifiants(contenu: bytes) -> dict[str, str]:
    """Vérifie le fichier JSON d'un client OAuth « Application de bureau »."""
    try:
        donnees = json.loads(contenu)
    except ValueError:
        raise ValueError("Ce fichier n'est pas le fichier JSON de Google.") from None
    if isinstance(donnees, dict) and "web" in donnees:
        raise ValueError(
            "Ce client Google est de type « Application Web ». "
            "Crée un client « Application de bureau »."
        )
    client = donnees.get("installed") if isinstance(donnees, dict) else None
    if not isinstance(client, dict):
        raise ValueError("Ce fichier n'est pas celui d'un client « Application de bureau ».")
    identifiant, secret = client.get("client_id"), client.get("client_secret", "")
    if not isinstance(identifiant, str) or not identifiant or not isinstance(secret, str):
        raise ValueError("Le fichier de Google est incomplet.")
    # Les adresses du fichier sont ignorées : seules celles de Google servent.
    return {"client_id": identifiant, "client_secret": secret}


class _Attente:
    """Une demande d'autorisation, et le serveur local qui attend sa réponse."""

    def __init__(
        self,
        terminer: Callable[[_Attente, dict[str, str]], str | None],
        site: str = "YouTube",
        chemin: str = "",
    ) -> None:
        self.etat = secrets.token_urlsafe(32)
        self.verificateur = secrets.token_urlsafe(64)
        self.finie = threading.Event()
        attente = self
        verrou = threading.Lock()

        class Reponse(BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self) -> None:
                morceaux = urllib.parse.urlsplit(self.path)
                valeurs = dict(urllib.parse.parse_qsl(morceaux.query))
                if morceaux.path != (chemin or "/") or not secrets.compare_digest(
                    valeurs.get("state", "").encode(), attente.etat.encode()
                ):
                    self.send_error(404)
                    return
                with verrou:
                    if attente.finie.is_set():
                        self.send_error(410)
                        return
                    try:
                        erreur = terminer(attente, valeurs)
                        self._page(erreur)
                    finally:
                        attente.finie.set()

            def _page(self, erreur: str | None) -> None:
                titre = "Connexion impossible" if erreur else f"{site} est connecté"
                suite = "Retourne dans l'application" + (
                    " pour voir pourquoi." if erreur else " : tu peux fermer cet onglet."
                )
                corps = (
                    "<!doctype html><html lang=\"fr\"><meta charset=\"utf-8\">"
                    f"<title>{titre}</title><h1>{titre}</h1><p>{suite}</p></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args: Any) -> None:
                """Rien dans la console : l'adresse contient un code secret."""

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Reponse)
        self.retour = f"http://127.0.0.1:{self._serveur.server_port}{chemin}"

    def ecouter(self, delai: float, expirer: Callable[[_Attente], None]) -> None:
        def attendre() -> None:
            if not self.finie.wait(delai):
                expirer(self)
            self._serveur.shutdown()
            self._serveur.server_close()

        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()
        threading.Thread(target=attendre, daemon=True).start()

    def url(self, client_id: str) -> str:
        empreinte = hashlib.sha256(self.verificateur.encode("ascii")).digest()
        return URL_AUTORISATION + "?" + urllib.parse.urlencode(
            {
                "client_id": client_id,
                "redirect_uri": self.retour,
                "response_type": "code",
                "scope": " ".join(PORTEES),
                "state": self.etat,
                "code_challenge": base64.urlsafe_b64encode(empreinte).decode().rstrip("="),
                "code_challenge_method": "S256",
                "access_type": "offline",
                # Permet de choisir la chaîne et garantit un jeton durable.
                "prompt": "select_account consent",
            }
        )


class Connexion:
    """Identifiants, autorisation et jeton, enregistrés dans ``dossier``."""

    def __init__(self, dossier: Path | None = None) -> None:
        dossier = dossier or dossier_defaut()
        self._identifiants = dossier / "identifiants.json"
        self._jeton = dossier / "jeton.json"
        self._verrou = threading.RLock()
        # Un seul renouvellement à la fois, sans bloquer etat() pendant l'appel.
        self._renouvellement = threading.Lock()
        self._attente: _Attente | None = None
        self._erreur: str | None = None

    def etat(self) -> dict[str, Any]:
        """État affiché dans la page ; ne contient aucun secret."""
        with self._verrou:
            jeton = self._lire(self._jeton)
            identifiants = self._lire(self._identifiants)
            return {
                "identifiants": identifiants is not None,
                "connecte": jeton is not None,
                "chaine": jeton.get("chaine") if jeton else None,
                "en_attente": self._attente is not None,
                "erreur": self._erreur,
                "activation": _url_activation(identifiants)
                if self._erreur == API_INACTIVE
                else None,
            }

    def enregistrer_identifiants(self, contenu: bytes) -> None:
        identifiants = lire_identifiants(contenu)
        with self._verrou:
            # Un jeton ne marche qu'avec le client qui l'a obtenu.
            if identifiants != self._lire(self._identifiants):
                self._oublier()
            self._ecrire(self._identifiants, identifiants)
            self._erreur = None

    def demarrer(self) -> str:
        """Ouvre la page de Google dans le navigateur et renvoie son adresse."""
        with self._verrou:
            identifiants = self._client()
            self.annuler()
            self._erreur = None
            self._attente = attente = _Attente(self._terminer)
            attente.ecouter(DELAI_AUTORISATION, self._expirer)
        url = attente.url(identifiants["client_id"])
        webbrowser.open(url)
        return url

    def annuler(self) -> None:
        with self._verrou:
            if self._attente is not None:
                self._attente.finie.set()
                self._attente = None

    def verifier(self) -> None:
        """Demande à YouTube le nom de la chaîne, ce qui teste la connexion."""
        try:
            jeton = self.jeton_acces()
            elements = _appeler(URL_CHAINE, jeton=jeton).get("items")
            if not elements:
                self._oublier()
                raise YouTubeErreur(
                    "Aucune chaîne YouTube sur ce compte. Reconnecte-toi et choisis ta chaîne."
                )
            try:
                nom = str(elements[0]["snippet"]["title"])
            except (KeyError, IndexError, TypeError):
                raise YouTubeErreur("Réponse de YouTube illisible.") from None
        except ConnexionExpiree as exc:
            self._oublier()
            self._erreur = str(exc)
            raise
        except YouTubeErreur as exc:
            self._erreur = str(exc)
            raise
        with self._verrou:
            enregistre = self._lire(self._jeton)
            # L'utilisateur a pu se déconnecter pendant l'appel.
            if enregistre is not None and enregistre["acces"] == jeton:
                self._ecrire(self._jeton, {**enregistre, "chaine": nom})
                self._erreur = None

    def jeton_acces(self) -> str:
        """Jeton valable pour appeler YouTube, renouvelé si besoin."""
        with self._renouvellement:
            with self._verrou:
                enregistre = self._lire(self._jeton)
                if enregistre is None:
                    raise ConnexionExpiree("YouTube n'est pas connecté.")
                if enregistre["expire"] - MARGE > time.time():
                    return enregistre["acces"]
                client = self._client()
            durable = enregistre["renouvellement"]
            try:
                reponse = _appeler(
                    URL_JETON,
                    formulaire={
                        **client,
                        "grant_type": "refresh_token",
                        "refresh_token": durable,
                    },
                )
            except ConnexionExpiree:
                self._meme_connexion(durable)
                raise
            with self._verrou:
                nouveau = {**self._meme_connexion(durable), **_acces(reponse)}
                self._ecrire(self._jeton, nouveau)
                return nouveau["acces"]

    def _meme_connexion(self, durable: str) -> dict[str, Any]:
        """Jeton enregistré, s'il vient toujours de la même autorisation."""
        with self._verrou:
            actuel = self._lire(self._jeton)
        if actuel is None:
            raise ConnexionExpiree("YouTube n'est pas connecté.")
        if actuel["renouvellement"] != durable:
            raise YouTubeErreur("La connexion YouTube vient de changer. Réessaie.")
        return actuel

    def videos(self, identifiants: list[str]) -> dict[str, dict[str, Any]]:
        """État des vidéos demandées ; celles qui n'existent plus sont absentes."""
        trouvees: dict[str, dict[str, Any]] = {}
        for debut in range(0, len(identifiants), PAR_APPEL):
            groupe = identifiants[debut : debut + PAR_APPEL]
            reponse = self._lire_api("videos", part="status,snippet", id=",".join(groupe))
            for video in reponse:
                statut, infos = video.get("status") or {}, video.get("snippet") or {}
                trouvees[str(video.get("id"))] = {
                    "titre": infos.get("title"),
                    "visibilite": statut.get("privacyStatus"),
                    "sortie": statut.get("publishAt"),
                    "publiee": infos.get("publishedAt"),
                    "traitement": statut.get("uploadStatus"),
                    "motif": statut.get("rejectionReason") or statut.get("failureReason"),
                }
        return trouvees

    def toutes_les_videos(self) -> dict[str, dict[str, Any]]:
        """Toutes les vidéos de la chaîne, même privées ou programmées.

        Une vidéo envoyée il y a longtemps peut sortir demain : aucune page n'est
        sautée. Une lecture coûte environ 2 unités de quota pour 50 vidéos.
        """
        return self.videos(self._identifiants_chaine())

    def mesures(self) -> dict[str, dict[str, Any]]:
        """Textes, durée, vues, likes et commentaires de toute la chaîne."""
        idents = self._identifiants_chaine()
        trouvees: dict[str, dict[str, Any]] = {}
        for debut in range(0, len(idents), PAR_APPEL):
            for video in self._lire_api(
                "videos",
                part="snippet,status,statistics,contentDetails",
                id=",".join(idents[debut : debut + PAR_APPEL]),
            ):
                infos = video.get("snippet") or {}
                chiffres = video.get("statistics") or {}
                trouvees[str(video.get("id"))] = {
                    "titre": str(infos.get("title") or ""),
                    "description": str(infos.get("description") or ""),
                    "publiee": infos.get("publishedAt"),
                    "publique": (video.get("status") or {}).get("privacyStatus") == "public",
                    "duree": _secondes((video.get("contentDetails") or {}).get("duration")),
                    "vues": _entier(chiffres.get("viewCount")),
                    # Absents si les likes ou les commentaires sont masqués.
                    "likes": _entier(chiffres.get("likeCount")),
                    "commentaires": _entier(chiffres.get("commentCount")),
                }
        return trouvees

    def rapport(
        self, debut: str, fin: str, identifiants: list[str]
    ) -> dict[str, dict[str, float]]:
        """Mesures de YouTube Analytics entre deux jours compris (AAAA-MM-JJ).

        Une vidéo sans vue sur la période est absente.
        """
        trouvees: dict[str, dict[str, float]] = {}
        for rang in range(0, len(identifiants), PAR_RAPPORT):
            for valeurs in self.tableau(
                debut,
                fin,
                MESURES,
                "video",
                filtres="video==" + ",".join(identifiants[rang : rang + PAR_RAPPORT]),
                tri="-views",
                maximum=PAR_RAPPORT,
            ):
                trouvees[valeurs.pop("video")] = valeurs
        return trouvees

    def tableau(
        self,
        debut: date | str,
        fin: date | str,
        mesures: Sequence[str],
        dimensions: str = "",
        *,
        filtres: str = "",
        tri: str = "",
        maximum: int | None = None,
    ) -> list[dict[str, Any]]:
        """Lignes d'un rapport de YouTube Analytics : dimensions, puis mesures."""
        parametres = {
            "ids": "channel==MINE",
            "startDate": str(debut),
            "endDate": str(fin),
            "metrics": ",".join(mesures),
            "dimensions": dimensions,
            "filters": filtres,
            "sort": tri,
            "maxResults": "" if maximum is None else str(maximum),
        }
        utiles = {nom: valeur for nom, valeur in parametres.items() if valeur}
        reponse = _appeler(
            f"{URL_RAPPORT}?{urllib.parse.urlencode(utiles)}", jeton=self.jeton_acces()
        )
        try:
            noms = [colonne["name"] for colonne in reponse["columnHeaders"]]
            return [
                {
                    nom: float(valeur or 0) if nom in mesures else str(valeur)
                    for nom, valeur in zip(noms, ligne, strict=True)
                }
                for ligne in reponse.get("rows") or []
            ]
        except (KeyError, TypeError, ValueError):
            raise YouTubeErreur("Réponse de YouTube Analytics illisible.") from None

    def compte(self) -> dict[str, int | None]:
        """Abonnés et vues de toute la chaîne."""
        chaines = self._lire_api("channels", part="statistics", mine="true")
        chiffres = (chaines[0].get("statistics") if chaines else None) or {}
        return {
            # YouTube arrondit ce nombre au-delà de 1 000 abonnés.
            "abonnes": _entier(chiffres.get("subscriberCount")),
            "vues": _entier(chiffres.get("viewCount")),
        }

    def activation_stats(self) -> str:
        """Page d'activation de YouTube Analytics, dans le bon projet Google."""
        return _url_activation(self._lire(self._identifiants), URL_ACTIVATION_STATS)

    def _identifiants_chaine(self) -> list[str]:
        parametres = {
            "part": "contentDetails",
            "playlistId": self._liste_envois(),
            "maxResults": str(PAR_APPEL),
        }
        identifiants: dict[str, None] = {}
        for _ in range(PAGES_MAX):
            page = self._lire_page("playlistItems", **parametres)
            try:
                for element in page["items"]:
                    identifiants[str(element["contentDetails"]["videoId"])] = None
            except (KeyError, TypeError):
                raise YouTubeErreur("Réponse de YouTube illisible.") from None
            if not page.get("nextPageToken"):
                return list(identifiants)
            parametres["pageToken"] = str(page["nextPageToken"])
        raise YouTubeErreur("Ta chaîne a trop de vidéos pour être lue en entier.")

    def _liste_envois(self) -> str:
        """Identifiant de la liste où YouTube range toutes les vidéos envoyées."""
        chaines = self._lire_api("channels", part="contentDetails", mine="true")
        try:
            return str(chaines[0]["contentDetails"]["relatedPlaylists"]["uploads"])
        except (IndexError, KeyError, TypeError):
            raise YouTubeErreur("Réponse de YouTube illisible.") from None

    def derniers_envois(self) -> dict[str, dict[str, Any]]:
        """Les 50 dernières vidéos de la chaîne, avec leur date d'arrivée."""
        liste = self._liste_envois()
        arrivees = {
            str(element["snippet"]["resourceId"]["videoId"]): element["snippet"].get(
                "publishedAt"
            )
            for element in self._lire_api(
                "playlistItems", part="snippet", playlistId=liste, maxResults=str(PAR_APPEL)
            )
        }
        return {
            ident: {**video, "arrivee": arrivees.get(ident)}
            for ident, video in self.videos(list(arrivees)).items()
        }

    def _lire_page(self, ressource: str, **parametres: str) -> dict[str, Any]:
        url = f"{URL_API}{ressource}?{urllib.parse.urlencode(parametres)}"
        page = _appeler(url, jeton=self.jeton_acces())
        if not isinstance(page.setdefault("items", []), list):
            raise YouTubeErreur("Réponse de YouTube illisible.")
        return page

    def _lire_api(self, ressource: str, **parametres: str) -> list[dict[str, Any]]:
        return self._lire_page(ressource, **parametres)["items"]

    def deconnecter(self) -> bool:
        """Oublie le jeton ; faux si Google n'a pas confirmé le retrait."""
        with self._verrou:
            self.annuler()
            enregistre = self._lire(self._jeton)
            self._oublier()
            self._erreur = None
        if enregistre is None:
            return True
        try:
            _appeler(URL_REVOCATION, formulaire={"token": enregistre["renouvellement"]})
        except YouTubeErreur:
            return False
        return True

    def _terminer(self, attente: _Attente, valeurs: dict[str, str]) -> str | None:
        """Traite la réponse de Google ; renvoie l'erreur à signaler."""
        try:
            if "code" not in valeurs:
                raise YouTubeErreur("Tu as refusé l'autorisation, ou Google l'a bloquée.")
            reponse = _appeler(
                URL_JETON,
                formulaire={
                    **self._client(),
                    "grant_type": "authorization_code",
                    "code": valeurs["code"],
                    "code_verifier": attente.verificateur,
                    "redirect_uri": attente.retour,
                },
            )
            if not set(PORTEES) <= set(str(reponse.get("scope", "")).split()):
                raise YouTubeErreur(
                    "Il manque une autorisation. Reconnecte-toi et coche les deux cases."
                )
            renouvellement = reponse.get("refresh_token")
            if not isinstance(renouvellement, str):
                raise YouTubeErreur("Google n'a pas donné d'autorisation durable.")
            jeton = {**_acces(reponse), "renouvellement": renouvellement, "chaine": None}
            with self._verrou:
                if self._attente is not attente:
                    return "demande annulée"
                self._ecrire(self._jeton, jeton)
            self.verifier()
        except (YouTubeErreur, OSError) as exc:
            message = (
                str(exc)
                if isinstance(exc, YouTubeErreur)
                else "Impossible d'enregistrer la connexion sur cet ordinateur."
            )
            with self._verrou:
                if self._attente is attente:
                    self._erreur = message
            return message
        finally:
            with self._verrou:
                if self._attente is attente:
                    self._attente = None
        return None

    def _expirer(self, attente: _Attente) -> None:
        with self._verrou:
            if self._attente is attente:
                self._attente = None
                self._erreur = "Pas de réponse de Google après 5 minutes. Recommence."

    def _client(self) -> dict[str, str]:
        identifiants = self._lire(self._identifiants)
        if identifiants is None:
            raise YouTubeErreur("Choisis d'abord le fichier d'identifiants de Google.")
        return identifiants

    def _oublier(self) -> None:
        with self._verrou:
            self._jeton.unlink(missing_ok=True)

    @staticmethod
    def _lire(fichier: Path) -> dict[str, Any] | None:
        try:
            donnees = json.loads(fichier.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return donnees if isinstance(donnees, dict) else None

    @staticmethod
    def _ecrire(fichier: Path, donnees: dict[str, Any]) -> None:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps(donnees), encoding="utf-8")
        os.replace(temporaire, fichier)


def _url_activation(
    identifiants: dict[str, Any] | None, page: str = URL_ACTIVATION
) -> str:
    """Page d'activation de l'API, dans le projet qui a créé les identifiants."""
    # Un identifiant de client commence par le numéro de son projet.
    numero = re.match(r"(\d+)-", (identifiants or {}).get("client_id", ""))
    return page + (f"?project={numero[1]}" if numero else "")


def _entier(valeur: Any) -> int | None:
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def _secondes(duree: Any) -> int | None:
    """Durée ISO 8601 de YouTube : « PT1M3S » vaut 63."""
    morceaux = re.fullmatch(
        r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", str(duree)
    )
    if morceaux is None:
        return None
    jours, heures, minutes, secondes = (int(m or 0) for m in morceaux.groups())
    return ((jours * 24 + heures) * 60 + minutes) * 60 + secondes


def _acces(reponse: dict[str, Any]) -> dict[str, Any]:
    acces, duree = reponse.get("access_token"), reponse.get("expires_in")
    if not isinstance(acces, str) or not isinstance(duree, (int, float)):
        raise YouTubeErreur("Réponse de Google incomplète.")
    return {"acces": acces, "expire": time.time() + duree}
