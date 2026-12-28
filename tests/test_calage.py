"""Tests du calage des sous-titres sur la voix."""

from __future__ import annotations

import json
from pathlib import Path
import wave

import pytest

import calage
from calage import CalageError, caler_fichiers, caler_segments, zones_du_segment
from sous_titres import MIN_DURATION_SECONDS


def _ecrire_wav(chemin: Path, *, frequence: int = 16000) -> None:
    with wave.open(str(chemin), "wb") as fichier:
        fichier.setnchannels(1)
        fichier.setsampwidth(2)
        fichier.setframerate(frequence)
        fichier.writeframes(b"\0\0" * frequence)


def test_texte_place_sur_la_parole_et_non_sur_le_silence() -> None:
    # Cas réel : whisper étale la phrase de 0 à 11,34 s, dite vers 10,8 s.
    captions = caler_segments([(0.0, 11.34, "Y'a un mec là")], [(10.8, 11.5)])

    assert [caption.text for caption in captions] == ["Y'a un mec là"]
    assert captions[0].start == pytest.approx(10.8)
    assert captions[0].end < 12.0


def test_texte_partage_de_part_et_d_autre_d_un_long_silence() -> None:
    captions = caler_segments(
        [(0.0, 10.0, "un deux trois quatre")], [(1.0, 2.0), (8.0, 9.0)]
    )

    assert " ".join(caption.text for caption in captions) == "un deux trois quatre"
    assert captions[0].start == pytest.approx(1.0)
    assert captions[0].end < 3.0
    assert captions[1].start == pytest.approx(8.0)


def test_fin_de_parole_du_segment_precedent_ignoree() -> None:
    # 22,9 à 23,1 s est la fin du mot précédent, pas le début de la phrase.
    assert zones_du_segment(22.92, 27.4, [(22.7, 23.1), (26.4, 27.5)]) == [
        (26.4, 27.4)
    ]


def test_segment_sans_parole_garde_son_debut_et_une_duree_de_lecture() -> None:
    captions = caler_segments([(5.0, 20.0, "Bonjour")], [])

    assert captions[0].start == 5.0
    assert MIN_DURATION_SECONDS <= captions[0].end - captions[0].start < 2.0


def test_aucun_mot_perdu_et_aucun_chevauchement() -> None:
    segments = [
        (0.0, 9.0, "T'as accès à mon compte ou quoi ?"),
        (9.0, 12.5, "Ouais"),
        (12.5, 13.8, "Pardon"),
    ]
    paroles = [(0.0, 0.6), (4.1, 5.5), (7.8, 8.8), (11.3, 13.9)]

    captions = caler_segments(segments, paroles)

    attendu = " ".join(texte for _, _, texte in segments)
    assert " ".join(caption.text for caption in captions) == attendu
    for precedent, suivant in zip(captions, captions[1:]):
        assert precedent.end <= suivant.start
    assert all(caption.end > caption.start for caption in captions)


def test_audio_illisible_laisse_le_srt_intact(tmp_path: Path) -> None:
    donnees = tmp_path / "clip_01.json"
    donnees.write_text(json.dumps({"transcription": []}), encoding="utf-8")
    wav = tmp_path / "clip_01.wav"
    wav.write_bytes(b"WAV")
    srt = tmp_path / "clip_01.srt"
    srt.write_text("avant", encoding="utf-8")

    with pytest.raises(CalageError, match="audio illisible"):
        caler_fichiers(donnees, wav, srt)
    assert srt.read_text(encoding="utf-8") == "avant"

    _ecrire_wav(wav, frequence=8000)
    with pytest.raises(CalageError, match="16 kHz"):
        caler_fichiers(donnees, wav, srt)
    assert srt.read_text(encoding="utf-8") == "avant"


def test_silence_sans_parole(tmp_path: Path) -> None:
    wav = tmp_path / "silence.wav"
    _ecrire_wav(wav)

    assert calage.detecter_parole(wav) == []


def test_recaler_dossier_conserve_le_premier_srt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "vod" / "clip_01"
    clip.mkdir(parents=True)
    (clip / "clip_01.mp4").write_bytes(b"VIDEO")
    (clip / "clip_01.srt").write_text("premier", encoding="utf-8")
    segment = {"text": "Salut", "offsets": {"from": 0, "to": 9000}}
    (clip / "clip_01.json").write_text(
        json.dumps({"transcription": [segment]}), encoding="utf-8"
    )
    monkeypatch.setattr(calage.shutil, "which", lambda nom: nom)
    monkeypatch.setattr(
        calage.subprocess,
        "run",
        lambda commande, **options: calage.subprocess.CompletedProcess(commande, 0),
    )
    monkeypatch.setattr(calage, "detecter_parole", lambda wav: [(8.0, 8.9)])

    assert calage.recaler_dossier(tmp_path) == 1
    assert calage.recaler_dossier(tmp_path) == 1

    origine = clip / "clip_01.origine.srt"
    assert origine.read_text(encoding="utf-8") == "premier"
    assert "00:00:08,000" in (clip / "clip_01.srt").read_text(encoding="utf-8")
    assert (clip / "clip_01.mp4").read_bytes() == b"VIDEO"
