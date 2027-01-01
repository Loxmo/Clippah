"""File d'attente et montages de la page Export.

Une seule vidéo verticale est créée à la fois, dans un fil d'exécution séparé.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import threading
from typing import Any, TypeVar

from media import find_ffmpeg_tools, probe_media
import montage_fichier
from montage_fichier import chemin_vertical
from ordre import passages_actuels
from parametres import Parametres
import vertical
import voix

T = TypeVar("T")

# États pour lesquels « Créer les vidéos restantes » a quelque chose à faire.
A_CREER = ("absente", "a-refaire", "erreur")


class ExportOccupe(RuntimeError):
    """Des vidéos verticales sont en cours de création."""


def creer_verticale(clip: Path, parametres: Parametres) -> Path:
    # Import tardif : numpy ne sert qu'à cette étape.
    import montage_auto

    return montage_auto.creer_verticale(clip, parametres)


def analyser(clip: Path, parametres: Parametres) -> dict[str, Any]:
    """Prépare le montage d'un clip ; renvoie les réglages utilisés."""
    import montage_auto

    reglages = parametres.lire()
    montage_auto.preparer(clip, parametres, tools=find_ffmpeg_tools())
    return reglages


def encoder(clip: Path, parametres: Parametres) -> Path:
    """Crée la vidéo d'un clip déjà analysé."""
    import montage_auto

    return montage_auto.encoder(clip, parametres, tools=find_ffmpeg_tools())


class FileExport:
    """Crée les vidéos demandées une par une, dans l'ordre des demandes."""

    def __init__(self, parametres: Parametres | None = None) -> None:
        self._parametres = parametres or Parametres()
        self._verrou = threading.Lock()
        self._attente: dict[str, Path] = {}
        self._en_cours: str | None = None
        self._erreurs: dict[str, str] = {}

    def ajouter(self, cle: str, clip: Path) -> bool:
        """Ajoute un clip ; faux s'il attend déjà son tour."""
        with self._verrou:
            if cle in self._attente:
                return False
            self._erreurs.pop(cle, None)
            demarrer = self._en_cours is None and not self._attente
            self._attente[cle] = clip
            if demarrer:
                threading.Thread(target=self._travailler, daemon=True).start()
            return True

    def _travailler(self) -> None:
        # Le clip suivant est analysé (processeur) pendant que celui-ci est encodé
        # (carte graphique). Une seule analyse et un seul encodage à la fois.
        avance: tuple[str, Future[dict[str, Any]]] | None = None
        with ThreadPoolExecutor(1) as analyses:
            while True:
                with self._verrou:
                    self._en_cours = next(iter(self._attente), None)
                    if self._en_cours is None:
                        return
                    cle, clip = self._en_cours, self._attente.pop(self._en_cours)
                if avance is None or avance[0] != cle:
                    avance = cle, analyses.submit(analyser, clip, self._parametres)
                analyse, avance = avance[1], None
                try:
                    pret = analyse.exception() is None
                    with self._verrou:
                        suivant = next(iter(self._attente.items()), None)
                    if suivant is not None:
                        avance = suivant[0], analyses.submit(
                            analyser, suivant[1], self._parametres
                        )
                    # Réglages changés ou analyse ratée : tout est repris au propre.
                    if pret and analyse.result() == self._parametres.lire():
                        encoder(clip, self._parametres)
                    else:
                        creer_verticale(clip, self._parametres)
                except Exception as exc:
                    with self._verrou:
                        self._erreurs[cle] = str(exc)

    def executer_si_inactive(self, action: Callable[[], T]) -> T:
        """Exécute ``action`` sans qu'une création puisse commencer pendant."""
        with self._verrou:
            if self._en_cours is not None or self._attente:
                raise ExportOccupe(
                    "Des vidéos verticales sont en cours de création."
                )
            return action()

    def etat(self, cle: str, clip: Path) -> dict[str, Any]:
        """État affiché, message d'erreur et date de la vidéo (ou ``None``)."""
        with self._verrou:
            premier = self._en_cours or next(iter(self._attente), None)
            en_cours = premier == cle
            attente = cle in self._attente and not en_cours
            erreur = self._erreurs.get(cle)
        version = _date_ns(chemin_vertical(clip))
        if attente:
            etat = "en-attente"
        elif en_cours:
            etat = "en-cours"
        elif erreur is not None:
            etat = "erreur"
        elif version is None:
            etat = "absente"
        else:
            etat = "a-refaire" if _corrige_depuis(clip, version) else "prete"
        return {"etat": etat, "erreur": erreur, "version": version}


def _date_ns(fichier: Path) -> int | None:
    try:
        return fichier.stat().st_mtime_ns
    except OSError:
        return None


def _corrige_depuis(clip: Path, version: int) -> bool:
    date = _date_ns(montage_fichier.chemin(clip))
    if date is None or date <= version:
        return False
    return montage_fichier.est_corrige(clip)


