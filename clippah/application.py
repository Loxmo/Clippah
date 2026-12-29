"""Point d'entrée de ``Clippah.exe`` : ouvre l'interface dans le navigateur.

Les données (``clips/``, ``choix.csv``, ``parametres/``, ``models/``) sont lues à
côté de l'exécutable. Le reste du code lance certains scripts avec
``sys.executable`` : dans l'exécutable, c'est ``Clippah.exe``, qui joue donc ici le
rôle de Python pour ces scripts, et pour eux seulement.

Pour créer l'exécutable : ``python clippah/outils/construire_exe.py``.
"""

from __future__ import annotations

import argparse
import http.client
import os
from pathlib import Path
import shutil
import socket
import sys
import threading
import webbrowser

HOTE = "127.0.0.1"
PORT = 5000
PORTS_ESSAYES = 10


def _lancer_script(arguments: list[str]) -> int | None:
    """Exécute un script interne ; ``None`` si ce n'en est pas un."""
    if not arguments:
        return None
    if arguments[0] == "-c":
        import generation

        # Seul le choix d'une VOD passe par ici : aucun autre code n'est accepté.
        if arguments[1:] != [generation._DIALOGUE_VOD_SCRIPT]:
            return 2
        exec(compile(arguments[1], "dialogue_vod", "exec"), {"__name__": "__main__"})
        return 0
    nom = Path(arguments[0]).name
    if nom == "clips.py":
        import clips

        return clips.main(arguments[1:])
    if nom == "sous_titres.py":
        import sous_titres

        return sous_titres.main(arguments[1:])
    return None


def _liberer_dll() -> None:
    """Évite que FFmpeg et whisper-cli prennent les DLL de l'exécutable."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    import ctypes

    os.add_dll_directory(sys._MEIPASS)
    ctypes.windll.kernel32.SetDllDirectoryW(None)


def _port_occupe(port: int) -> bool:
    try:
        with socket.create_connection((HOTE, port), timeout=1):
            return True
    except OSError:
        return False


def _est_clippah(port: int, nom: str) -> bool:
    """Vrai si l'interface de Clippah répond déjà sur ce port."""
    connexion = http.client.HTTPConnection(HOTE, port, timeout=3)
    try:
        connexion.request("GET", "/")
        page = connexion.getresponse().read(20_000).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connexion.close()
    return f"<title>Tri · {nom}</title>" in page


def choisir_port(nom: str, depart: int = PORT) -> tuple[int, bool]:
    """Port à utiliser, et vrai si Clippah y est déjà ouvert."""
    for port in range(depart, min(depart + PORTS_ESSAYES, 65536)):
        if not _port_occupe(port):
            return port, False
        if _est_clippah(port, nom):
            return port, True
    raise RuntimeError(
        f"Aucune adresse libre entre {depart} et {depart + PORTS_ESSAYES - 1}."
    )


def ouvrir(dossier: Path, port: int, navigateur: bool = True) -> int:
    """Lance l'interface sur les données de ``dossier`` jusqu'à la fermeture."""
    from werkzeug.serving import make_server, WSGIRequestHandler

    import interface

    class SansJournal(WSGIRequestHandler):
        def log_request(self, *_args: object) -> None:
            """N'affiche pas chaque page demandée."""

    nom = interface.NOM_APPLICATION
    port, deja_ouvert = choisir_port(nom, port)
    adresse = f"http://{HOTE}:{port}"
    if deja_ouvert:
        print(f"{nom} est déjà ouvert : {adresse}")
        if navigateur:
            webbrowser.open(adresse)
        return 0

    for outil in ("ffmpeg", "ffprobe"):
        if shutil.which(outil) is None:
            print(
                f"Attention : {outil} est introuvable. Installe-le avec "
                "« winget install Gyan.FFmpeg », puis relance."
            )
    app = interface.create_app(dossier / "clips", dossier / "choix.csv")
    serveur = make_server(
        HOTE, port, app, threaded=True, request_handler=SansJournal
    )
    print(f"{nom} est ouvert : {adresse}")
    print("Garde cette fenêtre ouverte. Ferme-la pour arrêter.", flush=True)
    if navigateur:
        threading.Timer(0.5, webbrowser.open, (adresse,)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
    return 0


def _dossier_donnees() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    _liberer_dll()
    code = _lancer_script(arguments)
    if code is not None:
        return code
    parser = argparse.ArgumentParser(description="Ouvre Clippah dans le navigateur.")
    parser.add_argument(
        "--dossier", type=Path, default=_dossier_donnees(),
        help="dossier des données (celui de l'exécutable par défaut)",
    )
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--sans-navigateur", action="store_true")
    options = parser.parse_args(arguments)
    try:
        return ouvrir(
            options.dossier.resolve(), options.port, not options.sans_navigateur
        )
    except Exception as exc:
        print(f"Clippah n'a pas pu démarrer : {exc}", file=sys.stderr)
        if sys.stdin is not None and sys.stdin.isatty():
            input("Appuie sur Entrée pour fermer.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
