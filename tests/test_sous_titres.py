"""Tests de l'ajustement des sous-titres SRT."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sous_titres import (
    MAX_CAPTION_CHARS,
    MAX_DURATION_SECONDS,
    MAX_LINE_CHARS,
    MIN_DURATION_SECONDS,
    Caption,
    build_captions,
    captions_from_whisper_json,
    convert_json_file,
    format_srt,
    format_timestamp,
    split_sentences,
    wrap_two_lines,
)


def test_decoupage_aux_fins_de_phrases() -> None:
    assert split_sentences("Bonjour. Ca va ? Oui !") == [
        "Bonjour.",
        "Ca va ?",
        "Oui !",
    ]


def test_ligne_courte_tenue_sur_une_ligne() -> None:
    assert wrap_two_lines("C'est petit.") == ["C'est petit."]


def test_ligne_longue_coupee_en_deux_lignes_de_42_caracteres_max() -> None:
    text = "Tu veux juste tirer dessus la, tu veux juste tirer dessus la."

    lines = wrap_two_lines(text)

    assert len(lines) == 2
    assert all(len(line) <= MAX_LINE_CHARS for line in lines)
    assert " ".join(lines) == text


def test_texte_qui_ne_tient_pas_en_deux_lignes_est_decoupe() -> None:
    text = (
        "Je vais faire des live ou je fais des prompt de Claude, "
        "voila c'est bon, c'est bon,"
    )

    captions = build_captions([(0.0, 3.0, text)])

    assert len(captions) >= 2
    assert all(len(wrap_two_lines(caption.text)) <= 2 for caption in captions)
    assert " ".join(caption.text for caption in captions) == text


def test_phrase_longue_decoupee_en_sous_titres_lisibles() -> None:
    text = (
        "pourquoi il a pousse la balle quand ca frere je courais meme pas "
        "je courais meme pas il a juste pousse la balle comme un gol"
    )

    captions = build_captions([(10.32, 26.22, text)])

    assert len(captions) >= 2
    assert all(len(caption.text) <= MAX_CAPTION_CHARS for caption in captions)
    assert all(
        caption.end - caption.start <= MAX_DURATION_SECONDS + 1e-6
        for caption in captions
    )
    assert captions[0].start == pytest.approx(10.32)
    assert captions[-1].end == pytest.approx(26.22)
    for previous, current in zip(captions, captions[1:]):
        assert previous.end == pytest.approx(current.start)
    assert " ".join(caption.text for caption in captions) == text


def test_phrase_courte_sur_un_long_segment_n_a_pas_de_duree_nulle() -> None:
    captions = build_captions(
        [(0.0, 2.0, "- C'est le beau jeu. - Bah alors ca c'est beau ca.")]
    )

    assert len(captions) == 2
    assert all(caption.end > caption.start for caption in captions)
    assert captions[0].text == "- C'est le beau jeu."
    assert captions[1].text == "- Bah alors ca c'est beau ca."
    assert captions[0].end == pytest.approx(captions[1].start)


def test_timing_reparti_proportionnellement_dans_le_segment() -> None:
    captions = build_captions([(0.0, 5.0, "Court. Phrase un peu plus longue.")])

    assert len(captions) == 2
    assert captions[0].end > 0.0
    assert captions[0].end < captions[1].end
    assert captions[0].end == pytest.approx(
        5.0
        * len("Court.")
        / (len("Court.") + len("Phraseunpeupluslongue."))
    )


def test_fragment_trop_court_fusionne_avec_le_precedent() -> None:
    captions = build_captions(
        [
            (0.0, 2.0, "Une phrase normale"),
            (2.0, 2.3, "la"),
        ]
    )

    assert len(captions) == 1
    assert captions[0].start == 0.0
    assert captions[0].end == 2.3
    assert captions[0].text == "Une phrase normale la"
    assert captions[0].end - captions[0].start > MIN_DURATION_SECONDS


def test_format_srt() -> None:
    captions = [
        Caption(start=0.0, end=0.821, text="- C'est le beau jeu."),
        Caption(start=0.821, end=2.0, text="- Bah alors ca c'est beau ca."),
    ]

    srt = format_srt(captions)

    assert srt == (
        "1\n"
        "00:00:00,000 --> 00:00:00,821\n"
        "- C'est le beau jeu.\n"
        "\n"
        "2\n"
        "00:00:00,821 --> 00:00:02,000\n"
        "- Bah alors ca c'est beau ca.\n"
    )


def test_format_timestamp() -> None:
    assert format_timestamp(0.0) == "00:00:00,000"
    assert format_timestamp(65.4321) == "00:01:05,432"
    assert format_timestamp(3661.5) == "01:01:01,500"


def test_lecture_json_whisper_ignore_les_segments_vides_et_invalides() -> None:
    data = {
        "transcription": [
            {"offsets": {"from": 0, "to": 2000}, "text": " Bonjour."},
            {"offsets": {"from": 2000, "to": 2000}, "text": " zero."},
            {"offsets": {"from": 2000, "to": 3000}, "text": " "},
            {"offsets": {"from": 3000, "to": 4000}, "text": "[Musique]"},
            {"offsets": {"from": 4000, "to": 6000}, "text": " Au revoir."},
        ]
    }

    captions = captions_from_whisper_json(data)

    assert [caption.text for caption in captions] == ["Bonjour.", "Au revoir."]
    assert captions[0].start == 0.0
    assert captions[-1].end == 6.0


def test_conversion_fichier_json_en_srt_utf8(tmp_path: Path) -> None:
    json_path = tmp_path / "entree.json"
    srt_path = tmp_path / "sortie.srt"
    json_path.write_text(
        json.dumps(
            {
                "transcription": [
                    {
                        "offsets": {"from": 0, "to": 2000},
                        "text": " Déjà très bien. ",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    convert_json_file(json_path, srt_path)

    content = srt_path.read_text(encoding="utf-8")
    assert "Déjà très bien." in content
    assert "00:00:00,000 --> 00:00:02,000" in content
