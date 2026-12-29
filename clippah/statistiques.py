"""Stats des shorts : ce qui marche selon la réaction, le titre et la description.

Les chiffres viennent de la chaîne, en lecture seule. Ils sont gardés dans
``parametres/stats.json``, que Git ignore, avec la réaction choisie pour chaque short.

Avec peu de shorts, le hasard fait plus que le titre. Une différence n'est donc
retenue que si chaque groupe a assez de shorts et si l'écart est net ; seules ces
différences servent ensuite aux titres proposés par l'IA.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from statistics import median
import threading
import time
import traceback
from typing import Any

import analytics
import youtube

# Au-delà, ce n'est plus un Short pour YouTube.
DUREE_SHORT = 180
# Un short fait l'essentiel de ses vues au début : avant, il serait désavantagé.
AGE_MIN = timedelta(days=3)
ESSAIS_LECTURE = 5
FRAICHEUR = timedelta(minutes=30)
# Relevés des vues : un par lecture pendant 3 jours, puis un par jour.
RELEVES_FINS = timedelta(days=3)
RELEVES_MAX = 800
# Pour retenir une différence entre deux groupes.
GROUPE_MIN = 5
ECART_MIN = 1.3
# Part des duels gagnés par le meilleur groupe : 0,5 serait le pur hasard.
DUELS_MIN = 0.75
SEMAINES = 8
# YouTube Analytics complète ses chiffres avec quelques jours de retard.
RETARD = timedelta(days=4)
TITRE_COURT = 40

REACTIONS = {
    "peur": "Peur ou sursaut",
    "rire": "Rire ou blague",
    "rage": "Rage ou cri",
    "surprise": "Surprise",
    "echec": "Mort ou échec",
    "reussite": "Réussite",
    "discussion": "Discussion",
    "autre": "Autre",
}

_HASHTAG = re.compile(r"#\w+")
_JE = re.compile(r"\b(?:je|j|me|m|moi|mon|ma|mes|jcroyais|jvais|jsuis|jai)\b", re.IGNORECASE)


class StatsRefus(ValueError):
    """Action impossible ; le message est destiné à l'utilisateur."""


def _sans_hashtags(texte: str) -> str:
    return " ".join(_HASHTAG.sub("", texte).split())


def _majuscules(titre: str) -> bool:
    lettres = [c for c in _sans_hashtags(titre) if c.isalpha()]
    return bool(lettres) and sum(c.isupper() for c in lettres) > len(lettres) / 2


def _description(texte: str) -> str:
    phrase = _sans_hashtags(texte)
    if not phrase:
        return "Vide ou hashtags seuls"
    return "Avec une question" if "?" in phrase else "Texte sans question"


def _oui_non(oui: str, non: str, test: Callable[[str], bool]) -> Callable[[dict], str]:
    return lambda short: oui if test(short["titre"]) else non


# Pour chaque critère : la question posée et le groupe d'un short (``None`` : inconnu).
CRITERES: dict[str, tuple[str, Callable[[dict[str, Any]], str | None]]] = {
    "reaction": ("Réaction", lambda s: REACTIONS.get(s.get("reaction"))),
    "jeu": ("Jeu", lambda s: (s.get("jeu") or "").strip().capitalize() or None),
    "titre_longueur": (
        "Longueur du titre",
        _oui_non(
            f"Court ({TITRE_COURT} caractères au plus)",
            "Long",
            lambda t: len(_sans_hashtags(t)) <= TITRE_COURT,
        ),
    ),
    "titre_question": (
        "Question dans le titre", _oui_non("Avec", "Sans", lambda t: "?" in t)
    ),
    "titre_je": (
        "Titre à la première personne",
        _oui_non("Avec « je »", "Sans « je »", lambda t: bool(_JE.search(t))),
    ),
    "titre_majuscules": (
        "Titre en majuscules", _oui_non("Majuscules", "Minuscules", _majuscules)
    ),
    "titre_hashtags": (
        "Hashtags dans le titre",
        _oui_non("Avec", "Sans", lambda t: bool(_HASHTAG.search(t))),
    ),
    "description": ("Description", lambda s: _description(s["description"])),
}

