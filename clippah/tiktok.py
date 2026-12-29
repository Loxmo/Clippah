"""Connexion de Clippah au compte TikTok de l'utilisateur (OAuth 2.0, PKCE).

Comme pour YouTube, TikTok renvoie sa réponse à un petit serveur local. La clé, le
secret et le jeton restent dans ``%LOCALAPPDATA%\\Clippah\\tiktok``, hors du projet.
Ils ne sont jamais affichés ni renvoyés à la page.
"""

from __future__ import annotations

import hashlib
import http.client
import json
from pathlib import Path
import re
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import youtube

URL_AUTORISATION = "https://www.tiktok.com/v2/auth/authorize/"
URL_API = "https://open.tiktokapis.com/v2/"
URL_JETON = URL_API + "oauth/token/"
URL_REVOCATION = URL_API + "oauth/revoke/"
URL_COMPTE = URL_API + "user/info/?fields=display_name"
# Lire le nom du compte, et déposer une vidéo dans ses brouillons.
PORTEES = ("user.info.basic", "video.upload")
# À déclarer dans l'application TikTok ; l'étoile accepte n'importe quel port.
RETOUR = "http://127.0.0.1:*/callback/"
DELAI_RESEAU = 30.0
CHAMPS = {"client_key": "La clé", "client_secret": "Le secret"}


class TikTokErreur(RuntimeError):
    """Demande impossible ; le message est destiné à l'utilisateur."""


class ConnexionExpiree(TikTokErreur):
    """L'autorisation n'est plus valable : il faut se reconnecter."""


class PanneTikTok(TikTokErreur):
    """Coupure ou panne passagère : il suffit de réessayer plus tard."""


class LimiteBrouillons(TikTokErreur):
    """Trop de brouillons attendent déjà dans l'application TikTok."""


ERREURS = {
    "invalid_client": "TikTok ne reconnaît pas la clé ou le secret. Vérifie-les.",
    "scope_not_authorized": "Il manque une autorisation. Reconnecte-toi et accepte tout.",
    "scope_permission_missed": "Il manque une autorisation. Reconnecte-toi et accepte tout.",
    "spam_risk_too_many_pending_share": (
        "TikTok accepte 5 brouillons en attente par 24 heures. Publie ou supprime "
        "ceux de ton application TikTok, puis réessaie."
    ),
    "spam_risk_user_banned_from_posting": "TikTok bloque les publications de ce compte.",
}
EXPIREES = ("access_token_invalid", "invalid_grant")


def _erreur(statut: int, donnees: dict[str, Any]) -> TikTokErreur | None:
    """Erreur en français, ou ``None`` ; TikTok a deux formats de réponse."""
    brute = donnees.get("error")
    code = str(brute.get("code", "") if isinstance(brute, dict) else brute or "")
    if statut < 400 and code in ("", "ok"):
        return None
    if code in EXPIREES:
        return ConnexionExpiree("L'autorisation TikTok n'est plus valable. Reconnecte-toi.")
    if code == "spam_risk_too_many_pending_share":
        return LimiteBrouillons(ERREURS[code])
    if code in ERREURS:
        return TikTokErreur(ERREURS[code])
    if code == "rate_limit_exceeded" or statut == 429 or statut >= 500:
        return PanneTikTok("TikTok est trop occupé. Réessaie dans quelques minutes.")
    # Le code de TikTok est un simple mot, utile pour comprendre le problème.
    detail = f", {code}" if re.fullmatch(r"\w{1,80}", code) else ""
    return TikTokErreur(f"TikTok a refusé la demande (erreur {statut}{detail}).")


