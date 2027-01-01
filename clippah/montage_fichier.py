"""Montage vertical d'un clip, enregistré dans ``clip_XX.montage.json``.

Contient les cadrages, les coupes, les titres, la musique, les polices, la position du texte
et les sous-titres corrigés. Le clip et son SRT ne sont jamais modifiés. Les positions des caméras n'y sont pas
écrites : elles sont communes à tous les clips.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any

import effets
from effets import Effet
from ordre import coupes_de, duree_totale
from parametres import Parametres
import polices
from sous_titres import Caption
from vertical import DUREE_MIN, Montage, Plan, passages_gardes
import voix

DECALAGE_MIN, DECALAGE_MAX = -1200, 350
DUREE_MIN_PLAN = 0.2
DUREE_MIN_VIDEO = 1.0
DUREE_INCONNUE = 86400.0
LONGUEUR_MAX_TEXTE = 500
PASSAGES_MAX, EFFETS_MAX = 60, 40
# Tenu entre la lecture et l'écriture d'un montage : la page enregistre pendant qu'un
# clip s'ajoute.
verrou = threading.RLock()


@dataclass(frozen=True)
class Ajout:
    """Clip ajouté au montage, et sa place dans la bande (voir ``bande.py``)."""

    nom: str
    debut: float
    fin: float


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
    ajouts: tuple[Ajout, ...] = ()
    bande: str | None = None


def chemin(clip: Path) -> Path:
    return clip.with_suffix(".montage.json")


def chemin_vertical(clip: Path) -> Path:
    return clip.with_name(f"{clip.stem}_vertical.mp4")


def chemin_source(clip: Path, montage: MontageClip | None) -> Path:
    """Vidéo dont part le montage : le clip, ou la bande s'il en contient plusieurs."""
    return clip.with_name(montage.bande) if montage and montage.bande else clip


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
    passages = _passages(donnees.get("passages"), duree)
    coupes = coupes_de(passages, duree) if passages else tuple(
        sorted(
            (
                round(_nombre(coupe.get("debut"), "début du passage", 0, duree), 3),
                round(_nombre(coupe.get("fin"), "fin du passage", 0, duree), 3),
            )
            for coupe in _objets(donnees.get("coupes", []), "passages retirés")
        )
    )
    reste = sum(fin - debut for debut, fin in passages_gardes(coupes, duree))
    if passages:
        reste = duree_totale(passages)
    if reste < DUREE_MIN_VIDEO:
        raise ValueError("il doit rester au moins une seconde de vidéo")
    musique = donnees.get("musique")
    if musique is not None and (
        not isinstance(musique, str) or not musique or Path(musique).name != musique
    ):
        raise ValueError("musique invalide")
    place = donnees.get("musique_place") or {}
    if not isinstance(place, dict):
        raise ValueError("place de la musique invalide")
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
            _effets(donnees.get("zooms", []), effets.ZOOMS, "zoom", duree),
            _effets(donnees.get("sons", []), effets.SONS, "son", duree),
            passages,
            _place_musique(place.get("debut"), duree),
            _place_musique(place.get("fin"), duree),
            round(_nombre(place.get("depart", 0), "début de la musique", 0, 86400), 3),
        ),
        _textes(donnees.get("sous_titres"), "sous-titre", duree),
        donnees.get("corrige") is True,
        afficher_sous_titres=afficher,
        ajouts=tuple(
            Ajout(
                str(ajout.get("nom"))[:100],
                _nombre(ajout.get("debut"), "début du clip ajouté", 0, duree),
                _nombre(ajout.get("fin"), "fin du clip ajouté", 0, duree),
            )
            for ajout in _objets(donnees.get("ajouts", []), "clips ajoutés")
        ),
        bande=_bande(donnees.get("bande")),
    )


def _place_musique(valeur: Any, duree: float) -> float | None:
    # Négatif : pendant l'intro, avant les clips.
    return None if valeur is None else round(_nombre(valeur, "musique", -60, duree), 3)


def _bande(valeur: Any) -> str | None:
    if valeur is None:
        return None
    if not isinstance(valeur, str) or not re.fullmatch(r"[\w-]+\.bande\d+\.mp4", valeur):
        raise ValueError("bande invalide")
    return valeur


def _passages(valeur: Any, duree: float) -> tuple[tuple[float, float], ...] | None:
    if valeur is None:
        return None
    passages = []
    for passage in _objets(valeur, "morceaux"):
        debut = round(_nombre(passage.get("debut"), "début du morceau", 0, duree), 3)
        fin = round(_nombre(passage.get("fin"), "fin du morceau", 0, duree + 0.001), 3)
        if fin - debut < DUREE_MIN:
            raise ValueError("un morceau doit finir après son début")
        passages.append((debut, fin))
    if not passages or len(passages) > PASSAGES_MAX:
        raise ValueError(f"un montage contient de 1 à {PASSAGES_MAX} morceaux")
    return tuple(passages)


def _effets(
    valeur: Any, sortes: dict[str, str], nom: str, duree: float
) -> tuple[Effet, ...]:
    objets = _objets(valeur, f"{nom}s")
    if len(objets) > EFFETS_MAX:
        raise ValueError(f"{EFFETS_MAX} {nom}s au plus")
    resultat = []
    for objet in objets:
        sorte = objet.get("sorte")
        if not isinstance(sorte, str) or sorte not in sortes:
            raise ValueError(f"{nom} inconnu")
        resultat.append(
            Effet(
                sorte,
                round(_nombre(objet.get("debut"), f"début du {nom}", 0, duree), 3),
                round(
                    _nombre(objet.get("duree"), f"durée du {nom}", effets.DUREE_MIN, 60), 3
                ),
                round(_nombre(objet.get("depart", 0), f"départ du {nom}", 0, 60), 3),
            )
        )
    return tuple(sorted(resultat, key=lambda effet: effet.debut))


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
        "musique_place": {
            "debut": montage.musique_debut,
            "fin": montage.musique_fin,
            "depart": montage.musique_depart,
        },
        "police": montage.police,
        "police_titre": montage.police_titre,
        "voix": montage.voix.en_dict(),
        "afficher_sous_titres": montage_clip.afficher_sous_titres,
        "sous_titres": _en_liste(montage_clip.captions),
        "zooms": [zoom.en_dict() for zoom in montage.zooms],
        "sons": [son.en_dict() for son in montage.sons],
        "passages": None
        if montage.passages is None
        else [{"debut": debut, "fin": fin} for debut, fin in montage.passages],
        "ajouts": [asdict(ajout) for ajout in montage_clip.ajouts],
        "bande": montage_clip.bande,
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
