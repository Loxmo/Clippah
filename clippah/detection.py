"""Détection des pics sonores et calcul des bornes des clips.

Ce module est volontairement indépendant de FFmpeg : il travaille sur une
série de niveaux en dBFS et des instants en secondes. Toute la logique de
décision est donc testable sans vidéo.

Règle de détection :
  1. P90 est calculé sur toutes les valeurs finies.
  2. Une fenêtre est active si son niveau dépasse P90 - 20 dB.
  3. Pour chaque fenêtre active, la médiane locale est calculée sur les
     fenêtres actives situées à ±2 minutes.
  4. La fenêtre est chaude si elle dépasse cette médiane locale d'au moins
     6 dB.
  5. Le score d'un pic est son niveau moins la médiane locale.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
import math

# --- Constantes de détection (à modifier ici si besoin) ---
ACTIVE_FILTER_MARGIN_DB = 20.0
"""Une fenêtre est active si son niveau dépasse P90 - 20 dB."""

LOCAL_HALF_WINDOW_SECONDS = 120.0
"""Demi-fenêtre glissante : 2 minutes avant et 2 minutes après chaque valeur."""

MIN_EXCESS_ABOVE_MEDIAN_DB = 6.0
"""Une fenêtre chaude doit dépasser la médiane locale d'au moins 6 dB."""

MAX_UNHOT_GAP_FRAMES = 1
"""Nombre maximal de fenêtres non chaudes tolérées dans un même événement."""

# --- Constantes de placement ---
BEFORE_RATIO = 2.0 / 3.0
"""Part du clip avant le pic : 20 s avant et 10 s après pour 30 s."""

_EPSILON = 1e-9


@dataclass(frozen=True)
class Peak:
    """Un pic candidat détecté dans la série de niveaux."""

    time: float
    level_db: float
    local_median_db: float
    score: float
    event_start: float
    event_end: float


@dataclass(frozen=True)
class Clip:
    """Un clip retenu, avec ses bornes définitives dans la VOD."""

    start: float
    end: float
    peak_time: float
    score: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def _median_sorted(values: Sequence[float]) -> float:
    """Médiane d'une liste déjà triée et non vide."""
    count = len(values)
    middle = count // 2
    if count % 2 == 1:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2.0


