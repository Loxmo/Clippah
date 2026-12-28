"""Tests de la ligne de commande de clips.py."""

from __future__ import annotations

from pathlib import Path

import pytest

import clips as clips_module
from clips import (
    build_parser,
    decaler_clips,
    resolve_analysis_window,
    run,
)
from detection import Clip
from media import (
    AudioStream,
    EncoderChoice,
    FFmpegTools,
    MediaError,
    MediaInfo,
    VolumeCurve,
)


def test_repartir_est_desactive_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.repartir is False


def test_option_repartir_active_la_repartition() -> None:
    args = build_parser().parse_args(["vod.mp4", "--repartir"])

    assert args.repartir is True


def test_filtrer_souffle_est_actif_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.filtrer_souffle is True


def test_option_no_filtrer_souffle_desactive_le_filtre() -> None:
    args = build_parser().parse_args(["vod.mp4", "--no-filtrer-souffle"])

    assert args.filtrer_souffle is False


def test_repartir_reste_desactive_meme_avec_filtre_actif() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.repartir is False
    assert args.filtrer_souffle is True


def test_debut_et_fin_ont_des_valeurs_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.debut == 0.0
    assert args.fin is None


def test_debut_et_fin_acceptent_le_format_mm_ss() -> None:
    args = build_parser().parse_args(
        ["vod.mp4", "--debut", "01:30", "--fin", "27:03"]
    )

    assert args.debut == 90.0
    assert args.fin == 1623.0


@pytest.mark.parametrize(
    "valeur", ["90", "1:60", "aa:bb", "-1:00", "1:5", "00:00:10"]
)
def test_debut_refuse_un_format_invalide(valeur: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["vod.mp4", "--debut", valeur])


def test_fenetre_par_defaut_couvre_toute_la_vod() -> None:
    assert resolve_analysis_window(None, None, 1643.267) == (
        0.0,
        1643.267,
    )


@pytest.mark.parametrize(
    ("debut", "fin", "attendu"),
    [
        (90.0, 300.0, (90.0, 300.0)),
        (None, 120.0, (0.0, 120.0)),
        (120.0, None, (120.0, 600.0)),
        (0.0, 600.0, (0.0, 600.0)),
    ],
)
def test_fenetre_d_analyse(
    debut: float | None, fin: float | None, attendu: tuple[float, float]
) -> None:
    assert resolve_analysis_window(debut, fin, 600.0) == attendu


@pytest.mark.parametrize(
    ("debut", "fin", "message"),
    [
        (120.0, 120.0, "posterieure"),
        (200.0, 100.0, "posterieure"),
        (600.0, None, "au-dela"),
        (700.0, 800.0, "au-dela"),
        (None, 601.0, "depasse"),
        (10.0, 601.0, "depasse"),
    ],
)
def test_fenetre_d_analyse_invalide(
    debut: float | None, fin: float | None, message: str
) -> None:
    with pytest.raises(MediaError, match=message):
        resolve_analysis_window(debut, fin, 600.0)


def test_decaler_clips_ramene_en_temps_vod() -> None:
    clips = [Clip(start=2.0, end=32.0, peak_time=22.0, score=12.5)]
    decales = decaler_clips(clips, 40.0)
    assert [(c.start, c.end, c.peak_time, c.score) for c in decales] == [
        (42.0, 72.0, 62.0, 12.5)
    ]


def test_run_n_analyse_que_la_partie_demandee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = MediaInfo(
        path=tmp_path / "vod.mp4",
        duration=100.0,
        audio_streams=(
            AudioStream(
                audio_index=0,
                stream_index=1,
                codec_name="aac",
                channels=2,
                sample_rate=48000,
            ),
        ),
    )
    curve_args: dict[str, float | None] = {}
    cuts: list[tuple[Path, float, float]] = []

    def fake_extract(
        video_path: str | Path,
        audio_index: int = 0,
        *,
        tools: FFmpegTools | None = None,
        highpass_hz: float | None = None,
        start: float = 0.0,
        duration: float | None = None,
        progression=None,
    ) -> VolumeCurve:
        curve_args["start"] = start
        curve_args["duration"] = duration
        times = [i * 0.5 for i in range(60)]
        levels = [-40.0] * 60
        levels[30] = -5.0  # pic a 15 s dans la zone analysee
        return VolumeCurve(times=tuple(times), levels=tuple(levels), window_seconds=0.5)

    def fake_cut(
        video_path: str | Path,
        output_path: str | Path,
        start: float,
        duration: float,
        audio_index: int = 0,
        encoder: str = "h264_amf",
        *,
        tools: FFmpegTools | None = None,
    ) -> Path:
        destination = Path(output_path)
        destination.write_bytes(b"clip")
        cuts.append((destination, start, duration))
        return destination

    monkeypatch.setattr(clips_module, "find_ffmpeg_tools", lambda: FFmpegTools("ffmpeg", "ffprobe"))
    monkeypatch.setattr(clips_module, "probe_media", lambda vod, tools: media)
    monkeypatch.setattr(clips_module, "extract_volume_curve", fake_extract)
    monkeypatch.setattr(
        clips_module,
        "choose_video_encoder",
        lambda tools: EncoderChoice(name="libx264", reason="test"),
    )
    monkeypatch.setattr(clips_module, "cut_clip", fake_cut)

    sortie = tmp_path / "sortie"
    created = run(
        tmp_path / "vod.mp4",
        sortie=sortie,
        filtrer_souffle=False,
        debut=40.0,
        fin=70.0,
    )

    assert curve_args == {"start": 40.0, "duration": 30.0}
    assert len(created) == 1
    assert cuts == [(sortie / "clip_01.mp4", 40.0, 30.0)]
    lignes = (sortie / "clips.csv").read_text(encoding="utf-8").splitlines()
    assert lignes[0] == "nom,debut,fin,pic,score"
    assert lignes[1].startswith("clip_01.mp4,40.000,70.000,55.000,")


def test_run_refuse_une_fenetre_invalide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = MediaInfo(
        path=tmp_path / "vod.mp4",
        duration=100.0,
        audio_streams=(
            AudioStream(
                audio_index=0,
                stream_index=1,
                codec_name="aac",
                channels=2,
                sample_rate=48000,
            ),
        ),
    )
    monkeypatch.setattr(clips_module, "find_ffmpeg_tools", lambda: FFmpegTools("ffmpeg", "ffprobe"))
    monkeypatch.setattr(clips_module, "probe_media", lambda vod, tools: media)
    with pytest.raises(MediaError, match="depasse"):
        run(tmp_path / "vod.mp4", sortie=tmp_path / "sortie", fin=120.0)
