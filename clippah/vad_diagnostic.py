"""Diagnostic Silero VAD sur processeur, sans modifier la detection.

Le modele ONNX officiel (silero-vad 6.3, licence MIT) est execute avec
onnxruntime sur CPUExecutionProvider. Le script verifie d'abord le
pretraitement sur le clip 1 (parole connue) et sur un silence, puis mesure
la part de parole detectee autour de chacun des pics.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np
import onnxruntime as ort

from detection import plan_clips
from media import (
    MediaError,
    extract_volume_curve,
    find_ffmpeg_tools,
    probe_media,
    validate_audio_track,
)

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "silero_vad.onnx"
SAMPLE_RATE = 16000
WINDOW_SAMPLES = 512
CONTEXT_SAMPLES = 64
STATE_SHAPE = (2, 1, 128)

# Parametres par defaut de get_speech_timestamps de silero-vad.
THRESHOLD = 0.5
NEG_THRESHOLD = 0.35
MIN_SPEECH_DURATION_MS = 250
MIN_SILENCE_DURATION_MS = 100
SPEECH_PAD_MS = 30


class SileroVad:
    """Modele Silero VAD ONNX execute uniquement sur le processeur."""

    def __init__(self, model_path: Path = MODEL_PATH) -> None:
        if not model_path.is_file():
            raise MediaError(f"Modele ONNX introuvable : {model_path}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.providers = self.session.get_providers()
        if self.providers != ["CPUExecutionProvider"]:
            raise MediaError(
                f"Fournisseur CPU attendu, obtenu : {self.providers}"
            )

    def probabilities(self, audio: np.ndarray) -> np.ndarray:
        """Probabilites de parole par fenetre de 512 echantillons (16 kHz)."""
        if audio.ndim != 1:
            raise ValueError("audio doit etre un tableau 1D")
        frame_count = math.ceil(audio.size / WINDOW_SAMPLES)
        if frame_count == 0:
            return np.empty(0, dtype=np.float32)

        state = np.zeros(STATE_SHAPE, dtype=np.float32)
        context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
        sr = np.array(SAMPLE_RATE, dtype=np.int64)
        probabilities = np.empty(frame_count, dtype=np.float32)
        for index in range(frame_count):
            chunk = audio[index * WINDOW_SAMPLES : (index + 1) * WINDOW_SAMPLES]
            if chunk.size < WINDOW_SAMPLES:
                chunk = np.pad(chunk, (0, WINDOW_SAMPLES - chunk.size))
            model_input = np.concatenate(
                [context, chunk.reshape(1, WINDOW_SAMPLES)], axis=1
            ).astype(np.float32)
            output, state = self.session.run(
                ["output", "stateN"],
                {"input": model_input, "state": state, "sr": sr},
            )
            context = model_input[:, -CONTEXT_SAMPLES:]
            probabilities[index] = float(output[0, 0])
        return probabilities


def decode_audio_f32(path: Path, tools, audio_index: int = 0) -> tuple[np.ndarray, float]:
    """Decode la piste audio en mono 16 kHz float32 via FFmpeg."""
    command = [
        tools.ffmpeg,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        str(path),
        "-map",
        f"0:a:{audio_index}",
        "-vn",
        "-sn",
        "-dn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "f32le",
        "-",
    ]
    started = time.perf_counter()
    result = subprocess.run(
        command,
        capture_output=True,
        encoding=None,
        check=False,
    )
    elapsed = time.perf_counter() - started
    if result.returncode != 0:
        error = result.stderr.decode("utf-8", "replace").strip()
        raise MediaError(f"Echec du decodage audio de {path.name} : {error}")
    raw = result.stdout
    if len(raw) % 4 != 0:
        raise MediaError(
            f"Flux PCM invalide pour {path.name} : {len(raw)} octets"
        )
    audio = np.frombuffer(raw, dtype="<f4").astype(np.float32, copy=True)
    return audio, elapsed


def speech_timestamps_from_probs(
    probabilities: np.ndarray,
    audio_length_samples: int,
    *,
    sampling_rate: int = SAMPLE_RATE,
    threshold: float = THRESHOLD,
    neg_threshold: float = NEG_THRESHOLD,
    min_speech_duration_ms: int = MIN_SPEECH_DURATION_MS,
    min_silence_duration_ms: int = MIN_SILENCE_DURATION_MS,
    speech_pad_ms: int = SPEECH_PAD_MS,
) -> list[tuple[float, float]]:
    """Convertit les probabilites par fenetre en segments (debut, fin) en s.

    Reprend la machine a etats de silero-vad 6.3 (sans la decoupe des
    segments tres longs, inutile ici avec max_speech_duration_s infini).
    """
    window_samples = WINDOW_SAMPLES
    min_speech_samples = sampling_rate * min_speech_duration_ms / 1000.0
    speech_pad_samples = sampling_rate * speech_pad_ms / 1000.0
    min_silence_samples = sampling_rate * min_silence_duration_ms / 1000.0

    triggered = False
    speeches: list[dict[str, int]] = []
    current: dict[str, int] = {}
    temp_end = 0

    for index, probability in enumerate(probabilities):
        cur_sample = window_samples * index
        value = float(probability)
        if value >= threshold and temp_end:
            temp_end = 0
        if value >= threshold and not triggered:
            triggered = True
            current["start"] = cur_sample
            continue
        if value < neg_threshold and triggered:
            if not temp_end:
                temp_end = cur_sample
            if cur_sample - temp_end < min_silence_samples:
                continue
            current["end"] = temp_end
            if current["end"] - current["start"] > min_speech_samples:
                speeches.append(current)
            current = {}
            temp_end = 0
            triggered = False

    if current and (audio_length_samples - current["start"]) > min_speech_samples:
        current["end"] = audio_length_samples
        speeches.append(current)

    for index, speech in enumerate(speeches):
        if index == 0:
            speech["start"] = int(max(0, speech["start"] - speech_pad_samples))
        if index != len(speeches) - 1:
            silence_duration = speeches[index + 1]["start"] - speech["end"]
            if silence_duration < 2 * speech_pad_samples:
                speech["end"] += int(silence_duration // 2)
                speeches[index + 1]["start"] = int(
                    max(0, speeches[index + 1]["start"] - silence_duration // 2)
                )
            else:
                speech["end"] = int(
                    min(audio_length_samples, speech["end"] + speech_pad_samples)
                )
                speeches[index + 1]["start"] = int(
                    max(0, speeches[index + 1]["start"] - speech_pad_samples)
                )
        else:
            speech["end"] = int(
                min(audio_length_samples, speech["end"] + speech_pad_samples)
            )

    duration = audio_length_samples / sampling_rate
    return [
        (
            max(round(speech["start"] / sampling_rate, 1), 0.0),
            min(round(speech["end"] / sampling_rate, 1), duration),
        )
        for speech in speeches
    ]


def speech_seconds_in_window(
    segments: list[tuple[float, float]], start: float, end: float
) -> float:
    """Duree de parole detectee dans l'intervalle [start, end]."""
    total = 0.0
    for seg_start, seg_end in segments:
        total += max(0.0, min(seg_end, end) - max(seg_start, start))
    return total


