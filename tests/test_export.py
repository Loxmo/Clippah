"""Tests de la page Export et des montages enregistrés."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import threading
import time

import pytest

import export
from interface import create_app
from media import FFmpegTools, MediaError, find_ffmpeg_tools
import montage_auto
import montage_fichier

URL = "/api/export/vod1/60.000/62.000"
MONTAGE = {
    "plans": [
        {"debut": 0, "cadrage": "jeu-large"},
        {"debut": 1.0, "cadrage": "jeu-plein"},
    ],
    "centre_jeu": 0.3,
    "centre_camera": 0.25,
    "decalage_texte": -200,
    "sous_titres": [{"debut": 0.2, "fin": 1.5, "texte": "  Texte \n corrigé "}],
}


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(str(exc))


@pytest.fixture
def clip(tmp_path: Path, tools: FFmpegTools) -> Path:
    clip = tmp_path / "clips" / "vod1" / "clip_01" / "clip_01.mp4"
    clip.parent.mkdir(parents=True)
    subprocess.run(
        [
            tools.ffmpeg, "-v", "error", "-y",
            "-f", "lavfi", "-i", "color=0x101018:size=1920x1080:rate=10:duration=2",
            "-c:v", "libx264", "-preset", "ultrafast", str(clip),
        ],
        check=True,
    )  # fmt: skip
    clip.with_suffix(".srt").write_text(
        "1\n00:00:00,100 --> 00:00:01,000\nBonjour\n", encoding="utf-8"
    )
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,62,61,9\n", encoding="utf-8"
    )
    return clip


@pytest.fixture
def client(clip: Path, tmp_path: Path):
    app = create_app(tmp_path / "clips", tmp_path / "choix.csv")
    app.extensions["choice_store"].set("vod1", 60, 62, "garder")
    return app.test_client()


def _attendre(client, attendu: str) -> dict:
    for _ in range(600):
        etat = client.get("/api/export").get_json()["clips"][0]
        if etat["etat"] == attendu:
            return etat
        time.sleep(0.1)
    raise AssertionError(f"état {etat} au lieu de {attendu}")


def test_seuls_les_clips_gardes_sont_listes(client) -> None:
    clips = client.get("/api/export").get_json()["clips"]
    assert [(c["clip"], c["etat"], c["vertical_url"]) for c in clips] == [
        ("clip_01", "absente", None)
    ]
    client.application.extensions["choice_store"].set("vod1", 60, 62, "jeter")
    assert client.get("/api/export").get_json()["clips"] == []
    assert client.get("/export").status_code == 200


def test_page_avec_un_panneau_par_onglet(client) -> None:
    html = client.get("/export").get_data(as_text=True)
    onglets = re.findall(r'role="tab" type="button" aria-controls="([^"]+)"', html)
    assert len(onglets) == 7
    for panneau in onglets:
        assert html.count(f'id="{panneau}"') == 1
    # Tous les éléments demandés par export.js existent dans la page.
    js = client.get("/static/export.js").get_data(as_text=True)
    for identifiant in set(re.findall(r'element\("([^"]+)"\)', js)):
        assert html.count(f'id="{identifiant}"') == 1, identifiant


def test_corriger_puis_refaire_la_video(client, clip: Path) -> None:
    avant = clip.read_bytes(), clip.with_suffix(".srt").read_bytes()
    propose = client.get(URL).get_json()
    assert propose["corrige"] is False
    assert propose["sous_titres"] == [{"debut": 0.1, "fin": 1.0, "texte": "Bonjour"}]

    assert client.post(f"{URL}/creer").status_code == 200
    premiere = _attendre(client, "prete")

    assert client.put(URL, json=MONTAGE).get_json()["etat"] == "a-refaire"
    relu = client.get(URL).get_json()
    assert relu["corrige"] is True
    assert relu["plans"] == MONTAGE["plans"]
    assert relu["decalage_texte"] == -200
    assert relu["sous_titres"][0]["texte"] == "Texte corrigé"

    assert client.post("/api/export/manquantes").get_json() == {"ajoutees": 1}
    seconde = _attendre(client, "prete")
    assert seconde["vertical_url"] != premiere["vertical_url"]
    reponse = client.get(seconde["vertical_url"], headers={"Range": "bytes=0-9"})
    assert reponse.status_code == 206
    assert (clip.read_bytes(), clip.with_suffix(".srt").read_bytes()) == avant
    assert client.post("/api/export/manquantes").get_json() == {"ajoutees": 0}
    tout = client.post("/api/export/manquantes?toutes=1").get_json()
    assert tout == {"ajoutees": 1}
    _attendre(client, "prete")


def test_la_creation_automatique_garde_les_corrections(client, clip: Path) -> None:
    client.put(URL, json=MONTAGE)
    montage_auto.creer_verticales(clip.parent.parent)
    enregistre = json.loads(montage_fichier.chemin(clip).read_text(encoding="utf-8"))
    assert enregistre["corrige"] is True
    assert enregistre["plans"] == MONTAGE["plans"]


def test_proposition_automatique_sans_enregistrement(client) -> None:
    client.put(URL, json=MONTAGE)
    propose = client.get(f"{URL}?automatique=1").get_json()
    assert propose["plans"] == [{"debut": 0.0, "cadrage": "jeu-large"}]
    assert client.get(URL).get_json()["plans"] == MONTAGE["plans"]


@pytest.mark.parametrize(
    "changement",
    [
        {"plans": []},
        {"plans": [{"debut": 0, "cadrage": "inconnu"}]},
        {"plans": [{"debut": 1, "cadrage": "jeu-large"}]},
        {"plans": [{"debut": 0, "cadrage": "jeu-large"}] * 2},
        {"plans": [*MONTAGE["plans"], {"debut": 9, "cadrage": "jeu-large"}]},
        {"centre_jeu": 2},
        {"centre_jeu": float("nan")},
        {"decalage_texte": 5000},
        {"sous_titres": [{"debut": 1, "fin": 0.5, "texte": "a"}]},
        {"sous_titres": [{"debut": 0, "fin": 1, "texte": 3}]},
    ],
)
def test_montage_refuse(client, clip: Path, changement: dict) -> None:
    reponse = client.put(URL, json={**MONTAGE, **changement})
    assert reponse.status_code == 400
    assert reponse.get_json()["erreur"]
    assert not montage_fichier.chemin(clip).exists()


def test_clip_inconnu(client) -> None:
    inconnu = "/api/export/vod1/1.000/2.000"
    assert client.get(inconnu).status_code == 404
    assert client.put(inconnu, json=MONTAGE).status_code == 404
    assert client.post(f"{inconnu}/creer").status_code == 404
    assert client.get("/media-vertical/vod1/60.000/62.000").status_code == 404


def test_file_une_video_a_la_fois(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feu_vert = threading.Event()
    faits: list[str] = []

    def creer(clip: Path, parametres) -> Path:
        assert feu_vert.wait(10)
        faits.append(clip.stem)
        if clip.stem == "a":
            raise MediaError("panne")
        return clip

    monkeypatch.setattr(export, "creer_verticale", creer)
    file = export.FileExport()
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    assert file.ajouter("a", a) and file.ajouter("b", b)
    assert not file.ajouter("b", b)
    assert file.etat("a", a)["etat"] == "en-cours"
    assert file.etat("b", b)["etat"] == "en-attente"
    with pytest.raises(export.ExportOccupe):
        file.executer_si_inactive(lambda: None)

    feu_vert.set()
    for _ in range(100):
        try:
            assert file.executer_si_inactive(lambda: "libre") == "libre"
            break
        except export.ExportOccupe:
            time.sleep(0.05)
    assert faits == ["a", "b"]
    assert file.etat("a", a) == {"etat": "erreur", "erreur": "panne", "version": None}


def test_creation_refusee_pendant_une_analyse(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = client.application.extensions["generation_manager"]
    monkeypatch.setattr(manager, "est_en_cours", lambda: True)
    assert client.post(f"{URL}/creer").status_code == 409
    assert client.post("/api/export/manquantes").status_code == 409


def _attendre_la_fin(file: export.FileExport) -> None:
    limite = time.monotonic() + 10
    while time.monotonic() < limite:
        try:
            return file.executer_si_inactive(lambda: None)
        except export.ExportOccupe:
            time.sleep(0.01)
    raise AssertionError("file bloquée")


def test_le_clip_suivant_est_analyse_pendant_l_encodage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b_analyse = threading.Event()
    analyses: list[str] = []
    encodes: list[str] = []
    repris: list[str] = []

    def analyser(clip: Path, parametres) -> dict:
        analyses.append(clip.stem)
        if clip.stem == "b":
            b_analyse.set()
        if clip.stem == "c":
            raise MediaError("illisible")
        return parametres.lire()

    def encoder(clip: Path, parametres) -> Path:
        if clip.stem == "a":
            assert b_analyse.wait(10)
        encodes.append(clip.stem)
        return clip

    def creer(clip: Path, parametres) -> Path:
        repris.append(clip.stem)
        raise MediaError("illisible")

    monkeypatch.setattr(export, "analyser", analyser)
    monkeypatch.setattr(export, "encoder", encoder)
    monkeypatch.setattr(export, "creer_verticale", creer)
    file = export.FileExport()
    with file._verrou:  # Les quatre demandes arrivent avant le premier travail.
        file._attente = {nom: tmp_path / f"{nom}.mp4" for nom in "abcd"}
    file._travailler()

    assert analyses == ["a", "b", "c", "d"]
    assert encodes == ["a", "b", "d"] and repris == ["c"]
    assert file.etat("c", tmp_path / "c.mp4")["erreur"] == "illisible"
    assert file.etat("b", tmp_path / "b.mp4")["erreur"] is None


def test_un_reglage_change_apres_l_analyse_la_fait_refaire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refaits: list[str] = []
    monkeypatch.setattr(export, "analyser", lambda clip, parametres: {"ancien": True})
    monkeypatch.setattr(export, "encoder", lambda clip, parametres: pytest.fail("ancien"))
    monkeypatch.setattr(
        export, "creer_verticale", lambda clip, parametres: refaits.append(clip.stem)
    )
    file = export.FileExport()
    assert file.ajouter("a", tmp_path / "a.mp4")
    _attendre_la_fin(file)
    assert refaits == ["a"]
    assert file.etat("a", tmp_path / "a.mp4")["erreur"] is None
