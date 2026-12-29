"""Tests de l'onglet TikTok."""

from __future__ import annotations

from pathlib import Path

import pytest

import envoi_tiktok
import interface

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
    assert envoi_tiktok.lire(clip) == {"legende": "", "publiee": None}
