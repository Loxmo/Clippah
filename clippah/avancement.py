"""Avancement détaillé d'une analyse de VOD : étape, pourcentage, temps restant.

``clips.py`` tourne dans un autre processus. Quand l'interface le lance, elle
met ``CLIPPAH_AVANCEMENT=1`` : ``signaler`` écrit alors des lignes ``@avancement``
que l'interface lit une à une. Lancé à la main, ``clips.py`` n'affiche rien de
plus.

``Suivi`` transforme ces nouvelles en pourcentage. Chaque étape compte selon sa
durée habituelle, mesurée sur de vraies VOD. Le pourcentage ne recule jamais et
n'atteint 100 qu'à la fin.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import os
import time
from typing import Any

VARIABLE = "CLIPPAH_AVANCEMENT"
PREFIXE = "@avancement "

NOMS = {
    "son": "Lecture du son",
    "moments": "Recherche des moments forts",
    "texte": "Choix selon le texte",
    "decoupe": "Découpe des clips",
    "import": "Récupération des clips",
    "transcription": "Transcription et calage des sous-titres",
    "verticales": "Vidéos verticales",
}
# Durées habituelles en secondes : par minute de VOD, puis par clip de 30 s.
PAR_MINUTE = {"son": 0.25, "moments": 0.06}
PAR_CLIP = {
    "texte": 6.0, "decoupe": 7.0, "import": 10.0, "transcription": 1.1, "verticales": 8.0,
}  # fmt: skip
# Clips déjà faits : rien à chercher ni à découper.
ETAPES_IMPORT = ("import", "transcription", "verticales")
MINUTES_INCONNUES = 90.0  # avant que clips.py ait lu la durée de la VOD

# Un temps restant n'est donné qu'après ce délai, et si des nouvelles arrivent.
DELAI_RESTE = 8.0
SILENCE_MAX = 60.0
PART_MIN = 0.1  # part de l'étape à avoir faite pour se fier à son rythme


def signaler(etape: str, **champs: Any) -> None:
    """Donne une nouvelle à l'interface, si c'est elle qui a lancé le programme."""
    if os.environ.get(VARIABLE) == "1":
        print(PREFIXE + json.dumps({"etape": etape, **champs}), flush=True)


def suiveur(etape: str) -> Callable[[float], None]:
    """Fonction qui signale la part faite d'une étape, au plus 200 fois."""
    derniere = -1.0

    def suivre(part: float) -> None:
        nonlocal derniere
        part = min(1.0, max(0.0, part))
        if part - derniere >= 0.005:
            derniere = part
            signaler(etape, part=round(part, 4))

    return suivre


def lire(ligne: str) -> dict[str, Any] | None:
    """Nouvelle contenue dans une ligne de ``clips.py``, ou ``None``."""
    if not ligne.startswith(PREFIXE):
        return None
    try:
        nouvelle = json.loads(ligne[len(PREFIXE) :])
    except ValueError:
        return {}
    return nouvelle if isinstance(nouvelle, dict) else {}


