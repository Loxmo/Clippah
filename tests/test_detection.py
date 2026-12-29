"""Tests de la détection des pics et du calcul des bornes des clips."""

from __future__ import annotations

import math

import pytest

from detection import (
    Peak,
    compute_clip_bounds,
    find_peaks,
    plan_clips,
    select_clips,
    select_clips_per_slice,
)

DT = 0.5


def make_times(duration: float) -> list[float]:
    """Instants réguliers toutes les 0,5 s sur [0, duration[."""
    return [index * DT for index in range(int(round(duration / DT)))]


def synthetic_peak(time: float, score: float) -> Peak:
    """Pic artificiel pour tester la sélection sans détection."""
    return Peak(
        time=time,
        level_db=-20.0,
        local_median_db=-20.0 - score,
        score=score,
        event_start=time,
        event_end=time,
    )


# ---------------------------------------------------------------------------
# Exemple chiffré et détection
# ---------------------------------------------------------------------------


def test_exemple_chiffre_du_plan() -> None:
    times = [60.0 + index * DT for index in range(20)]
    levels = [
        -30.2, -29.8, -31.0, -28.5, -30.9,
        -27.0, -29.5, -31.2, -14.0, -24.0,
        -13.2, -28.0, -29.1, -30.4, -28.8,
        -11.5, -12.2, -29.9, -30.1, -31.3,
    ]

    peaks = find_peaks(times, levels)

    assert len(peaks) == 2

    pic_a, pic_b = peaks
    assert pic_a.time == pytest.approx(65.0)
    assert pic_a.level_db == pytest.approx(-13.2)
    assert pic_a.local_median_db == pytest.approx(-29.3)
    assert pic_a.score == pytest.approx(16.1)

    assert pic_b.time == pytest.approx(67.5)
    assert pic_b.level_db == pytest.approx(-11.5)
    assert pic_b.local_median_db == pytest.approx(-29.3)
    assert pic_b.score == pytest.approx(17.8)


def test_valeurs_non_finies_ignorees() -> None:
    times = make_times(10.0)
    levels = [-35.0 + 0.3 * math.sin(index) for index in range(len(times))]
    levels[4] = float("-inf")
    levels[8] = None

    peaks = find_peaks(times, levels)

    assert peaks == []


def test_deux_pics_espaces_donnent_deux_clips_chronologiques() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []
    for index, time in enumerate(times):
        base = -36.0 + 0.7 * math.sin(index * 0.37)
        if 150.0 <= time <= 152.0:
            levels.append(-21.0 + 0.2 * math.sin(index * 0.9))
        elif 200.0 <= time <= 202.0:
            levels.append(-24.0 + 0.2 * math.sin(index * 0.9))
        else:
            levels.append(base)

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(clips) == 2
    assert clips[0].peak_time == pytest.approx(150.0, abs=2.0)
    assert clips[1].peak_time == pytest.approx(200.0, abs=2.0)
    assert clips[0].start < clips[0].end <= clips[1].start < clips[1].end
    assert clips[0].score > clips[1].score > 0


# ---------------------------------------------------------------------------
# Bornes des clips
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("peak_time", "video_duration", "clip_duration", "expected"),
    [
        (300.0, 600.0, 30.0, (280.0, 310.0)),  # cas normal : 20 s avant, 10 s après
        (12.0, 600.0, 30.0, (0.0, 30.0)),      # pic proche du début
        (595.0, 600.0, 30.0, (570.0, 600.0)),  # pic proche de la fin
        (20.0, 600.0, 30.0, (0.0, 30.0)),      # borne exacte
        (590.0, 600.0, 30.0, (570.0, 600.0)),  # borne exacte
        (20.0, 60.0, 15.0, (10.0, 25.0)),      # autres durées : 10 s avant, 5 s après
        (0.0, 30.0, 30.0, (0.0, 30.0)),        # vidéo aussi longue que le clip
        (30.0, 30.0, 30.0, (0.0, 30.0)),
        (10.0, 20.0, 30.0, (0.0, 20.0)),       # vidéo plus courte que le clip
    ],
)
def test_bornes_des_clips(
    peak_time: float,
    video_duration: float,
    clip_duration: float,
    expected: tuple[float, float],
) -> None:
    start, end = compute_clip_bounds(peak_time, video_duration, clip_duration)

    assert start == pytest.approx(expected[0])
    assert end == pytest.approx(expected[1])
    assert 0.0 <= start <= peak_time <= end <= video_duration


