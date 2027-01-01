"""Tests du point d'entrée de l'exécutable."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest
from werkzeug.serving import make_server

import application
import generation
import interface


def test_scripts_internes(monkeypatch: pytest.MonkeyPatch) -> None:
    import clips
    import sous_titres

    recus = []
    monkeypatch.setattr(clips, "main", lambda a: recus.append(("clips", a)) or 0)
    monkeypatch.setattr(sous_titres, "main", lambda a: recus.append(("srt", a)) or 0)

    assert application._lancer_script([r"dossier/clips.py", "vod.mp4"]) == 0
    assert application._lancer_script(["sous_titres.py", "a.json", "a.srt"]) == 0
    assert recus == [("clips", ["vod.mp4"]), ("srt", ["a.json", "a.srt"])]


def test_code_quelconque_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    assert application._lancer_script(["-c", "raise SystemExit(0)"]) == 2
    monkeypatch.setattr(generation, "_DIALOGUE_VOD_SCRIPT", "x = 1")
    assert application._lancer_script(["-c", "x = 1"]) == 0


def test_options_normales_pas_prises_pour_un_script() -> None:
    assert application._lancer_script([]) is None
    assert application._lancer_script(["--port", "5001"]) is None


def test_executable_contient_les_fichiers_lus_par_le_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un fichier rangé à côté du code et oublié ici manquerait dans Clippah.exe."""
    construire_exe = pytest.importorskip("construire_exe")
    recues: list[str] = []

    def arreter(options: list[str]) -> None:
        recues.extend(options)
        raise SystemExit

    monkeypatch.setattr(construire_exe.PyInstaller.__main__, "run", arreter)
    with pytest.raises(SystemExit):
        construire_exe.main()
    code = Path(application.__file__).parent
    ajoutes = {
        Path(valeur.rpartition(os.pathsep)[0]).name
        for option, valeur in zip(recues, recues[1:])
        if option == "--add-data"
    }
    dossiers = {
        dossier.name
        for dossier in code.iterdir()
        if dossier.is_dir() and dossier.name not in ("__pycache__", "outils")
    }
    assert dossiers | {"clips.py", "sous_titres.py"} <= ajoutes


def test_port_deja_utilise_par_clippah(tmp_path) -> None:
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv")
    serveur = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_port
        assert application.choisir_port(interface.NOM_APPLICATION, port) == (port, True)
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_port_libre_trouve_sans_attendre() -> None:
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        port = libre.getsockname()[1]
    debut = time.perf_counter()
    assert application._port_occupe(port) is False
    assert time.perf_counter() - debut < 0.5


def test_port_pris_par_un_autre_programme() -> None:
    class Autre(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<title>Autre chose</title>")

        def log_message(self, *_args: object) -> None:
            pass

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Autre)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port, deja_ouvert = application.choisir_port("Clippah", serveur.server_port)
        assert port != serveur.server_port
        assert deja_ouvert is False
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_journal_de_taille_limitee(tmp_path: Path) -> None:
    chemin = tmp_path / "Clippah" / "journal.txt"
    journal = application.Journal(chemin, taille_max=100)
    journal.write("é" * 60 + "\n")
    journal.write("suite\n")
    journal.flush()
    assert chemin.read_text(encoding="utf-8") == "suite\n"


def test_journal_seulement_sans_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    sortie = sys.stdout
    application._ouvrir_journal()
    assert sys.stdout is sortie
    assert not (tmp_path / "Clippah").exists()

    # Script lancé par l'interface : sa sortie est lue, elle ne change pas.
    monkeypatch.setattr(sys, "stderr", None)
    application._ouvrir_journal()
    assert sys.stdout is sortie
    assert isinstance(sys.stderr, application.Journal)


def test_erreur_d_un_script_sans_boite_de_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import clips

    def casser(_arguments: list[str]) -> int:
        raise RuntimeError("panne")

    monkeypatch.setattr(clips, "main", casser)
    assert application.main(["clips.py", "vod.mp4"]) == 1
    assert "panne" in capsys.readouterr().err


def test_travail_en_cours(tmp_path: Path) -> None:
    app = interface.create_app(
        tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube"
    )
    assert application._travail_en_cours(app) is None

    app.extensions["envois"]._cle = ("vod", 0.0, 1.0)
    assert "YouTube" in application._travail_en_cours(app)
    app.extensions["file_export"]._en_cours = ("vod", 0.0, 1.0)
    assert "verticales" in application._travail_en_cours(app)
    app.extensions["creations_best_of"]._en_cours = "0" * 16
    assert "vidéo d'un best of" in application._travail_en_cours(app)
    app.extensions["best_ofs"]._en_cours = "0" * 16
    assert "préparation" in application._travail_en_cours(app)
    app.extensions["generation_manager"]._etat["etat"] = "en_cours"
    assert "analyse" in application._travail_en_cours(app)


