"""Ordre des morceaux d'une vidéo, quand des clips sont ajoutés, coupés ou déplacés.

Les clips d'un montage sont mis bout à bout une fois pour toutes, le premier étant le
clip d'origine : c'est la « bande ». Un clip ajouté va toujours à la fin de la bande, et
aucun temps déjà enregistré ne change. ``passages`` dit ensuite quels morceaux de la bande
sont joués, et dans quel ordre.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from sous_titres import Caption

if TYPE_CHECKING:
    from vertical import Montage

Passage = tuple[float, float]

DUREE_MIN = 0.05  # plus court, un morceau ou un texte est ignoré


def duree_totale(passages: Sequence[Passage]) -> float:
    return sum(fin - debut for debut, fin in passages)


def sur_les_images(
    passages: Sequence[Passage], cadence: float
) -> tuple[Passage, ...]:
    """Les mêmes passages, commençant et finissant pile sur une image."""
    return tuple(
        (round(debut * cadence) / cadence, round(fin * cadence) / cadence)
        for debut, fin in passages
        if round(fin * cadence) > round(debut * cadence)
    )


def coupes_de(passages: Sequence[Passage], duree: float) -> tuple[Passage, ...]:
    """Ce que les passages ne montrent jamais, dans l'ordre de la bande."""
    coupes: list[Passage] = []
    vu = 0.0
    for debut, fin in sorted(passages):
        if debut - vu >= DUREE_MIN:
            coupes.append((vu, debut))
        vu = max(vu, fin)
    if duree - vu >= DUREE_MIN:
        coupes.append((vu, duree))
    return tuple(coupes)


def passages_actuels(
    passages: Sequence[Passage] | None, coupes: Sequence[Passage], duree: float
) -> tuple[Passage, ...]:
    """Morceaux joués ; un montage d'avant les clips ajoutés n'a que des coupes."""
    if passages is not None:
        return tuple(passages)
    gardes: list[Passage] = []
    debut = 0.0
    for coupe_debut, coupe_fin in sorted(coupes):
        if coupe_debut - debut >= DUREE_MIN:
            gardes.append((debut, min(coupe_debut, duree)))
        debut = max(debut, coupe_fin)
    if duree - debut >= DUREE_MIN:
        gardes.append((debut, duree))
    return tuple(gardes)


def placer(passages: Sequence[Passage], debut: float, fin: float) -> float | None:
    """Instant de la vidéo où commence un élément ; ``None`` s'il n'y est plus.

    Un élément suit le morceau où il commence. Si son début a été coupé, il commence
    avec le premier morceau qu'il recouvre.
    """
    places: list[tuple[bool, float]] = []
    avant = 0.0
    for a, b in passages:
        if a <= debut < b:
            places.append((False, avant + debut - a))
        elif debut < a < fin:
            places.append((True, avant))
        avant += b - a
    return min(places)[1] if places else None


def _couper_captions(
    captions: Sequence[Caption], passages: Sequence[Passage]
) -> tuple[Caption, ...]:
    resultat: list[Caption] = []
    avant = 0.0
    for a, b in passages:
        for caption in captions:
            debut, fin = max(caption.start, a), min(caption.end, b)
            if fin - debut >= DUREE_MIN:
                resultat.append(
                    Caption(avant + debut - a, avant + fin - a, caption.text)
                )
        avant += b - a
    return tuple(sorted(resultat, key=lambda caption: caption.start))


def assembler(
    montage: Montage, captions: Sequence[Caption]
) -> tuple[Montage, tuple[Caption, ...]]:
    """Même montage, avec tous les temps comptés dans la vidéo montée."""
    passages = montage.passages
    if passages is None:
        return montage, tuple(captions)
    total = duree_totale(passages)
    plans = []
    avant = 0.0
    for a, b in passages:
        for index, plan in enumerate(montage.plans):
            suite = montage.plans[index + 1].debut if index + 1 < len(montage.plans) else b
            debut, fin = max(plan.debut, a), min(suite, b)
            if fin - debut < DUREE_MIN:
                continue
            instant = avant + debut - a if plans else 0.0
            if not plans or plans[-1].cadrage != plan.cadrage:
                plans.append(replace(plan, debut=instant))
        avant += b - a

    def deplacer(debut: float, duree: float) -> tuple[float, float] | None:
        instant = placer(passages, debut, debut + duree)
        if instant is None or total - instant < DUREE_MIN:
            return None
        return instant, min(duree, total - instant)

    titres = []
    for titre in montage.titres:
        place = deplacer(titre.start, titre.end - titre.start)
        if place:
            titres.append(Caption(place[0], place[0] + place[1], titre.text))
    zooms, sons = (
        tuple(
            replace(effet, debut=place[0], duree=place[1])
            for effet in effets
            if (place := deplacer(effet.debut, effet.duree))
        )
        for effets in (montage.zooms, montage.sons)
    )
    return (
        replace(
            montage,
            plans=tuple(plans),
            coupes=(),
            passages=None,
            titres=tuple(titres),
            zooms=zooms,
            sons=sons,
            voix=replace(
                montage.voix,
                # 0 : au début de la vidéo, même si un autre clip y est passé devant.
                debut=montage.voix.debut
                and (placer(passages, montage.voix.debut, float("inf")) or 0.0),
            ),
        ),
        _couper_captions(captions, passages),
    )
