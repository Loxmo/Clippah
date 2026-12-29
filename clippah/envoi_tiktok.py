"""Préparation d'une vidéo verticale pour TikTok, et envoi dans les brouillons.

La vidéo arrive dans la boîte de réception de l'application TikTok : rien n'est
publié tant que l'utilisateur ne le fait pas lui-même. TikTok ne reçoit pas la
légende, qui reste à coller. Tout est noté à côté du clip, dans
``clip_XX.tiktok.json``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import subprocess
import threading
from typing import Any, TypeVar
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from envoi_youtube import EnvoiAnnule, EnvoiOccupe, EnvoiRefuse, _SansRedirection
import tiktok
from tiktok import TikTokErreur

T = TypeVar("T")

# TikTok compte comme le navigateur : un émoji compte double.
LEGENDE_MAX = 2200
URL_ENVOI = tiktok.URL_API + "post/publish/inbox/video/init/"
URL_STUDIO = "https://www.tiktok.com/tiktokstudio/upload"
URL_STATUT = tiktok.URL_API + "post/publish/status/fetch/"
# TikTok veut des morceaux de 5 à 64 Mo ; le dernier prend aussi le reste.
MORCEAU = 10 * 1024 * 1024
DELAI_MORCEAU = 180.0
# Attentes entre deux essais d'un même morceau, en secondes.
ATTENTES = (1, 2, 4, 8, 16, 30, 60)
# Attentes entre deux questions à TikTok, une fois la vidéo partie : 2 minutes.
ATTENTES_STATUT = (2, 3, 5, 10, 20, 20, 30, 30)
INCERTAIN = (
    "La vidéo est partie, mais TikTok n'a pas encore confirmé. Regarde la boîte de "
    "réception de ton application TikTok avant de la renvoyer."
)
_ouvreur = urllib.request.build_opener(_SansRedirection)


class VideoRefusee(TikTokErreur):
    """TikTok a reçu la vidéo, mais n'en veut pas."""


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def chemin(clip: Path) -> Path:
    return clip.with_suffix(".tiktok.json")


