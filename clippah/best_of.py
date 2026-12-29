"""Best of d'une VOD : le choix des passages et leurs corrections.

Chaque VOD a un seul best of, gardé dans ``parametres/best_of/<id>.json``. Les
clips gardés y sont d'office, les clips jetés jamais. Les moments forts suivants
complètent jusqu'à la durée voulue. La VOD est seulement lue.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import hashlib
import json
import os
from pathlib import Path
import threading
from typing import Any

from bibliotheque import _parse_nombre
from detection import Peak, compute_clip_bounds, find_peaks
from media import MediaError, extract_volume_curve, find_ffmpeg_tools, probe_media

MINUTES_DEFAUT = 12
MINUTES_MIN, MINUTES_MAX = 3, 14
# Au-delà de 15 minutes, YouTube demande un compte validé par téléphone.
DUREE_MAX = 14.5 * 60
ECART_FUSION = 5.0  # deux passages plus proches n'en font qu'un
DUREE_MIN = 3.0
TITRE_MAX = 80
_TOLERANCE = 0.01

Bornes = tuple[float, float]


class BestOfErreur(ValueError):
    """Demande refusée, avec un message pour la page."""


class BestOfOccupe(BestOfErreur):
    """Un best of est déjà en préparation."""


class VodIntrouvable(BestOfErreur):
    """Le fichier de la VOD n'est plus à sa place, ou n'a jamais été noté."""


def identifiant(vod: str) -> str:
    """Nom court et sans danger pour un fichier et une adresse."""
    return hashlib.sha256(vod.encode("utf-8")).hexdigest()[:16]


def _touche(a: Bornes, b: Bornes) -> bool:
    return a[0] < b[1] - _TOLERANCE and b[0] < a[1] - _TOLERANCE


def trouver_candidats(
    pics: Sequence[Peak],
    duree_vod: float,
    duree_passage: float,
    avant: float,
    interdits: Sequence[Bornes],
) -> list[dict[str, float]]:
    """Moments forts du meilleur au moins bon, sans jamais se chevaucher."""
    pris = list(interdits)
    candidats: list[dict[str, float]] = []
    for pic in sorted(pics, key=lambda pic: (-pic.score, pic.time)):
        bornes = compute_clip_bounds(pic.time, duree_vod, duree_passage, avant)
        if any(_touche(bornes, autre) for autre in pris):
            continue
        pris.append(bornes)
        candidats.append(
            {"debut": round(bornes[0], 3), "fin": round(bornes[1], 3)}
        )
    return candidats


def fusionner(
    passages: Sequence[dict[str, Any]], jetes: Sequence[Bornes] = ()
) -> list[dict[str, Any]]:
    """Passages dans l'ordre de la VOD ; les voisins n'en font qu'un.

    Un trou qui contient un clip jeté reste coupé.
    """
    resultat: list[dict[str, Any]] = []
    for passage in sorted(passages, key=lambda p: (p["debut"], p["fin"])):
        dernier = resultat[-1] if resultat else None
        if dernier is not None and passage["debut"] - dernier["fin"] <= ECART_FUSION:
            trou = (dernier["fin"], passage["debut"])
            if not any(_touche(trou, jete) for jete in jetes):
                dernier["fin"] = max(dernier["fin"], passage["fin"])
                dernier["garde"] = dernier["garde"] or passage["garde"]
                continue
        resultat.append(dict(passage))
    return resultat


def duree_totale(passages: Sequence[dict[str, Any]]) -> float:
    return sum(passage["fin"] - passage["debut"] for passage in passages)


def choisir(
    gardes: Sequence[Bornes],
    jetes: Sequence[Bornes],
    candidats: Sequence[dict[str, float]],
    cible: float,
) -> list[dict[str, Any]]:
    """Clips gardés, puis meilleurs candidats jusqu'à environ ``cible`` secondes."""
    retenus = [{"debut": a, "fin": b, "garde": True} for a, b in gardes]
    passages = fusionner(retenus, jetes)
    for candidat in candidats:
        if duree_totale(passages) >= cible:
            break
        retenus.append({**candidat, "garde": False})
        essai = fusionner(retenus, jetes)
        if duree_totale(essai) > cible + (candidat["fin"] - candidat["debut"]) / 2:
            break
        passages = essai
    return passages


def analyser(
    chemin: Path,
    decoupe: dict[str, Any],
    interdits: Sequence[Bornes],
    progression: Callable[[float], None],
) -> tuple[float, list[dict[str, float]]]:
    """Durée de la VOD et moments forts, avec la même règle que ``clips.py``."""
    # Import tardif : numpy ne sert qu'à cette étape.
    from souffle import decode_analysis_audio, split_souffle_peaks

    tools = find_ffmpeg_tools()
    media = probe_media(chemin, tools)
    if not media.audio_streams:
        raise MediaError("cette VOD n'a pas de son")
    # Le volume prend environ quatre fois plus de temps que les souffles.
    part_volume = 0.8 if decoupe["filtrer_souffle"] else 1.0
    courbe = extract_volume_curve(
        media.path,
        0,
        tools=tools,
        start=0.0,
        duration=media.duration,
        progression=lambda part: progression(part * part_volume),
    )
    pics = find_peaks(courbe.times, courbe.levels, min_excess_db=decoupe["ecart_min"])
    if decoupe["filtrer_souffle"]:
        audio = decode_analysis_audio(
            media.path,
            0,
            tools=tools,
            duration=media.duration,
            progression=lambda part: progression(part_volume + part * (1 - part_volume)),
        )
        pics = split_souffle_peaks(pics, audio)[0]
    return media.duration, trouver_candidats(
        pics, media.duration, decoupe["duree"], decoupe["avant"], interdits
    )


