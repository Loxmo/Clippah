"""Tests de la notation des clips (grille, demarrage, CSV)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from notation import (
    ClipInfo,
    ClipResult,
    ModelScore,
    collect_unique_clips,
    construire_requete,
    demarrage_note,
    longest_silence,
    note_sur_10,
    parse_srt,
    total_sur_50,
    write_results_csv,
)


def test_parse_srt_extrait_les_bornes() -> None:
    srt = (
        "1\n00:00:00,500 --> 00:00:02,000\nbonjour\n\n"
        "2\n00:00:02,000 --> 00:00:04,250\nsalut\n"
    )
    assert parse_srt(srt) == [(0.5, 2.0), (2.0, 4.25)]


def test_plus_long_silence_dans_la_fenetre_de_demarrage() -> None:
    cues = [(0.0, 5.0), (8.0, 9.0), (15.0, 25.0)]
    assert longest_silence(cues) == pytest.approx(6.0)


def test_plus_long_silence_sans_sous_titre_vaut_la_fenetre() -> None:
    assert longest_silence([]) == pytest.approx(20.0)


def test_plus_long_silence_fusionne_les_chevauchements() -> None:
    cues = [(0.0, 10.0), (5.0, 12.0), (12.5, 20.0)]
    assert longest_silence(cues) == pytest.approx(0.5)


def test_plus_long_silence_ignore_ce_qui_suit_la_fenetre() -> None:
    cues = [(0.0, 3.0), (22.0, 30.0)]
    assert longest_silence(cues) == pytest.approx(17.0)


def test_note_demarrage_lineaire_et_plancher() -> None:
    assert demarrage_note(0.0) == 5.0
    assert demarrage_note(6.38) == 1.81
    assert demarrage_note(10.0) == 0.0
    assert demarrage_note(14.0) == 0.0


def test_total_pondere_sur_50() -> None:
    total = total_sur_50(
        accroche=4,
        demarrage=3.5,
        autonomie=4,
        coherence=3,
        reaction=5,
        interet=2,
    )
    assert total == pytest.approx(38.0)
    assert note_sur_10(total) == pytest.approx(7.6)


def test_doublons_ecartes_et_series_conservees(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    series = {
        "vod1": [("clip_01.mp4", 10.0, 40.0, 12.0)],
        "vod2/standard": [
            ("clip_01.mp4", 827.0, 857.0, 29.15),
            ("clip_04.mp4", 1222.5, 1252.5, 30.34),
        ],
        "vod2/reparti": [
            ("clip_01.mp4", 827.0, 857.0, 29.15),
            ("clip_02.mp4", 1057.5, 1087.5, 21.87),
            ("clip_03.mp4", 1222.5, 1252.5, 30.34),
        ],
    }
    for serie, rows in series.items():
        dossier = racine / serie
        dossier.mkdir(parents=True)
        with (dossier / "clips.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["nom", "debut", "fin", "score"])
            writer.writerows(rows)
        for nom, *_ in rows:
            clip_id = Path(nom).stem
            (dossier / clip_id).mkdir()
            (dossier / clip_id / f"{clip_id}.txt").write_text(
                f"texte {serie} {clip_id}", encoding="utf-8"
            )
    clips = collect_unique_clips(racine)
    assert [(c.serie, c.clip) for c in clips] == [
        ("vod1", "clip_01"),
        ("vod2/standard", "clip_01"),
        ("vod2/standard", "clip_04"),
        ("vod2/reparti", "clip_02"),
    ]


def test_requete_temperature_zero_sans_thinking() -> None:
    clip = ClipInfo(
        vod="vod1",
        serie="vod1",
        clip="clip_01",
        folder=Path("clips/vod1/clip_01"),
        debut=0.0,
        fin=30.0,
        score=12.0,
        texte="un extrait",
        srt=Path("clips/vod1/clip_01/clip_01.srt"),
    )
    requete = construire_requete("qwen3.5:4b", clip, "contexte")
    assert requete["think"] is False
    assert requete["options"]["temperature"] == 0
    assert requete["format"]["required"] == [
        "accroche",
        "autonomie",
        "coherence",
        "reaction",
        "interet",
        "resume",
        "raison",
    ]
    assert "demarrage" not in requete["format"]["properties"]


def _resultat(note1: int, note2: int) -> ClipResult:
    clip = ClipInfo(
        vod="vod2",
        serie="vod2/standard",
        clip="clip_01",
        folder=Path("clips/vod2/standard/clip_01"),
        debut=827.0,
        fin=857.0,
        score=29.15,
        texte="texte",
        srt=Path("clips/vod2/standard/clip_01/clip_01.srt"),
    )
    s1 = ModelScore(note1, 3, 2, 4, 1, "resume\nsur deux lignes", "raison  un\npeu longue")
    s2 = ModelScore(note2, 3, 2, 4, 1, "resume 2", "raison 2")
    total1 = total_sur_50(
        accroche=note1, demarrage=4.0, autonomie=3, coherence=2, reaction=4, interet=1
    )
    total2 = total_sur_50(
        accroche=note2, demarrage=4.0, autonomie=3, coherence=2, reaction=4, interet=1
    )
    return ClipResult(
        clip=clip,
        silence_s=0.0,
        demarrage=4.0,
        run1=s1,
        run2=s2,
        total1=total1,
        total2=total2,
        note1=note_sur_10(total1),
        note2=note_sur_10(total2),
    )


def test_signalement_ecart_strictement_superieur_a_un_point() -> None:
    assert _resultat(4, 3).instable is False  # 0.4 pt d'ecart
    assert _resultat(5, 3).instable is False  # 0.8 pt d'ecart
    assert _resultat(5, 2).instable is True  # 1.2 pt d'ecart


def test_csv_une_ligne_par_clip_et_justification_sur_une_ligne(tmp_path: Path) -> None:
    sortie = tmp_path / "selection_notes.csv"
    write_results_csv(sortie, [_resultat(5, 2)])
    with sortie.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    ligne = rows[0]
    assert ligne["serie"] == "vod2/standard"
    assert ligne["clip"] == "clip_01"
    assert ligne["instable"] == "oui"
    assert ligne["justification_run1"] == "raison un peu longue"
    assert ligne["justification_run2"] == "raison 2"
    assert ligne["demarrage_note"] == "4.00"
    assert ligne["ecart_note10"] == "1.20"