# Ce que l'IA des titres peut suivre, quand la différence est nette.
CONSIGNES = {
    ("titre_longueur", f"Court ({TITRE_COURT} caractères au plus)"):
        f"Chaque titre fait {TITRE_COURT} caractères au plus.",
    ("titre_longueur", "Long"):
        f"Chaque titre fait entre {TITRE_COURT} et 70 caractères.",
    ("titre_question", "Avec"): "Au moins trois titres sont des questions.",
    ("titre_question", "Sans"): "Aucun titre n'est une question.",
    ("titre_je", "Avec « je »"): "Écris les titres à la première personne, avec « je ».",
    ("titre_je", "Sans « je »"): "Écris les titres sans « je ».",
    ("description", "Avec une question"): "La description finit par une question.",
    ("description", "Texte sans question"): "La description ne pose pas de question.",
}


def lire_date(texte: Any) -> datetime | None:
    try:
        instant = datetime.fromisoformat(texte)
    except (TypeError, ValueError):
        return None
    return instant.astimezone(timezone.utc) if instant.tzinfo else None


def engagement(short: dict[str, Any]) -> float | None:
    """Likes, commentaires et partages connus, pour 100 vues."""
    if not short["vues"]:
        return None
    gestes = sum(short.get(nom) or 0 for nom in ("likes", "commentaires", "partages"))
    return 100 * gestes / short["vues"]


def _mediane(valeurs: list[float | None]) -> float | None:
    connues = [v for v in valeurs if v is not None]
    return median(connues) if connues else None


def _difference(groupes: dict[str, list[dict[str, Any]]], mesure: Callable) -> str | None:
    """Groupe nettement au-dessus de tous les autres shorts, ou ``None``."""
    valeurs = {
        nom: connues
        for nom, shorts in groupes.items()
        if len(connues := [v for s in shorts if (v := mesure(s)) is not None]) >= GROUPE_MIN
    }
    if len(valeurs) < 2:
        return None
    meilleur = max(valeurs, key=lambda nom: median(valeurs[nom]))
    haut = valeurs[meilleur]
    bas = [v for nom, liste in valeurs.items() if nom != meilleur for v in liste]
    if median(haut) < ECART_MIN * median(bas) or not median(haut):
        return None
    gagnes = sum((a > b) + (a == b) / 2 for a in haut for b in bas)
    return meilleur if gagnes / (len(haut) * len(bas)) >= DUELS_MIN else None


