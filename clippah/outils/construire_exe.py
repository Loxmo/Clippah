"""Crée ``Clippah.exe`` et son dossier ``Clippah-fichiers`` à la racine du projet.

    .\\.venv\\Scripts\\python.exe -m pip install -r requirements-exe.txt
    .\\.venv\\Scripts\\python.exe clippah\\outils\\construire_exe.py

Ferme Clippah avant : Windows ne remplace pas un programme ouvert. Les clips, les
choix et les réglages ne sont pas touchés.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

import PyInstaller.__main__

CODE = Path(__file__).resolve().parent.parent
PROJET = CODE.parent
NOM = "Clippah"
FICHIERS = "Clippah-fichiers"


def main() -> int:
    travail = PROJET / "build"
    exe = NOM + (".exe" if os.name == "nt" else "")
    options = [
        str(CODE / "application.py"),
        "--name", NOM,
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--contents-directory", FICHIERS,
        "--paths", str(CODE),
        "--icon", str(CODE / "outils" / "clippah.ico"),
        "--distpath", str(travail / "sortie"),
        "--workpath", str(travail / "travail"),
        "--specpath", str(travail),
        "--python-option", "X utf8",
        "--hidden-import", "tkinter.filedialog",
        "--hidden-import", "webview.platforms.edgechromium",
        "--hidden-import", "webview.platforms.winforms",
        "--exclude-module", "pytest",
    ]
    for source, cible in (
        ("templates", "templates"),
        ("static", "static"),
        ("modeles", "modeles"),
        # Lancés par leur chemin : le code vérifie que ces fichiers existent.
        ("clips.py", "."),
        ("sous_titres.py", "."),
    ):
        options += ["--add-data", f"{CODE / source}{os.pathsep}{cible}"]
    PyInstaller.__main__.run(options)

    sortie = travail / "sortie" / NOM
    # L'exécutable d'abord : s'il est ouvert, on s'arrête sans rien casser.
    try:
        (PROJET / exe).unlink(missing_ok=True)
        if (PROJET / FICHIERS).exists():
            shutil.rmtree(PROJET / FICHIERS)
    except OSError as exc:
        print(f"Ferme Clippah, puis recommence ({exc}).", file=sys.stderr)
        return 1
    shutil.move(sortie / FICHIERS, PROJET / FICHIERS)
    shutil.move(sortie / exe, PROJET / exe)
    print(f"Prêt : {PROJET / exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