def _bornes_valides(element: Any, duree: float) -> bool:
    if not isinstance(element, dict):
        return False
    debut, fin = _parse_nombre(element.get("debut")), _parse_nombre(element.get("fin"))
    return debut is not None and fin is not None and 0 <= debut < fin <= duree + 1


def _fiche_valide(fiche: Any) -> bool:
    if not isinstance(fiche, dict) or not all(
        isinstance(fiche.get(cle), str) for cle in ("vod", "nom", "chemin")
    ):
        return False
    duree = _parse_nombre(fiche.get("duree_vod"))
    if duree is None or type(fiche.get("minutes")) is not int:
        return False
    return all(
        isinstance(fiche.get(liste), list)
        and all(_bornes_valides(element, duree) for element in fiche[liste])
        for liste in ("passages", "retires", "candidats")
    ) and all(
        isinstance(passage.get("id"), str) and isinstance(passage.get("garde"), bool)
        for passage in fiche["passages"] + fiche["retires"]
    )


def _titre(valeur: Any) -> str:
    """Nom du chapitre YouTube qui commence à ce passage, ou « »."""
    if not isinstance(valeur, str):
        raise BestOfErreur("Nom de passage attendu.")
    titre = " ".join(valeur.split())
    if len(titre) > TITRE_MAX or any(signe in titre for signe in "<>"):
        raise BestOfErreur(
            f"Un nom fait {TITRE_MAX} caractères au plus, sans les signes < et >."
        )
    return titre