@pytest.mark.skipif(os.name != "nt", reason="propre à Windows")
def test_enfants_sans_console_et_arretes_avec_clippah(tmp_path: Path) -> None:
    """L'enfant n'a pas de fenêtre de console et ne survit pas à son parent."""
    temoin = tmp_path / "temoin.txt"
    enfant = (
        "import ctypes, sys, time\n"
        "debut = time.time()\n"
        "while time.time() - debut < 20:\n"
        "    with open(sys.argv[1], 'w') as f:\n"
        "        f.write(str(ctypes.windll.kernel32.GetConsoleWindow()))\n"
        "    time.sleep(0.05)\n"
    )
    parent = (
        "import os, subprocess, sys, time\n"
        "import application\n"
        "application.encadrer_processus()\n"
        "subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]])\n"
        "while not (os.path.exists(sys.argv[2]) and os.path.getsize(sys.argv[2])):\n"
        "    time.sleep(0.05)\n"
        "os._exit(0)\n"
    )
    subprocess.run(
        [sys.executable, "-c", parent, enfant, str(temoin)],
        cwd=Path(application.__file__).parent,
        check=True,
        timeout=15,
    )
    time.sleep(0.5)
    assert temoin.read_text() in ("", "0")
    date = temoin.stat().st_mtime_ns
    time.sleep(0.5)
    assert temoin.stat().st_mtime_ns == date


@pytest.mark.skipif(os.name != "nt", reason="propre à Windows")
def test_deuxieme_lancement_reveille_la_fenetre() -> None:
    import fenetre

    port = 59_999
    assert fenetre.montrer_existante(port) is False
    vue = fenetre.Fenetre("Clippah", port, lambda: None)
    assert fenetre.montrer_existante(port) is True
    assert fenetre._kernel32.WaitForSingleObject(vue._signal, 0) == 0
    fenetre._kernel32.CloseHandle(vue._signal)


def test_le_ffmpeg_pose_a_cote_de_clippah_passe_devant(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", "ailleurs")
    dossier = tmp_path / "ffmpeg"
    dossier.mkdir()
    suffixe = ".exe" if os.name == "nt" else ""
    (dossier / f"ffmpeg{suffixe}").write_bytes(b"")
    (dossier / f"ffmpeg{suffixe}").chmod(0o755)
    application.ajouter_ffmpeg_local(tmp_path)
    assert os.environ["PATH"] == "ailleurs"  # il manque ffprobe : dossier incomplet

    (dossier / f"ffprobe{suffixe}").write_bytes(b"")
    (dossier / f"ffprobe{suffixe}").chmod(0o755)
    application.ajouter_ffmpeg_local(tmp_path)
    assert os.environ["PATH"].split(os.pathsep) == [str(dossier), "ailleurs"]
    assert Path(shutil.which("ffmpeg")).parent == dossier


@pytest.mark.skipif(os.name != "nt", reason="marque propre à Windows")
def test_les_dll_de_la_fenetre_sont_debloquees(tmp_path, monkeypatch) -> None:
    dll = tmp_path / "pythonnet" / "runtime" / "Python.Runtime.dll"
    autre = tmp_path / "numpy" / "autre.dll"
    for fichier in (dll, autre):
        fichier.parent.mkdir(parents=True)
        fichier.write_bytes(b"MZ")
        Path(f"{fichier}:Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=3\n")

    # Dossier en lecture seule : un message clair plutôt qu'une erreur de .NET.
    def refuser(chemin):
        raise PermissionError(chemin)

    with monkeypatch.context() as m:
        m.setattr(application.os, "remove", refuser)
        with pytest.raises(RuntimeError, match="Python.Runtime.dll"):
            application.debloquer_fenetre(tmp_path)

    application.debloquer_fenetre(tmp_path)
    application.debloquer_fenetre(tmp_path)  # sans marque : rien à faire
    assert not os.path.exists(f"{dll}:Zone.Identifier")
    assert dll.read_bytes() == b"MZ"
    assert os.path.exists(f"{autre}:Zone.Identifier")  # inutile à la fenêtre : pas touché
