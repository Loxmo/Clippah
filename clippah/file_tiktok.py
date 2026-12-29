"""Envoi sur TikTok des shorts de la file d'attente, à leur heure de sortie.

Un clip coché « aussi sur TikTok » part dans les brouillons TikTok quand son Short
sort sur YouTube, ou au prochain lancement si Clippah était fermé. Il ne part jamais
deux fois tout seul : la fiche du clip est notée avant la fin de chaque envoi.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import threading
import traceback
from typing import TYPE_CHECKING, Any

import envoi_tiktok
from envoi_youtube import EnvoiAnnule, EnvoiOccupe, EnvoiRefuse
from montage_fichier import chemin_vertical
import tiktok
import youtube

if TYPE_CHECKING:
    from file_attente import FileAttente

# États du brouillon TikTok d'un élément de la file.
PREVU = "prevu"  # partira à l'heure du Short
PARTI = "parti"  # déposé, ou peut-être déposé : jamais renvoyé tout seul
ARRET = "arret"  # impossible ; attend un nouveau clic
ETATS = (PREVU, PARTI, ARRET)

REPOS = 30.0
DELAI_PANNE = timedelta(minutes=10)
DELAI_LIMITE = timedelta(hours=1)
DECONNECTE = (
    "TikTok n'est pas connecté. Connecte ton compte dans Paramètres : les brouillons "
    "partiront tout seuls."
)


def valide(suivi: Any) -> bool:
    return (
        isinstance(suivi, dict)
        and suivi.get("etat") in ETATS
        and (suivi.get("message") is None or isinstance(suivi["message"], str))
    )


class EnvoiTikTok:
    """Fil d'exécution séparé : un long envoi YouTube ne retarde pas TikTok."""

    def __init__(self, file: FileAttente, envois: envoi_tiktok.Envois) -> None:
        self._file = file
        self._envois = envois
        self._fil: threading.Thread | None = None
        self._reveil = threading.Event()
        # Jamais enregistrés : un nouveau lancement réessaie tout de suite.
        self._pas_avant: datetime | None = None
        self._message: str | None = None
        self.envoi_id: str | None = None

    def message(self) -> str | None:
        """Ce qui retient tous les brouillons, ou ``None``."""
        if not self._envois.connecte():
            return DECONNECTE
        return self._message

    def relancer(self) -> None:
        """Oublie l'attente après une panne."""
        self._pas_avant = self._message = None

    def demarrer(self) -> None:
        with self._file.verrou:
            self._reveil.set()
            if self._fil is None and self._file.tiktok_prevus():
                self._fil = threading.Thread(target=self._travailler, daemon=True)
                self._fil.start()

    def _travailler(self) -> None:
        while True:
            self._reveil.clear()
            try:
                delai = self.avancer()
            except Exception:
                traceback.print_exc()
                delai = REPOS
            with self._file.verrou:
                if not self._file.tiktok_prevus():
                    self._fil = None
                    return
            self._reveil.wait(delai)

    def _attendre(self, message: str, delai: timedelta) -> float:
        self._message = message
        self._pas_avant = self._file.maintenant() + delai
        return REPOS

    def avancer(self) -> float:
        """Envoie au plus un brouillon ; renvoie l'attente avant le suivant."""
        maintenant = self._file.maintenant()
        if self._pas_avant is not None and maintenant < self._pas_avant:
            return REPOS
        if not self._envois.connecte():
            return REPOS
        self.relancer()
        element = self._file.tiktok_a_l_heure()
        if element is None:
            return REPOS
        try:
            # La sortie a pu être annulée ou déplacée dans YouTube Studio.
            self._file.verifier_sortie(element)
        except youtube.YouTubeErreur as exc:
            return self._attendre(
                f"Je n'ai pas pu vérifier la sortie du Short : {exc}", DELAI_PANNE
            )
        with self._file.verrou:
            if self._file.tiktok_a_l_heure(element["id"]) is None:
                return 0
            clip = self._file.clip(element["cle"])
            if clip is None:
                self._file.noter_tiktok(
                    element, ARRET, "Ce clip a été supprimé, ou n'est plus gardé dans Tri."
                )
                return 0
            fiche = envoi_tiktok.lire(clip.video)
            if fiche["brouillon"] or fiche["publiee"]:
                self._noter_parti(element, fiche)
                return 0
            video = chemin_vertical(clip.video)
            try:
                meme = video.stat().st_mtime_ns == element.get("version")
            except OSError:
                meme = False
            if not meme:
                self._file.noter_tiktok(
                    element, ARRET,
                    "La vidéo a changé depuis l'envoi du Short. Envoie-la depuis Export.",
                )  # fmt: skip
                return 0
            self.envoi_id = element["id"]
        # Sans le verrou de la file : l'envoi peut durer plusieurs minutes.
        erreur: Exception | None = None
        try:
            self._envois.envoyer_et_attendre(element["cle"], clip.video, video)
        except Exception as exc:
            erreur = exc
        with self._file.verrou:
            self.envoi_id = None
            return self._conclure(element, envoi_tiktok.lire(clip.video), erreur)

    def _noter_parti(self, element: dict[str, Any], fiche: dict[str, Any]) -> None:
        brouillon = fiche["brouillon"]
        doute = brouillon and brouillon.get("arrive") is not True and not fiche["publiee"]
        self._file.noter_tiktok(element, PARTI, envoi_tiktok.INCERTAIN if doute else None)

    def _conclure(
        self, element: dict[str, Any], fiche: dict[str, Any], erreur: Exception | None
    ) -> float:
        if isinstance(erreur, EnvoiOccupe):
            return 5
        if fiche["brouillon"]:
            # Même après une erreur : la vidéo a pu arriver, un renvoi ferait un doublon.
            self._noter_parti(element, fiche)
        elif isinstance(erreur, tiktok.LimiteBrouillons):
            return self._attendre(
                "TikTok accepte 5 brouillons en attente par 24 heures. Publie ou supprime "
                "ceux de ton application TikTok : je réessaie toutes les heures.",
                DELAI_LIMITE,
            )
        elif isinstance(erreur, tiktok.ConnexionExpiree):
            self._envois.verifier_connexion()
            return self._attendre(str(erreur), DELAI_PANNE)
        elif isinstance(erreur, tiktok.PanneTikTok):
            return self._attendre(
                f"{erreur} Nouvel essai dans quelques minutes.", DELAI_PANNE
            )
        elif isinstance(erreur, EnvoiAnnule):
            self._file.noter_tiktok(element, ARRET, "Envoi TikTok annulé.")
        elif isinstance(erreur, EnvoiRefuse) and not self._envois.connecte():
            return REPOS
        else:
            self._file.noter_tiktok(
                element, ARRET, f"L'envoi TikTok n'a pas marché : {erreur}"
            )
        return 0
