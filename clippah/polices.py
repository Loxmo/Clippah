"""Polices au choix pour les textes écrits dans les vidéos.

Toutes ont la hauteur de ligne d'Inter (voir ``outils/preparer_polices.py``) :
changer de police ne change ni les tailles ni les positions. Dans les pages, la
police ``anton`` s'appelle ``police-anton`` (voir ``interface.css``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
import shutil
from typing import Any

from media import MediaError

DOSSIER = Path(__file__).with_name("static") / "polices"


@dataclass(frozen=True)
class Police:
    libelle: str
    fichier: str
    nom_ass: str


POLICE_DEFAUT = "inter"
# Les clés sont enregistrées dans les réglages : ne pas les changer.
POLICES = {
    "inter": Police("Inter", "Inter-ExtraBold.otf", "Inter ExtraBold"),
    "montserrat": Police("Montserrat", "Montserrat.ttf", "Clippah Montserrat"),
    "poppins": Police("Poppins", "Poppins.ttf", "Clippah Poppins"),
    "anton": Police("Anton", "Anton.ttf", "Clippah Anton"),
    "bangers": Police("Bangers", "Bangers.ttf", "Clippah Bangers"),
    "luckiest-guy": Police("Luckiest Guy", "LuckiestGuy.ttf", "Clippah Luckiest Guy"),
}


def valider(cle: Any) -> str:
    if not isinstance(cle, str) or cle not in POLICES:
        raise ValueError("police inconnue")
    return cle


def copier(cles: Iterable[str], dossier: Path) -> None:
    """Copie les polices utiles là où FFmpeg est lancé (``fontsdir=.``)."""
    for cle in set(cles):
        source = DOSSIER / POLICES[cle].fichier
        if not source.is_file():
            raise MediaError(f"police introuvable : {source.name}")
        shutil.copyfile(source, dossier / source.name)
