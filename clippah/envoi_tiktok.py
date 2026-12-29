"""Préparation d'une vidéo verticale pour TikTok.

La légende et la date de publication sont gardées à côté du clip, dans
``clip_XX.tiktok.json``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any

# TikTok compte comme le navigateur : un émoji compte double.
LEGENDE_MAX = 2200


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def chemin(clip: Path) -> Path:
    return clip.with_suffix(".tiktok.json")


def lire(clip: Path) -> dict[str, Any]:
    """Légende et suivi d'un clip ; vide si rien n'est enregistré."""
    try:
        donnees = json.loads(chemin(clip).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        donnees = None
    donnees = donnees if isinstance(donnees, dict) else {}
    publiee = donnees.get("publiee")
    return {
        "legende": str(donnees.get("legende", "")),
        # Date où l'utilisateur a dit avoir publié la vidéo.
        "publiee": publiee if isinstance(publiee, str) else None,
    }


def _ecrire(clip: Path, fiche: dict[str, Any]) -> None:
    fichier = chemin(clip)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(
        json.dumps(fiche, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(provisoire, fichier)


def verifier_legende(legende: Any) -> str:
    if not isinstance(legende, str):
        raise ValueError("légende attendue")
    legende = legende.replace("\r\n", "\n").strip()
    if len(legende.encode("utf-16-le", errors="surrogatepass")) // 2 > LEGENDE_MAX:
        raise ValueError(f"La légende dépasse {LEGENDE_MAX} caractères.")
    return legende


class Envois:
    """Fiches TikTok des clips."""

    def __init__(self) -> None:
        self._verrou = threading.RLock()

    def enregistrer_legende(self, clip: Path, legende: Any) -> None:
        legende = verifier_legende(legende)
        with self._verrou:
            _ecrire(clip, {**lire(clip), "legende": legende})

    def marquer_publiee(self, clip: Path, publiee: Any) -> None:
        """Note que la vidéo est sur TikTok, ou l'inverse ; rien n'est envoyé."""
        if not isinstance(publiee, bool):
            raise ValueError("publiee : oui ou non attendu")
        with self._verrou:
            _ecrire(clip, {**lire(clip), "publiee": _maintenant() if publiee else None})

    def etat(self, clip: Path) -> dict[str, Any]:
        """Ce que la page affiche pour un clip."""
        with self._verrou:
            return lire(clip)