def _geometrie(reglages: vertical.Reglages) -> dict[str, Any]:
    """Mesures dont la page a besoin pour dessiner le même cadrage que FFmpeg."""

    taille = reglages.taille_texte

    def zone(valeur: vertical.Zone | None) -> list[int] | None:
        if valeur is None:
            return None
        return [valeur.x, valeur.y, valeur.largeur, valeur.hauteur]

    return {
        "largeur": vertical.LARGEUR,
        "hauteur": vertical.HAUTEUR,
        "camera": zone(reglages.camera),
        "grande_camera": zone(reglages.grande_camera),
        "hauteur_camera": vertical.HAUTEUR_CAMERA,
        "haut_jeu_large": vertical.HAUT_JEU_LARGE,
        "haut_camera_seule": vertical.HAUT_CAMERA_SEULE,
        "hauteur_texte": vertical.HAUTEUR_TEXTE,
        "taille_texte": taille,
        "caracteres_par_ligne": vertical.caracteres_par_ligne(taille),
        "hauteur_titre": vertical.HAUTEUR_TITRE,
        "taille_titre": vertical.TAILLE_TITRE,
        "volume_sous_voix": vertical.VOLUME_SOUS_VOIX,
        "pause_intro": vertical.INTRO_PAUSE,
        "avance_intro": [
            vertical.INTRO_AVANCE, vertical.INTRO_AVANCE_MAX, vertical.INTRO_AVANCE_PART,
        ],
        "intro": {
            "fondu": vertical.INTRO_FONDU,
            "relecture": vertical.INTRO_RELECTURE,
            "image": vertical.INTRO_IMAGE,
            "image_y": vertical.INTRO_IMAGE_Y,
            "texte_y": vertical.INTRO_TEXTE_Y,
            "bord": vertical.INTRO_BORD,
            "blancs": [voix.BLANC_DEBUT, voix.BLANC_FIN],
        },
        "caracteres_par_ligne_titre": vertical.CARACTERES_PAR_LIGNE,
        "police": reglages.police,
        "police_titre": reglages.police_titre,
        "decalage_min": montage_fichier.DECALAGE_MIN,
        "decalage_max": montage_fichier.DECALAGE_MAX,
    }


def montage_pour(
    clip: Path, parametres: Parametres, *, automatique: bool = False
) -> dict[str, Any]:
    """Montage enregistré, sinon proposition automatique (alors enregistrée).

    Avec ``automatique``, renvoie une nouvelle proposition sans rien enregistrer.
    """
    import montage_auto

    enregistre = montage_fichier.lire(clip, parametres)
    montage = None if automatique else enregistre
    if montage is None:
        montage = montage_auto.proposer(clip, parametres)
        if not automatique:
            montage_fichier.ecrire(clip, montage)
        elif enregistre is not None and enregistre.ajouts:
            montage = _garder_ajouts(montage, enregistre)
    return decrire(clip, parametres, montage)


def _garder_ajouts(
    propose: montage_fichier.MontageClip, actuel: montage_fichier.MontageClip
) -> montage_fichier.MontageClip:
    """Montage proposé du clip d'origine ; les clips ajoutés restent à portée de main."""
    fin = actuel.ajouts[0].debut
    passages = passages_actuels(None, propose.montage.coupes, fin)
    suite = tuple(plan for plan in actuel.montage.plans if plan.debut >= fin - 0.01)
    return replace(
        propose,
        montage=replace(
            propose.montage,
            plans=(
                *(p for p in propose.montage.plans if p.debut < fin - 0.2),
                *suite,
            ),
            coupes=(),
            passages=passages,
        ),
        captions=(
            *(c for c in propose.captions if c.end <= fin),
            *(c for c in actuel.captions if c.start >= fin - 0.01),
        ),
        ajouts=actuel.ajouts,
        bande=actuel.bande,
    )


def decrire(
    clip: Path, parametres: Parametres, montage: montage_fichier.MontageClip
) -> dict[str, Any]:
    """Montage envoyé à la page, avec ce qu'il lui faut pour le dessiner."""
    duree_clip = probe_media(clip).duration
    source = montage_fichier.chemin_source(clip, montage)
    duree = duree_clip if source == clip else probe_media(source).duration
    donnees = montage_fichier.vers_dict(montage)
    passages = passages_actuels(montage.montage.passages, montage.montage.coupes, duree)
    return {
        **donnees,
        "voix": voix.proposer(montage.montage.voix).en_dict(),
        "passages": [{"debut": debut, "fin": fin} for debut, fin in passages],
        "duree": duree,
        "duree_clip": montage.ajouts[0].debut if montage.ajouts else duree_clip,
        "geometrie": _geometrie(parametres.reglages()),
    }


def enregistrer(clip: Path, parametres: Parametres, donnees: Any) -> None:
    """Enregistre les corrections faites dans la page."""
    with montage_fichier.verrou:
        actuel = montage_fichier.lire(clip, parametres)
        source = montage_fichier.chemin_source(clip, actuel)
        montage = montage_fichier.depuis_dict(
            donnees, parametres, probe_media(source).duration
        )
        musique = montage.montage.musique
        if musique is not None and not musique.is_file():
            raise ValueError(f"musique introuvable : {musique.name}")
        montage_fichier.ecrire(
            clip,
            replace(
                montage,
                corrige=True,
                # Seul un ajout change la bande : la page ne choisit pas de fichier.
                ajouts=actuel.ajouts if actuel else (),
                bande=actuel.bande if actuel else None,
            ),
        )

