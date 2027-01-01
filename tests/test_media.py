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
    cut_clip,
    extract_volume_curve,
    find_ffmpeg_tools,
    probe_media,
    validate_audio_track,
)
from souffle import decode_analysis_audio, volume_et_son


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


def _images(chemin: Path, tools: FFmpegTools, *avant: str, duree: float) -> list[str]:
    """Empreinte de chaque image décodée."""
    commande = [tools.ffmpeg, "-v", "error", *avant, "-i", str(chemin)]
    commande += ["-t", str(duree), "-map", "0:v:0", "-f", "framemd5", "-"]
    sortie = subprocess.run(commande, check=True, capture_output=True, text=True).stdout
    return [ligne.split(",")[-1] for ligne in sortie.splitlines() if ligne[0] != "#"]


@pytest.mark.parametrize("debut", [0.0, 1.0, 1.7])
def test_decoupe_sans_reencoder_montre_les_images_de_la_vod(
    generated_video: Path, tools: FFmpegTools, tmp_path: Path, debut: float
) -> None:
    def encodeur() -> str:
        raise AssertionError("l'image devait être copiée")

    clip = cut_clip(
        generated_video, tmp_path / "clip.mp4", debut, 2.0, encoder=encodeur, tools=tools
    )

    attendues = _images(
        generated_video, tools, *(["-ss", str(debut)] if debut else []), duree=2.0
    )
    assert len(attendues) == 60
    assert _images(clip, tools, duree=2.0)[:60] == attendues
    # Une copie peut garder jusqu'à trois images de plus à la fin.
    assert probe_media(clip, tools).duration == pytest.approx(2.0, abs=0.11)


def test_decoupe_reencode_ce_qui_ne_se_copie_pas(
    tools: FFmpegTools, tmp_path: Path
) -> None:
    source = tmp_path / "source.mp4"
    commande = [tools.ffmpeg, "-v", "error", "-f", "lavfi", "-i"]
    commande += ["testsrc2=size=320x180:rate=30:duration=2", "-f", "lavfi", "-i"]
    commande += ["sine=duration=2", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(source)]
    subprocess.run(commande, check=True, capture_output=True)
    appels: list[int] = []

    def encodeur() -> str:
        appels.append(1)
        return "libx264"

    assert probe_media(source, tools).image_copiable is False
    clip = cut_clip(source, tmp_path / "clip.mp4", 0.5, 1.0, encoder=encodeur, tools=tools)

    assert appels == [1]
    assert probe_media(clip, tools).image_copiable is True


@pytest.mark.parametrize("passe_haut", [None, 200.0])
@pytest.mark.parametrize(("debut", "duree"), [(0.0, 4.0), (1.3, 2.1)])
def test_une_seule_lecture_donne_le_meme_son(
    generated_video: Path,
    tools: FFmpegTools,
    debut: float,
    duree: float,
    passe_haut: float | None,
) -> None:
    partie = {"tools": tools, "start": debut, "duration": duree}

    courbe, son = volume_et_son(generated_video, 0, highpass_hz=passe_haut, **partie)

    assert courbe == extract_volume_curve(
        generated_video, 0, highpass_hz=passe_haut, **partie
    )
    assert (son == decode_analysis_audio(generated_video, 0, **partie)).all()