def appeler(
    url: str,
    *,
    formulaire: dict[str, str] | None = None,
    donnees: dict[str, Any] | None = None,
    jeton: str | None = None,
) -> dict[str, Any]:
    """Appelle TikTok et traduit ses erreurs, sans jamais citer un secret."""
    entetes = {} if jeton is None else {"Authorization": f"Bearer {jeton}"}
    corps = None
    if formulaire is not None:
        corps = urllib.parse.urlencode(formulaire).encode("ascii")
    elif donnees is not None:
        corps = json.dumps(donnees).encode("ascii")
        entetes["Content-Type"] = "application/json; charset=UTF-8"
    requete = urllib.request.Request(url, data=corps, headers=entetes)
    try:
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_RESEAU) as reponse:
                statut, contenu = reponse.status, reponse.read()
        except urllib.error.HTTPError as exc:
            with exc:
                statut, contenu = exc.code, exc.read()
    except (OSError, http.client.HTTPException):
        raise PanneTikTok(
            "TikTok ne répond pas. Vérifie ta connexion Internet."
        ) from None
    try:
        recu = json.loads(contenu or b"{}")
    except ValueError:
        recu = None
    erreur = _erreur(statut, recu if isinstance(recu, dict) else {})
    if erreur is not None:
        raise erreur
    if not isinstance(recu, dict):
        raise TikTokErreur("Réponse de TikTok illisible.")
    return recu


def lire_identifiants(donnees: Any) -> dict[str, str]:
    """Vérifie la clé et le secret copiés depuis le site de TikTok."""
    if not isinstance(donnees, dict):
        raise ValueError("clé et secret attendus")
    propres = {}
    for champ, nom in CHAMPS.items():
        valeur = donnees.get(champ)
        valeur = valeur.strip() if isinstance(valeur, str) else ""
        if not re.fullmatch(r"[\x21-\x7e]{1,200}", valeur):
            raise ValueError(f"{nom} est vide ou mal copié.")
        propres[champ] = valeur
    return propres


def _acces(reponse: dict[str, Any]) -> dict[str, Any]:
    acces, duree = reponse.get("access_token"), reponse.get("expires_in")
    durable = reponse.get("refresh_token")
    if (
        not isinstance(acces, str)
        or not isinstance(durable, str)
        or not isinstance(duree, (int, float))
    ):
        raise TikTokErreur("Réponse de TikTok incomplète.")
    # TikTok peut donner un nouveau jeton de renouvellement à chaque fois.
    return {"acces": acces, "renouvellement": durable, "expire": time.time() + duree}


