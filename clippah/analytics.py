"""Rapports détaillés de YouTube Analytics, pour la chaîne ou pour une vidéo.

YouTube complète ces chiffres avec deux ou trois jours de retard. Une période finit
donc au dernier jour compté, et se compare à la période de même durée juste avant.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import threading
import time
from typing import Any

import youtube

PERIODES: dict[str, int | None] = {"7": 7, "28": 28, "90": 90, "365": 365, "tout": None}
MESURES = (
    "views", "engagedViews", "estimatedMinutesWatched", "averageViewDuration",
    "averageViewPercentage", "likes", "dislikes", "comments", "shares",
    "subscribersGained", "subscribersLost",
)  # fmt: skip
CACHE = 1800.0
# Jours relus en plus, pour trouver le dernier jour compté.
RETARD_MAX = 10


class Rapports:
    def __init__(self, connexion: Any) -> None:
        self._connexion = connexion
        self._verrou = threading.Lock()
        self._cache: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}

    def oublier(self) -> None:
        with self._verrou:
            self._cache.clear()

    def lire(
        self, periode: str, premier: date, aujourd_hui: date, video: str | None = None
    ) -> dict[str, Any]:
        """Tous les rapports d'une période ; ``premier`` est le premier jour utile."""
        cle = (
            periode, premier.isoformat(), aujourd_hui.isoformat(), video or "",
            str(self._connexion.etat()["chaine"]),
        )  # fmt: skip
        with self._verrou:
            garde = self._cache.get(cle)
        if garde is not None and time.monotonic() - garde[0] < CACHE:
            return garde[1]
        resultat = self._lire(PERIODES[periode], premier, aujourd_hui, video)
        # Un rapport manqué doit pouvoir être relu tout de suite.
        if not resultat["manquants"]:
            with self._verrou:
                self._cache[cle] = (time.monotonic(), resultat)
        return resultat

    def _lire(
        self, duree: int | None, premier: date, aujourd_hui: date, video: str | None
    ) -> dict[str, Any]:
        filtre = f"video=={video}" if video else ""
        depuis = premier
        if duree is not None:
            depuis = max(premier, aujourd_hui - timedelta(days=2 * duree + RETARD_MAX))
        jours = self._connexion.tableau(
            depuis, aujourd_hui, MESURES, "day", filtres=filtre, tri="day"
        )
        resultat: dict[str, Any] = {
            "jusqu_au": None, "du": None, "jours": [], "total": None, "avant": None,
            "manquants": [],
        }  # fmt: skip
        if not jours:
            return resultat
        fin = date.fromisoformat(jours[-1]["day"])
        debut = premier if duree is None else max(premier, fin - timedelta(days=duree - 1))
        demandes: dict[str, dict[str, Any]] = {
            "total": {"mesures": MESURES},
            "sources": {
                "mesures": ("views", "estimatedMinutesWatched", "averageViewPercentage"),
                "dimensions": "insightTrafficSourceType",
                "tri": "-views",
            },
            "recherches": {
                "mesures": ("views",),
                "dimensions": "insightTrafficSourceDetail",
                "filtres": "insightTrafficSourceType==YT_SEARCH",
                "tri": "-views",
                "maximum": 10,
            },
            "pays": {
                "mesures": ("views", "estimatedMinutesWatched", "averageViewPercentage"),
                "dimensions": "country",
                "tri": "-views",
                "maximum": 10,
            },
            "appareils": {
                "mesures": ("views", "estimatedMinutesWatched"),
                "dimensions": "deviceType",
                "tri": "-views",
            },
            "ages": {"mesures": ("viewerPercentage",), "dimensions": "ageGroup,gender"},
            "partages": {
                "mesures": ("shares",), "dimensions": "sharingService", "tri": "-shares"
            },
        }  # fmt: skip
        if video:
            demandes["retention"] = {
                "mesures": ("audienceWatchRatio", "relativeRetentionPerformance"),
                "dimensions": "elapsedVideoTimeRatio",
            }
        else:
            demandes["videos"] = {
                "mesures": MESURES, "dimensions": "video", "tri": "-views", "maximum": 200
            }  # fmt: skip
        # Une période précédente en partie avant la chaîne donnerait une fausse hausse.
        avant = None if duree is None else debut - timedelta(days=duree)
        if avant is not None and avant >= premier:
            demandes["avant"] = {"mesures": MESURES}

        def demander(nom: str) -> tuple[str, list[dict[str, Any]] | None]:
            demande = dict(demandes[nom])
            filtres = [f for f in (demande.pop("filtres", ""), filtre) if f]
            bornes = (avant, debut - timedelta(days=1)) if nom == "avant" else (debut, fin)
            try:
                return nom, self._connexion.tableau(
                    *bornes, filtres=";".join(filtres), **demande
                )
            except youtube.ConnexionExpiree:
                raise
            except youtube.YouTubeErreur:
                return nom, None

        with ThreadPoolExecutor(4) as fils:
            recus = dict(fils.map(demander, demandes))
        for nom in ("total", "avant"):
            recus[nom] = (recus.get(nom) or [None])[0]
        return {
            **resultat,
            **recus,
            "du": debut.isoformat(),
            "jusqu_au": fin.isoformat(),
            "jours": [j for j in jours if j["day"] >= debut.isoformat()],
            "manquants": [nom for nom in demandes if recus[nom] is None],
        }
