"""Tests du point d'entrée de l'exécutable."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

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
