"""Montage vertical d'un clip, enregistré dans ``clip_XX.montage.json``.

Contient les cadrages, les coupes, les titres, la musique, les polices, la position du texte
et les sous-titres corrigés. Le clip et son SRT ne sont jamais modifiés. Les positions des caméras n'y sont pas
écrites : elles sont communes à tous les clips.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
from typing import Any

from parametres import Parametres
import polices
from sous_titres import Caption
from vertical import Montage, Plan, passages_gardes
import voix

DECALAGE_MIN, DECALAGE_MAX = -1200, 350
DUREE_MIN_PLAN = 0.2
DUREE_MIN_VIDEO = 1.0
DUREE_INCONNUE = 86400.0
LONGUEUR_MAX_TEXTE = 500


@dataclass(frozen=True)
class MontageClip:
    """Montage et sous-titres ; ``corrige`` si une personne les a modifiés.

    Sans ``afficher_sous_titres``, les sous-titres sont gardés mais pas incrustés.
    """

    montage: Montage
    captions: tuple[Caption, ...] = ()
    corrige: bool = False
    date_ns: int = 0
    afficher_sous_titres: bool = True


def chemin(clip: Path) -> Path:
    return clip.with_suffix(".montage.json")


def chemin_vertical(clip: Path) -> Path:
    return clip.with_name(f"{clip.stem}_vertical.mp4")


def _nombre(valeur: Any, nom: str, mini: float, maxi: float) -> float:
    if (
        isinstance(valeur, bool)
        or not isinstance(valeur, (int, float))
        or not math.isfinite(valeur)
        or not mini <= valeur <= maxi
    ):
        raise ValueError(f"{nom} : nombre entre {mini:g} et {maxi:g} attendu")
    return float(valeur)


def _objets(valeur: Any, nom: str) -> Sequence[dict[str, Any]]:
    if not isinstance(valeur, list) or not all(isinstance(v, dict) for v in valeur):
        raise ValueError(f"{nom} : liste attendue")
    return valeur


def _police(valeur: Any) -> str | None:
    return None if valeur is None else polices.valider(valeur)


def depuis_dict(donnees: Any, parametres: Parametres, duree: float) -> MontageClip:
    """Vérifie des données reçues ou relues ; ``ValueError`` si elles sont fausses."""
    if not isinstance(donnees, dict):
        raise ValueError("montage invalide")
    plans = tuple(
        Plan(
            round(_nombre(plan.get("debut"), "début du cadrage", 0, duree), 3),
            str(plan.get("cadrage")),
        )
        for plan in _objets(donnees.get("plans"), "cadrages")
    )
    bornes = [plan.debut for plan in plans] + [duree]
    if any(b - a < DUREE_MIN_PLAN for a, b in zip(bornes, bornes[1:])):
        raise ValueError(f"chaque cadrage doit durer au moins {DUREE_MIN_PLAN:g} s")
    coupes = tuple(
        sorted(
            (
                round(_nombre(coupe.get("debut"), "début du passage", 0, duree), 3),
                round(_nombre(coupe.get("fin"), "fin du passage", 0, duree), 3),
            )
            for coupe in _objets(donnees.get("coupes", []), "passages retirés")
        )
    )
    reste = sum(fin - debut for debut, fin in passages_gardes(coupes, duree))
    if reste < DUREE_MIN_VIDEO:
        raise ValueError("il doit rester au moins une seconde de vidéo")
    musique = donnees.get("musique")
    if musique is not None and (
        not isinstance(musique, str) or not musique or Path(musique).name != musique
    ):
        raise ValueError("musique invalide")
    afficher = donnees.get("afficher_sous_titres", True)
    if not isinstance(afficher, bool):
        raise ValueError("affichage des sous-titres invalide")
    return MontageClip(
        Montage(
            plans,
            replace(
                parametres.reglages(),
                centre_jeu=_nombre(donnees.get("centre_jeu"), "centre du jeu", 0, 1),
                centre_camera=_nombre(
                    donnees.get("centre_camera"), "centre de la caméra", 0, 1
                ),
            ),
            int(
                _nombre(
                    donnees.get("decalage_texte"),
                    "position du texte",
                    DECALAGE_MIN,
                    DECALAGE_MAX,
                )
            ),
            coupes,
            _textes(donnees.get("titres", []), "titre", duree),
            parametres.musiques / musique if musique else None,
            # Sans valeur, le montage date d'avant ce réglage : il garde l'ancien volume.
            _nombre(donnees.get("volume_musique", 0.15), "volume", 0, 1),
            _police(donnees.get("police")),
            _police(donnees.get("police_titre")),
            voix.depuis_dict(donnees.get("voix"), duree),
        ),
        _textes(donnees.get("sous_titres"), "sous-titre", duree),
        donnees.get("corrige") is True,
        afficher_sous_titres=afficher,
    )


def _textes(valeur: Any, nom: str, duree: float) -> tuple[Caption, ...]:
    captions: list[Caption] = []
    for element in _objets(valeur, f"{nom}s"):
        texte = element.get("texte")
        if not isinstance(texte, str) or len(texte) > LONGUEUR_MAX_TEXTE:
            raise ValueError(f"texte de {nom} invalide")
        # Un SRT peut dépasser un peu la fin du clip.
        debut = _nombre(element.get("debut"), f"début du {nom}", 0, duree + 60)
        fin = _nombre(element.get("fin"), f"fin du {nom}", 0, duree + 60)
        if fin <= debut:
            raise ValueError(f"un {nom} doit finir après son début")
        if texte.strip():
            captions.append(
                Caption(round(debut, 3), round(fin, 3), " ".join(texte.split()))
            )
    captions.sort(key=lambda caption: caption.start)
    return tuple(captions)


def _en_liste(captions: Sequence[Caption]) -> list[dict[str, Any]]:
    return [
        {"debut": caption.start, "fin": caption.end, "texte": caption.text}
        for caption in captions
    ]


def vers_dict(montage_clip: MontageClip) -> dict[str, Any]:
    montage = montage_clip.montage
    return {
        "corrige": montage_clip.corrige,
        "plans": [
            {"debut": plan.debut, "cadrage": plan.cadrage} for plan in montage.plans
        ],
        "centre_jeu": montage.reglages.centre_jeu,
        "centre_camera": montage.reglages.centre_camera,
        "decalage_texte": montage.decalage_texte,
        "coupes": [{"debut": debut, "fin": fin} for debut, fin in montage.coupes],
        "titres": _en_liste(montage.titres),
        "musique": montage.musique.name if montage.musique else None,
        "volume_musique": montage.volume_musique,
        "police": montage.police,
        "police_titre": montage.police_titre,
        "voix": montage.voix.en_dict(),
        "afficher_sous_titres": montage_clip.afficher_sous_titres,
        "sous_titres": _en_liste(montage_clip.captions),
    }


def lire(clip: Path, parametres: Parametres) -> MontageClip | None:
    """Montage enregistré, ou ``None`` s'il est absent ou illisible."""
    fichier = chemin(clip)
    try:
        date_ns = fichier.stat().st_mtime_ns
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        # La durée a été vérifiée à l'enregistrement.
        return replace(depuis_dict(donnees, parametres, DUREE_INCONNUE), date_ns=date_ns)
    except (OSError, ValueError):
        return None


def est_corrige(clip: Path) -> bool:
    try:
        donnees = json.loads(chemin(clip).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(donnees, dict) and donnees.get("corrige") is True


def ecrire(clip: Path, montage_clip: MontageClip) -> None:
    fichier = chemin(clip)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(
        json.dumps(vers_dict(montage_clip), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(provisoire, fichier)
