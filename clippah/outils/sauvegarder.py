"""Sauvegarde ce que Git ignore et qu'on ne peut pas refaire : choix, réglages, file d'attente.

    .\\.venv\\Scripts\\python.exe clippah\\outils\\sauvegarder.py "E:\\Sauvegardes Clippah"

Crée un zip daté dans le dossier donné, le relit, et garde les 30 derniers. Rien n'est
créé si rien n'a changé. Les vidéos n'y sont pas : elles se recréent depuis la VOD.
Les identifiants YouTube et TikTok, rangés hors du projet, n'y sont pas non plus.

Pour restaurer : fermer Clippah, puis extraire le zip dans le dossier du projet.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import fnmatch
import hashlib
import os
from pathlib import Path
import sys
import zipfile

PROJET = Path(__file__).resolve().parents[2]
GARDEES = 30
PREFIXE = "clippah-donnees-"
# Dans clips/, seuls ces fichiers sont gardés : tout le reste est de la vidéo.
TEXTES = {".json", ".csv", ".srt", ".txt", ".md"}
# Par précaution : aucun identifiant ne doit se trouver dans ces dossiers.
INTERDITS = (
    "client_secret*", "credentials*", "identifiants*", "jeton*", "token*",
    ".env*", "*.pem", "*.key", "*.p12", "*.pfx",
)
PROVISOIRES = ("*.tmp", "*.partiel")


def a_sauvegarder(projet: Path) -> list[Path]:
    """Les fichiers à garder, triés."""
    trouves = list(projet.glob("choix.csv*"))
    trouves += (projet / "parametres").rglob("*")
    trouves += (f for f in (projet / "clips").rglob("*") if f.suffix.lower() in TEXTES)
    for nom in ("passation", "reprise-v4"):
        trouves += (projet / "archives" / nom).rglob("*")
    return sorted(
        f for f in trouves
        if f.is_file()
        and not any(fnmatch.fnmatch(f.name.lower(), m) for m in INTERDITS + PROVISOIRES)
    )


def _empreintes(archive: Path) -> dict[str, str] | None:
    """L'empreinte de chaque fichier du zip, ou None s'il est abîmé."""
    try:
        with zipfile.ZipFile(archive) as z:
            return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}
    except (OSError, zipfile.BadZipFile, EOFError):
        return None


def sauvegarder(projet: Path, destination: Path, gardees: int = GARDEES) -> Path | None:
    """Crée le zip et le renvoie, ou None si rien n'a changé depuis le dernier."""
    # Lus d'un coup, pour ne pas gêner Clippah s'il est en train d'enregistrer.
    contenu = {
        f.relative_to(projet).as_posix(): f.read_bytes() for f in a_sauvegarder(projet)
    }
    if "choix.csv" not in contenu:
        raise RuntimeError(f"choix.csv introuvable dans {projet}")
    attendues = {n: hashlib.sha256(d).hexdigest() for n, d in contenu.items()}

    destination.mkdir(exist_ok=True)
    anciennes = sorted(destination.glob(f"{PREFIXE}*.zip"))
    if anciennes and _empreintes(anciennes[-1]) == attendues:
        return None

    archive = destination / f"{PREFIXE}{datetime.now():%Y-%m-%d_%H%M%S}.zip"
    provisoire = archive.with_suffix(".partiel")
    try:
        with zipfile.ZipFile(provisoire, "w", zipfile.ZIP_DEFLATED) as z:
            for nom, donnees in contenu.items():
                z.writestr(nom, donnees)
        if _empreintes(provisoire) != attendues:
            raise RuntimeError("le zip relu ne correspond pas aux fichiers")
        os.replace(provisoire, archive)
    finally:
        provisoire.unlink(missing_ok=True)

    for ancienne in sorted(destination.glob(f"{PREFIXE}*.zip"))[:-gardees]:
        ancienne.unlink()
    return archive


def _alerter(message: str) -> None:
    """Une fenêtre Windows : lancée par une tâche planifiée, une erreur passerait inaperçue."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Sauvegarde de Clippah", 0x30)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description="Sauvegarde les données de Clippah.")
    lecteur.add_argument("destination", type=Path, help="dossier qui reçoit les zips")
    lecteur.add_argument(
        "--meme-disque", action="store_true",
        help="accepte un dossier du même disque, s'il est synchronisé en ligne (OneDrive)",
    )
    lecteur.add_argument("--alerte", action="store_true", help="fenêtre Windows en cas d'échec")
    options = lecteur.parse_args(arguments)
    try:
        parent = options.destination.resolve().parent
        if not parent.is_dir():
            raise RuntimeError(f"{parent} introuvable : le disque est-il branché ?")
        if not options.meme_disque and parent.stat().st_dev == PROJET.stat().st_dev:
            raise RuntimeError(
                "ce dossier est sur le même disque que Clippah : il ne protège pas d'une panne"
            )
        archive = sauvegarder(PROJET, options.destination)
    except (OSError, RuntimeError) as erreur:
        message = f"Sauvegarde impossible : {erreur}"
        if sys.stderr:  # absent avec pythonw
            print(message, file=sys.stderr)
        if options.alerte:
            _alerter(message)
        return 1
    if sys.stdout:
        print(f"Sauvegarde créée : {archive}" if archive else "Rien n'a changé.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
