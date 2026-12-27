"""Tests du filtre de souffle micro sur la fenêtre d'un pic."""

from __future__ import annotations

import numpy as np
import pytest

from detection import Peak
from souffle import (
    SAMPLE_RATE,
    WINDOW_SAMPLES,
    is_souffle_window,
    split_souffle_peaks,
    window_metrics,
)

TIMES = np.arange(WINDOW_SAMPLES) / SAMPLE_RATE


def tone(frequency: float, amplitude: float = 0.2) -> np.ndarray:
    return amplitude * np.sin(2.0 * np.pi * frequency * TIMES)


def synthetic_peak(time: float, score: float = 10.0) -> Peak:
    return Peak(
        time=time,
        level_db=-10.0,
        local_median_db=-10.0 - score,
        score=score,
        event_start=time,
        event_end=time,
    )


def test_bruit_tres_grave_est_un_souffle() -> None:
    window = tone(50.0)

    centroid, high_ratio, _total = window_metrics(window)

    assert centroid < 80.0
    assert high_ratio < 0.06
    assert is_souffle_window(window) is True


def test_son_aigu_n_est_pas_un_souffle() -> None:
    window = tone(440.0)

    assert is_souffle_window(window) is False


def test_son_grave_avec_assez_d_energie_au_dessus_de_250_hz_n_est_pas_un_souffle() -> None:
    # 50 Hz domine (centroide < 80 Hz) mais 300 Hz apporte plus de 6 % de
    # l'energie : le critere de souffle ne doit pas se declencher.
    window = tone(50.0) + tone(300.0, amplitude=0.06)

    centroid, high_ratio, _total = window_metrics(window)

    assert centroid < 80.0
    assert high_ratio >= 0.06
    assert is_souffle_window(window) is False


def test_offset_continu_ignore_grace_au_retrait_de_la_moyenne() -> None:
    window = np.full(WINDOW_SAMPLES, 0.5) + tone(50.0)

    assert is_souffle_window(window) is True


def test_silence_n_est_pas_un_souffle() -> None:
    assert is_souffle_window(np.zeros(WINDOW_SAMPLES)) is False


def test_split_souffle_peaks_separe_et_conserve_l_ordre() -> None:
    audio = np.zeros(SAMPLE_RATE * 4, dtype=np.float32)
    times = [0.5, 1.0, 2.0]
    for time in times:
        start = int(round(time * SAMPLE_RATE))
        audio[start : start + WINDOW_SAMPLES] = tone(50.0)
    start = int(round(1.5 * SAMPLE_RATE))
    audio[start : start + WINDOW_SAMPLES] = tone(440.0)
    peaks = [
        synthetic_peak(time=0.5, score=1.0),
        synthetic_peak(time=1.0, score=2.0),
        synthetic_peak(time=1.5, score=3.0),
        synthetic_peak(time=2.0, score=4.0),
    ]

    kept, removed = split_souffle_peaks(peaks, audio)

    assert [peak.time for peak in kept] == pytest.approx([1.5])
    assert [peak.time for peak in removed] == pytest.approx([0.5, 1.0, 2.0])
    assert [peak.score for peak in kept] == pytest.approx([3.0])
    assert [peak.score for peak in removed] == pytest.approx([1.0, 2.0, 4.0])
