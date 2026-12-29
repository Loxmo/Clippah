"""Tests de l'onglet TikTok et de l'envoi en brouillon, face à un faux TikTok."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
import urllib.request

import pytest

import envoi_tiktok
import envoi_youtube
import export
import interface
import tiktok

URL = "/api/export/vod1/60.000/62.000/tiktok"


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    clip = tmp_path / "clips" / "vod1" / "clip_01" / "clip_01.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"clip")
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,62,61,9\n", encoding="utf-8"
    )
    return clip


@pytest.fixture
def client(clip: Path, tmp_path: Path):
    app = interface.create_app(
        tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube"
    )
    app.extensions["choice_store"].set("vod1", 60, 62, "garder")
    return app.test_client()


def test_legende_gardee_a_cote_du_clip(client, clip: Path) -> None:
    reponse = client.put(URL, json={"legende": "  Bien joué 🎮\r\n#gaming  "})
    assert reponse.get_json()["tiktok"]["legende"] == "Bien joué 🎮\n#gaming"
    assert client.get("/api/export").get_json()["clips"][0]["tiktok_url"] == URL
    assert envoi_tiktok.lire(clip)["legende"] == "Bien joué 🎮\n#gaming"
    # Les textes de YouTube n'ont pas bougé.
    assert not clip.with_name("clip_01.youtube.json").exists()


@pytest.mark.parametrize("legende", [None, 3, "🎮" * 1101])
def test_legende_refusee(client, clip: Path, legende) -> None:
    assert client.put(URL, json={"legende": legende}).status_code == 400
    assert not envoi_tiktok.chemin(clip).exists()


def test_publiee_garde_la_legende_et_compte_dans_l_accueil(client) -> None:
    client.put(URL, json={"legende": "Texte"})
    assert client.get("/api/accueil").get_json()["lives"][0]["publies"] == 0
    fiche = client.post(f"{URL}/publiee", json={"publiee": True}).get_json()["tiktok"]
    assert fiche["publiee"] and fiche["legende"] == "Texte"
    assert client.get("/api/accueil").get_json()["lives"][0]["publies"] == 1
    fiche = client.post(f"{URL}/publiee", json={"publiee": False}).get_json()["tiktok"]
    assert fiche["publiee"] is None
    assert client.post(f"{URL}/publiee", json={"publiee": "oui"}).status_code == 400


def test_fiche_abimee_est_ignoree(clip: Path) -> None:
    envoi_tiktok.chemin(clip).write_text("[1", encoding="utf-8")
    assert envoi_tiktok.lire(clip) == {
        "legende": "",
        "publiee": None,
        "brouillon": None,
    }


class FauxTikTok:
    """Reçoit les morceaux ; ``pannes`` liste les codes renvoyés à la place."""

    def __init__(self) -> None:
        self.recu = b""
        self.plages: list[str] = []
        self.pannes: list[int] = []
        self.jeton_vu = False
        self.demandes: list[tuple[str, dict]] = []
        self.statuts = ["PROCESSING_UPLOAD", "SEND_TO_USER_INBOX"]
        self.erreur: Exception | None = None
        faux = self

        class Reponse(BaseHTTPRequestHandler):
            def do_PUT(self) -> None:
                corps = self.rfile.read(int(self.headers["Content-Length"]))
                faux.jeton_vu |= "Authorization" in self.headers
                code = faux.pannes.pop(0) if faux.pannes else 0
                if not code:
                    plage, total = self.headers["Content-Range"].split(" ")[1].split("/")
                    faux.plages.append(plage)
                    assert int(plage.split("-")[0]) == len(faux.recu)
                    faux.recu += corps
                    code = 201 if len(faux.recu) == int(total) else 206
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args) -> None:
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Reponse)
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def appeler(self, url, *, formulaire=None, donnees=None, jeton=None):
        assert jeton == "acces-1"
        self.demandes.append((url, donnees))
        if self.erreur is not None:
            raise self.erreur
        if url == envoi_tiktok.URL_ENVOI:
            adresse = f"http://127.0.0.1:{self.serveur.server_port}/envoi"
            return {"data": {"publish_id": "v_inbox~1", "upload_url": adresse}}
        statut = self.statuts.pop(0) if len(self.statuts) > 1 else self.statuts[0]
        return {"data": {"status": statut, "fail_reason": "duration_check"}}


@pytest.fixture
def faux(monkeypatch, client, clip: Path, tmp_path: Path):
    serveur = FauxTikTok()
    monkeypatch.setattr(tiktok, "appeler", serveur.appeler)
    monkeypatch.setattr(envoi_tiktok, "_adresse_sure", lambda url: True)
    monkeypatch.setattr(envoi_tiktok, "MORCEAU", 300)
    monkeypatch.setattr(envoi_tiktok, "ATTENTES", (0.01,) * 3)
    monkeypatch.setattr(envoi_tiktok, "ATTENTES_STATUT", (0.01,) * 3)
    monkeypatch.setattr(
        envoi_tiktok,
        "_ouvreur",
        urllib.request.build_opener(
            urllib.request.ProxyHandler({}), envoi_youtube._SansRedirection
        ),
    )
    video = export.chemin_vertical(clip)
    video.write_bytes(bytes(range(250)) * 4)
    monkeypatch.setattr(
        client.application.extensions["file_export"],
        "etat",
        lambda cle, chemin: {"etat": "prete", "erreur": None, "version": video.stat().st_mtime_ns},
    )
    dossier = tmp_path / "tiktok"
    dossier.mkdir()
    (dossier / "jeton.json").write_text(
        json.dumps({"acces": "acces-1", "expire": time.time() + 3600, "renouvellement": "r"}),
        encoding="utf-8",
    )
    yield serveur
    serveur.serveur.shutdown()
    serveur.serveur.server_close()


def _fin(client) -> dict:
    for _ in range(500):
        fiche = client.get("/api/export").get_json()["clips"][0]["tiktok"]
        if not fiche["en_cours"]:
            return fiche
        time.sleep(0.01)
    raise AssertionError("envoi sans fin")


def test_decoupe_selon_les_regles_de_tiktok() -> None:
    mo = 1024 * 1024
    assert envoi_tiktok.decouper(3 * mo) == (3 * mo, [(0, 3 * mo)])
    assert envoi_tiktok.decouper(19 * mo) == (19 * mo, [(0, 19 * mo)])
    morceau, bornes = envoi_tiktok.decouper(45 * mo)
    assert (morceau, len(bornes)) == (10 * mo, 45 // 10)
    assert bornes[-1] == (30 * mo, 45 * mo)


def test_brouillon_envoye_par_morceaux_malgre_une_panne(client, faux) -> None:
    faux.pannes = [503]
    assert client.post(URL, json={}).status_code == 200
    fiche = _fin(client)
    assert fiche["erreur"] is None
    assert fiche["brouillon"]["arrive"] and fiche["brouillon"]["actuelle"]
    assert faux.recu == bytes(range(250)) * 4
    assert faux.plages == ["0-299", "300-599", "600-999"]
    assert faux.demandes[0][1]["source_info"] == {
        "source": "FILE_UPLOAD", "video_size": 1000, "chunk_size": 300, "total_chunk_count": 3,
    }  # fmt: skip
    assert not faux.jeton_vu
    # Un deuxième envoi demande une confirmation.
    assert client.post(URL, json={}).status_code == 409


def test_video_refusee_ne_laisse_pas_de_brouillon(client, faux) -> None:
    faux.statuts = ["FAILED"]
    client.post(URL, json={})
    fiche = _fin(client)
    assert "duration_check" in fiche["erreur"] and fiche["brouillon"] is None


def test_sans_confirmation_le_doute_est_dit(client, faux) -> None:
    faux.statuts = ["PROCESSING_UPLOAD"]
    client.post(URL, json={})
    fiche = _fin(client)
    assert fiche["erreur"] == envoi_tiktok.INCERTAIN
    assert fiche["brouillon"]["arrive"] is False


def test_refus_a_l_ouverture_et_sans_connexion(client, faux, tmp_path: Path) -> None:
    faux.erreur = tiktok.TikTokErreur("Trop de brouillons")
    client.post(URL, json={})
    fiche = _fin(client)
    assert (fiche["erreur"], fiche["brouillon"]) == ("Trop de brouillons", None)
    (tmp_path / "tiktok" / "jeton.json").unlink()
    assert client.post(URL, json={}).status_code == 409


def test_la_video_ne_part_que_chez_tiktok() -> None:
    sure = envoi_tiktok._adresse_sure
    assert sure("https://open-upload.tiktokapis.com/video/?a=1")
    for url in (None, "", "http://open-upload.tiktokapis.com/", "https://tiktokapis.com.x.fr/"):
        assert not sure(url)


def test_publier_depuis_le_pc_ouvre_sans_rien_envoyer(client, faux, clip, monkeypatch) -> None:
    ouverts, lances = [], []
    monkeypatch.setattr(envoi_tiktok.webbrowser, "open", ouverts.append)
    monkeypatch.setattr(envoi_tiktok.subprocess, "Popen", lances.append)
    assert client.post(f"{URL}/pc").status_code == 200
    assert ouverts == ["https://www.tiktok.com/tiktokstudio/upload"]
    assert lances[0].endswith(f'/select,"{export.chemin_vertical(clip).resolve()}"')
    assert faux.demandes == []
    etat = client.application.extensions["file_export"]
    monkeypatch.setattr(etat, "etat", lambda *_: {"etat": "absente", "erreur": None, "version": None})
    assert client.post(f"{URL}/pc").status_code == 409
    assert len(ouverts) == 1


def test_video_programmee_exportable_meme_retouchee(client, faux, monkeypatch) -> None:
    ouverts = []
    monkeypatch.setattr(envoi_tiktok, "ouvrir_sur_pc", ouverts.append)
    extensions = client.application.extensions
    monkeypatch.setattr(
        extensions["file_export"], "etat",
        lambda *_: {"etat": "a-refaire", "erreur": None, "version": 1},
    )  # fmt: skip
    assert client.post(f"{URL}/pc").status_code == 409
    cle = client.get("/api/export").get_json()["clips"][0]["cle"]
    extensions["file_youtube"]._elements.append(
        {"id": "a", "cle": cle, "titre": "Titre", "etat": "programme",
         "date": "2099-01-01T17:00:00Z", "video": "yt1", "version": 1}
    )  # fmt: skip
    assert client.post(f"{URL}/pc").status_code == 200
    assert len(ouverts) == 1
    element = client.get("/api/file").get_json()["partis"][0]
    assert element["tiktok_url"] == URL and element["tiktok_publiee"] is False
    assert element["tiktok"] is None and element["legende"] == "Titre"
