"""Petites fonctions partagées : durées affichées et lecture de clips.csv."""

from __future__ import annotations

import csv
from pathlib import Path


def format_mmss(secondes: float) -> str:
    """Convertit des secondes en mm:ss (partie entière)."""
    minutes, reste = divmod(max(0, int(secondes)), 60)
    return f"{minutes:02d}:{reste:02d}"


def format_hms(secondes: float) -> str:
    """Convertit des secondes en h:mm:ss, le moment d'un clip dans la VOD."""
    heures, reste = divmod(max(0, int(secondes)), 3600)
    return f"{heures}:{reste // 60:02d}:{reste % 60:02d}"


def lire_clips_csv(csv_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Colonnes et lignes d'un ``clips.csv``."""
    with csv_path.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.DictReader(fichier)
        try:
            colonnes = list(lecteur.fieldnames or [])
            return colonnes, list(lecteur)
        except UnicodeError as exc:
            # Un seul fichier abîmé ne doit pas bloquer toutes les pages.
            raise csv.Error(f"{csv_path.name} n'est pas en UTF-8") from exc


def noms_des_clips(csv_path: Path) -> list[str]:
    """Noms de fichier des clips d'un ``clips.csv``, sans aucun dossier."""
    bruts = ((ligne.get("nom") or "").strip() for ligne in lire_clips_csv(csv_path)[1])
    noms = (Path(nom.replace("\\", "/")).name for nom in bruts if nom)
    return [nom for nom in noms if nom]
