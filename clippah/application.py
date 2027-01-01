"""Point d'entrée de ``Clippah.exe`` : ouvre l'interface dans sa propre fenêtre.

Les données (``clips/``, ``choix.csv``, ``parametres/``, ``models/``) sont lues à
côté de l'exécutable. Le reste du code lance certains scripts avec
``sys.executable`` : dans l'exécutable, c'est ``Clippah.exe``, qui joue donc ici le
rôle de Python pour ces scripts, et pour eux seulement.

Pour créer l'exécutable : ``python clippah/outils/construire_exe.py``.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
from datetime import datetime
import http.client
import io
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import traceback
from typing import Any

HOTE = "127.0.0.1"
PORT = 5000
PORTS_ESSAYES = 10
TAILLE_JOURNAL = 200_000


def _dossier_local() -> Path:
    """Données propres à ce PC : journal et réglages de la fenêtre."""
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Clippah" if local else Path.home() / ".clippah"


class Journal(io.TextIOBase):
    """Remplace la console, absente au double-clic. Repart de zéro une fois plein."""

    def __init__(self, chemin: Path, taille_max: int = TAILLE_JOURNAL) -> None:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self._fichier = open(chemin, "a", encoding="utf-8", buffering=1)
        self._taille_max = taille_max
        self._verrou = threading.Lock()

    def writable(self) -> bool:
        return True

    def write(self, texte: str) -> int:
        with self._verrou:
            if self._fichier.tell() > self._taille_max:
                self._fichier.truncate(0)
            return self._fichier.write(texte)

    def flush(self) -> None:
        if not self._fichier.closed:
            self._fichier.flush()


def _ouvrir_journal() -> None:
    """Une sortie déjà branchée est gardée : l'interface lit celle des scripts."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        journal: Any = Journal(_dossier_local() / "journal.txt")
        journal.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n")
    except OSError:
        journal = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or journal
    sys.stderr = sys.stderr or journal


def _prevenir(message: str) -> None:
    """Affiche un message même sans console."""
    print(message, file=sys.stderr, flush=True)
    if os.name == "nt" and getattr(sys, "frozen", False):
        MB_ICONWARNING, MB_SETFOREGROUND = 0x30, 0x10000
        ctypes.windll.user32.MessageBoxW(
            None, message, "Clippah", MB_ICONWARNING | MB_SETFOREGROUND
        )