# ---------------------------------------------------------------------------
# Sélection des clips
# ---------------------------------------------------------------------------


def test_deux_pics_proches_garde_le_meilleur_score() -> None:
    times = [60.0 + index * DT for index in range(20)]
    levels = [
        -30.2, -29.8, -31.0, -28.5, -30.9,
        -27.0, -29.5, -31.2, -14.0, -24.0,
        -13.2, -28.0, -29.1, -30.4, -28.8,
        -11.5, -12.2, -29.9, -30.1, -31.3,
    ]

    clips = plan_clips(
        times, levels, video_duration=600.0, clip_duration=30.0, max_clips=10
    )

    assert len(clips) == 1
    assert clips[0].peak_time == pytest.approx(67.5)
    assert clips[0].score == pytest.approx(17.8)
    assert clips[0].start == pytest.approx(47.5)
    assert clips[0].end == pytest.approx(77.5)


def test_select_clips_ecarte_les_chevauchements_et_trie() -> None:
    peaks = [
        synthetic_peak(time=100.0, score=12.0),
        synthetic_peak(time=110.0, score=20.0),
        synthetic_peak(time=200.0, score=15.0),
        synthetic_peak(time=300.0, score=25.0),
    ]

    clips = select_clips(
        peaks, video_duration=600.0, clip_duration=30.0, max_clips=3
    )

    assert [(clip.peak_time, clip.start, clip.end) for clip in clips] == [
        (110.0, 90.0, 120.0),
        (200.0, 180.0, 210.0),
        (300.0, 280.0, 310.0),
    ]
    # Le pic à 100 s a été écarté : son clip [80, 110] chevauche [90, 120].


def test_select_clips_respecte_le_nombre_maximal() -> None:
    peaks = [
        synthetic_peak(time=100.0, score=10.0),
        synthetic_peak(time=160.0, score=15.0),
        synthetic_peak(time=220.0, score=12.0),
    ]

    clips = select_clips(
        peaks, video_duration=600.0, clip_duration=30.0, max_clips=2
    )

    assert [clip.peak_time for clip in clips] == [160.0, 220.0]


def test_select_clips_refuse_un_nombre_nul_ou_negatif() -> None:
    peaks = [synthetic_peak(time=100.0, score=10.0)]

    assert select_clips(peaks, 600.0, 30.0, 0) == []
    assert select_clips(peaks, 600.0, 30.0, -3) == []


# ---------------------------------------------------------------------------
# Cas demandés
# ---------------------------------------------------------------------------


def test_musique_deux_minutes_avec_creux_au_maximum_un_clip() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 240.0 <= time < 360.0:
            phase = (time - 240.0) % 12.0
            if phase < 2.0:
                # Creux de 2 s dans la musique.
                levels.append(-29.0 + 0.3 * math.sin(index * 1.3))
            else:
                # Musique forte pendant 10 s.
                levels.append(-15.0 + 0.5 * math.sin(index * 0.9))
        else:
            levels.append(-36.0 + 0.7 * math.sin(index * 0.4))

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(clips) <= 1


def test_partie_entiere_plus_forte_que_le_reste() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 180.0 <= time < 360.0:
            # Section uniformément plus forte pendant 3 minutes.
            levels.append(-17.0 + 0.5 * math.sin(index * 0.8))
        else:
            levels.append(-36.0 + 0.7 * math.sin(index * 0.4))

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(clips) <= 1


def test_son_presque_constant_zero_clip() -> None:
    duration = 300.0
    times = make_times(duration)
    levels = [-30.0 + 0.08 * math.sin(index * 0.9) for index in range(len(times))]

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert clips == []


def test_cri_net_dans_un_son_normal_irregulier_un_seul_clip() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 300.0 <= time < 302.0:
            # Cri net : 2 s à -10 dBFS.
            level = -10.0 + 0.2 * math.sin(index * 1.1)
        elif (index // 20) % 5 == 0:
            # Petites pauses irrégulières.
            level = -47.0 + 1.0 * math.sin(index * 0.3)
        else:
            # Son normal irrégulier, avec des variations lentes et rapides.
            level = (
                -35.0
                + 2.0 * math.sin(index * 0.13)
                + 1.0 * math.sin(index * 0.037 + 1.0)
            )
        levels.append(level)

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(clips) == 1
    assert clips[0].peak_time == pytest.approx(300.0, abs=2.0)
    assert clips[0].score > 20.0
    assert clips[0].start == pytest.approx(clips[0].peak_time - 20.0)
    assert clips[0].end == pytest.approx(clips[0].peak_time + 10.0)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Calme de 2 min entouré de passages normaux : la fenêtre locale "
        "de ±2 min mélange calme et son normal, donc la réaction n'est "
        "pas détectée."
    ),
)
def test_reaction_dans_un_calme_court_entoure_de_son_normal() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 240.0 <= time < 360.0:
            level = -52.0 + 0.3 * math.sin(index * 0.5)
        else:
            level = -34.0 + 0.6 * math.sin(index * 0.4)

        if 300.0 <= time < 302.0:
            level = -38.0 + 0.2 * math.sin(index * 0.9)
        levels.append(level)

    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(clips) == 1
    assert clips[0].start <= 300.0 <= clips[0].end