def _ecrire_json(fichier: Path, donnees: dict[str, Any]) -> None:
    fichier.parent.mkdir(parents=True, exist_ok=True)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(
        json.dumps(donnees, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    os.replace(provisoire, fichier)


class BestOfs:
    """Best of enregistrés, et préparation en arrière-plan, une à la fois."""

    def __init__(self, dossier: Path) -> None:
        self._dossier = dossier
        self._modeles = dossier.with_name("best_of_modeles.json")
        self._verrou = threading.Lock()
        self._en_cours: str | None = None
        self._part = 0.0
        self._erreurs: dict[str, str] = {}

    def _fichier(self, ident: str) -> Path:
        return self._dossier / f"{ident}.json"

    def lire(self, ident: str) -> dict[str, Any] | None:
        """Best of enregistré, ou ``None`` s'il est absent ou illisible."""
        try:
            fiche = json.loads(self._fichier(ident).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return fiche if _fiche_valide(fiche) else None

    def tous(self) -> dict[str, dict[str, Any]]:
        fiches = {
            fichier.stem: self.lire(fichier.stem)
            for fichier in sorted(self._dossier.glob("*.json"))
        }
        return {ident: fiche for ident, fiche in fiches.items() if fiche is not None}

    def _ecrire(self, ident: str, fiche: dict[str, Any]) -> None:
        _ecrire_json(self._fichier(ident), fiche)

    def est_en_cours(self) -> bool:
        with self._verrou:
            return self._en_cours is not None

    def preparation(self, ident: str) -> dict[str, Any]:
        with self._verrou:
            en_cours = self._en_cours == ident
            return {
                "en_cours": en_cours,
                "pourcentage": int(self._part * 100) if en_cours else None,
                "erreur": self._erreurs.get(ident),
            }

    def preparer(
        self,
        vod: str,
        nom: str,
        chemin: Path,
        minutes: Any,
        gardes: Sequence[Bornes],
        jetes: Sequence[Bornes],
        decoupe: dict[str, Any],
    ) -> None:
        """Lance le choix des passages ; remplace le best of seulement s'il réussit."""
        if type(minutes) is not int or not MINUTES_MIN <= minutes <= MINUTES_MAX:
            raise BestOfErreur(
                f"Choisis une durée entre {MINUTES_MIN} et {MINUTES_MAX} minutes."
            )
        ident = identifiant(vod)
        with self._verrou:
            if self._en_cours is not None:
                raise BestOfOccupe("Un best of est déjà en préparation.")
            self._en_cours, self._part = ident, 0.0
            self._erreurs.pop(ident, None)

        def suivre(part: float) -> None:
            self._part = min(1.0, max(0.0, part))

        def travailler() -> None:
            erreur = None
            try:
                duree, candidats = analyser(
                    chemin, decoupe, [*gardes, *jetes], suivre
                )
                if any(fin > duree + 1 for _, fin in gardes):
                    raise MediaError(
                        "ce fichier est plus court que la VOD de tes clips gardés"
                    )
                dedans = [(debut, min(fin, duree)) for debut, fin in gardes]
                passages = choisir(dedans, jetes, candidats, minutes * 60)
                if not passages:
                    raise MediaError("aucun moment fort trouvé dans cette VOD")
                fiche = {
                    "vod": vod,
                    "nom": nom,
                    "chemin": str(chemin),
                    "duree_vod": round(duree, 3),
                    "minutes": minutes,
                    "suivant": len(passages),
                    "passages": [
                        {"id": f"p{rang}", **passage}
                        for rang, passage in enumerate(passages)
                    ],
                    "retires": [],
                    "candidats": candidats,
                }
                with self._verrou:
                    # Intro, outro, textes et vidéo créée ne dépendent pas du choix.
                    ancienne = self.lire(ident) or {}
                    for cle in ("montage", "video"):
                        if cle in ancienne:
                            fiche[cle] = ancienne[cle]
                    self._ecrire(ident, fiche)
            except Exception as exc:
                erreur = f"Préparation impossible : {exc}"
            with self._verrou:
                self._en_cours = None
                if erreur:
                    self._erreurs[ident] = erreur

        threading.Thread(target=travailler, daemon=True).start()

    def _modifiable(self, ident: str) -> dict[str, Any]:
        """Best of à modifier. Le verrou doit être pris."""
        if self._en_cours == ident:
            raise BestOfOccupe("Ce best of est en préparation.")
        fiche = self.lire(ident)
        if fiche is None:
            raise BestOfErreur("Ce best of n'est pas encore préparé.")
        return fiche

    def modifier(self, ident: str, demande: Any) -> None:
        """Garde l'ordre et les bornes envoyés ; un passage absent est retiré."""
        if not isinstance(demande, list) or not demande:
            raise BestOfErreur("Il doit rester au moins un passage.")
        with self._verrou:
            fiche = self._modifiable(ident)
            connus = {p["id"]: p for p in fiche["passages"] + fiche["retires"]}
            passages: list[dict[str, Any]] = []
            for element in demande:
                connu = connus.pop(element.get("id"), None) if (
                    isinstance(element, dict) and isinstance(element.get("id"), str)
                ) else None
                if connu is None:
                    raise BestOfErreur("Passage inconnu. Recharge la page.")
                debut = _parse_nombre(element.get("debut"))
                fin = _parse_nombre(element.get("fin"))
                if (
                    debut is None
                    or fin is None
                    or debut < 0
                    or fin > fiche["duree_vod"] + _TOLERANCE
                    or fin - debut < DUREE_MIN - _TOLERANCE
                ):
                    raise BestOfErreur(
                        f"Un passage doit durer au moins {DUREE_MIN:g} secondes "
                        "et rester dans la VOD."
                    )
                bornes = (round(debut, 3), round(fin, 3))
                if any(_touche(bornes, (p["debut"], p["fin"])) for p in passages):
                    raise BestOfErreur("Deux passages montrent le même moment.")
                passage = {**connu, "debut": bornes[0], "fin": bornes[1]}
                titre = _titre(element.get("titre", connu.get("titre", "")))
                passage.pop("titre", None)
                if titre:
                    passage["titre"] = titre
                passages.append(passage)
            fiche["passages"] = passages
            fiche["retires"] = list(connus.values())
            self._ecrire(ident, fiche)

    def lire_modeles(self) -> dict[str, Any]:
        """Intro et outro reprises par les prochains best of."""
        try:
            modeles = json.loads(self._modeles.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return modeles if isinstance(modeles, dict) else {}

    def garder_modele(self, nom: str, ecran: dict[str, Any]) -> None:
        with self._verrou:
            _ecrire_json(self._modeles, {**self.lire_modeles(), nom: ecran})

    def noter(self, ident: str, cle: str, valeur: Any) -> None:
        """Garde les réglages du montage (``montage``) ou la vidéo (``video``)."""
        with self._verrou:
            self._ecrire(ident, {**self._modifiable(ident), cle: valeur})

    def ajouter(self, ident: str) -> str:
        """Ajoute le meilleur moment pas encore vu, à sa place dans la VOD."""
        with self._verrou:
            fiche = self._modifiable(ident)
            passages = fiche["passages"]
            vus = [(p["debut"], p["fin"]) for p in passages + fiche["retires"]]
            for candidat in fiche["candidats"]:
                if not any(
                    _touche((candidat["debut"], candidat["fin"]), vu) for vu in vus
                ):
                    break
            else:
                raise BestOfErreur("Il n'y a plus d'autre moment fort dans cette VOD.")
            nouveau = {"id": f"p{fiche['suivant']}", **candidat, "garde": False}
            fiche["suivant"] += 1
            rang = next(
                (i for i, p in enumerate(passages) if p["debut"] > nouveau["debut"]),
                len(passages),
            )
            passages.insert(rang, nouveau)
            self._ecrire(ident, fiche)
            return nouveau["id"]