def dbfs(value: float) -> str:
    if value <= 0.0:
        return "-inf"
    return f"{20.0 * math.log10(value):.2f}"


def format_mmss(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, remaining = divmod(total, 60)
    return f"{minutes:02d}:{remaining:02d}"


def print_hardware(vad: SileroVad, model_path: Path) -> None:
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    print("=== Silero VAD ONNX sur processeur ===")
    print(f"Modele : {model_path} (sha256 {digest})")
    print(f"ONNX Runtime : {ort.__version__}")
    print(f"Device ONNX Runtime : {ort.get_device()}")
    print(f"Fournisseurs disponibles : {ort.get_available_providers()}")
    print(f"Fournisseurs de la session : {vad.providers}")
    print(
        f"Processeur : {os.environ.get('PROCESSOR_IDENTIFIER', 'inconnu')} "
        f"({os.cpu_count()} threads logiques)"
    )


def analyze_audio(
    vad: SileroVad, audio: np.ndarray
) -> tuple[list[tuple[float, float]], float, float]:
    started = time.perf_counter()
    probabilities = vad.probabilities(audio)
    timestamps = speech_timestamps_from_probs(probabilities, audio.size)
    return timestamps, time.perf_counter() - started, float(probabilities.max()) if probabilities.size else 0.0


def verify_preprocessing(
    vad: SileroVad, clip_path: Path, tools, audio_index: int
) -> None:
    print()
    print("=== Verification du pretraitement ===")

    audio, decode_s = decode_audio_f32(clip_path, tools, audio_index)
    duration = audio.size / SAMPLE_RATE
    segments, vad_s, max_prob = analyze_audio(vad, audio)
    speech_s = sum(end - start for start, end in segments)
    peak_relative = 20.0
    near_speech = speech_seconds_in_window(
        segments, peak_relative - 5.0, peak_relative + 5.0
    )
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    print(f"[1] Parole connue : {clip_path}")
    print(
        f"  Decodage FFmpeg : {audio.size} echantillons f32le mono "
        f"16 kHz ({duration:.3f} s) en {decode_s:.3f} s"
    )
    print(
        f"  Niveau : max abs={float(np.max(np.abs(audio))):.4f}, "
        f"RMS={dbfs(rms)} dBFS"
    )
    print(
        f"  VAD : {speech_s:.1f} s de parole ({100.0 * speech_s / duration:.1f} %) "
        f"en {len(segments)} segment(s) : {segments}"
    )
    print(
        f"  Part autour du pic (20.0 s, +/-5 s) : {near_speech:.1f} s "
        f"({100.0 * near_speech / 10.0:.1f} %)"
    )
    print(
        f"  Temps VAD : {vad_s:.3f} s (CPU) ; probabilite max : {max_prob:.3f}"
    )

    with tempfile.TemporaryDirectory(prefix="silero_silence_") as temp_dir:
        silence_path = Path(temp_dir) / "silence.wav"
        command = [
            tools.ffmpeg,
            "-hide_banner",
            "-nostats",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-t",
            "10",
            "-c:a",
            "pcm_s16le",
            str(silence_path),
        ]
        result = subprocess.run(command, capture_output=True, check=False)
        if result.returncode != 0:
            raise MediaError("Impossible de generer le silence de test.")
        silence_audio, silence_decode_s = decode_audio_f32(
            silence_path, tools, audio_index=0
        )
    silence_duration = silence_audio.size / SAMPLE_RATE
    silence_segments, silence_vad_s, silence_max_prob = analyze_audio(
        vad, silence_audio
    )
    silence_speech = sum(end - start for start, end in silence_segments)
    silence_rms = float(
        np.sqrt(np.mean(np.square(silence_audio, dtype=np.float64)))
    )
    print("[2] Silence : 10 s de silence encode en WAV 48 kHz stereo")
    print(
        f"  Decodage FFmpeg : {silence_audio.size} echantillons f32le mono "
        f"16 kHz ({silence_duration:.3f} s) en {silence_decode_s:.3f} s"
    )
    print(
        f"  Niveau : max abs={float(np.max(np.abs(silence_audio))):.6f}, "
        f"RMS={dbfs(silence_rms)} dBFS"
    )
    print(
        f"  VAD : {silence_speech:.1f} s de parole "
        f"({100.0 * silence_speech / silence_duration:.1f} %), "
        f"{len(silence_segments)} segment(s) : {silence_segments}"
    )
    print(
        f"  Temps VAD : {silence_vad_s:.3f} s (CPU) ; "
        f"probabilite max : {silence_max_prob:.3f}"
    )


def analyze_peaks(
    vad: SileroVad,
    vod: Path,
    clips_dir: Path,
    audio_index: int,
    tools,
) -> None:
    media = probe_media(vod, tools)
    validate_audio_track(media, audio_index)
    curve = extract_volume_curve(media.path, audio_index, tools=tools)
    clips = plan_clips(
        curve.times,
        curve.levels,
        video_duration=media.duration,
        clip_duration=30.0,
        max_clips=10,
    )

    print()
    print(
        "=== Part de parole Silero VAD autour des 10 pics "
        "(seuil 0.5, modele CPU) ==="
    )
    print(
        "  #  clip         pic      parole 30s          parole pic +/-5s    "
        "segments  VAD(s)  decodage(s)"
    )
    total_vad = 0.0
    total_decode = 0.0
    for index, clip in enumerate(clips, start=1):
        clip_path = clips_dir / f"clip_{index:02d}.mp4"
        audio, decode_s = decode_audio_f32(clip_path, tools, audio_index)
        duration = audio.size / SAMPLE_RATE
        segments, vad_s, _max_prob = analyze_audio(vad, audio)
        speech_s = sum(end - start for start, end in segments)
        peak_relative = clip.peak_time - clip.start
        window_start = max(0.0, peak_relative - 5.0)
        window_end = min(duration, peak_relative + 5.0)
        near_speech = speech_seconds_in_window(segments, window_start, window_end)
        window_duration = window_end - window_start
        total_vad += vad_s
        total_decode += decode_s
        print(
            f"{index:>3}  {clip_path.name}  {format_mmss(clip.peak_time)}  "
            f"{speech_s:5.1f} s ({100.0 * speech_s / duration:5.1f} %)     "
            f"{near_speech:4.1f} s ({100.0 * near_speech / window_duration:5.1f} %)    "
            f"{len(segments):>3}       {vad_s:6.3f}  {decode_s:6.3f}"
        )
    print(
        f"Total VAD sur 10 clips : {total_vad:.3f} s "
        f"(moyenne {total_vad / len(clips):.3f} s/clip) ; "
        f"decodage FFmpeg total : {total_decode:.3f} s"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Diagnostic Silero VAD sur CPU (sans modifier la detection)."
    )
    parser.add_argument("vod", nargs="?", default="VODtest.mp4")
    parser.add_argument("--dossier-clips", default="clips")
    parser.add_argument("--piste-audio", type=int, default=0)
    parser.add_argument(
        "--verification-seule",
        action="store_true",
        help="s'arrete apres clip 1 et silence",
    )
    parser.add_argument(
        "--sans-verification",
        action="store_true",
        help="saute la verification clip 1 et silence",
    )
    parser.add_argument(
        "--modele",
        default=str(MODEL_PATH),
        help="chemin du modele ONNX",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    model_path = Path(args.modele)
    try:
        tools = find_ffmpeg_tools()
        vad = SileroVad(model_path)
        print_hardware(vad, model_path)
        clips_dir = Path(args.dossier_clips)
        if not args.sans_verification:
            verify_preprocessing(
                vad, clips_dir / "clip_01.mp4", tools, args.piste_audio
            )
        if not args.verification_seule:
            analyze_peaks(
                vad, Path(args.vod), clips_dir, args.piste_audio, tools
            )
    except MediaError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