def _percentile_sorted(values: Sequence[float], fraction: float) -> float:
    """Quantile d'une liste triée, par interpolation linéaire."""
    if not values:
        raise ValueError("liste vide")
    position = (len(values) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return values[lower]
    weight = position - lower
    return values[lower] * (1.0 - weight) + values[upper] * weight


def _active_and_local_medians(
    times: Sequence[float],
    levels: Sequence[float | None],
    half_window_seconds: float,
    active_filter_margin_db: float,
) -> tuple[list[bool], list[float | None]]:
    """Applique le filtre actif et calcule les médianes locales.

    Seules les valeurs finies (temps et niveau) participent au P90. Les
    fenêtres dont le niveau est strictement supérieur à P90 - marge sont
    actives. Pour chaque fenêtre active, la médiane locale est calculée
    uniquement sur les fenêtres actives situées dans ± demi-fenêtre.
    """
    count = len(times)
    finite_points: list[tuple[float, float, int]] = []
    for index, (time, level) in enumerate(zip(times, levels)):
        if level is None:
            continue
        level_float = float(level)
        time_float = float(time)
        if not (math.isfinite(level_float) and math.isfinite(time_float)):
            continue
        finite_points.append((time_float, level_float, index))

    active_mask = [False] * count
    medians: list[float | None] = [None] * count
    if not finite_points:
        return active_mask, medians

    finite_points.sort(key=lambda point: point[0])
    sorted_levels = sorted(point[1] for point in finite_points)
    p90 = _percentile_sorted(sorted_levels, 0.90)
    active_threshold = p90 - active_filter_margin_db

    active_points = [
        point for point in finite_points if point[1] > active_threshold
    ]
    if not active_points:
        return active_mask, medians

    active_times = [point[0] for point in active_points]
    active_levels = [point[1] for point in active_points]

    for position, (time, _level, original_index) in enumerate(active_points):
        active_mask[original_index] = True
        left = bisect_left(
            active_times, time - half_window_seconds - _EPSILON
        )
        right = bisect_right(
            active_times, time + half_window_seconds + _EPSILON
        )
        # La fenêtre courante fait toujours partie de son propre voisinage.
        if not (left <= position < right):
            left = min(left, position)
            right = max(right, position + 1)
        window = sorted(active_levels[left:right])
        medians[original_index] = _median_sorted(window)

    return active_mask, medians


def hot_windows(
    times: Sequence[float],
    levels: Sequence[float | None],
    *,
    half_window_seconds: float = LOCAL_HALF_WINDOW_SECONDS,
    min_excess_db: float = MIN_EXCESS_ABOVE_MEDIAN_DB,
    active_filter_margin_db: float = ACTIVE_FILTER_MARGIN_DB,
) -> list[bool]:
    """Indique, pour chaque fenêtre, si elle est chaude.

    Une fenêtre est chaude si elle est active et si son niveau dépasse la
    médiane locale des fenêtres actives d'au moins ``min_excess_db`` dB.
    """
    if len(times) != len(levels):
        raise ValueError("times et levels doivent avoir la même longueur")

    active_mask, medians = _active_and_local_medians(
        times, levels, half_window_seconds, active_filter_margin_db
    )

    hot = [False] * len(times)
    for index, level in enumerate(levels):
        if not active_mask[index]:
            continue
        median = medians[index]
        if median is None:
            continue
        if float(level) - median >= min_excess_db - _EPSILON:
            hot[index] = True
    return hot


def find_peaks(
    times: Sequence[float],
    levels: Sequence[float | None],
    *,
    half_window_seconds: float = LOCAL_HALF_WINDOW_SECONDS,
    min_excess_db: float = MIN_EXCESS_ABOVE_MEDIAN_DB,
    max_gap_frames: int = MAX_UNHOT_GAP_FRAMES,
    active_filter_margin_db: float = ACTIVE_FILTER_MARGIN_DB,
) -> list[Peak]:
    """Détecte les pics sonores, triés par instant croissant.

    Les fenêtres chaudes consécutives forment un événement. Un trou d'au plus
    ``max_gap_frames`` fenêtres non chaudes est fusionné dans l'événement.
    Chaque événement donne un seul pic : la fenêtre la plus forte.
    Le score est ``niveau du pic - médiane locale``.
    """
    if len(times) != len(levels):
        raise ValueError("times et levels doivent avoir la même longueur")
    if max_gap_frames < 0:
        raise ValueError("max_gap_frames doit être positif ou nul")

    count = len(times)
    active_mask, medians = _active_and_local_medians(
        times, levels, half_window_seconds, active_filter_margin_db
    )

    hot = [False] * count
    for index, level in enumerate(levels):
        if not active_mask[index]:
            continue
        median = medians[index]
        if median is None:
            continue
        if float(level) - median >= min_excess_db - _EPSILON:
            hot[index] = True

    peaks: list[Peak] = []
    index = 0
    while index < count:
        if not hot[index]:
            index += 1
            continue

        event_start = index
        last_hot = index
        cursor = index

        while cursor + 1 < count:
            if hot[cursor + 1]:
                cursor += 1
                last_hot = cursor
                continue

            gap_start = cursor + 1
            gap_end = gap_start
            while (
                gap_end < count
                and not hot[gap_end]
                and gap_end - gap_start <= max_gap_frames
            ):
                gap_end += 1

            gap_length = gap_end - gap_start
            if (
                gap_end < count
                and hot[gap_end]
                and gap_length <= max_gap_frames
            ):
                cursor = gap_end
                last_hot = cursor
            else:
                break

        best = event_start
        for candidate in range(event_start, last_hot + 1):
            if hot[candidate] and float(levels[candidate]) > float(levels[best]):
                best = candidate

        level_best = float(levels[best])
        median = medians[best]
        assert median is not None
        peaks.append(
            Peak(
                time=float(times[best]),
                level_db=level_best,
                local_median_db=median,
                score=level_best - median,
                event_start=float(times[event_start]),
                event_end=float(times[last_hot]),
            )
        )
        index = last_hot + 1

    peaks.sort(key=lambda peak: (peak.time, -peak.score))
    return peaks


def compute_clip_bounds(
    peak_time: float,
    video_duration: float,
    clip_duration: float,
    before_ratio: float = BEFORE_RATIO,
) -> tuple[float, float]:
    """Place un clip autour du pic sans dépasser les bornes de la vidéo.

    Le pic est placé à ``before_ratio`` de la durée du clip. Si le clip
    dépasserait le début ou la fin de la vidéo, il est décalé vers
    l'intérieur. Si la vidéo est plus courte que le clip demandé, le clip
    couvre toute la vidéo.
    """
    if video_duration <= 0:
        raise ValueError("la durée de la vidéo doit être strictement positive")
    if clip_duration <= 0:
        raise ValueError("la durée du clip doit être strictement positive")
    if not 0 <= before_ratio <= 1:
        raise ValueError("before_ratio doit être entre 0 et 1")

    before = clip_duration * before_ratio
    after = clip_duration - before
    length = before + after

    if length >= video_duration - _EPSILON:
        return 0.0, float(video_duration)

    start = peak_time - before
    start = min(max(0.0, start), video_duration - length)
    return start, start + length


def _overlap(start_a: float, end_a: float, start_b: float, end_b: float) -> bool:
    """Deux intervalles se chevauchent-ils ? Des bornes égales ne comptent pas."""
    return start_a < end_b - _EPSILON and start_b < end_a - _EPSILON


def select_clips(
    peaks: Sequence[Peak],
    video_duration: float,
    clip_duration: float,
    max_clips: int,
    *,
    before_ratio: float = BEFORE_RATIO,
) -> list[Clip]:
    """Sélectionne au plus ``max_clips`` clips sans chevauchement.

    Les candidats sont examinés par score décroissant (puis par instant
    croissant en cas d'égalité). Un candidat est rejeté si son intervalle
    chevauche un clip déjà retenu. Les clips retenus sont renvoyés dans
    l'ordre chronologique.
    """
    if max_clips <= 0:
        return []

    candidates: list[Clip] = []
    for peak in peaks:
        start, end = compute_clip_bounds(
            peak.time, video_duration, clip_duration, before_ratio
        )
        candidates.append(
            Clip(
                start=start,
                end=end,
                peak_time=peak.time,
                score=peak.score,
            )
        )

    candidates.sort(key=lambda clip: (-clip.score, clip.peak_time))

    selected: list[Clip] = []
    for candidate in candidates:
        if any(
            _overlap(candidate.start, candidate.end, kept.start, kept.end)
            for kept in selected
        ):
            continue
        selected.append(candidate)
        if len(selected) >= max_clips:
            break

    selected.sort(key=lambda clip: (clip.start, clip.peak_time))
    return selected


def select_clips_per_slice(
    peaks: Sequence[Peak],
    video_duration: float,
    clip_duration: float,
    max_clips: int,
    *,
    slice_count: int = 5,
    before_ratio: float = BEFORE_RATIO,
) -> list[Clip]:
    """Sélectionne les meilleurs pics de chaque tranche égale de la VOD.

    La VOD est découpée en ``slice_count`` tranches égales. Un pic appartient
    à la tranche contenant son instant (une borne intérieure appartient à la
    tranche suivante). Chaque tranche fournit au plus ``max_clips //
    slice_count`` clips ; une tranche sans pic n'est pas complétée.
    Avec ``max_clips`` plus petit que ``slice_count``, il y a une tranche par clip.

    Les candidats sont examinés par score décroissant (puis par instant
    croissant), tous les clips déjà retenus étant pris en compte : un clip
    qui chevauche un clip d'une autre tranche, notamment à la limite entre
    deux tranches, est écarté. Les clips retenus sont renvoyés dans l'ordre
    chronologique.
    """
    if slice_count <= 0:
        raise ValueError("slice_count doit être strictement positif")
    if video_duration <= 0:
        raise ValueError("la durée de la vidéo doit être strictement positive")
    if clip_duration <= 0:
        raise ValueError("la durée du clip doit être strictement positive")
    if max_clips <= 0:
        return []

    # Moins de clips que de tranches : une tranche par clip, sinon aucun clip.
    slice_count = min(slice_count, max_clips)
    per_slice_limit = max_clips // slice_count

    inner_boundaries = [
        video_duration * index / slice_count
        for index in range(1, slice_count)
    ]
    candidates: list[tuple[int, Clip]] = []
    for peak in peaks:
        slice_index = bisect_right(inner_boundaries, peak.time)
        slice_index = min(max(slice_index, 0), slice_count - 1)
        start, end = compute_clip_bounds(
            peak.time, video_duration, clip_duration, before_ratio
        )
        candidates.append(
            (
                slice_index,
                Clip(
                    start=start,
                    end=end,
                    peak_time=peak.time,
                    score=peak.score,
                ),
            )
        )

    candidates.sort(key=lambda item: (-item[1].score, item[1].peak_time))

    selected: list[Clip] = []
    counts = [0] * slice_count
    for slice_index, candidate in candidates:
        if counts[slice_index] >= per_slice_limit:
            continue
        if any(
            _overlap(candidate.start, candidate.end, kept.start, kept.end)
            for kept in selected
        ):
            continue
        selected.append(candidate)
        counts[slice_index] += 1

    selected.sort(key=lambda clip: (clip.start, clip.peak_time))
    return selected


def plan_clips(
    times: Sequence[float],
    levels: Sequence[float | None],
    video_duration: float,
    clip_duration: float = 30.0,
    max_clips: int = 10,
    *,
    repartir: bool = False,
    before_ratio: float = BEFORE_RATIO,
    min_excess_db: float = MIN_EXCESS_ABOVE_MEDIAN_DB,
) -> list[Clip]:
    """Enchaîne détection des pics et sélection des clips."""
    peaks = find_peaks(times, levels, min_excess_db=min_excess_db)
    selection = select_clips_per_slice if repartir else select_clips
    return selection(
        peaks,
        video_duration,
        clip_duration,
        max_clips,
        before_ratio=before_ratio,
    )
