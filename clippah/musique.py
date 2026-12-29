"""Repère les passages d'un clip où il y a probablement de la musique.

YAMNet écoute le son sur ce PC, sans rien envoyer. Il dit « il y a de la musique »,
pas laquelle ni si son propriétaire la réclamera : seul YouTube le sait.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import json
import os
from pathlib import Path
import threading
import traceback
from typing import Any

import numpy as np

from bibliotheque import ClipEntry
from souffle import SAMPLE_RATE, decode_analysis_audio

MODELE = Path(__file__).resolve().parent / "modeles" / "yamnet.onnx"
CLASSE_MUSIQUE = 132
# YAMNet écoute 0,975 s à la fois ; une écoute sur deux chevauche la précédente.
FENETRE = 15600
PAS = FENETRE // 2
SEUIL = 0.3
# Un seul coup isolé est souvent un bruit : il faut deux écoutes de suite.
DUREE_MIN = 1.4
ECART_FUSION = 0.5
# À augmenter quand la détection change : les anciens résultats sont refaits.
VERSION = 1


def passages(scores: Sequence[float]) -> list[list[float]]:
    """Passages [début, fin] en secondes, d'après la note de chaque écoute."""
    trouves: list[list[float]] = []
    for index, score in enumerate(scores):
        if score <= SEUIL:
            continue
        debut = index * PAS / SAMPLE_RATE
        fin = debut + FENETRE / SAMPLE_RATE
        if trouves and debut - trouves[-1][1] <= ECART_FUSION:
            trouves[-1][1] = fin
        else:
            trouves.append([debut, fin])
    return [
        [round(debut, 1), round(fin, 1)]
        for debut, fin in trouves
        if fin - debut >= DUREE_MIN
    ]


class Detecteur:
    def __init__(self) -> None:
        # Import tardif : onnxruntime ne sert qu'ici et il est long à charger.
        import onnxruntime

        options = onnxruntime.SessionOptions()
        # Deux cœurs suffisent : l'interface reste fluide.
        options.intra_op_num_threads = 2
        self._session = onnxruntime.InferenceSession(
            str(MODELE), options, providers=["CPUExecutionProvider"]
        )
        self._entree = self._session.get_inputs()[0].name

    def scores(self, audio: np.ndarray) -> list[float]:
        return [
            float(
                self._session.run(
                    None,
                    {self._entree: np.ascontiguousarray(
                        audio[debut : debut + FENETRE], dtype=np.float32
                    )},
                )[0][0, CLASSE_MUSIQUE]
            )
            for debut in range(0, len(audio) - FENETRE + 1, PAS)
        ]

    def analyser(self, video: Path) -> list[list[float]]:
        return passages(self.scores(decode_analysis_audio(video)))


class Analyses:
    """Analyse les clips en arrière-plan et garde les résultats dans un fichier."""

    def __init__(self, fichier: Path, fabrique: Any = Detecteur) -> None:
        self.fichier = fichier
        self._fabrique = fabrique
        self._verrou = threading.Lock()
        # Pris pendant la lecture d'une vidéo : Windows refuserait de la supprimer.
        self.lecture = threading.Lock()
        self._attente: list[ClipEntry] = []
        self._actif = False
        self._erreur: str | None = None
        self._resultats = self._charger()

    def _charger(self) -> dict[str, dict[str, Any]]:
        try:
            donnees = json.loads(self.fichier.read_text(encoding="utf-8"))
            if donnees["version"] != VERSION:
                return {}
            return {
                cle: {
                    "date": int(resultat["date"]),
                    "passages": [
                        [float(debut), float(fin)] for debut, fin in resultat["passages"]
                    ]
                    if resultat["passages"] is not None
                    else None,
                }
                for cle, resultat in donnees["clips"].items()
            }
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {}

    def _enregistrer(self) -> None:
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self.fichier.with_suffix(".json.tmp")
        provisoire.write_text(
            json.dumps({"version": VERSION, "clips": self._resultats}), encoding="utf-8"
        )
        os.replace(provisoire, self.fichier)

    @staticmethod
    def _date(clip: ClipEntry) -> int | None:
        try:
            return clip.video.stat().st_mtime_ns
        except OSError:
            return None

    def etat(self, clips: Iterable[ClipEntry]) -> dict[str, Any]:
        """Résultats connus ; les clips jamais écoutés le sont en arrière-plan.

        ``passages`` vaut ``None`` pour un clip dont le son est illisible.
        """
        connus: dict[str, Any] = {}
        manquants: list[ClipEntry] = []
        with self._verrou:
            for clip in clips:
                date = self._date(clip)
                resultat = self._resultats.get(clip.cle)
                if date is None:
                    continue
                if resultat is not None and resultat["date"] == date:
                    connus[clip.cle] = resultat["passages"]
                else:
                    manquants.append(clip)
            if manquants and not self._actif and self._erreur is None:
                self._attente = manquants
                self._actif = True
                threading.Thread(target=self._travailler, daemon=True).start()
            return {"clips": connus, "en_cours": self._actif, "erreur": self._erreur}

    def _travailler(self) -> None:
        try:
            detecteur = self._fabrique()
            while True:
                with self._verrou:
                    if not self._attente:
                        break
                    clip = self._attente.pop(0)
                date = self._date(clip)
                if date is None:
                    continue
                trouves = None
                try:
                    with self.lecture:
                        trouves = detecteur.analyser(clip.video)
                except Exception:
                    traceback.print_exc()
                with self._verrou:
                    self._resultats[clip.cle] = {"date": date, "passages": trouves}
                    try:
                        # Fermer Clippah en route ne fait pas tout réécouter.
                        self._enregistrer()
                    except OSError:
                        pass  # Nouvel essai au clip suivant, puis à la fin.
            with self._verrou:
                self._enregistrer()
        except Exception:
            traceback.print_exc()
            with self._verrou:
                self._erreur = "La détection de musique ne marche pas sur ce PC."
        finally:
            with self._verrou:
                self._actif = False
