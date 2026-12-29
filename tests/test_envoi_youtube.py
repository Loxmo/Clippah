"""Tests de l'envoi sur YouTube, face à un faux YouTube local."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
import urllib.request

import pytest

import envoi_youtube
import interface

URL = "/api/export/vod1/60.000/62.000/youtube"
TEXTES = {"titre": "  Mon   titre ", "description": "Ligne 1\r\nLigne 2"}
TAILLE = 1000


class FauxYouTube:
    """Serveur « resumable » ; ``pannes`` liste ce qui arrive à chaque morceau."""

    def __init__(self) -> None:
        self.ouvertures: list[dict] = []
        self.jetons: set[str | None] = set()
        self.recu = b""
        self.pannes: list[str] = []
        self.visibilite: str | None = None
        self.refus: tuple[int, bytes] | None = None
        self.miniatures: list[tuple[str, bytes]] = []
        self.refus_miniatures: list[int] = []
        self.pause = threading.Event()
        self.pause.set()
        faux = self

        class Reponse(BaseHTTPRequestHandler):
            def _repondre(self, code: int, corps: bytes = b"", **entetes: str) -> None:
                self.send_response(code)
                for nom, valeur in entetes.items():
                    self.send_header(nom, valeur)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def _corps(self) -> bytes:
                faux.jetons.add(self.headers["Authorization"])
                return self.rfile.read(int(self.headers["Content-Length"]))

            def do_POST(self) -> None:
                if self.path.startswith("/miniature/"):
                    assert self.headers["Content-Type"] == "image/jpeg"
                    faux.miniatures.append((self.path.rsplit("/", 1)[1], self._corps()))
                    self._repondre(
                        faux.refus_miniatures.pop(0) if faux.refus_miniatures else 200, b"{}"
                    )
                    return
                donnees = json.loads(self._corps())
                if faux.refus:
                    self._repondre(*faux.refus)
                    return
                faux.ouvertures.append(donnees)
                faux.recu = b""
                assert self.headers["X-Upload-Content-Length"] == str(TAILLE)
                self._repondre(200, Location=f"{faux.adresse}/session")

            def do_PUT(self) -> None:
                corps = self._corps()
                plage, total = self.headers["Content-Range"].split(" ")[1].split("/")
                faux.pause.wait(10)
                panne = faux.pannes.pop(0) if faux.pannes and corps else None
                if panne == "503":
                    self._repondre(503)
                    return
                if corps:
                    assert int(plage.split("-")[0]) == len(faux.recu)
                    # Une coupure peut arriver après une partie du morceau.
                    faux.recu += corps[: len(corps) // 2] if panne == "coupe" else corps
                if panne in ("coupe", "muet"):
                    self.connection.close()
                    return
                if len(faux.recu) == int(total):
                    visible = faux.ouvertures[-1]["status"]["privacyStatus"]
                    video = {"id": "abc", "status": {"privacyStatus": faux.visibilite or visible}}
                    self._repondre(201, json.dumps(video).encode())
                elif faux.recu:
                    self._repondre(308, Range=f"bytes=0-{len(faux.recu) - 1}")
                else:
                    self._repondre(308)

            def log_message(self, *args) -> None:
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Reponse)
        self.serveur.handle_error = lambda *args: None
        self.adresse = f"http://127.0.0.1:{self.serveur.server_port}"
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()


@pytest.fixture
def faux(monkeypatch):
    serveur = FauxYouTube()
    monkeypatch.setattr(envoi_youtube, "URL_ENVOI", f"{serveur.adresse}/envoi")
    monkeypatch.setattr(envoi_youtube, "URL_MINIATURE", serveur.adresse + "/miniature/{}")
    monkeypatch.setattr(envoi_youtube, "ATTENTES_MINIATURE", (0.01,) * 2)
    monkeypatch.setattr(envoi_youtube, "MORCEAU", 300)
    monkeypatch.setattr(envoi_youtube, "ATTENTES", (0.01,) * 4)
    monkeypatch.setattr(
        envoi_youtube,
        "_ouvreur",
        urllib.request.build_opener(
            urllib.request.ProxyHandler({}), envoi_youtube._SansRedirection
        ),
    )
    yield serveur
    serveur.pause.set()
    serveur.serveur.shutdown()
    serveur.serveur.server_close()


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    clip = tmp_path / "clips" / "vod1" / "clip_01" / "clip_01.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"clip")
    clip.with_name("clip_01_vertical.mp4").write_bytes(bytes(range(250)) * 4)
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,62,61,9\n", encoding="utf-8"
    )
    return clip


@pytest.fixture
def client(clip: Path, tmp_path: Path, faux):
    dossier = tmp_path / "youtube"
    dossier.mkdir()
    (dossier / "jeton.json").write_text(
        json.dumps({"acces": "acces-1", "expire": time.time() + 3600, "renouvellement": "r"}),
        encoding="utf-8",
    )
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv", dossier)
    app.extensions["choice_store"].set("vod1", 60, 62, "garder")
    return app.test_client()


def _etat(client) -> dict:
    return client.get("/api/export").get_json()["clips"][0]["youtube"]


def _attendre_fin(client) -> dict:
    limite = time.monotonic() + 10
    while (etat := _etat(client))["en_cours"]:
        assert time.monotonic() < limite
        time.sleep(0.01)
    return etat


def test_envoi_prive_complet(client, faux, clip: Path) -> None:
    reponse = client.post(URL, json=TEXTES)
    assert reponse.status_code == 200

    etat = _attendre_fin(client)

    assert faux.recu == clip.with_name("clip_01_vertical.mp4").read_bytes()
    assert faux.jetons == {"Bearer acces-1"}
    assert faux.ouvertures == [
        {
            "snippet": {
                "title": "Mon titre",
                "description": "Ligne 1\nLigne 2",
                "categoryId": "20",
            },
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        }
    ]
    assert etat["erreur"] is None and etat["a_verifier"] is False
    assert etat["video"]["url"] == "https://studio.youtube.com/video/abc/edit"
    assert etat["video"]["actuelle"] is True
    assert "acces-1" not in envoi_youtube.chemin(clip).read_text(encoding="utf-8")


def test_aucun_moyen_de_publier(client, faux) -> None:
    corps = {**TEXTES, "privacyStatus": "public", "visibilite": "public"}
    client.post(URL, json=corps)
    _attendre_fin(client)

    assert faux.ouvertures[0]["status"]["privacyStatus"] == "private"
    source = Path(envoi_youtube.__file__).read_text(encoding="utf-8")
    assert '"public"' not in source and '"unlisted"' not in source


def test_alerte_si_youtube_ne_met_pas_en_prive(client, faux) -> None:
    faux.visibilite = "public"
    client.post(URL, json=TEXTES)
    etat = _attendre_fin(client)

    assert "pas mis la vidéo en privé" in etat["erreur"]
    assert etat["video"] is not None


@pytest.mark.parametrize(
    "pannes",
    [["503"], ["coupe"], [None, "coupe", "503"], [None, None, None, "muet"]],
)
def test_reprise_apres_une_coupure(client, faux, clip: Path, pannes: list) -> None:
    faux.pannes = pannes
    client.post(URL, json=TEXTES)
    etat = _attendre_fin(client)

    assert etat["erreur"] is None and etat["video"] is not None
    assert faux.recu == clip.with_name("clip_01_vertical.mp4").read_bytes()
    assert len(faux.ouvertures) == 1


def test_panne_longue_sans_doute(client, faux) -> None:
    faux.pannes = ["503"] * 50
    client.post(URL, json=TEXTES)
    etat = _attendre_fin(client)

    assert "n'est pas arrivée" in etat["erreur"]
    assert etat["video"] is None and etat["a_verifier"] is False
    faux.pannes = []
    assert client.post(URL, json=TEXTES).status_code == 200
    assert _attendre_fin(client)["video"] is not None


def test_fin_incertaine_demande_de_verifier(client, faux, monkeypatch) -> None:
    faux.pannes = [None, None, None] + ["503"] * 50
    client.post(URL, json=TEXTES)
    etat = _attendre_fin(client)

    assert "YouTube Studio" in etat["erreur"] and etat["a_verifier"] is True
    assert client.post(URL, json=TEXTES).status_code == 409


def test_deja_envoye_et_video_refaite(client, faux, clip: Path) -> None:
    client.post(URL, json=TEXTES)
    _attendre_fin(client)

    refus = client.post(URL, json=TEXTES)
    assert refus.status_code == 409 and "déjà" in refus.get_json()["erreur"]
    assert len(faux.ouvertures) == 1

    clip.with_name("clip_01_vertical.mp4").write_bytes(b"\0" * TAILLE)
    assert _etat(client)["video"]["actuelle"] is False
    assert client.post(URL, json={**TEXTES, "renvoyer": True}).status_code == 200
    assert _attendre_fin(client)["video"]["actuelle"] is True
    assert len(faux.ouvertures) == 2


def test_un_seul_envoi_et_pas_de_suppression_pendant(client, faux, clip: Path) -> None:
    faux.pause.clear()
    client.post(URL, json=TEXTES)

    assert client.post(URL, json={**TEXTES, "renvoyer": True}).status_code == 409
    inventaire = client.get("/api/stockage").get_json()
    jeton = json.dumps(inventaire).split('"jeton": "')[1].split('"')[0]
    refus = client.post(
        "/api/stockage/apercu", json={"action": "dossier", "jeton": jeton}
    )
    assert refus.status_code == 409 and "envoi" in refus.get_json()["erreur"]
    # Si Clippah s'arrête ici, le doute est déjà noté.
    assert envoi_youtube.lire(clip)["a_verifier"] is True

    client.post(f"{URL}/annuler")
    faux.pause.set()
    etat = _attendre_fin(client)
    assert etat["erreur"] == "Envoi annulé."
    assert etat["video"] is None and etat["a_verifier"] is False
    assert len(faux.recu) < TAILLE


def test_refus_de_google_explique(client, faux) -> None:
    faux.refus = (400, b'{"error": {"errors": [{"reason": "uploadLimitExceeded"}]}}')
    client.post(URL, json=TEXTES)
    assert "24 heures" in _attendre_fin(client)["erreur"]

    faux.refus = (400, b'{"error": {"errors": [{"reason": "invalidTruc"}]}}')
    client.post(URL, json=TEXTES)
    assert "invalidTruc" in _attendre_fin(client)["erreur"]


@pytest.mark.parametrize(
    "textes",
    [
        {},
        {"titre": " ", "description": ""},
        {"titre": "a" * 101, "description": ""},
        {"titre": "a", "description": "a" * 5001},
        {"titre": "a <b>", "description": ""},
        {"titre": 3, "description": ""},
    ],
)
def test_mauvais_textes_refuses(client, faux, textes: dict) -> None:
    reponse = client.post(URL, json=textes)

    assert reponse.status_code == 400 and reponse.get_json()["erreur"]
    assert faux.ouvertures == []


def test_textes_gardes_sans_envoi(client, faux, clip: Path) -> None:
    client.put(URL, json=TEXTES)

    etat = _etat(client)
    assert (etat["titre"], etat["description"]) == ("Mon titre", "Ligne 1\nLigne 2")
    assert etat["video"] is None and faux.ouvertures == []


def test_pas_d_envoi_sans_chaine_ni_video(client, faux, clip: Path, tmp_path) -> None:
    (tmp_path / "youtube" / "jeton.json").unlink()
    refus = client.post(URL, json=TEXTES)
    assert refus.status_code == 409 and "Paramètres" in refus.get_json()["erreur"]
    assert client.get("/api/export").get_json()["youtube_connecte"] is False

    clip.with_name("clip_01_vertical.mp4").unlink()
    assert client.post(URL, json=TEXTES).status_code == 409
    assert faux.ouvertures == []


def test_le_jeton_ne_part_que_chez_google() -> None:
    sure = envoi_youtube._adresse_sure
    assert sure("https://www.googleapis.com/upload/x?upload_id=1")
    for adresse in (
        None,
        "",
        "http://www.googleapis.com/upload",
        "https://evil.example/upload",
        "https://googleapis.com.evil.example/",
    ):
        assert not sure(adresse)
