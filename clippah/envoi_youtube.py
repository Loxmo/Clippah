"""Envoi d'une vidéo verticale sur YouTube, toujours en privé.

Un envoi de la file d'attente porte en plus une date de sortie : YouTube rend
alors la vidéo visible tout seul à cette date.

L'envoi suit le protocole « resumable » de Google : la vidéo part par morceaux
et reprend après une coupure. Le titre, la description et le lien de la vidéo
envoyée sont gardés à côté du clip, dans ``clip_XX.youtube.json``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
import json
import mmap
import os
from pathlib import Path
import threading
from typing import Any, TypeVar
import urllib.error
import urllib.parse
import urllib.request

import youtube
from youtube import YouTubeErreur

T = TypeVar("T")

URL_ENVOI = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=snippet,status"
)
URL_MINIATURE = (
    "https://youtube.googleapis.com/upload/youtube/v3/thumbnails/set"
    "?uploadType=media&videoId={}"
)
# Attentes entre deux essais : la vidéo peut mettre un instant à exister.
ATTENTES_MINIATURE = (2, 5, 10)
URL_STUDIO = "https://studio.youtube.com/video/{}/edit"
CATEGORIE_JEUX_VIDEO = "20"
TITRE_MAX = 100
DESCRIPTION_MAX = 5000
# Google demande un multiple de 256 Kio ; petit, pour que l'avancement soit suivi.
MORCEAU = 2 * 1024 * 1024
DELAI_MORCEAU = 120.0
# Au-delà, la vidéo est lue au fur et à mesure et part en plus gros morceaux.
GROSSE_VIDEO = 200 * 1024 * 1024
# Attentes entre deux essais, en secondes : environ 5 minutes de coupure.
ATTENTES = (1, 2, 4, 8, 16, 30, 60, 60, 60, 60)
INCERTAIN = (
    "La connexion a coupé à la toute fin. Regarde dans YouTube Studio si la vidéo "
    "est arrivée avant de la renvoyer."
)


class EnvoiRefuse(RuntimeError):
    """L'envoi ne peut pas commencer ; le message est destiné à l'utilisateur."""


class EnvoiOccupe(EnvoiRefuse):
    """Un autre envoi est déjà en cours."""


class EnvoiAnnule(Exception):
    """L'utilisateur a arrêté l'envoi."""


class EnvoiIncertain(YouTubeErreur):
    """Toute la vidéo est partie, mais YouTube n'a pas confirmé."""


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def chemin(clip: Path) -> Path:
    return clip.with_suffix(".youtube.json")