def _creer_groupe() -> int:
    """Groupe Windows dont les processus s'arrêtent avec Clippah."""
    from ctypes import wintypes

    class Limites(ctypes.Structure):
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("temps", ctypes.c_int64 * 2),
            ("options", wintypes.DWORD),
            ("memoire_travail", ctypes.c_size_t * 2),
            ("processus_max", wintypes.DWORD),
            ("affinite", ctypes.c_size_t),
            ("priorites", wintypes.DWORD * 2),
            ("compteurs", ctypes.c_uint64 * 6),
            ("memoire", ctypes.c_size_t * 4),
        ]

    ETENDUES, KILL_ON_JOB_CLOSE = 9, 0x2000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
    ]
    groupe = kernel32.CreateJobObjectW(None, None)
    limites = Limites(options=KILL_ON_JOB_CLOSE)
    if not groupe or not kernel32.SetInformationJobObject(
        groupe, ETENDUES, ctypes.byref(limites), ctypes.sizeof(limites)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return groupe


def encadrer_processus() -> None:
    """FFmpeg, whisper-cli et les scripts : sans fenêtre noire, arrêtés avec Clippah.

    Clippah lui-même reste hors du groupe : sinon le navigateur ouvert pour la
    connexion YouTube serait fermé avec lui.
    """
    from ctypes import wintypes

    groupe = _creer_groupe()
    rattacher = ctypes.WinDLL("kernel32").AssignProcessToJobObject
    rattacher.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

    class Processus(subprocess.Popen):
        def __init__(self, *args: Any, **options: Any) -> None:
            options["creationflags"] = (
                options.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            )
            super().__init__(*args, **options)
            # Échoue seulement si le processus est déjà fini.
            rattacher(groupe, int(self._handle))

    subprocess.Popen = Processus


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


def debloquer_fenetre(fichiers: Path) -> None:
    """Retire la marque « venu d'Internet » des DLL de la fenêtre.

    L'Explorateur la pose sur tout ce qu'il extrait d'un zip téléchargé, et .NET refuse
    alors ces DLL : Clippah ne démarrerait pas.
    """
    bloquees = []
    for nom in ("pythonnet", "webview"):
        for dll in (fichiers / nom).rglob("*.dll"):
            marque = f"{dll}:Zone.Identifier"
            try:
                os.remove(marque)
            except FileNotFoundError:
                continue
            except OSError:
                # Dossier en lecture seule : seule une marque bien présente gêne.
                if os.path.exists(marque):
                    bloquees.append(dll.name)
    if bloquees:
        raise RuntimeError(
            f"Windows bloque des fichiers venus d'Internet ({', '.join(bloquees)}). "
            "Déplace le dossier Clippah dans Documents, par exemple, puis rouvre Clippah."
        )


def _port_occupe(port: int) -> bool:
    # Réserver le port répond tout de suite. S'y connecter quand il est libre fait
    # attendre une seconde sous Windows : ce n'est fait que s'il semble pris.
    exclusif = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if exclusif is not None:
        with socket.socket() as essai:
            essai.setsockopt(socket.SOL_SOCKET, exclusif, 1)
            with contextlib.suppress(OSError):
                essai.bind((HOTE, port))
                return False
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
    # « Tri » était la première page avant l'accueil.
    return any(f"<title>{titre} · {nom}</title>" in page for titre in ("Accueil", "Tri"))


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


def _travail_en_cours(app: Any) -> str | None:
    """Ce qu'une fermeture interromprait, ou ``None``."""
    import envoi_youtube
    import export

    if app.extensions["generation_manager"].est_en_cours():
        return "Une analyse de VOD est en cours."
    if app.extensions["best_ofs"].est_en_cours():
        return "Un best of est en préparation."
    if app.extensions["creations_best_of"].est_en_cours():
        return "La vidéo d'un best of est en création."
    try:
        app.extensions["file_export"].executer_si_inactive(lambda: None)
        app.extensions["envois"].executer_si_inactif(lambda: None)
        app.extensions["envois_tiktok"].executer_si_inactif(lambda: None)
    except (export.ExportOccupe, envoi_youtube.EnvoiRefuse) as exc:
        return str(exc)
    return None


def ajouter_ffmpeg_local(racine: Path) -> None:
    """Préfère le FFmpeg posé par Installer.bat à côté de Clippah à celui du PATH."""
    dossier = racine / "ffmpeg"
    if all(shutil.which(nom, path=str(dossier)) for nom in ("ffmpeg", "ffprobe")):
        os.environ["PATH"] = f"{dossier}{os.pathsep}{os.environ.get('PATH', '')}"


def _verifier_ffmpeg() -> None:
    absents = [nom for nom in ("ffmpeg", "ffprobe") if shutil.which(nom) is None]
    if absents:
        _prevenir(
            f"Introuvable : {' et '.join(absents)}. Clippah en a besoin pour les "
            "vidéos. Lance Installer.bat, dans le dossier de Clippah, puis rouvre "
            "Clippah."
        )


def ouvrir(dossier: Path, port: int, avec_fenetre: bool = True) -> int:
    """Lance l'interface sur les données de ``dossier`` jusqu'à la fermeture."""
    from werkzeug.serving import make_server, WSGIRequestHandler

    import interface

    class SansJournal(WSGIRequestHandler):
        def log_request(self, *_args: object) -> None:
            """N'écrit pas chaque page demandée."""

    nom = interface.NOM_APPLICATION
    if avec_fenetre:
        import fenetre

        if getattr(sys, "frozen", False):
            debloquer_fenetre(Path(sys._MEIPASS))
        if not fenetre.webview2_present():
            raise RuntimeError(fenetre.WEBVIEW2)
    serveur = app = None
    with fenetre.demarrage_seul() if avec_fenetre else contextlib.nullcontext():
        port, deja_ouvert = choisir_port(nom, port)
        if avec_fenetre and deja_ouvert and fenetre.montrer_existante(port):
            return 0
        if not deja_ouvert:
            app = interface.create_app(dossier / "clips", dossier / "choix.csv")
            serveur = make_server(
                HOTE, port, app, threaded=True, request_handler=SansJournal
            )
        print(f"{nom} est ouvert : http://{HOTE}:{port}", flush=True)
        if avec_fenetre:
            # Un Clippah lancé par PowerShell garde ses travaux : rien à confirmer.
            vue = fenetre.Fenetre(
                nom, port, lambda: None if app is None else _travail_en_cours(app)
            )
            if serveur is not None:
                threading.Thread(target=serveur.serve_forever, daemon=True).start()
    if serveur is not None:
        _verifier_ffmpeg()
    if avec_fenetre:
        vue.ouvrir(_dossier_local() / "fenetre")
    elif serveur is not None:
        with contextlib.suppress(KeyboardInterrupt):
            serveur.serve_forever()
    return 0


def _dossier_donnees() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    _ouvrir_journal()
    if os.name == "nt" and getattr(sys, "frozen", False):
        _liberer_dll()
        encadrer_processus()
    ajouter_ffmpeg_local(_dossier_donnees())
    try:
        code = _lancer_script(arguments)
    except Exception:
        # Sans ça, l'exécutable montrerait une fenêtre d'erreur et attendrait.
        traceback.print_exc()
        return 1
    if code is not None:
        return code
    parser = argparse.ArgumentParser(description="Ouvre Clippah dans sa fenêtre.")
    parser.add_argument(
        "--dossier", type=Path, default=_dossier_donnees(),
        help="dossier des données (celui de l'exécutable par défaut)",
    )
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--sans-fenetre", action="store_true",
        help="lance seulement l'interface, pour les essais",
    )
    options = parser.parse_args(arguments)
    try:
        code = ouvrir(options.dossier.resolve(), options.port, not options.sans_fenetre)
    except Exception as exc:
        traceback.print_exc()
        _prevenir(f"Clippah n'a pas pu démarrer : {exc}")
        code = 1
    return code


if __name__ == "__main__":
    code_sortie = main()
    for flux in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            flux.flush()
    # Sortie immédiate : un travail abandonné ne doit pas retenir Clippah.
    os._exit(code_sortie)
