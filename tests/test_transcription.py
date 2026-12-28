"""Tests de la transcription automatique des clips."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import sous_titres
import transcription
from transcription import TranscriptionError, transcrire_clips


def _preparer_clip(tmp_path: Path, clip_id: str = "clip_01") -> tuple[Path, Path]:
    dossier = tmp_path / "serie"
    clip_dir = dossier / clip_id
    clip_dir.mkdir(parents=True)
    (clip_dir / f"{clip_id}.mp4").write_bytes(b"FAKE-VIDEO")
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        f"{clip_id}.mp4,60.000,90.000,80.000,12.50\n",
        encoding="utf-8",
    )
    return dossier, clip_dir


def _outils(tmp_path: Path) -> dict[str, Path | str]:
    whisper = tmp_path / "whisper-cli.exe"
    whisper.write_bytes(b"")
    modele = tmp_path / "ggml-large-v3-turbo.bin"
    modele.write_bytes(b"")
    return {
        "whisper_cli": whisper,
        "modele": modele,
        "ffmpeg": "ffmpeg-test",
        "python": "python-test",
        "script_sous_titres": Path(transcription.__file__).with_name(
            "sous_titres.py"
        ),
    }


def _installer_faux_run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    echec: str | None = None,
    omettre_json: bool = False,
):
    appels: list[tuple[list[str], dict]] = []

    def faux_run(commande, **kwargs):
        commande = list(commande)
        appels.append((commande, dict(kwargs)))
        if "-vn" in commande and "-ar" in commande:
            if echec == "ffmpeg":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="ffmpeg boum\n"
                )
            Path(commande[-1]).write_bytes(b"WAV")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "-ojf" in commande:
            if echec == "whisper":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="whisper boum\n"
                )
            base = commande[commande.index("-of") + 1]
            if not omettre_json:
                Path(f"{base}.json").write_text(
                    json.dumps(
                        {
                            "transcription": [
                                {
                                    "text": "Bonjour tout le monde.",
                                    "offsets": {"from": 0, "to": 2000},
                                }
                            ]
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                Path(f"{base}.txt").write_text(
                    "Bonjour tout le monde.\n", encoding="utf-8"
                )
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if str(commande[1]).endswith("sous_titres.py"):
            if echec == "sous_titres":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="srt boum\n"
                )
            sous_titres.convert_json_file(commande[2], commande[3])
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"commande inattendue : {commande}")

    monkeypatch.setattr(transcription.subprocess, "run", faux_run)
    return appels


def test_transcrire_clips_utilise_les_memes_reglages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    outils = _outils(tmp_path)
    appels = _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **outils)

    assert nombre == 1
    assert len(appels) == 3
    commande_ffmpeg, kwargs_ffmpeg = appels[0]
    assert commande_ffmpeg[:3] == ["ffmpeg-test", "-y", "-i"]
    assert commande_ffmpeg[3] == str(clip_dir / "clip_01.mp4")
    assert "-vn" in commande_ffmpeg
    assert commande_ffmpeg[commande_ffmpeg.index("-ac") + 1] == "1"
    assert commande_ffmpeg[commande_ffmpeg.index("-ar") + 1] == "16000"
    assert commande_ffmpeg[-1].endswith("clip_01.wav")

    commande_whisper, kwargs_whisper = appels[1]
    assert commande_whisper[0] == str(outils["whisper_cli"])
    assert commande_whisper[commande_whisper.index("-m") + 1] == str(
        outils["modele"]
    )
    assert commande_whisper[commande_whisper.index("-f") + 1].endswith(
        "clip_01.wav"
    )
    assert commande_whisper[commande_whisper.index("-l") + 1] == "fr"
    assert "-ojf" in commande_whisper
    assert "-otxt" in commande_whisper
    assert commande_whisper[commande_whisper.index("-of") + 1] == str(
        clip_dir / "clip_01"
    )

    commande_srt, kwargs_srt = appels[2]
    assert commande_srt == [
        "python-test",
        str(outils["script_sous_titres"]),
        str(clip_dir / "clip_01.json"),
        str(clip_dir / "clip_01.srt"),
    ]
    for kwargs in (kwargs_ffmpeg, kwargs_whisper, kwargs_srt):
        assert kwargs["shell"] is False
        assert kwargs["env"]["PYTHONUTF8"] == "1"
        assert kwargs["capture_output"] is True
        assert kwargs["encoding"] == "utf-8"

    assert (clip_dir / "clip_01.json").is_file()
    assert (clip_dir / "clip_01.txt").is_file()
    srt = (clip_dir / "clip_01.srt").read_text(encoding="utf-8")
    assert "Bonjour tout le monde." in srt
    assert "-->" in srt


def test_transcription_remplit_un_dossier_existant_sans_modifier_la_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    video = clip_dir / "clip_01.mp4"
    avant = video.read_bytes()
    _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **_outils(tmp_path))

    assert nombre == 1
    assert video.read_bytes() == avant
    srt = clip_dir / "clip_01.srt"
    assert srt.is_file()
    assert "Bonjour tout le monde." in srt.read_text(encoding="utf-8")


def test_transcrire_plusieurs_clips_dans_l_ordre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = tmp_path / "serie"
    for clip_id in ("clip_01", "clip_02"):
        clip_dir = dossier / clip_id
        clip_dir.mkdir(parents=True)
        (clip_dir / f"{clip_id}.mp4").write_bytes(b"FAKE")
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        "clip_01.mp4,60.000,90.000,80.000,12.50\n"
        "clip_02.mp4,100.000,130.000,120.000,11.00\n",
        encoding="utf-8",
    )
    _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **_outils(tmp_path))

    assert nombre == 2
    for clip_id in ("clip_01", "clip_02"):
        dossier_clip = dossier / clip_id
        assert (dossier_clip / f"{clip_id}.json").is_file()
        assert (dossier_clip / f"{clip_id}.txt").is_file()
        assert (dossier_clip / f"{clip_id}.srt").is_file()


@pytest.mark.parametrize(
    ("echec", "attendu"),
    [
        ("ffmpeg", "Extraction audio de clip_01"),
        ("whisper", "Transcription de clip_01"),
        ("sous_titres", "Ajustement des sous-titres de clip_01"),
    ],
)
def test_echec_transcription_conserve_le_clip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    echec: str,
    attendu: str,
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    _installer_faux_run(monkeypatch, echec=echec)

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **_outils(tmp_path))

    assert attendu in str(excinfo.value)
    assert "boum" in str(excinfo.value)
    assert (clip_dir / "clip_01.mp4").read_bytes() == b"FAKE-VIDEO"
    assert not (clip_dir / "clip_01.srt").exists()
    if echec == "sous_titres":
        assert (clip_dir / "clip_01.json").is_file()
        assert (clip_dir / "clip_01.txt").is_file()


def test_json_absent_est_signale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    _installer_faux_run(monkeypatch, omettre_json=True)

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **_outils(tmp_path))

    assert "fichier JSON absent" in str(excinfo.value)
    assert (clip_dir / "clip_01.mp4").is_file()
    assert not (clip_dir / "clip_01.srt").exists()


def test_outil_ou_modele_manquant_est_signale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, _ = _preparer_clip(tmp_path)
    outils = _outils(tmp_path)
    appels = _installer_faux_run(monkeypatch)
    modele_absent = tmp_path / "absent.bin"

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **{**outils, "modele": modele_absent})

    assert "modèle whisper introuvable" in str(excinfo.value)
    assert appels == []

    with pytest.raises(TranscriptionError):
        transcrire_clips(tmp_path / "sans_serie", **outils)
