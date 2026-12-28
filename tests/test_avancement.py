"""Tests de l'avancement détaillé d'une analyse."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

import avancement
from avancement import PREFIXE, VARIABLE, Suivi, lire, signaler, suiveur
from media import MediaError, extract_volume_curve, find_ffmpeg_tools
from souffle import decode_analysis_audio


class Horloge:
    def __init__(self) -> None:
        self.temps = 100.0

    def __call__(self) -> float:
        return self.temps


def test_lignes_seulement_quand_l_interface_lance(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(VARIABLE, raising=False)
    signaler("son", part=0.5)
    assert capsys.readouterr().out == ""

    monkeypatch.setenv(VARIABLE, "1")
    suivre = suiveur("son")
    for index in range(10001):
        suivre(index / 10000)
    lignes = capsys.readouterr().out.splitlines()
    assert len(lignes) <= 201
    assert lire(lignes[0]) == {"etape": "son", "part": 0}
    assert lire(lignes[-1])["part"] == pytest.approx(1, abs=0.005)


def test_lecture_des_lignes() -> None:
    assert lire("Analyse du volume...\n") is None
    assert lire(PREFIXE + "cassé") == {}
    assert lire(PREFIXE + "[1]") == {}
    assert lire(PREFIXE + json.dumps({"etape": "son"})) == {"etape": "son"}


def test_pourcentage_ne_recule_jamais_et_finit_a_100() -> None:
    horloge = Horloge()
    suivi = Suivi(10, texte=True, horloge=horloge)
    nouvelles = [
        {"etape": "son", "part": 0, "minutes": 96},
        {"etape": "son", "part": 0.6},
        {"etape": "son", "part": 0.3},
        {"etape": "moments", "part": 1},
        {"etape": "son", "part": 1},
        {"etape": "texte", "part": 0.9, "detail": "note du moment 18 sur 20"},
        # Moins de clips que prévu, puis beaucoup plus : le total change.
        {"etape": "decoupe", "index": 1, "total": 2},
        {"etape": "decoupe", "index": 1, "total": 40},
        {"etape": "transcription", "index": 1, "total": 40},
        {"etape": "verticales", "index": 40, "total": 40},
        {"etape": "verticales", "part": 1},
        {"etape": "inconnue", "part": 1},
        {"etape": None, "index": 0, "total": 0},
        {},
    ]
    vus = []
    for nouvelle in nouvelles:
        horloge.temps += 5
        suivi.recevoir(nouvelle)
        vus.append(suivi.instantane()["pourcentage"])
    assert vus == sorted(vus)
    assert vus[1] > 0 and vus[-1] == 99

    suivi.terminer()
    fin = suivi.instantane()
    assert fin["pourcentage"] == 100
    horloge.temps += 1000
    assert suivi.instantane() == fin
    assert fin["ecoule"] == 5 * len(nouvelles)


def test_temps_restant_seulement_s_il_est_credible() -> None:
    horloge = Horloge()
    suivi = Suivi(2, minutes=100, horloge=horloge)
    suivi.recevoir({"etape": "son", "part": 0.5})
    assert suivi.instantane()["reste"] is None  # trop tôt

    horloge.temps += 20
    suivi.recevoir({"etape": "son", "part": 0.5})
    suite = sum(suivi._poids(cle) for cle in suivi._cles[1:])
    # 20 s pour la moitié du son : encore 20 s, puis les autres étapes.
    assert suivi.instantane()["reste"] == round(20 + suite)

    horloge.temps += avancement.SILENCE_MAX + 1
    assert suivi.instantane()["reste"] is None  # plus de nouvelles

    lent = Suivi(2, minutes=100, horloge=horloge)
    horloge.temps += 20
    lent.recevoir({"etape": "son", "part": 0.02})
    assert lent.instantane()["reste"] is None  # vitesse encore inconnue


def test_erreur_garde_l_etape() -> None:
    suivi = Suivi(3, horloge=Horloge())
    suivi.clip("decoupe", 2, 3)
    avant = suivi.instantane()["pourcentage"]
    suivi.echouer()
    suivi.clip("verticales", 3, 3)
    vu = suivi.instantane()
    assert vu["pourcentage"] == avant
    assert [etape["etat"] for etape in vu["etapes"]] == [
        "fait",
        "fait",
        "erreur",
        "a_venir",
        "a_venir",
    ]
    assert vu["etapes"][2]["detail"] == "clip 2 sur 3"


def test_position_reelle_lue_dans_ffmpeg(tmp_path: Path) -> None:
    tools = find_ffmpeg_tools()
    son = tmp_path / "son.mkv"
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=60"]
        + ["-f", "lavfi", "-i", "color=size=64x36:rate=5:duration=60"]
        + [str(son)],
        check=True,
    )
    for lire_son in (extract_volume_curve, decode_analysis_audio):
        parts: list[float] = []
        lire_son(son, tools=tools, duration=60, progression=parts.append)
        assert parts == sorted(parts)
        assert len(parts) > 2
        assert parts[-1] == pytest.approx(1, abs=0.02)

    abime = tmp_path / "abime.mkv"
    abime.write_bytes(b"pas une video")
    with pytest.raises(MediaError):
        decode_analysis_audio(abime, tools=tools)
