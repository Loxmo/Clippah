"""Tests du module media (parser, extraction de volume, choix d'encodeur)."""

from __future__ import annotations

import math
from pathlib import Path
import subprocess

import pytest

from media import (
    FFmpegTools,
    MediaError,
    _parse_volume_output,
    choose_video_encoder,
    extract_volume_curve,
    find_ffmpeg_tools,
    probe_media,
    validate_audio_track,
)
from souffle import decode_analysis_audio


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(f"FFmpeg indisponible : {exc}")


@pytest.fixture(scope="module")
def generated_video(
    tmp_path_factory: pytest.TempPathFactory, tools: FFmpegTools
) -> Path:
    """Vidéo de 4 s : son à -23 dBFS pendant 2 s, puis à -9 dBFS pendant 2 s."""
    directory = tmp_path_factory.mktemp("media")
    output = directory / "test_volume.mp4"
    command = [
        tools.ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=30:duration=4",
        "-f",
        "lavfi",
        "-i",
        r"aevalsrc=0.1*sin(2*PI*440*t)*(if(lt(t\,2)\,1\,5)):s=48000:d=4",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(output),
    ]
    subprocess.run(command, check=True, capture_output=True)
    return output


def test_parse_volume_output() -> None:
    output = (
        "frame:0    pts:0       pts_time:0\n"
        "lavfi.astats.Overall.RMS_level=-23.009959\n"
        "frame:1    pts:8000    pts_time:0.5\n"
        "lavfi.astats.Overall.RMS_level=-inf\n"
    )

    times, levels = _parse_volume_output(output)

    assert times == [0.0, 0.5]
    assert levels[0] == pytest.approx(-23.009959)
    assert math.isinf(levels[1]) and levels[1] < 0


def test_probe_media_lit_la_duree_et_les_pistes(
    generated_video: Path, tools: FFmpegTools
) -> None:
    info = probe_media(generated_video, tools)

    assert info.duration == pytest.approx(4.0, abs=0.1)
    assert len(info.audio_streams) == 1
    track = info.audio_streams[0]
    assert track.audio_index == 0
    assert track.codec_name == "aac"
    assert track.sample_rate == 48000


def test_piste_audio_inexistante(generated_video: Path, tools: FFmpegTools) -> None:
    info = probe_media(generated_video, tools)

    with pytest.raises(MediaError, match="Piste audio 3 inexistante"):
        validate_audio_track(info, 3)


def test_fichier_introuvable(tools: FFmpegTools, tmp_path: Path) -> None:
    with pytest.raises(MediaError, match="introuvable"):
        probe_media(tmp_path / "absent.mp4", tools)


def test_extraction_volume_sur_video_generee(
    generated_video: Path, tools: FFmpegTools
) -> None:
    curve = extract_volume_curve(generated_video, 0, tools=tools)

    assert len(curve) == 8
    assert curve.window_seconds == 0.5
    assert list(curve.times) == pytest.approx(
        [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5]
    )
    for level in curve.levels[:4]:
        assert level == pytest.approx(-23.01, abs=0.1)
    for level in curve.levels[4:]:
        assert level == pytest.approx(-9.03, abs=0.1)


def test_extraction_volume_sur_une_partie_avec_debut_et_duree(
    generated_video: Path, tools: FFmpegTools
) -> None:
    curve = extract_volume_curve(
        generated_video, 0, tools=tools, start=2.0, duration=2.0
    )

    assert list(curve.times) == pytest.approx([0.0, 0.5, 1.0, 1.5])
    for level in curve.levels:
        assert level == pytest.approx(-9.03, abs=0.1)


def test_extraction_volume_avec_fin_seule_ne_depasse_pas_la_fin(
    generated_video: Path, tools: FFmpegTools
) -> None:
    curve = extract_volume_curve(generated_video, 0, tools=tools, duration=2.0)

    assert list(curve.times) == pytest.approx([0.0, 0.5, 1.0, 1.5])
    for level in curve.levels:
        assert level == pytest.approx(-23.01, abs=0.1)


def test_decode_audio_sur_une_partie(generated_video: Path, tools: FFmpegTools) -> None:
    audio = decode_analysis_audio(
        generated_video, 0, tools=tools, start=2.0, duration=2.0
    )

    assert audio.size == pytest.approx(32000, abs=16)


def test_choix_encodeur_reel(tools: FFmpegTools) -> None:
    choice = choose_video_encoder(tools)

    assert choice.name in {"h264_amf", "libx264"}
    assert choice.name in choice.reason
