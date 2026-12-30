"""Sauvegarde des données que Git ignore."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import zipfile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "clippah" / "outils" / "sauvegarder.py"
_spec = importlib.util.spec_from_file_location("sauvegarder", SCRIPT)
outil = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(outil)


@pytest.fixture
def projet(tmp_path: Path) -> Path:
    racine = tmp_path / "projet"
    for nom in (
        "choix.csv", "parametres/file_attente.json", "parametres/logo.png",
        "parametres/jeton.json", "parametres/file_attente.json.tmp",
        "clips/vod é/clip_01/clip_01.montage.json", "clips/vod é/clip_01/clip_01.mp4",
        "best_of/video.mp4", "archives/passation/PASSATION.md", "archives/release/gros.zip",
    ):
        (racine / nom).parent.mkdir(parents=True, exist_ok=True)
        (racine / nom).write_text(nom, encoding="utf-8")
    return racine


def test_garde_les_donnees_sans_video_ni_identifiant(projet: Path, tmp_path: Path) -> None:
    archive = outil.sauvegarder(projet, tmp_path / "copie")
    with zipfile.ZipFile(archive) as z:
        assert set(z.namelist()) == {
            "choix.csv", "parametres/file_attente.json", "parametres/logo.png",
            "clips/vod é/clip_01/clip_01.montage.json", "archives/passation/PASSATION.md",
        }
        assert z.read("choix.csv") == b"choix.csv"


def test_rien_de_neuf_puis_un_changement(projet: Path, tmp_path: Path) -> None:
    copie = tmp_path / "copie"
    archive = outil.sauvegarder(projet, copie)
    assert outil.sauvegarder(projet, copie) is None
    archive.write_bytes(b"abime")
    archive.rename(copie / f"{outil.PREFIXE}2000-01-01_000000.zip")
    assert outil.sauvegarder(projet, copie) is not None


def test_garde_les_plus_recentes(projet: Path, tmp_path: Path) -> None:
    copie = tmp_path / "copie"
    copie.mkdir()
    for jour in range(1, 5):
        (copie / f"{outil.PREFIXE}2000-01-0{jour}_000000.zip").write_bytes(b"")
    (copie / "photo.zip").write_bytes(b"")
    archive = outil.sauvegarder(projet, copie, gardees=2)
    assert {f.name for f in copie.iterdir()} == {
        "photo.zip", f"{outil.PREFIXE}2000-01-04_000000.zip", archive.name,
    }


def test_sans_choix_ne_touche_pas_aux_copies(projet: Path, tmp_path: Path) -> None:
    (projet / "choix.csv").unlink()
    with pytest.raises(RuntimeError):
        outil.sauvegarder(projet, tmp_path / "copie")
    assert not (tmp_path / "copie").exists()


def test_refuse_le_meme_disque_et_un_disque_absent(projet, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(outil, "PROJET", projet)
    assert outil.main([str(tmp_path / "copie")]) == 1
    assert "même disque" in capsys.readouterr().err
    assert outil.main([str(tmp_path / "absent" / "copie")]) == 1
    assert "branché" in capsys.readouterr().err
    assert outil.main([str(tmp_path / "copie"), "--meme-disque"]) == 0