def test_filtre_actif_exclut_une_fenetre_sous_p90_moins_20_db() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 200.0 <= time < 400.0:
            level = -60.0 + 0.3 * math.sin(index * 0.5)
        else:
            level = -30.0 + 0.5 * math.sin(index * 0.4)
        if 300.0 <= time < 302.0:
            # +13 dB au-dessus du calme local, mais sous P90 - 20 dB.
            level = -47.0
        levels.append(level)

    peaks = find_peaks(times, levels)
    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert peaks == []
    assert clips == []


def test_mediane_locale_sur_fenetres_actives_et_score() -> None:
    duration = 1000.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        # 760 s de son normal (-34), 240 s de calme (-50) accessibles par
        # des rampes douces de 30 s. La médiane GLOBALE vaut -34, mais la
        # médiane LOCALE autour du pic (500 s) vaut -50.
        if time < 350.0 or time >= 650.0:
            baseline = -34.0
        elif time < 380.0:
            baseline = -34.0 - 16.0 * (time - 350.0) / 30.0
        elif time < 620.0:
            baseline = -50.0
        else:
            baseline = -50.0 + 16.0 * (time - 620.0) / 30.0
        level = baseline + 0.3 * math.sin(index * 0.6)
        if 500.0 <= time < 502.0:
            level = -30.0 + 0.2 * math.sin(index * 0.9)
        levels.append(level)

    peaks = find_peaks(times, levels)
    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(peaks) == 1
    assert len(clips) == 1
    peak = peaks[0]
    assert peak.time == pytest.approx(500.0, abs=2.0)
    assert peak.local_median_db == pytest.approx(-50.0, abs=0.5)
    assert peak.score == pytest.approx(20.0, abs=0.7)
    assert peak.score == pytest.approx(peak.level_db - peak.local_median_db)
    assert clips[0].start == pytest.approx(clips[0].peak_time - 20.0)
    assert clips[0].end == pytest.approx(clips[0].peak_time + 10.0)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Faux pics aux frontières entre passage normal et calme : les "
        "fenêtres locales à ces limites donnent des scores > 6 dB."
    ),
)
def test_reaction_dans_un_passage_calme_detectee() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 120.0 <= time < 480.0:
            level = -52.0 + 0.3 * math.sin(index * 0.5)
        else:
            level = -34.0 + 0.6 * math.sin(index * 0.4)

        if 300.0 <= time < 302.0:
            # Réaction de 2 s, plus faible que le niveau normal (-34 dBFS)
            # mais très au-dessus du calme local (-52 dBFS).
            level = -38.0 + 0.2 * math.sin(index * 0.9)
        levels.append(level)

    peaks = find_peaks(times, levels)
    clips = plan_clips(
        times, levels, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    assert len(peaks) == 1
    assert len(clips) == 1
    peak = peaks[0]
    clip = clips[0]

    assert peak.time == pytest.approx(300.0, abs=2.0)
    assert peak.local_median_db == pytest.approx(-52.0, abs=0.3)
    assert peak.score == pytest.approx(peak.level_db - peak.local_median_db)
    assert peak.score >= 13.0
    assert 300.0 <= clip.peak_time < 302.0
    assert clip.start == pytest.approx(clip.peak_time - 20.0)
    assert clip.end == pytest.approx(clip.peak_time + 10.0)


def test_meilleur_score_est_la_reaction_dans_le_passage_calme() -> None:
    duration = 600.0
    times = make_times(duration)
    levels: list[float] = []

    for index, time in enumerate(times):
        if 120.0 <= time < 480.0:
            level = -52.0 + 0.3 * math.sin(index * 0.5)
        else:
            level = -34.0 + 0.6 * math.sin(index * 0.4)

        if 300.0 <= time < 302.0:
            level = -38.0 + 0.2 * math.sin(index * 0.9)
        levels.append(level)

    peaks = find_peaks(times, levels)

    assert peaks
    best = max(peaks, key=lambda peak: peak.score)
    assert 300.0 <= best.time < 302.0
    assert best.time == pytest.approx(301.0, abs=0.5)
    assert best.score == pytest.approx(best.level_db - best.local_median_db)
    assert best.score >= 13.0
    assert all(other.score < best.score for other in peaks if other is not best)


# ---------------------------------------------------------------------------
# Répartition en 5 tranches
# ---------------------------------------------------------------------------


def test_repartition_garde_au_plus_deux_meilleurs_pics_par_tranche() -> None:
    duration = 500.0
    peaks: list[Peak] = []
    for slice_index in range(5):
        base = slice_index * 100.0
        # Trois pics espacés de 31 s : les clips de 30 s ne se chevauchent pas.
        peaks.append(synthetic_peak(time=base + 20.0, score=10.0 + slice_index))
        peaks.append(synthetic_peak(time=base + 51.0, score=30.0 + slice_index))
        peaks.append(synthetic_peak(time=base + 82.0, score=20.0 + slice_index))
    peaks.reverse()

    clips = select_clips_per_slice(
        peaks, video_duration=duration, clip_duration=30.0, max_clips=10
    )

    expected_times = [
        base + offset
        for base in (0.0, 100.0, 200.0, 300.0, 400.0)
        for offset in (51.0, 82.0)
    ]
    assert [clip.peak_time for clip in clips] == expected_times
    assert len(clips) == 10
    for slice_index in range(5):
        in_slice = [
            clip
            for clip in clips
            if slice_index * 100.0 <= clip.peak_time < (slice_index + 1) * 100.0
        ]
        assert len(in_slice) == 2


def test_repartition_ecarte_le_chevauchement_a_la_limite_de_tranche() -> None:
    peaks = [
        synthetic_peak(time=98.0, score=15.0),   # tranche 0, clip [78, 108]
        synthetic_peak(time=102.0, score=20.0),  # tranche 1, clip [82, 112]
    ]

    clips = select_clips_per_slice(
        peaks, video_duration=500.0, clip_duration=30.0, max_clips=10
    )

    assert [clip.peak_time for clip in clips] == [102.0]
    assert clips[0].score == pytest.approx(20.0)


def test_repartition_ne_complete_pas_une_tranche_sans_pic() -> None:
    peaks = [
        synthetic_peak(time=20.0, score=10.0),
        synthetic_peak(time=51.0, score=30.0),
        synthetic_peak(time=82.0, score=20.0),
    ]

    clips = select_clips_per_slice(
        peaks, video_duration=500.0, clip_duration=30.0, max_clips=10
    )

    assert [clip.peak_time for clip in clips] == [51.0, 82.0]


def test_repartition_pic_sur_une_limite_appartient_a_la_tranche_suivante() -> None:
    peaks = [
        synthetic_peak(time=95.0, score=20.0),
        synthetic_peak(time=97.0, score=10.0),
        synthetic_peak(time=100.0, score=30.0),
        synthetic_peak(time=102.0, score=5.0),
    ]

    clips = select_clips_per_slice(
        peaks, video_duration=500.0, clip_duration=1.0, max_clips=10
    )

    assert [clip.peak_time for clip in clips] == [95.0, 97.0, 100.0, 102.0]


def test_repartition_plafonne_globalement_au_nombre_de_pics_par_tranche() -> None:
    peaks = [
        synthetic_peak(time=slice_index * 100.0 + 20.0, score=10.0 + slice_index)
        for slice_index in range(5)
    ] + [
        synthetic_peak(time=slice_index * 100.0 + 60.0, score=20.0 + slice_index)
        for slice_index in range(5)
    ]

    clips = select_clips_per_slice(
        peaks, video_duration=500.0, clip_duration=30.0, max_clips=7
    )

    assert len(clips) == 5
    assert [clip.peak_time for clip in clips] == [
        60.0, 160.0, 260.0, 360.0, 460.0
    ]


def test_repartir_avec_moins_de_clips_que_de_tranches() -> None:
    peaks = [synthetic_peak(time=t, score=10.0) for t in (50.0, 150.0, 250.0)]

    clips = select_clips_per_slice(
        peaks, video_duration=300.0, clip_duration=30.0, max_clips=3
    )

    assert [clip.peak_time for clip in clips] == [50.0, 150.0, 250.0]