def lire(clip: Path) -> dict[str, Any]:
    """Légende et suivi d'un clip ; vide si rien n'est enregistré."""
    try:
        donnees = json.loads(chemin(clip).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        donnees = None
    donnees = donnees if isinstance(donnees, dict) else {}
    publiee, brouillon = donnees.get("publiee"), donnees.get("brouillon")
    return {
        "legende": str(donnees.get("legende", "")),
        # Date où l'utilisateur a dit avoir publié la vidéo.
        "publiee": publiee if isinstance(publiee, str) else None,
        # Dernière vidéo envoyée : date, version, et si TikTok a confirmé.
        "brouillon": brouillon if isinstance(brouillon, dict) else None,
    }


def _ecrire(clip: Path, fiche: dict[str, Any]) -> None:
    fichier = chemin(clip)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(
        json.dumps(fiche, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(provisoire, fichier)


def ouvrir_sur_pc(video: Path) -> None:
    """Ouvre TikTok Studio dans le navigateur, et montre la vidéo dans l'Explorateur.

    Clippah ne clique sur rien : l'utilisateur glisse la vidéo et publie lui-même.
    """
    webbrowser.open(URL_STUDIO)
    explorateur = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
    # Une seule chaîne : l'Explorateur veut les guillemets après la virgule.
    subprocess.Popen(f'"{explorateur}" /select,"{video.resolve()}"')


def verifier_legende(legende: Any) -> str:
    if not isinstance(legende, str):
        raise ValueError("légende attendue")
    legende = legende.replace("\r\n", "\n").strip()
    if len(legende.encode("utf-16-le", errors="surrogatepass")) // 2 > LEGENDE_MAX:
        raise ValueError(f"La légende dépasse {LEGENDE_MAX} caractères.")
    return legende


def decouper(taille: int) -> tuple[int, list[tuple[int, int]]]:
    """Taille annoncée d'un morceau, et bornes de chaque morceau."""
    nombre = max(1, taille // MORCEAU)
    if nombre == 1:
        return taille, [(0, taille)]
    debuts = [rang * MORCEAU for rang in range(nombre)]
    return MORCEAU, list(zip(debuts, [*debuts[1:], taille], strict=True))


def _adresse_sure(url: Any) -> bool:
    """La vidéo ne part que vers TikTok."""
    morceaux = urllib.parse.urlsplit(url if isinstance(url, str) else "")
    return morceaux.scheme == "https" and (morceaux.hostname or "").endswith(
        ".tiktokapis.com"
    )


def _deposer(url: str, corps: bytes, entetes: dict[str, str]) -> int:
    """Envoie un morceau et renvoie le code de TikTok ; 0 après une coupure."""
    requete = urllib.request.Request(url, data=corps, method="PUT", headers=entetes)
    try:
        try:
            with _ouvreur.open(requete, timeout=DELAI_MORCEAU) as reponse:
                return reponse.status
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code
    except (OSError, http.client.HTTPException):
        return 0


class Envois:
    """Fiches TikTok des clips, et un seul envoi à la fois."""

    def __init__(self, connexion: tiktok.Connexion) -> None:
        self._connexion = connexion
        self._verrou = threading.RLock()
        self._cle: str | None = None
        self._arret = threading.Event()
        self._progression = 0
        self._erreurs: dict[str, str] = {}

    def enregistrer_legende(self, clip: Path, legende: Any) -> None:
        legende = verifier_legende(legende)
        with self._verrou:
            _ecrire(clip, {**lire(clip), "legende": legende})

    def marquer_publiee(self, clip: Path, publiee: Any) -> None:
        """Note que la vidéo est sur TikTok, ou l'inverse ; rien n'est envoyé."""
        if not isinstance(publiee, bool):
            raise ValueError("publiee : oui ou non attendu")
        with self._verrou:
            _ecrire(clip, {**lire(clip), "publiee": _maintenant() if publiee else None})

    def envoyer(self, cle: str, clip: Path, video: Path, *, renvoyer: bool = False) -> None:
        """Commence l'envoi dans les brouillons ; ``renvoyer`` accepte un doublon."""
        contenu, version = self._reserver(cle, clip, video, renvoyer)
        threading.Thread(
            target=self._travailler, args=(cle, clip, contenu, version), daemon=True
        ).start()

    def envoyer_et_attendre(self, cle: str, clip: Path, video: Path) -> None:
        """Le même envoi, mais rend la main à la fin et lève l'erreur éventuelle."""
        contenu, version = self._reserver(cle, clip, video, False)
        erreur = self._travailler(cle, clip, contenu, version)
        if erreur is not None:
            raise erreur

    def connecte(self) -> bool:
        return self._connexion.etat()["connecte"]

    def verifier_connexion(self) -> None:
        """Oublie un jeton mort : les pages proposent alors de se reconnecter."""
        try:
            self._connexion.verifier()
        except TikTokErreur:
            pass

    def _reserver(
        self, cle: str, clip: Path, video: Path, renvoyer: bool
    ) -> tuple[bytes, int]:
        """Vérifie que l'envoi est possible et prend la seule place."""
        with self._verrou:
            if self._cle is not None:
                raise EnvoiOccupe("Un envoi TikTok est déjà en cours. Attends la fin.")
            if lire(clip)["brouillon"] and not renvoyer:
                raise EnvoiRefuse("Ce clip a déjà été envoyé sur TikTok.")
            if not self._connexion.etat()["connecte"]:
                raise EnvoiRefuse("Connecte d'abord ton compte TikTok dans Paramètres.")
            version, contenu = video.stat().st_mtime_ns, video.read_bytes()
            if not contenu:
                raise EnvoiRefuse("La vidéo est vide. Refais-la.")
            self._cle, self._progression = cle, 0
            self._arret = threading.Event()
            self._erreurs.pop(cle, None)
        return contenu, version

    def _travailler(
        self, cle: str, clip: Path, contenu: bytes, version: int
    ) -> Exception | None:
        erreur = cause = None
        try:
            self._transferer(clip, contenu, version)
        except EnvoiAnnule as exc:
            erreur, cause = "Envoi annulé.", exc
        except TikTokErreur as exc:
            erreur, cause = str(exc), exc
        except Exception as exc:  # Le bouton ne doit jamais rester bloqué.
            cause = exc
            erreur = f"Envoi interrompu ({type(exc).__name__})."
        with self._verrou:
            if erreur is not None:
                self._erreurs[cle] = erreur
            self._cle = None
        return cause

    def _transferer(self, clip: Path, contenu: bytes, version: int) -> None:
        total = len(contenu)
        morceau, bornes = decouper(total)
        reponse = tiktok.appeler(
            URL_ENVOI,
            donnees={
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": total,
                    "chunk_size": morceau,
                    "total_chunk_count": len(bornes),
                }
            },
            jeton=self._connexion.jeton_acces(),
        ).get("data")
        reponse = reponse if isinstance(reponse, dict) else {}
        ident, url = reponse.get("publish_id"), reponse.get("upload_url")
        if not isinstance(ident, str) or not _adresse_sure(url):
            raise TikTokErreur("Réponse de TikTok illisible.")

        ancien = lire(clip)["brouillon"]

        def noter(arrive: bool) -> None:
            with self._verrou:
                brouillon = {"date": _maintenant(), "version": version, "arrive": arrive}
                _ecrire(clip, {**lire(clip), "brouillon": brouillon})

        for debut, fin in bornes:
            if fin == total:
                # Noté avant : si tout s'arrête ici, la vidéo a pu arriver.
                noter(False)
            self._envoyer_morceau(url, contenu, debut, fin)
            self._progression = fin * 100 // total
        try:
            arrivee = self._attendre_arrivee(ident)
        except VideoRefusee:
            # Aucun brouillon n'a été créé : l'ancien reste le dernier.
            with self._verrou:
                _ecrire(clip, {**lire(clip), "brouillon": ancien})
            raise
        if not arrivee:
            raise TikTokErreur(INCERTAIN)
        noter(True)

    def _envoyer_morceau(self, url: str, contenu: bytes, debut: int, fin: int) -> None:
        entetes = {
            "Content-Type": "video/mp4",
            "Content-Range": f"bytes {debut}-{fin - 1}/{len(contenu)}",
        }
        for attente in (*ATTENTES, None):
            if self._arret.is_set():
                raise EnvoiAnnule
            code = _deposer(url, contenu[debut:fin], entetes)
            if code in (200, 201, 206):
                return
            if code and code not in (408, 429) and code < 500:
                raise TikTokErreur(f"TikTok a abandonné cet envoi (erreur {code}). Recommence.")
            if attente is not None and self._arret.wait(attente):
                raise EnvoiAnnule
        raise tiktok.PanneTikTok("TikTok ne répond plus. Réessaie plus tard.")

    def _attendre_arrivee(self, ident: str) -> bool:
        """Vrai quand le brouillon est arrivé, faux si TikTok tarde trop."""
        for attente in ATTENTES_STATUT:
            if self._arret.wait(attente):
                return False
            try:
                donnees = tiktok.appeler(
                    URL_STATUT,
                    donnees={"publish_id": ident},
                    jeton=self._connexion.jeton_acces(),
                ).get("data")
            except tiktok.PanneTikTok:
                continue
            statut = donnees.get("status") if isinstance(donnees, dict) else None
            if statut in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
                return True
            if statut == "FAILED":
                motif = str(donnees.get("fail_reason", ""))
                raise VideoRefusee(f"TikTok a refusé la vidéo ({motif or 'sans raison'}).")
        return False

    def annuler(self, cle: str) -> None:
        with self._verrou:
            if self._cle == cle:
                self._arret.set()

    def executer_si_inactif(self, action: Callable[[], T]) -> T:
        """Exécute ``action`` sans qu'un envoi puisse commencer pendant."""
        with self._verrou:
            if self._cle is not None:
                raise EnvoiOccupe("Une vidéo est en cours d'envoi sur TikTok.")
            return action()

    def etat(self, cle: str, clip: Path, version: int | None) -> dict[str, Any]:
        """Ce que la page affiche pour un clip."""
        with self._verrou:
            fiche, en_cours = lire(clip), self._cle == cle
            brouillon = fiche["brouillon"]
            return {
                **fiche,
                "en_cours": en_cours,
                "progression": self._progression if en_cours else None,
                "erreur": self._erreurs.get(cle),
                "brouillon": None
                if brouillon is None
                else {
                    "date": brouillon.get("date"),
                    "arrive": brouillon.get("arrive") is True,
                    "actuelle": brouillon.get("version") == version,
                },
            }