def lire(clip: Path) -> dict[str, Any]:
    """Textes et dernier envoi d'un clip ; vide si rien n'est enregistré."""
    try:
        donnees = json.loads(chemin(clip).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        donnees = None
    donnees = donnees if isinstance(donnees, dict) else {}
    video = donnees.get("video")
    return {
        "titre": str(donnees.get("titre", "")),
        "description": str(donnees.get("description", "")),
        # Indications données à l'IA qui propose des titres.
        "jeu": str(donnees.get("jeu", "")),
        "contexte": str(donnees.get("contexte", "")),
        "video": video if isinstance(video, dict) and "id" in video else None,
        # Vrai tant qu'on ne sait pas si un envoi interrompu est arrivé.
        "a_verifier": donnees.get("a_verifier") is True,
    }


def _ecrire(clip: Path, fiche: dict[str, Any]) -> None:
    fichier = chemin(clip)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(
        json.dumps(fiche, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(provisoire, fichier)


def preremplir(clip: Path, titre: str, jeu: str) -> None:
    """Textes de départ d'un clip importé ; ``ValueError`` si YouTube les refuse."""
    titre, _ = verifier_textes(titre, "")
    _ecrire(clip, {**lire(clip), "titre": titre, "jeu": jeu, "contexte": titre})


def _longueur(texte: str) -> int:
    """Longueur comptée comme dans le navigateur : un émoji compte double."""
    return len(texte.encode("utf-16-le", errors="surrogatepass")) // 2


def verifier_textes(titre: Any, description: Any) -> tuple[str, str]:
    """Textes nettoyés ; ``ValueError`` si leur forme est refusée par YouTube."""
    if not isinstance(titre, str) or not isinstance(description, str):
        raise ValueError("titre et description attendus")
    titre = " ".join(titre.split())
    description = description.replace("\r\n", "\n").strip()
    if _longueur(titre) > TITRE_MAX:
        raise ValueError(f"Le titre dépasse {TITRE_MAX} caractères.")
    if _longueur(description) > DESCRIPTION_MAX:
        raise ValueError(f"La description dépasse {DESCRIPTION_MAX} caractères.")
    if any(signe in titre + description for signe in "<>"):
        raise ValueError("YouTube refuse les signes < et > dans le titre et la description.")
    return titre, description


def metadonnees(
    titre: str, description: str, sortie: str | None = None
) -> dict[str, Any]:
    """Fiche envoyée à YouTube ; ``sortie`` est une date UTC, « ...Z »."""
    donnees: dict[str, Any] = {
        "snippet": {
            "title": titre,
            "description": description,
            "categoryId": CATEGORIE_JEUX_VIDEO,
        },
        # Sans ce réglage, YouTube rend la vidéo publique.
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }
    if sortie is not None:
        donnees["status"]["publishAt"] = sortie
    return donnees


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Le code 308 veut dire « continue » ici, et le jeton ne doit pas voyager."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_ouvreur = urllib.request.build_opener(_SansRedirection)


def _requete(
    methode: str, url: str, jeton: str, corps: bytes, entetes: dict[str, str]
) -> tuple[int, Any, bytes]:
    requete = urllib.request.Request(
        url,
        data=corps,
        method=methode,
        headers={"Authorization": f"Bearer {jeton}", **entetes},
    )
    try:
        with _ouvreur.open(requete, timeout=DELAI_MORCEAU) as reponse:
            return reponse.status, reponse.headers, reponse.read()
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.headers, exc.read()


def _adresse_sure(url: str | None) -> bool:
    """Le jeton n'est envoyé qu'à Google."""
    recue, attendue = urllib.parse.urlsplit(url or ""), urllib.parse.urlsplit(URL_ENVOI)
    if (recue.scheme, recue.netloc) == (attendue.scheme, attendue.netloc):
        return True
    return recue.scheme == "https" and (recue.hostname or "").endswith(".googleapis.com")


class _Transfert:
    """Un envoi : ouverture, morceaux, reprise après une coupure."""

    def __init__(
        self,
        contenu: bytes | mmap.mmap,
        jeton: Callable[[], str],
        avancer: Callable[[int], None],
        arret: threading.Event,
    ) -> None:
        self._contenu = contenu
        self._morceau = MORCEAU * (4 if len(contenu) > GROSSE_VIDEO else 1)
        self._jeton = jeton
        self._avancer = avancer
        self._arret = arret
        self._echecs = 0
        # Vrai dès que le dernier morceau est parti : la vidéo peut exister.
        self.fin_partie = False

    def executer(self, donnees: dict[str, Any]) -> dict[str, Any]:
        session = self._ouvrir(donnees)
        total = len(self._contenu)
        recus, reprendre = 0, False
        while True:
            if reprendre:
                # Demande à YouTube ce qu'il a reçu, sans rien envoyer.
                corps, plage = b"", f"bytes */{total}"
            else:
                corps = self._contenu[recus : recus + self._morceau]
                fin = recus + len(corps)
                plage = f"bytes {recus}-{fin - 1}/{total}"
                self.fin_partie = self.fin_partie or fin == total
            entetes = {"Content-Type": "video/mp4", "Content-Range": plage}
            reponse = self._essayer("PUT", session, corps, entetes)
            if reponse is None:
                reprendre = True
                continue
            code, recues, contenu = reponse
            if code in (200, 201):
                return self._lire_video(contenu)
            if code == 308:
                nouveau = _octets_recus(recues.get("Range"))
                if nouveau > recus:
                    self._echecs = 0
                elif not reprendre:
                    self._attendre()
                recus, reprendre = nouveau, False
                if recus >= total:
                    # Tout est arrivé : il manque seulement la confirmation.
                    self._attendre()
                    reprendre = True
                self._avancer(recus)
                continue
            if code in (404, 410) and self.fin_partie:
                raise EnvoiIncertain(INCERTAIN)
            if code in (404, 410):
                raise YouTubeErreur("YouTube a abandonné cet envoi. Recommence.")
            if not reprendre:
                # Morceau refusé : la vidéo n'a pas été créée.
                self.fin_partie = False
            raise youtube.erreur_google(code, contenu)

    def _ouvrir(self, donnees: dict[str, Any]) -> str:
        entetes = {
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(len(self._contenu)),
            "X-Upload-Content-Type": "video/mp4",
        }
        corps = json.dumps(donnees).encode("ascii")
        while (reponse := self._essayer("POST", URL_ENVOI, corps, entetes)) is None:
            pass
        code, recus, contenu = reponse
        if code != 200:
            raise youtube.erreur_google(code, contenu)
        session = recus.get("Location")
        if not _adresse_sure(session):
            raise YouTubeErreur("Réponse de YouTube illisible.")
        self._echecs = 0
        return session

    def _essayer(
        self, methode: str, url: str, corps: bytes, entetes: dict[str, str]
    ) -> tuple[int, Any, bytes] | None:
        """Réponse de YouTube, ou ``None`` après une panne passagère."""
        if self._arret.is_set():
            raise EnvoiAnnule
        try:
            reponse = _requete(methode, url, self._jeton(), corps, entetes)
        except youtube.ConnexionExpiree:
            raise
        except (YouTubeErreur, OSError, http.client.HTTPException):
            reponse = None
        if reponse is None or reponse[0] in (408, 429) or reponse[0] >= 500:
            self._attendre()
            return None
        return reponse

    def _attendre(self) -> None:
        if self._echecs >= len(ATTENTES):
            if self.fin_partie:
                raise EnvoiIncertain(INCERTAIN)
            raise youtube.PanneYouTube(
                "YouTube ne répond plus. La vidéo n'est pas arrivée : réessaie plus tard."
            )
        duree = ATTENTES[self._echecs]
        self._echecs += 1
        if self._arret.wait(duree):
            raise EnvoiAnnule

    @staticmethod
    def _lire_video(contenu: bytes) -> dict[str, Any]:
        try:
            video = json.loads(contenu)
            return {
                "id": str(video["id"]),
                "visibilite": str(video["status"]["privacyStatus"]),
            }
        except (ValueError, KeyError, TypeError):
            raise EnvoiIncertain(INCERTAIN) from None


def _octets_recus(plage: str | None) -> int:
    """``bytes=0-99`` ou ``0-99`` veut dire 100 octets reçus ; rien, aucun."""
    try:
        return int(plage.rsplit("-", 1)[1]) + 1 if plage else 0
    except (IndexError, ValueError):
        raise YouTubeErreur("Réponse de YouTube illisible.") from None


def _lire_contenu(video: Path) -> bytes | mmap.mmap:
    """Vidéo à envoyer.

    Un short est lu d'un coup : il peut être refait pendant l'envoi. Un best of
    est trop gros pour la mémoire, mais une nouvelle version a un autre nom.
    """
    if video.stat().st_size <= GROSSE_VIDEO:
        return video.read_bytes()
    with video.open("rb") as fichier:
        return mmap.mmap(fichier.fileno(), 0, access=mmap.ACCESS_READ)


@dataclass(frozen=True)
class Miniature:
    """Image JPEG, et de quoi savoir plus tard si elle a changé."""

    contenu: bytes
    signature: str


def _envoyer_miniature(
    ident: str,
    contenu: bytes,
    jeton: Callable[[], str],
    arret: threading.Event,
) -> str | None:
    """Pose la miniature sur la vidéo ; renvoie l'erreur à afficher, ou ``None``."""
    url = URL_MINIATURE.format(urllib.parse.quote(ident, safe=""))
    erreur = "YouTube ne répond plus."
    for attente in (0, *ATTENTES_MINIATURE):
        if arret.wait(attente):
            return "Envoi de la miniature annulé."
        try:
            code, _entetes, reponse = _requete(
                "POST", url, jeton(), contenu, {"Content-Type": "image/jpeg"}
            )
        except (YouTubeErreur, OSError, http.client.HTTPException) as exc:
            if isinstance(exc, youtube.ConnexionExpiree):
                return "L'autorisation YouTube n'est plus valable. Reconnecte-toi dans Paramètres."
            continue
        if code == 200:
            return None
        refus = youtube.erreur_google(code, reponse)
        if code == 403 and type(refus) is YouTubeErreur:
            return (
                "YouTube a refusé la miniature. Ta chaîne doit être validée par "
                "téléphone : fais-le sur youtube.com/verify, puis renvoie la miniature."
            )
        erreur = str(refus)
        if code not in (404, 408, 429) and code < 500:
            break
    return f"La miniature n'est pas arrivée. {erreur}"


class Envois:
    """Un seul envoi à la fois, dans un fil d'exécution séparé."""

    def __init__(self, connexion: youtube.Connexion) -> None:
        self._connexion = connexion
        self._verrou = threading.RLock()
        self._cle: str | None = None
        self._arret = threading.Event()
        self._progression = 0
        self._erreurs: dict[str, str] = {}

    def enregistrer_textes(self, clip: Path, titre: Any, description: Any) -> None:
        titre, description = verifier_textes(titre, description)
        with self._verrou:
            _ecrire(clip, {**lire(clip), "titre": titre, "description": description})

    def enregistrer_indications(self, clip: Path, jeu: str, contexte: str) -> None:
        with self._verrou:
            _ecrire(clip, {**lire(clip), "jeu": jeu, "contexte": contexte})

    def envoyer(
        self,
        cle: str,
        clip: Path,
        video: Path,
        titre: Any,
        description: Any,
        *,
        renvoyer: bool = False,
        miniature: Miniature | None = None,
    ) -> None:
        """Commence l'envoi ; ``renvoyer`` accepte un clip déjà envoyé."""
        travail = self._commencer(cle, clip, video, titre, description, renvoyer)
        threading.Thread(
            target=self._travailler,
            args=travail,
            kwargs={"miniature": miniature},
            daemon=True,
        ).start()

    def envoyer_miniature(self, cle: str, clip: Path, miniature: Miniature) -> None:
        """Change seulement la miniature de la vidéo déjà envoyée."""
        with self._verrou:
            if self._cle is not None:
                raise EnvoiOccupe("Un envoi est déjà en cours. Attends qu'il se termine.")
            video = lire(clip)["video"]
            if video is None:
                raise EnvoiRefuse("Envoie d'abord la vidéo.")
            if not self._connexion.etat()["connecte"]:
                raise EnvoiRefuse("Connecte d'abord ta chaîne YouTube dans Paramètres.")
            # 100 : la page n'affiche plus que l'attente de la fin.
            self._cle, self._progression = cle, 100
            self._arret = threading.Event()
            self._erreurs.pop(cle, None)

        def travailler() -> None:
            erreur = self._poser_miniature(clip, video, miniature)
            with self._verrou:
                if erreur is not None:
                    self._erreurs[cle] = erreur
                self._cle = None

        threading.Thread(target=travailler, daemon=True).start()

    def _poser_miniature(
        self, clip: Path, video: dict[str, Any], miniature: Miniature
    ) -> str | None:
        """Envoie la miniature et le note ; renvoie l'erreur à afficher."""
        try:
            erreur = _envoyer_miniature(
                str(video["id"]), miniature.contenu, self._connexion.jeton_acces, self._arret
            )
            if erreur is None:
                with self._verrou:
                    _ecrire(
                        clip,
                        {**lire(clip), "video": {**video, "miniature": miniature.signature}},
                    )
        except Exception as exc:  # Le bouton ne doit jamais rester bloqué.
            erreur = f"Envoi de la miniature interrompu ({type(exc).__name__})."
        return erreur

    def envoyer_programme(
        self,
        cle: str,
        clip: Path,
        video: Path,
        titre: str,
        description: str,
        *,
        sortie: str,
        version: int,
    ) -> dict[str, Any]:
        """Envoie maintenant, avec une date de sortie, et attend la fin.

        Lève l'erreur rencontrée ; ``lire(clip)["a_verifier"]`` dit alors si la
        vidéo a pu arriver quand même.
        """
        *travail, _doute = self._commencer(
            cle, clip, video, titre, description, True, version
        )
        envoyee, erreur = self._travailler(*travail, False, sortie)
        if envoyee is None:
            raise erreur or YouTubeErreur("Envoi interrompu.")
        return envoyee

    def noter_verification(
        self, clip: Path, video: dict[str, Any] | None, version: int
    ) -> None:
        """Fin d'un doute : la vidéo retrouvée sur la chaîne, ou aucune."""
        with self._verrou:
            fiche = {**lire(clip), "a_verifier": False}
            if video is not None:
                fiche["video"] = {**video, "version": version, "date": _maintenant()}
            _ecrire(clip, fiche)
            self._erreurs.clear()

    def _commencer(
        self,
        cle: str,
        clip: Path,
        video: Path,
        titre: Any,
        description: Any,
        renvoyer: bool,
        version_attendue: int | None = None,
    ) -> tuple[Any, ...]:
        """Réserve l'envoi et lit la vidéo ; renvoie de quoi le faire."""
        titre, description = verifier_textes(titre, description)
        if not titre:
            raise ValueError("Écris d'abord un titre.")
        with self._verrou:
            if self._cle is not None:
                raise EnvoiOccupe("Un envoi est déjà en cours. Attends qu'il se termine.")
            fiche = {**lire(clip), "titre": titre, "description": description}
            if (fiche["video"] or fiche["a_verifier"]) and not renvoyer:
                raise EnvoiRefuse("Ce clip a déjà été envoyé sur YouTube.")
            if not self._connexion.etat()["connecte"]:
                raise EnvoiRefuse("Connecte d'abord ta chaîne YouTube dans Paramètres.")
            version = video.stat().st_mtime_ns
            if version_attendue not in (None, version):
                raise EnvoiRefuse("La vidéo vient de changer.")
            contenu = _lire_contenu(video)
            if not contenu:
                raise EnvoiRefuse("La vidéo est vide. Refais-la.")
            # Noté avant l'envoi : si Clippah est fermé, le doute reste visible.
            _ecrire(clip, {**fiche, "a_verifier": True})
            self._cle, self._progression = cle, 0
            self._arret = threading.Event()
            self._erreurs.pop(cle, None)
            return cle, clip, contenu, version, titre, description, fiche["a_verifier"]

    def _travailler(
        self,
        cle: str,
        clip: Path,
        contenu: bytes | mmap.mmap,
        version: int,
        titre: str,
        description: str,
        doute: bool,
        sortie: str | None = None,
        miniature: Miniature | None = None,
    ) -> tuple[dict[str, Any] | None, Exception | None]:
        def avancer(recus: int) -> None:
            self._progression = recus * 100 // len(contenu)

        transfert = _Transfert(
            contenu, self._connexion.jeton_acces, avancer, self._arret
        )
        video, erreur, exception = None, None, None
        try:
            video = transfert.executer(metadonnees(titre, description, sortie))
            if video["visibilite"] != "private":
                erreur = (
                    "Attention : YouTube n'a pas mis la vidéo en privé. "
                    "Change sa visibilité tout de suite dans YouTube Studio."
                )
        except EnvoiAnnule as exc:
            exception = exc
            erreur = INCERTAIN if transfert.fin_partie else "Envoi annulé."
        except youtube.ConnexionExpiree as exc:
            exception = exc
            erreur = "L'autorisation YouTube n'est plus valable. Reconnecte-toi dans Paramètres."
        except YouTubeErreur as exc:
            exception = exc
            erreur = str(exc)
        except Exception as exc:  # Le bouton ne doit jamais rester bloqué.
            exception = exc
            erreur = f"Envoi interrompu ({type(exc).__name__})."
        if isinstance(contenu, mmap.mmap):
            contenu.close()
        with self._verrou:
            fiche = lire(clip)
            if video is not None:
                fiche["video"] = {
                    **video,
                    "version": version,
                    "date": _maintenant(),
                }
            fiche["a_verifier"] = video is None and (doute or transfert.fin_partie)
            try:
                _ecrire(clip, fiche)
            except OSError:
                if video is not None:
                    erreur = (
                        "La vidéo est sur YouTube, mais cela n'a pas pu être noté ici. "
                        "Ne la renvoie pas."
                    )
        if video is not None and miniature is not None and erreur is None:
            # La vidéo est déjà notée : un échec ici ne la fait pas renvoyer.
            probleme = self._poser_miniature(clip, fiche["video"], miniature)
            if probleme is not None:
                erreur = f"La vidéo est bien envoyée. {probleme}"
        with self._verrou:
            if erreur is not None:
                self._erreurs[cle] = erreur
            self._cle = None
        return video, exception

    def annuler(self, cle: str) -> None:
        with self._verrou:
            if self._cle == cle:
                self._arret.set()

    def executer_si_inactif(self, action: Callable[[], T]) -> T:
        """Exécute ``action`` sans qu'un envoi puisse commencer pendant."""
        with self._verrou:
            if self._cle is not None:
                raise EnvoiOccupe("Une vidéo est en cours d'envoi sur YouTube.")
            return action()

    def etat(self, cle: str, clip: Path, version: int | None) -> dict[str, Any]:
        """Ce que la page affiche pour un clip."""
        with self._verrou:
            fiche = lire(clip)
            en_cours = self._cle == cle
            video = fiche["video"]
            return {
                "titre": fiche["titre"],
                "description": fiche["description"],
                "jeu": fiche["jeu"],
                "contexte": fiche["contexte"],
                "en_cours": en_cours,
                "progression": self._progression if en_cours else None,
                "erreur": self._erreurs.get(cle),
                "a_verifier": fiche["a_verifier"] and not en_cours,
                "video": None
                if video is None
                else {
                    "url": URL_STUDIO.format(urllib.parse.quote(str(video["id"]), safe="")),
                    "date": video.get("date"),
                    "actuelle": video.get("version") == version,
                    "miniature": video.get("miniature"),
                },
            }
