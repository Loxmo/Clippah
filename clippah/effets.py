"""Zooms et petits sons posés sur un montage.

Les sons sont calculés ici : aucun fichier n'est repris ailleurs, et il n'y a donc
aucun droit à vérifier.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import io
import math
import random
import struct
from typing import Any
import wave

CADENCE = 48000

ZOOMS = {"coup": "Coup de zoom", "lent": "Zoom lent", "secousse": "Secousse"}
DUREES_ZOOMS = {"coup": 1.5, "lent": 3.0, "secousse": 0.8}
SONS = {"boum": "Boum", "woosh": "Woosh", "ding": "Ding", "bip": "Bip de censure"}
DUREES_SONS = {"boum": 1.0, "woosh": 0.6, "ding": 1.2, "bip": 0.8}

ZOOM_COUP = 1.35
ZOOM_LENT = 1.25
ZOOM_SECOUSSE = 1.1
DUREE_MIN = 0.2


@dataclass(frozen=True)
class Effet:
    """Zoom ou son placé à un instant du montage, en secondes.

    ``depart`` : début du son retiré, quand son bord gauche a été tiré.
    """

    sorte: str
    debut: float
    duree: float
    depart: float = 0.0

    def en_dict(self) -> dict[str, Any]:
        valeurs = {"sorte": self.sorte, "debut": self.debut, "duree": self.duree}
        return {**valeurs, "depart": self.depart} if self.depart else valeurs


def catalogue(noms: dict[str, str], durees: dict[str, float]) -> dict[str, Any]:
    """Noms et durées de départ, pour la page Export."""
    return {cle: {"nom": nom, "duree": durees[cle]} for cle, nom in noms.items()}


def filtre_zoom(sorte: str, debut: float, duree: float) -> str:
    """Filtre d'un morceau de vidéo verticale ; ``debut`` : temps déjà passé dans le zoom."""
    if sorte == "coup":
        return _agrandir(ZOOM_COUP, "(iw-ow)/2", "(ih-oh)/2")
    if sorte == "secousse":
        # Deux rythmes différents : le mouvement ne paraît pas régulier.
        return _agrandir(
            ZOOM_SECOUSSE,
            f"(iw-ow)/2*(1+0.9*sin(61*(t+{debut:.3f})))",
            f"(ih-oh)/2*(1+0.9*sin(47*(t+{debut:.3f})))",
        )
    avance = f"min(1,(t+{debut:.3f})/{duree:.3f})"
    echelle = f"(1+{ZOOM_LENT - 1:.2f}*{avance})"
    # L'image est agrandie peu à peu, puis recoupée en son milieu.
    return (
        f"scale=w='2*trunc(1080*{echelle}/2)':h='2*trunc(1920*{echelle}/2)':eval=frame,"
        f"crop=1080:1920:x='(2*trunc(1080*{echelle}/2)-1080)/2'"
        f":y='(2*trunc(1920*{echelle}/2)-1920)/2'"
    )


def _agrandir(zoom: float, x: str, y: str) -> str:
    largeur, hauteur = round(1080 * zoom / 2) * 2, round(1920 * zoom / 2) * 2
    return f"scale={largeur}:{hauteur},crop=1080:1920:x='{x}':y='{y}'"


def _boum(t: float, _: float) -> float:
    return math.sin(2 * math.pi * (45 * t + 9 * (1 - math.exp(-9 * t)))) * math.exp(
        -4.5 * t
    )


def _ding(t: float, _: float) -> float:
    return (
        0.6 * math.sin(2 * math.pi * 1318.5 * t)
        + 0.25 * math.sin(2 * math.pi * 2637 * t)
        + 0.15 * math.sin(2 * math.pi * 3951 * t)
    ) * math.exp(-5 * t)


def _bip(t: float, _: float) -> float:
    return 0.5 * math.sin(2 * math.pi * 1000 * t)


@lru_cache(maxsize=None)
def son_wav(sorte: str) -> bytes:
    """Son complet, en WAV mono 16 bits."""
    duree = DUREES_SONS[sorte]
    nombre = int(duree * CADENCE)
    if sorte == "woosh":
        # Un souffle filtré qui monte puis redescend ; toujours le même tirage.
        hasard = random.Random(7)
        valeurs, bas, tres_bas = [], 0.0, 0.0
        for index in range(nombre):
            avance = index / nombre
            force = 0.04 + 0.3 * math.sin(math.pi * avance)
            bas += force * (hasard.uniform(-1, 1) - bas)
            tres_bas += 0.01 * (bas - tres_bas)
            valeurs.append((bas - tres_bas) * math.sin(math.pi * avance) ** 2)
    else:
        calcul = {"boum": _boum, "ding": _ding, "bip": _bip}[sorte]
        valeurs = [calcul(index / CADENCE, duree) for index in range(nombre)]
    # 5 ms de montée et de descente : aucun claquement aux deux bouts.
    bord = int(0.005 * CADENCE)
    for index in range(bord):
        valeurs[index] *= index / bord
        valeurs[-1 - index] *= index / bord
    plafond = 0.7 / max(abs(valeur) for valeur in valeurs)
    if sorte == "bip":
        plafond *= 0.5
    sortie = io.BytesIO()
    with wave.open(sortie, "wb") as fichier:
        fichier.setnchannels(1)
        fichier.setsampwidth(2)
        fichier.setframerate(CADENCE)
        fichier.writeframes(
            b"".join(struct.pack("<h", round(v * plafond * 32767)) for v in valeurs)
        )
    return sortie.getvalue()
