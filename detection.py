"""Détection des pics sonores et calcul des bornes des clips.

Ce module est volontairement indépendant de FFmpeg : il travaille sur une
série de niveaux en dBFS et des instants en secondes. Toute la logique de
décision est donc testable sans vidéo.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
import math

# --- Constantes de détection (à modifier ici si besoin) ---
LOCAL_HALF_WINDOW_SECONDS = 120.0
"""Demi-fenêtre glissante : 2 minutes avant et 2 minutes après chaque valeur."""

MIN_EXCESS_ABOVE_MEDIAN_DB = 6.0
"""Une fenêtre chaude doit dépasser la médiane locale d'au moins 6 dB."""

QUARTILE_FACTOR = 1.5
"""Seuil de quartile : Q3 + QUARTILE_FACTOR * (Q3 - Q1)."""

MAX_UNHOT_GAP_FRAMES = 1
"""Nombre maximal de fenêtres non chaudes tolérées dans un même événement."""

# --- Constantes de placement ---
BEFORE_RATIO = 2.0 / 3.0
AFTER_RATIO = 1.0 / 3.0
"""Proportions avant/après le pic : 20 s avant et 10 s après pour 30 s."""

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


def _local_quartiles_sorted(
    values: Sequence[float],
) -> tuple[float, float, float]:
    """Renvoie (médiane, Q1, Q3) d'une liste triée et non vide.

    Les quartiles sont les médianes des deux moitiés (méthode des gonds de
    Tukey). Pour un nombre impair de valeurs, la médiane appartient aux deux
    moitiés.
    """
    count = len(values)
    median = _median_sorted(values)
    if count == 1:
        return median, values[0], values[0]

    middle = count // 2
    if count % 2 == 0:
        lower = values[:middle]
        upper = values[middle:]
    else:
        lower = values[: middle + 1]
        upper = values[middle:]

    return median, _median_sorted(lower), _median_sorted(upper)


def _local_statistics(
    times: Sequence[float],
    levels: Sequence[float | None],
    half_window_seconds: float,
) -> list[tuple[float, float, float] | None]:
    """Calcule (médiane, Q1, Q3) locaux pour chaque fenêtre d'origine.

    Seules les valeurs finies participent aux statistiques. Les valeurs
    None, NaN ou infinies (silence numérique ``-inf``) sont ignorées.
    """
    if len(times) != len(levels):
        raise ValueError("times et levels doivent avoir la même longueur")
    if half_window_seconds < 0:
        raise ValueError("half_window_seconds doit être positif ou nul")

    finite_points: list[tuple[float, float, int]] = []
    for index, (time, level) in enumerate(zip(times, levels)):
        if level is None:
            continue
        level_float = float(level)
        time_float = float(time)
        if not (math.isfinite(level_float) and math.isfinite(time_float)):
            continue
        finite_points.append((time_float, level_float, index))

    finite_points.sort(key=lambda point: point[0])
    finite_times = [point[0] for point in finite_points]
    finite_levels = [point[1] for point in finite_points]

    stats: list[tuple[float, float, float] | None] = [None] * len(times)
    for position, (time, _level, original_index) in enumerate(finite_points):
        left = bisect_left(
            finite_times, time - half_window_seconds - _EPSILON
        )
        right = bisect_right(
            finite_times, time + half_window_seconds + _EPSILON
        )
        # On inclut toujours la valeur courante, même si deux timestamps
        # identiques ou un demi-tour de bisect pouvaient l'exclure.
        if not (left <= position < right):
            left = min(left, position)
            right = max(right, position + 1)
        window = sorted(finite_levels[left:right])
        stats[original_index] = _local_quartiles_sorted(window)

    return stats


def find_peaks(
    times: Sequence[float],
    levels: Sequence[float | None],
    *,
    half_window_seconds: float = LOCAL_HALF_WINDOW_SECONDS,
    min_excess_db: float = MIN_EXCESS_ABOVE_MEDIAN_DB,
    quartile_factor: float = QUARTILE_FACTOR,
    max_gap_frames: int = MAX_UNHOT_GAP_FRAMES,
) -> list[Peak]:
    """Détecte les pics sonores, triés par instant croissant.

    Pour chaque fenêtre finie :
      - médiane, Q1 et Q3 sont calculés sur les fenêtres finies situées à
        ± ``half_window_seconds`` ;
      - la fenêtre est chaude si elle est strictement au-dessus de
        ``Q3 + quartile_factor * (Q3 - Q1)`` ET si elle dépasse la médiane
        locale d'au moins ``min_excess_db`` dB.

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
    stats = _local_statistics(times, levels, half_window_seconds)

    hot = [False] * count
    for index, level in enumerate(levels):
        local = stats[index]
        if local is None:
            continue
        median, q1, q3 = local
        level_float = float(level)
        fence = q3 + quartile_factor * (q3 - q1)
        hot[index] = (
            level_float > fence + _EPSILON
            and level_float - median >= min_excess_db - _EPSILON
        )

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
        median, _q1, _q3 = stats[best]  # type: ignore[misc]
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
) -> tuple[float, float]:
    """Place un clip autour du pic sans dépasser les bornes de la vidéo.

    Le pic est placé à ``BEFORE_RATIO`` de la durée du clip. Si le clip
    dépasserait le début ou la fin de la vidéo, il est décalé vers
    l'intérieur. Si la vidéo est plus courte que le clip demandé, le clip
    couvre toute la vidéo.
    """
    if video_duration <= 0:
        raise ValueError("la durée de la vidéo doit être strictement positive")
    if clip_duration <= 0:
        raise ValueError("la durée du clip doit être strictement positive")

    before = clip_duration * BEFORE_RATIO
    after = clip_duration * AFTER_RATIO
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
            peak.time, video_duration, clip_duration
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


def plan_clips(
    times: Sequence[float],
    levels: Sequence[float | None],
    video_duration: float,
    clip_duration: float = 30.0,
    max_clips: int = 10,
) -> list[Clip]:
    """Enchaîne détection des pics et sélection des clips."""
    peaks = find_peaks(times, levels)
    return select_clips(peaks, video_duration, clip_duration, max_clips)