class Suivi:
    """Où en est une analyse. À utiliser sous le verrou de l'interface."""

    def __init__(
        self,
        nombre: int,
        *,
        texte: bool = False,
        minutes: float | None = None,
        duree_clip: float = 30.0,
        importation: bool = False,
        horloge: Callable[[], float] = time.monotonic,
    ) -> None:
        self._horloge = horloge
        self._cles = [
            cle
            for cle in NOMS
            if (cle in ETAPES_IMPORT if importation else cle != "import")
            and (texte or cle != "texte")
        ]
        self._nombres = {cle: nombre for cle in PAR_CLIP}
        self._nombres["texte"] = 2 * nombre
        self._minutes = MINUTES_INCONNUES if minutes is None else minutes
        self._echelle = duree_clip / 30.0
        self._rang = 0
        self._part = 0.0
        self._detail = ""
        self._pourcentage = 0
        self._debut = self._debut_etape = self._nouvelle = horloge()
        self._fin: float | None = None
        self._etat = "en_cours"
        self._ratees: dict[str, str] = {}

    def _poids(self, cle: str) -> float:
        if cle in PAR_MINUTE:
            return max(0.5, PAR_MINUTE[cle] * self._minutes)
        return PAR_CLIP[cle] * self._echelle * self._nombres[cle]

    def recevoir(self, nouvelle: dict[str, Any]) -> None:
        """Prend en compte une ligne de ``clips.py`` ; ignore ce qui est inconnu."""
        minutes = nouvelle.get("minutes")
        if isinstance(minutes, (int, float)) and minutes > 0:
            self._minutes = float(minutes)
        cle = nouvelle.get("etape")
        index, total = nouvelle.get("index"), nouvelle.get("total")
        if isinstance(index, int) and isinstance(total, int):
            self.clip(cle, index, total)
        elif isinstance(part := nouvelle.get("part"), (int, float)):
            detail = str(nouvelle.get("detail") or "")
            if cle == "son":
                detail = f"{part * self._minutes:.0f} min sur {self._minutes:.0f}"
            self.avancer(cle, float(part), detail)

    def clip(self, cle: Any, index: int, total: int) -> None:
        """Le travail ``index`` sur ``total`` d'une étape commence."""
        if cle not in self._cles or total < 1 or not 1 <= index <= total:
            return
        self._nombres[cle] = total
        if cle == "decoupe":
            # Il peut y avoir moins de moments forts que de clips demandés.
            self._nombres["transcription"] = self._nombres["verticales"] = total
        self.avancer(cle, (index - 1) / total, f"clip {index} sur {total}")

    def avancer(self, cle: Any, part: float, detail: str = "") -> None:
        """Place l'analyse à ``part`` (0 à 1) d'une étape, sans jamais reculer."""
        if self._etat != "en_cours" or cle not in self._cles:
            return
        rang = self._cles.index(cle)
        if rang < self._rang:
            return
        self._nouvelle = self._horloge()
        if rang > self._rang:
            self._rang, self._part = rang, 0.0
            self._debut_etape = self._nouvelle
        self._part = max(self._part, min(1.0, part))
        self._detail = detail
        self._calculer()

    def _calculer(self) -> None:
        poids = [self._poids(cle) for cle in self._cles]
        fait = sum(poids[: self._rang]) + self._part * poids[self._rang]
        self._pourcentage = max(self._pourcentage, min(99, int(100 * fait / sum(poids))))

    def terminer(self) -> None:
        self._etat, self._fin = "termine", self._horloge()
        self._pourcentage = 100

    def echouer(self) -> None:
        """Garde l'étape et le pourcentage où l'erreur est arrivée."""
        self._etat, self._fin = "erreur", self._horloge()

    def rater(self, cle: str) -> None:
        """Note qu'une étape a échoué sans arrêter l'analyse."""
        rang = self._cles.index(cle)
        self._ratees[cle] = self._detail if rang == self._rang else ""

    def _reste(self, maintenant: float) -> int | None:
        """Secondes restantes, ou ``None`` tant qu'elles ne sont pas crédibles."""
        if (
            self._etat != "en_cours"
            or maintenant - self._debut < DELAI_RESTE
            or maintenant - self._nouvelle > SILENCE_MAX
        ):
            return None
        cle = self._cles[self._rang]
        if self._part >= PART_MIN:
            # Le rythme réel de l'étape vaut mieux que sa durée habituelle.
            rythme = (self._nouvelle - self._debut_etape) / self._part
        elif cle == "son":
            return None  # la vitesse du disque n'est pas encore connue
        else:
            rythme = self._poids(cle)
        etape = rythme * (1 - self._part) - (maintenant - self._nouvelle)
        suite = sum(self._poids(autre) for autre in self._cles[self._rang + 1 :])
        return round(max(0.0, etape) + suite)

    def instantane(self) -> dict[str, Any]:
        """Tout ce que la page affiche."""
        maintenant = self._fin if self._fin is not None else self._horloge()
        etapes = []
        for rang, cle in enumerate(self._cles):
            if cle in self._ratees:
                etat = "erreur"
            elif self._etat == "termine" or rang < self._rang:
                etat = "fait"
            elif rang > self._rang:
                etat = "a_venir"
            else:
                etat = self._etat
            detail = self._detail if etat in ("en_cours", "erreur") else ""
            detail = self._ratees.get(cle, detail)
            etapes.append({"cle": cle, "nom": NOMS[cle], "etat": etat, "detail": detail})
        return {
            "pourcentage": self._pourcentage,
            "etapes": etapes,
            "ecoule": round(maintenant - self._debut),
            "reste": self._reste(maintenant),
        }
