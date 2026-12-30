"""Clips déjà faits sur Twitch : lecture des liens et téléchargement.

Aucun compte n'est demandé. L'adresse de la vidéo vient de l'API qu'utilise le site
de Twitch, qui n'est pas documentée : l'API officielle ne donne un clip qu'au
streamer ou à ses éditeurs, avec une application à déclarer. Si Twitch change son
site, seul ce fichier est à corriger ; un clip téléchargé à la main reste importable.
"""

from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
from pathlib import Path
import re
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

URL_API = "https://gql.twitch.tv/gql"
# Identifiant public du site twitch.tv, le même pour tous les visiteurs.
CLIENT_SITE = "kimne78kx3ncx6brgo4mv6wki5h1ko"
REQUETE = """
query($slug: ID!) {
  clip(slug: $slug) {
    title
    broadcaster { displayName }
    game { displayName }
    playbackAccessToken(
      params: {platform: "web", playerBackend: "mediaplayer", playerType: "site"}
    ) { signature value }
    videoQualities { quality frameRate sourceURL }
  }
}
"""
DELAI_RESEAU = 30
TAILLE_MAX = 500 * 1024 * 1024
MORCEAU = 256 * 1024
_CODE_RE = re.compile(r"[A-Za-z0-9_-]{1,120}")
_SITES = ("twitch.tv", "www.twitch.tv", "m.twitch.tv", "go.twitch.tv")


class TwitchErreur(RuntimeError):
    """Erreur lisible pendant la récupération d'un clip."""


@dataclass(frozen=True)
class ClipTwitch:
    """Ce que Twitch dit d'un clip."""

    titre: str
    chaine: str
    jeu: str
    adresse: str


def code_du_lien(lien: str) -> str | None:
    """Code d'un clip dans son lien, ou ``None`` si ce n'est pas un clip Twitch."""
    if not re.match(r"https?://", lien, re.IGNORECASE):
        lien = f"https://{lien}"
    try:
        morceaux = urllib.parse.urlsplit(lien)
        hote = (morceaux.hostname or "").lower()
    except ValueError:
        return None
    chemin = [partie for partie in morceaux.path.split("/") if partie]
    code = None
    if hote == "clips.twitch.tv" and chemin:
        code = chemin[-1]
        if code == "embed":
            code = urllib.parse.parse_qs(morceaux.query).get("clip", [""])[0]
    elif hote in _SITES and len(chemin) in (2, 3) and chemin[-2] == "clip":
        code = chemin[-1]
    return code if code and _CODE_RE.fullmatch(code) else None


def _texte(donnees: Any, *cles: str) -> str:
    for cle in cles:
        donnees = donnees.get(cle) if isinstance(donnees, dict) else None
    return " ".join(donnees.split()) if isinstance(donnees, str) else ""


def _nombre(valeur: Any) -> float:
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return 0.0


def lire_reponse(donnees: Any) -> ClipTwitch:
    """Informations d'un clip, avec l'adresse de sa meilleure vidéo."""
    if not isinstance(donnees, dict) or not isinstance(donnees.get("data"), dict):
        raise TwitchErreur("Twitch a répondu autre chose que prévu")
    clip = donnees["data"].get("clip")
    if clip is None:
        raise TwitchErreur("ce clip n'existe pas ou a été supprimé")
    signature = _texte(clip, "playbackAccessToken", "signature")
    jeton = _texte(clip, "playbackAccessToken", "value")
    qualites = clip.get("videoQualities") if isinstance(clip, dict) else None
    videos = [
        q
        for q in (qualites if isinstance(qualites, list) else [])
        if _texte(q, "sourceURL").startswith("https://")
    ]
    if not videos or not signature or not jeton:
        raise TwitchErreur("Twitch ne donne pas la vidéo de ce clip")
    meilleure = max(
        videos, key=lambda q: (_nombre(q.get("quality")), _nombre(q.get("frameRate")))
    )
    acces = urllib.parse.urlencode({"sig": signature, "token": jeton})
    return ClipTwitch(
        titre=_texte(clip, "title"),
        chaine=_texte(clip, "broadcaster", "displayName"),
        jeu=_texte(clip, "game", "displayName"),
        adresse=f"{_texte(meilleure, 'sourceURL')}?{acces}",
    )


def chercher(code: str) -> ClipTwitch:
    """Demande à Twitch les informations d'un clip."""
    corps = json.dumps({"query": REQUETE, "variables": {"slug": code}})
    requete = urllib.request.Request(
        URL_API,
        data=corps.encode("utf-8"),
        headers={"Client-ID": CLIENT_SITE, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(requete, timeout=DELAI_RESEAU) as reponse:
            contenu = reponse.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        raise TwitchErreur(f"Twitch refuse la demande (code {exc.code})") from None
    except (OSError, http.client.HTTPException):
        raise TwitchErreur(
            "Twitch ne répond pas, vérifie ta connexion Internet"
        ) from None
    try:
        return lire_reponse(json.loads(contenu))
    except ValueError:
        raise TwitchErreur("Twitch a répondu autre chose que prévu") from None


def telecharger(adresse: str, sortie: Path) -> None:
    """Enregistre la vidéo d'un clip dans ``sortie``."""
    # L'adresse contient un accès temporaire : elle n'est jamais citée.
    try:
        with urllib.request.urlopen(adresse, timeout=DELAI_RESEAU) as reponse:
            attendue = reponse.headers.get("Content-Length")
            recue = 0
            with sortie.open("wb") as fichier:
                while morceau := reponse.read(MORCEAU):
                    recue += len(morceau)
                    if recue > TAILLE_MAX:
                        raise TwitchErreur("cette vidéo est trop lourde pour un clip")
                    fichier.write(morceau)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise TwitchErreur(
            f"Twitch refuse le téléchargement (code {exc.code})"
        ) from None
    except (OSError, http.client.HTTPException) as exc:
        if getattr(exc, "errno", None) == 28:  # ENOSPC
            raise TwitchErreur("le disque est plein") from None
        raise TwitchErreur("le téléchargement a été interrompu") from None
    if not recue or (attendue and attendue.isdigit() and int(attendue) != recue):
        raise TwitchErreur("le téléchargement est incomplet")