def comparer(shorts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Un tableau par critère, du groupe le plus vu au moins vu."""
    tableaux = []
    for nom, (titre, groupe_de) in CRITERES.items():
        groupes: dict[str, list[dict[str, Any]]] = {}
        for short in shorts:
            groupe = groupe_de(short)
            if groupe is not None:
                groupes.setdefault(groupe, []).append(short)
        lignes = [
            {
                "nom": groupe,
                "nombre": len(membres),
                "vues": _mediane([s["vues"] for s in membres]),
                "engagement": _mediane([engagement(s) for s in membres]),
                "retention": _mediane([s.get("retention") for s in membres]),
            }
            for groupe, membres in groupes.items()
        ]
        tableaux.append(
            {
                "critere": nom,
                "titre": titre,
                "groupes": sorted(lignes, key=lambda g: -(g["vues"] or 0)),
                "plus_vu": _difference(groupes, lambda s: s["vues"]),
                "plus_engageant": _difference(groupes, engagement),
            }
        )
    return tableaux


def lecons(tableaux: list[dict[str, Any]]) -> list[str]:
    """Différences nettes, en phrases."""
    phrases = []
    for tableau in tableaux:
        for cle, effet in (("plus_vu", "plus de vues"), ("plus_engageant", "plus de réactions")):
            if tableau[cle] is not None:
                phrases.append(f"{tableau['titre']} : « {tableau[cle]} » fait {effet}.")
    return phrases


def consignes(tableaux: list[dict[str, Any]]) -> list[str]:
    """Règles ajoutées à l'IA des titres ; les vues passent avant les réactions."""
    trouvees = (
        CONSIGNES.get((t["critere"], t["plus_vu"] or t["plus_engageant"])) for t in tableaux
    )
    return [consigne for consigne in trouvees if consigne]


def alleger(releves: list[dict[str, Any]], maintenant: datetime) -> list[dict[str, Any]]:
    """Garde un seul relevé par jour, le dernier, quand ils sont anciens."""
    gardes: dict[str, dict[str, Any]] = {}
    for releve in releves:
        quand = lire_date(releve["t"])
        recent = quand is not None and maintenant - quand < RELEVES_FINS
        gardes[releve["t"] if recent else releve["t"][:10]] = releve
    return list(gardes.values())[-RELEVES_MAX:]


def lundi(jour: date) -> date:
    return jour - timedelta(days=jour.weekday())


class Statistiques:
    """Dernière lecture de la chaîne, réactions choisies et semaines passées."""

    def __init__(
        self,
        chemin: Path,
        connexion: Any,
        infos_clips: Callable[[], dict[str, dict[str, Any]]],
        *,
        deviner: Callable[[dict[str, Any]], str | None] | None = None,
        horloge: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        """``infos_clips`` donne, par vidéo, le clip, le jeu et le contexte connus.
        ``deviner`` propose la réaction d'un short, ou ``None`` si c'est impossible."""
        self._chemin = chemin
        self._connexion = connexion
        self._infos_clips = infos_clips
        self._deviner = deviner
        self._maintenant = horloge
        self._verrou = threading.RLock()
        self._lecture = threading.Lock()
        self._classement = False
        self._rapports = analytics.Rapports(connexion)
        self._charger()

    # Fichier

    def _charger(self) -> None:
        self._donnees: dict[str, Any] = {
            "chaine": None, "lu": None, "detail": None, "vue": None,
            "videos": {}, "reactions": {}, "semaines": {}, "compte": {}, "releves": [],
        }  # fmt: skip
        try:
            lues = json.loads(self._lire_fichier())
            for nom, defaut in self._donnees.items():
                # Un fichier d'une version plus ancienne n'a pas tous les champs.
                valeur = lues.get(nom, defaut)
                if defaut is not None and type(valeur) is not type(defaut):
                    raise ValueError(nom)
                self._donnees[nom] = valeur
        except FileNotFoundError:
            return
        except (OSError, ValueError, AttributeError):
            # Les chiffres se relisent, mais pas les réactions choisies à la main.
            try:
                os.replace(self._chemin, self._chemin.with_name(self._chemin.name + ".abime"))
            except OSError:
                pass

    def _lire_fichier(self) -> str:
        """Contenu du fichier ; un antivirus peut le bloquer un court instant."""
        for _ in range(ESSAIS_LECTURE):
            try:
                return self._chemin.read_text(encoding="utf-8")
            except FileNotFoundError:
                raise
            except OSError:
                time.sleep(0.1)
        return self._chemin.read_text(encoding="utf-8")

    def _enregistrer(self) -> None:
        self._chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self._chemin.with_name(self._chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps(self._donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(provisoire, self._chemin)

    # Lecture de la chaîne

    def actualiser(self, forcer: bool = False) -> None:
        """Relit la chaîne si la dernière lecture est ancienne."""
        with self._lecture:
            etat = self._connexion.etat()
            if not etat["connecte"]:
                raise StatsRefus("Connecte d'abord ta chaîne YouTube dans Paramètres.")
            lu = lire_date(self._donnees["lu"])
            maintenant = self._maintenant()
            if (
                not forcer
                and etat["chaine"] == self._donnees["chaine"]
                and lu is not None
                and timedelta(0) <= maintenant - lu < FRAICHEUR
            ):
                return
            infos = self._infos_clips()
            shorts = {
                ident: {**video, "short": 0 < (video["duree"] or 0) <= DUREE_SHORT}
                for ident, video in self._connexion.mesures().items()
                if video["publique"] and lire_date(video["publiee"]) is not None
            }
            compte = self._connexion.compte()
            self._rapports.oublier()
            semaines, detail = self._lire_detail(shorts, maintenant)
            with self._verrou:
                anciens = self._donnees["videos"]
                for ident, short in shorts.items():
                    # Un clip supprimé depuis garde le jeu et le lien déjà connus.
                    ancien = anciens.get(ident, {})
                    for nom in ("cle", "jeu", "contexte", "paroles"):
                        valeur = infos.get(ident, {}).get(nom)
                        short[nom] = ancien.get(nom, "") if valeur is None else valeur
                chaine = self._connexion.etat()["chaine"]
                releves = self._donnees["releves"] if chaine == self._donnees["chaine"] else []
                releves.append(
                    {
                        "t": maintenant.isoformat(timespec="seconds"),
                        "vues": {i: s["vues"] or 0 for i, s in shorts.items()},
                    }
                )
                self._donnees.update(
                    compte=compte,
                    releves=alleger(releves, maintenant),
                    chaine=chaine,
                    lu=maintenant.isoformat(timespec="seconds"),
                    detail=detail,
                    videos=shorts,
                    semaines=semaines,
                )
                self._enregistrer()
        self._classer()

    def _lire_detail(
        self, shorts: dict[str, dict[str, Any]], maintenant: datetime
    ) -> tuple[dict[str, Any], str]:
        """Complète les shorts avec YouTube Analytics ; renvoie aussi son état."""
        gardees = {
            nom: semaine
            for nom, semaine in self._donnees["semaines"].items()
            if semaine.get("complete")
            and self._donnees["chaine"] == self._connexion.etat()["chaine"]
        }
        if not shorts:
            return gardees, "ok"
        idents = list(shorts)
        premier = min(lire_date(s["publiee"]) for s in shorts.values()).date()
        aujourd_hui = maintenant.date()
        try:
            total = self._connexion.rapport(
                (premier - timedelta(days=1)).isoformat(), aujourd_hui.isoformat(), idents
            )
            semaines = {}
            debut = lundi(aujourd_hui) - timedelta(weeks=1)
            for _ in range(SEMAINES):
                fin = debut + timedelta(days=6)
                if fin < premier:
                    break
                nom = debut.isoformat()
                semaines[nom] = gardees.get(nom) or {
                    "complete": aujourd_hui - fin >= RETARD,
                    "videos": self._connexion.rapport(nom, fin.isoformat(), idents),
                }
                debut -= timedelta(weeks=1)
        except youtube.StatsInactives:
            return gardees, "inactive"
        except youtube.StatsNonAutorisees:
            return gardees, "autorisation"
        except youtube.ConnexionExpiree:
            raise
        except youtube.YouTubeErreur:
            return gardees, "panne"
        for ident, short in shorts.items():
            mesures = total.get(ident, {})
            short["partages"] = mesures.get("shares")
            short["abonnes"] = mesures.get("subscribersGained")
            short["retention"] = mesures.get("averageViewPercentage")
        return semaines, "ok"

    # Réactions

    def choisir_reaction(self, ident: Any, reaction: Any) -> None:
        with self._verrou:
            if not isinstance(ident, str) or ident not in self._donnees["videos"]:
                raise StatsRefus("Ce short n'est plus dans la liste.")
            if not isinstance(reaction, str) or reaction not in REACTIONS:
                raise StatsRefus("Réaction inconnue.")
            self._donnees["reactions"][ident] = {"type": reaction, "auto": False}
            self._enregistrer()

    def _classer(self) -> None:
        """Demande à l'IA locale la réaction des nouveaux shorts, en arrière-plan."""
        with self._verrou:
            if self._deviner is None or self._classement:
                return
            manquants = [
                (ident, dict(short))
                for ident, short in self._donnees["videos"].items()
                if short.get("short", True) and ident not in self._donnees["reactions"]
            ]
            if not manquants:
                return
            self._classement = True
        threading.Thread(target=self._deviner_tout, args=(manquants,), daemon=True).start()

    def _deviner_tout(self, manquants: list[tuple[str, dict[str, Any]]]) -> None:
        try:
            for ident, short in manquants:
                reaction = self._deviner(short)
                if not isinstance(reaction, str) or reaction not in REACTIONS:
                    break  # L'IA n'est pas prête : nouvel essai à la prochaine lecture.
                with self._verrou:
                    # Un choix fait à la main pendant ce temps passe avant.
                    self._donnees["reactions"].setdefault(
                        ident, {"type": reaction, "auto": True}
                    )
                    self._enregistrer()
        except Exception:
            traceback.print_exc()
        finally:
            with self._verrou:
                self._classement = False

    # Résultats

    def _shorts(self) -> list[dict[str, Any]]:
        return [v for v in self._videos() if v["short"]]

    def _videos(self) -> list[dict[str, Any]]:
        """Vidéos publiques, de la plus vue à la moins vue."""
        shorts = []
        for ident, video in self._donnees["videos"].items():
            choix = self._donnees["reactions"].get(ident, {})
            shorts.append(
                {
                    **video,
                    "id": ident,
                    "short": video.get("short", True),
                    "vues": video["vues"] or 0,
                    "reaction": choix.get("type"),
                    "reaction_auto": choix.get("auto", False),
                }
            )
        return sorted(shorts, key=lambda s: -s["vues"])

    def _comparables(self, shorts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        limite = self._maintenant() - AGE_MIN
        return [s for s in shorts if lire_date(s["publiee"]) <= limite]

    def consignes(self) -> list[str]:
        """Règles tirées des stats pour les prochains titres proposés."""
        with self._verrou:
            return consignes(comparer(self._comparables(self._shorts())))

    def _semaine(self, debut: date, shorts: list[dict[str, Any]]) -> dict[str, Any]:
        """Résumé d'une semaine, du lundi au dimanche."""
        fin = debut + timedelta(days=7)
        sortis = [
            s for s in shorts if debut <= lire_date(s["publiee"]).astimezone().date() < fin
        ]
        semaine = self._donnees["semaines"].get(debut.isoformat())
        if semaine and not semaine["complete"] and not semaine["videos"]:
            semaine = None  # YouTube Analytics n'a encore rien compté.
        resume: dict[str, Any] = {
            "debut": debut.isoformat(),
            "sortis": len(sortis),
            "exact": semaine is not None,
            "provisoire": semaine is not None and not semaine["complete"],
        }
        if semaine is None:
            # Sans YouTube Analytics : les vues d'aujourd'hui des shorts sortis alors.
            resume["vues"] = sum(s["vues"] for s in sortis)
            resume["abonnes"] = None
            chiffres = {s["id"]: s["vues"] for s in sortis}
        else:
            connues = {s["id"] for s in shorts}
            mesures = {i: m for i, m in semaine["videos"].items() if i in connues}
            resume["vues"] = int(sum(m["views"] for m in mesures.values()))
            resume["abonnes"] = int(sum(m["subscribersGained"] for m in mesures.values()))
            chiffres = {ident: int(m["views"]) for ident, m in mesures.items()}
        titres = {s["id"]: s["titre"] for s in shorts}
        connus = [ident for ident in chiffres if ident in titres and chiffres[ident]]
        meilleur = max(connus, key=chiffres.__getitem__, default=None)
        resume["meilleur"] = meilleur and {
            "titre": titres[meilleur], "vues": chiffres[meilleur]
        }
        return resume

    def _semaines(self, shorts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not shorts:
            return []
        premier = min(lire_date(s["publiee"]) for s in shorts).astimezone().date()
        debut = lundi(self._maintenant().astimezone().date()) - timedelta(weeks=1)
        resumes = []
        while len(resumes) < SEMAINES and debut + timedelta(days=6) >= premier:
            resumes.append(self._semaine(debut, shorts))
            debut -= timedelta(weeks=1)
        for resume, avant in zip(resumes, resumes[1:]):
            if resume["exact"] and avant["exact"] and avant["vues"]:
                resume["evolution"] = round(100 * (resume["vues"] / avant["vues"] - 1))
        return resumes

    def nouveau_resume(self) -> bool:
        """Vrai si la page n'a pas été ouverte depuis la fin de la dernière semaine."""
        with self._verrou:
            semaines = self._semaines(self._shorts())
            return bool(semaines) and self._donnees["vue"] != semaines[0]["debut"]

    def noter_vue(self) -> None:
        with self._verrou:
            semaines = self._semaines(self._shorts())
            if semaines and self._donnees["vue"] != semaines[0]["debut"]:
                self._donnees["vue"] = semaines[0]["debut"]
                self._enregistrer()

    def _direct(self, ident: str | None = None) -> dict[str, Any]:
        """Vues relevées par Clippah, à jour, et celles gagnées depuis un jour environ."""

        def vues(releve: dict[str, Any]) -> int:
            return releve["vues"].get(ident, 0) if ident else sum(releve["vues"].values())

        releves = [
            r for r in self._donnees["releves"] if ident is None or ident in r["vues"]
        ]
        if not releves:
            return {"points": [], "gagnees": None, "depuis": None}
        limite = self._maintenant() - timedelta(hours=24)
        anciens = [r for r in releves[:-1] if lire_date(r["t"]) <= limite]
        repere = anciens[-1] if anciens else releves[0]
        return {
            "points": [{"t": r["t"], "vues": vues(r)} for r in releves],
            "gagnees": vues(releves[-1]) - vues(repere) if repere is not releves[-1] else None,
            "depuis": repere["t"],
        }

    def detail(self, periode: Any, ident: Any = None) -> dict[str, Any]:
        """Rapports de YouTube Analytics pour la chaîne, ou pour une vidéo."""
        if not isinstance(periode, str) or periode not in analytics.PERIODES:
            raise StatsRefus("Période inconnue.")
        if not self._connexion.etat()["connecte"]:
            raise StatsRefus("Connecte d'abord ta chaîne YouTube dans Paramètres.")
        with self._verrou:
            videos = self._videos()
            video = next((v for v in videos if v["id"] == ident), None)
            if ident is not None and video is None:
                raise StatsRefus("Cette vidéo n'est pas dans la liste.")
            direct = self._direct(ident)
        concernees = videos if video is None else [video]
        if not concernees:
            raise StatsRefus("Aucune vidéo publique pour l'instant.")
        premier = min(lire_date(v["publiee"]) for v in concernees).date()
        try:
            rapports = self._rapports.lire(
                # YouTube compte les jours à l'heure de Californie, en retard sur nous.
                periode, premier - timedelta(days=1), self._maintenant().date(), ident
            )  # fmt: skip
        except youtube.StatsInactives:
            raise StatsRefus("YouTube Analytics n'est pas encore active chez Google.") from None
        return {**rapports, "direct": direct, "video": ident}

    def resume(self) -> dict[str, Any]:
        """Quelques chiffres pour la page d'accueil."""
        connexion = self._connexion.etat()
        with self._verrou:
            memes = connexion["chaine"] in (None, self._donnees["chaine"])
            videos = self._videos() if memes else []
            lu = lire_date(self._donnees["lu"])
            semaines = self._semaines([v for v in videos if v["short"]])
            return {
                "chaine": connexion["chaine"],
                "lu": self._donnees["lu"] if memes else None,
                "a_relire": connexion["connecte"]
                and (not memes or lu is None or self._maintenant() - lu >= FRAICHEUR),
                "abonnes": self._donnees["compte"].get("abonnes") if memes else None,
                "vues": sum(v["vues"] for v in videos),
                "likes": sum(v["likes"] or 0 for v in videos),
                "commentaires": sum(v["commentaires"] or 0 for v in videos),
                "direct": self._direct() if memes else None,
                "videos": [
                    {nom: v[nom] for nom in ("id", "titre", "vues", "likes", "publiee")}
                    for v in videos[:3]
                ],
                "nouveau": bool(semaines) and self._donnees["vue"] != semaines[0]["debut"],
            }

    def etat(self) -> dict[str, Any]:
        """Ce que la page affiche."""
        connexion = self._connexion.etat()
        with self._verrou:
            memes = connexion["chaine"] in (None, self._donnees["chaine"])
            videos = self._videos() if memes else []
            shorts = [v for v in videos if v["short"]]
            comparables = self._comparables(shorts)
            tableaux = comparer(comparables)
            lu = lire_date(self._donnees["lu"])
            return {
                "connecte": connexion["connecte"],
                "chaine": self._donnees["chaine"],
                "lu": self._donnees["lu"],
                "a_relire": connexion["connecte"]
                and (not memes or lu is None or self._maintenant() - lu >= FRAICHEUR),
                "detail": self._donnees["detail"],
                "activation": self._connexion.activation_stats()
                if self._donnees["detail"] == "inactive"
                else None,
                "classement": self._classement,
                "reactions": REACTIONS,
                "groupe_min": GROUPE_MIN,
                "comparables": len(comparables),
                "nombre_shorts": len(shorts),
                "compte": self._donnees["compte"] if memes else {},
                "direct": self._direct() if memes else None,
                "videos": [
                    {
                        **{
                            nom: short.get(nom)
                            for nom in (
                                "id", "titre", "publiee", "vues", "likes", "commentaires",
                                "partages", "abonnes", "retention", "reaction",
                                "reaction_auto", "cle", "short", "duree", "jeu",
                            )
                        },
                        "engagement": engagement(short),
                        "recent": short["short"] and short not in comparables,
                    }
                    for short in videos
                ],
                "tableaux": tableaux,
                "lecons": lecons(tableaux),
                "consignes": consignes(tableaux),
                "semaines": self._semaines(shorts),
            }  # fmt: skip
