"""Ajustement des sous-titres SRT produits par whisper.cpp.

Transforme la sortie JSON complète de whisper.cpp (``-ojf``) en sous-titres
lisibles : deux lignes de 42 caractères maximum, découpage aux fins de
phrases et à la ponctuation, durée minimale et maximale par sous-titre.

Les horodatages internes à un segment Whisper sont répartis proportionnellement
à la longueur des morceaux de texte, faute d'horodatage mot à mot fiable avec
le modèle ``large-v3-turbo`` et l'attention flash.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

MAX_LINE_CHARS = 42
MAX_LINES = 2
MAX_CAPTION_CHARS = MAX_LINE_CHARS * MAX_LINES
MAX_DURATION_SECONDS = 6.0
MIN_DURATION_SECONDS = 0.8
MAX_MERGE_DURATION_SECONDS = MAX_DURATION_SECONDS + 0.5

_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?…])\s+")
_CLAUSE_BREAK_RE = re.compile(r"(?<=[,;:])\s+")


@dataclass(frozen=True)
class Caption:
    """Un sous-titre : intervalle en secondes et texte sans mise en forme."""

    start: float
    end: float
    text: str


def split_sentences(text: str) -> list[str]:
    """Découpe un texte aux fins de phrases en conservant la ponctuation."""
    parts = _SENTENCE_BREAK_RE.split(" ".join(text.split()))
    return [part.strip() for part in parts if part.strip()]


def _fits_two_lines(text: str) -> bool:
    return len(wrap_two_lines(text)) <= MAX_LINES


def _split_words(text: str, max_chars: int) -> list[str]:
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    for word in words:
        trial = " ".join(current + [word])
        if current and len(trial) > max_chars:
            chunks.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _split_words_to_fit(text: str) -> list[str]:
    """Découpe aux espaces pour que chaque morceau tienne sur deux lignes."""
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    for word in words:
        trial = " ".join(current + [word])
        if current and not _fits_two_lines(trial):
            chunks.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _pack_clauses(text: str, max_chars: int) -> list[str]:
    """Découpe un texte trop long, de préférence aux virgules et points-virgules."""
    if len(text) <= max_chars and _fits_two_lines(text):
        return [text]
    clauses = [
        part.strip()
        for part in _CLAUSE_BREAK_RE.split(text)
        if part.strip()
    ]
    if len(clauses) > 1:
        chunks: list[str] = []
        current = ""
        for clause in clauses:
            trial = f"{current} {clause}".strip()
            if current and (
                len(trial) > max_chars or not _fits_two_lines(trial)
            ):
                chunks.append(current)
                current = clause
            else:
                current = trial
        if current:
            chunks.append(current)
        result: list[str] = []
        for chunk in chunks:
            if _fits_two_lines(chunk):
                result.append(chunk)
            else:
                result.extend(_split_words_to_fit(chunk))
        return result
    return _split_words_to_fit(text)


def _weight(text: str) -> int:
    return max(1, len(text.replace(" ", "")))


def _balanced_word_chunks(text: str, parts: int) -> list[str]:
    """Partage des mots en ``parts`` morceaux de longueurs équilibrées."""
    words = text.split()
    if parts <= 1 or len(words) <= 1:
        return [text]
    parts = min(parts, len(words))
    count = len(words)
    target = (
        sum(len(word) for word in words) + count - 1
    ) / parts
    prefix = [0]
    for word in words:
        prefix.append(prefix[-1] + len(word))

    def chunk_length(start: int, end: int) -> int:
        spaces = max(0, end - start - 1)
        return prefix[end] - prefix[start] + spaces

    infinity = float("inf")
    best = [[infinity] * (count + 1) for _ in range(parts + 1)]
    previous = [[0] * (count + 1) for _ in range(parts + 1)]
    best[0][0] = 0.0
    for part in range(1, parts + 1):
        for end in range(part, count + 1):
            for start in range(part - 1, end):
                if best[part - 1][start] == infinity:
                    continue
                length = chunk_length(start, end)
                cost = best[part - 1][start] + (length - target) ** 2
                if cost < best[part][end]:
                    best[part][end] = cost
                    previous[part][end] = start
    chunks: list[str] = []
    end = count
    for part in range(parts, 0, -1):
        start = previous[part][end]
        chunks.append(" ".join(words[start:end]))
        end = start
    chunks.reverse()
    return chunks


def _build_unit_captions(
    text: str, start: float, end: float
) -> list[Caption]:
    units: list[str] = []
    for sentence in split_sentences(text):
        units.extend(_pack_clauses(sentence, MAX_CAPTION_CHARS))
    if not units:
        return []

    duration = max(0.0, end - start)
    if len(units) > 1 and duration < len(units) * MIN_DURATION_SECONDS:
        merged: list[str] = []
        current = units[0]
        for unit in units[1:]:
            trial = f"{current} {unit}"
            if len(trial) <= MAX_CAPTION_CHARS and _fits_two_lines(trial):
                current = trial
            else:
                merged.append(current)
                current = unit
        merged.append(current)
        units = merged

    weights = [_weight(unit) for unit in units]
    total_weight = sum(weights)
    captions: list[Caption] = []
    cursor = start
    for index, unit in enumerate(units):
        if index == len(units) - 1:
            unit_end = end
        else:
            unit_end = cursor + duration * weights[index] / total_weight
        captions.append(
            Caption(start=cursor, end=max(cursor, unit_end), text=unit)
        )
        cursor = unit_end
    return captions


def _split_long_captions(captions: list[Caption]) -> list[Caption]:
    result: list[Caption] = []
    for caption in captions:
        duration = caption.end - caption.start
        words = caption.text.split()
        if duration <= MAX_DURATION_SECONDS or len(words) <= 2:
            result.append(caption)
            continue
        parts = min(len(words), int(duration // MAX_DURATION_SECONDS) + 1)
        chunks = _balanced_word_chunks(caption.text, parts)
        if any(not _fits_two_lines(chunk) for chunk in chunks):
            chunks = _split_words_to_fit(caption.text)
        if len(chunks) <= 1:
            result.append(caption)
            continue
        weights = [_weight(chunk) for chunk in chunks]
        total_weight = sum(weights)
        cursor = caption.start
        for index, chunk in enumerate(chunks):
            if index == len(chunks) - 1:
                chunk_end = caption.end
            else:
                chunk_end = cursor + duration * weights[index] / total_weight
            result.append(
                Caption(start=cursor, end=max(cursor, chunk_end), text=chunk)
            )
            cursor = chunk_end
    return result


def _merge_short_captions(captions: list[Caption]) -> list[Caption]:
    result: list[Caption] = []
    for caption in captions:
        if result:
            previous = result[-1]
            too_short = (caption.end - caption.start) < MIN_DURATION_SECONDS
            trial = f"{previous.text} {caption.text}".strip()
            merged_duration = caption.end - previous.start
            if (
                too_short
                and len(trial) <= MAX_CAPTION_CHARS
                and _fits_two_lines(trial)
                and merged_duration <= MAX_MERGE_DURATION_SECONDS
            ):
                result[-1] = Caption(
                    start=previous.start, end=caption.end, text=trial
                )
                continue
        result.append(caption)
    return result


def build_captions(segments: list[tuple[float, float, str]]) -> list[Caption]:
    """Construit les sous-titres à partir de segments (début, fin, texte)."""
    captions: list[Caption] = []
    for start, end, text in segments:
        captions.extend(_build_unit_captions(text, start, end))
    captions = _merge_short_captions(captions)
    return _split_long_captions(captions)


def wrap_two_lines(text: str) -> list[str]:
    """Répartit un texte sur une ou deux lignes de 42 caractères maximum."""
    text = " ".join(text.split())
    if len(text) <= MAX_LINE_CHARS:
        return [text]
    words = text.split()
    best: tuple[int, list[str]] | None = None
    for index in range(1, len(words)):
        first = " ".join(words[:index])
        second = " ".join(words[index:])
        if len(first) > MAX_LINE_CHARS or len(second) > MAX_LINE_CHARS:
            continue
        score = abs(len(first) - len(second))
        if first.endswith((",", ".", "!", "?", ";", ":")):
            score -= 6
        if best is None or score < best[0]:
            best = (score, [first, second])
    if best is not None:
        return best[1]
    return _split_words(text, MAX_LINE_CHARS)


def format_timestamp(seconds: float) -> str:
    """Convertit des secondes en horodatage SRT ``HH:MM:SS,mmm``."""
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, total_ms = divmod(total_ms, 3_600_000)
    minutes, total_ms = divmod(total_ms, 60_000)
    secs, millis = divmod(total_ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_srt(captions: list[Caption]) -> str:
    """Formate les sous-titres en SRT."""
    blocks: list[str] = []
    for index, caption in enumerate(captions, start=1):
        lines = [
            str(index),
            f"{format_timestamp(caption.start)} --> "
            f"{format_timestamp(caption.end)}",
            *wrap_two_lines(caption.text),
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def segments_from_whisper_json(data: dict) -> list[tuple[float, float, str]]:
    """Lit les segments (début, fin, texte) de la sortie ``-ojf``."""
    segments: list[tuple[float, float, str]] = []
    for segment in data.get("transcription") or []:
        text = str(segment.get("text") or "").strip()
        if not text or text.startswith("["):
            continue
        offsets = segment.get("offsets") or {}
        try:
            start = float(offsets["from"]) / 1000.0
            end = float(offsets["to"]) / 1000.0
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue
        segments.append((start, end, text))
    return segments


def captions_from_whisper_json(data: dict) -> list[Caption]:
    """Lit la sortie ``-ojf`` de whisper.cpp et renvoie les sous-titres."""
    return build_captions(segments_from_whisper_json(data))


def convert_json_file(json_path: str | Path, srt_path: str | Path) -> list[Caption]:
    """Convertit un JSON whisper.cpp en fichier SRT ajusté."""
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    captions = captions_from_whisper_json(data)
    Path(srt_path).write_text(
        format_srt(captions), encoding="utf-8", newline="\n"
    )
    return captions


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Convertit la sortie JSON de whisper.cpp en SRT ajusté."
    )
    parser.add_argument("json", help="fichier JSON complet (whisper-cli -ojf)")
    parser.add_argument("srt", help="fichier SRT à écrire")
    args = parser.parse_args(argv)
    convert_json_file(args.json, args.srt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