class Connexion:
    """Clé, autorisation et jeton, enregistrés dans ``dossier``."""

    def __init__(self, dossier: Path | None = None) -> None:
        dossier = dossier or youtube.dossier_defaut().with_name("tiktok")
        self._identifiants = dossier / "identifiants.json"
        self._jeton = dossier / "jeton.json"
        self._verrou = threading.RLock()
        self._renouvellement = threading.Lock()
        self._attente: youtube._Attente | None = None
        self._erreur: str | None = None

    _lire = staticmethod(youtube.Connexion._lire)
    _ecrire = staticmethod(youtube.Connexion._ecrire)

    def etat(self) -> dict[str, Any]:
        """État affiché dans la page ; ne contient aucun secret."""
        with self._verrou:
            jeton = self._lire(self._jeton)
            return {
                "identifiants": self._lire(self._identifiants) is not None,
                "connecte": jeton is not None,
                "compte": jeton.get("compte") if jeton else None,
                "en_attente": self._attente is not None,
                "erreur": self._erreur,
                "retour": RETOUR,
            }

    def enregistrer_identifiants(self, donnees: Any) -> None:
        identifiants = lire_identifiants(donnees)
        with self._verrou:
            # Un jeton ne marche qu'avec l'application qui l'a obtenu.
            if identifiants != self._lire(self._identifiants):
                self._jeton.unlink(missing_ok=True)
            self._ecrire(self._identifiants, identifiants)
            self._erreur = None

    def demarrer(self) -> str:
        """Ouvre la page de TikTok dans le navigateur et renvoie son adresse."""
        with self._verrou:
            cle = self._client()["client_key"]
            self.annuler()
            self._erreur = None
            self._attente = attente = youtube._Attente(
                self._terminer, "TikTok", "/callback/"
            )
            attente.ecouter(youtube.DELAI_AUTORISATION, self._expirer)
        url = URL_AUTORISATION + "?" + urllib.parse.urlencode(
            {
                "client_key": cle,
                "scope": ",".join(PORTEES),
                "redirect_uri": attente.retour,
                "state": attente.etat,
                "response_type": "code",
                # TikTok veut l'empreinte en hexadécimal, pas en base64.
                "code_challenge": hashlib.sha256(
                    attente.verificateur.encode("ascii")
                ).hexdigest(),
                "code_challenge_method": "S256",
            }
        )
        webbrowser.open(url)
        return url

    def annuler(self) -> None:
        with self._verrou:
            if self._attente is not None:
                self._attente.finie.set()
                self._attente = None

    def _expirer(self, attente: youtube._Attente) -> None:
        with self._verrou:
            if self._attente is attente:
                self._attente = None
                self._erreur = "Pas de réponse de TikTok après 5 minutes. Recommence."

    def _terminer(self, attente: youtube._Attente, valeurs: dict[str, str]) -> str | None:
        """Traite la réponse de TikTok ; renvoie l'erreur à signaler."""
        message = None
        try:
            if "code" not in valeurs:
                raise TikTokErreur("Tu as refusé l'autorisation, ou TikTok l'a bloquée.")
            reponse = appeler(
                URL_JETON,
                formulaire={
                    **self._client(),
                    "grant_type": "authorization_code",
                    "code": valeurs["code"],
                    "code_verifier": attente.verificateur,
                    "redirect_uri": attente.retour,
                },
            )
            jeton = {**_acces(reponse), "compte": None}
            if not set(PORTEES) <= set(re.split(r"[,\s]+", str(reponse.get("scope", "")))):
                raise TikTokErreur(ERREURS["scope_not_authorized"])
            with self._verrou:
                if self._attente is not attente:
                    return "demande annulée"
                self._ecrire(self._jeton, jeton)
            self.verifier()
        except TikTokErreur as exc:
            message = str(exc)
        except OSError:
            message = "Impossible d'enregistrer la connexion sur cet ordinateur."
        finally:
            with self._verrou:
                if self._attente is attente:
                    self._attente = None
                    self._erreur = message
        return message

    def verifier(self) -> None:
        """Demande à TikTok le nom du compte, ce qui teste la connexion."""
        try:
            jeton = self.jeton_acces()
            donnees = appeler(URL_COMPTE, jeton=jeton).get("data")
            utilisateur = donnees.get("user") if isinstance(donnees, dict) else None
            nom = utilisateur.get("display_name") if isinstance(utilisateur, dict) else None
        except TikTokErreur as exc:
            with self._verrou:
                if isinstance(exc, ConnexionExpiree):
                    self._jeton.unlink(missing_ok=True)
                self._erreur = str(exc)
            raise
        with self._verrou:
            enregistre = self._lire(self._jeton)
            # L'utilisateur a pu se déconnecter pendant l'appel.
            if enregistre is not None and enregistre["acces"] == jeton:
                self._ecrire(self._jeton, {**enregistre, "compte": str(nom or "")})
                self._erreur = None

    def jeton_acces(self) -> str:
        """Jeton valable pour appeler TikTok, renouvelé si besoin."""
        with self._renouvellement:
            with self._verrou:
                ancien = self._lire(self._jeton)
                if ancien is None:
                    raise ConnexionExpiree("TikTok n'est pas connecté.")
                if ancien["expire"] - youtube.MARGE > time.time():
                    return ancien["acces"]
                client = self._client()
            nouveau = _acces(
                appeler(
                    URL_JETON,
                    formulaire={
                        **client,
                        "grant_type": "refresh_token",
                        "refresh_token": ancien["renouvellement"],
                    },
                )
            )
            with self._verrou:
                if self._lire(self._jeton) != ancien:
                    raise TikTokErreur("La connexion TikTok vient de changer. Réessaie.")
                self._ecrire(self._jeton, {**ancien, **nouveau})
            return nouveau["acces"]

    def deconnecter(self) -> bool:
        """Oublie le jeton ; faux si TikTok n'a pas confirmé le retrait."""
        with self._verrou:
            self.annuler()
            jeton = self._lire(self._jeton)
            self._jeton.unlink(missing_ok=True)
            self._erreur = None
        if jeton is None:
            return True
        try:
            appeler(URL_REVOCATION, formulaire={**self._client(), "token": jeton["acces"]})
        except TikTokErreur:
            return False
        return True

    def _client(self) -> dict[str, str]:
        identifiants = self._lire(self._identifiants)
        if identifiants is None:
            raise TikTokErreur("Écris d'abord la clé et le secret de ton application TikTok.")
        return identifiants
