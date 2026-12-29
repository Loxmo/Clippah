"""Tests du choix des clips selon le volume et l'accroche du texte."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import accroche
import clips as clips_module
from detection import Clip
import generation
import interface
from media import (
    AudioStream,
    EncoderChoice,
    FFmpegTools,
    MediaInfo,
    VolumeCurve,
)
from parametres import DEFAUTS, Parametres
import transcription

TOOLS = FFmpegTools("ffmpeg", "ffprobe")


def _clip(debut: float, score: float) -> Clip:
    return Clip(start=debut, end=debut + 30, peak_time=debut + 20, score=score)


def _debuts(clips: list[Clip]) -> list[float]:
    return [clip.start for clip in clips]


def test_classement_combine_volume_et_accroche() -> None:
    candidats = [_clip(0, 10), _clip(100, 20), _clip(200, 19), _clip(300, 11)]

    assert _debuts(accroche.classer(candidats, [0, 0, 5, 5], 2)) == [200, 300]
    assert _debuts(accroche.classer(candidats, [5, 0, 5, 0], 1)) == [200]
    assert accroche.classer([], [], 2) == []


def test_accroches_identiques_gardent_le_choix_au_volume() -> None:
    candidats = [_clip(0, 10), _clip(100, 20), _clip(200, 19), _clip(300, 11)]

    choisis = accroche.classer(candidats, [3, 3, 3, 3], 2)

    assert choisis == accroche.meilleurs_au_volume(candidats, 2)
    assert _debuts(choisis) == [100, 200]


def test_egalite_departagee_par_le_volume() -> None:
    # z(volume) et z(accroche) opposes : les deux notes valent exactement 0.
    candidats = [_clip(0, 10), _clip(100, 20)]

    assert _debuts(accroche.classer(candidats, [5, 0], 1)) == [100]


def _reponse(donnees) -> io.BytesIO:
    return io.BytesIO(json.dumps(donnees).encode())


def _message(contenu: str) -> dict:
    return {"message": {"content": contenu}}


def test_requete_locale_avec_l_invite_validee(monkeypatch: pytest.MonkeyPatch) -> None:
    requetes = []

    def ouvrir(requete, timeout):
        requetes.append((requete.full_url, json.loads(requete.data)))
        return _reponse(_message('{"accroche": 4}'))

    monkeypatch.delenv("CLIPPAH_OLLAMA_URL", raising=False)
    monkeypatch.setattr(accroche.urllib.request, "urlopen", ouvrir)

    assert accroche.noter_accroche("Bonjour") == 4
    accroche.liberer_modele()
    (url, corps), (url_fin, corps_fin) = requetes
    assert url == "http://localhost:11434/api/chat"
    assert corps["model"] == "qwen3.5:4b"
    assert corps["options"] == {"temperature": 0, "num_ctx": 8192, "num_predict": 400}
    assert corps["think"] is False
    assert accroche.CONTEXTE in corps["messages"][0]["content"]
    assert corps["messages"][1]["content"].endswith("Bonjour")
    assert url_fin == "http://localhost:11434/api/generate"
    assert corps_fin == {"model": "qwen3.5:4b", "keep_alive": 0}


@pytest.mark.parametrize(
    "contenu",
    ["pas du json", "[]", "{}", '{"accroche": 6}', '{"accroche": true}', '{"accroche": "4"}'],
)
def test_note_invalide_refusee(monkeypatch: pytest.MonkeyPatch, contenu: str) -> None:
    monkeypatch.setattr(
        accroche.urllib.request,
        "urlopen",
        lambda requete, timeout: _reponse(_message(contenu)),
    )

    with pytest.raises(accroche.AccrocheError):
        accroche.noter_accroche("Bonjour")


def test_modele_absent_ou_ollama_arrete(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        accroche.urllib.request,
        "urlopen",
        lambda requete, timeout: _reponse({"models": [{"name": "autre:1b"}]}),
    )
    with pytest.raises(accroche.AccrocheError, match="absent"):
        accroche.verifier_modele()

    def refus(requete, timeout):
        raise OSError("connexion refusee")

    monkeypatch.setattr(accroche.urllib.request, "urlopen", refus)
    with pytest.raises(accroche.AccrocheError, match="ne repond pas"):
        accroche.verifier_modele()
    accroche.liberer_modele()  # ne leve rien


def test_transcription_du_son_seul(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commandes: list[list[str]] = []

    def executer(commande, *, env, etape):
        commandes.append(commande)
        if "-of" in commande:
            base = commande[commande.index("-of") + 1]
            Path(base + ".txt").write_text(" Bonjour \n", encoding="utf-8")

    monkeypatch.setattr(transcription, "_chemin_whisper_cli", lambda: Path("whisper-cli"))
    monkeypatch.setattr(transcription, "_chemin_modele", lambda: Path("modele.bin"))
    monkeypatch.setattr(transcription, "_executer", executer)

    textes = accroche.transcrire(
        tmp_path / "vod.mp4", [_clip(12.5, 9)], piste_audio=1, tools=TOOLS
    )

    assert textes == ["Bonjour"]
    extraction, whisper = commandes
    assert extraction[extraction.index("-ss") + 1] == "12.500"
    assert extraction[extraction.index("-t") + 1] == "30.000"
    assert extraction[extraction.index("-map") + 1] == "0:a:1"
    assert "-vn" in extraction and extraction[-1].endswith(".wav")
    assert whisper[whisper.index("-l") + 1] == "fr"


@pytest.fixture
def etapes(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Remplace Ollama et whisper ; compte les liberations du modele."""
    suivi = {"liberations": 0}

    def liberer() -> None:
        suivi["liberations"] += 1

    monkeypatch.setattr(accroche, "verifier_modele", lambda: None)
    monkeypatch.setattr(
        accroche,
        "transcrire",
        lambda vod, candidats, **_: [str(int(clip.start)) for clip in candidats],
    )
    monkeypatch.setattr(
        accroche, "noter_accroche", lambda texte: 5 if int(texte) >= 200 else 0
    )
    monkeypatch.setattr(accroche, "liberer_modele", liberer)
    return suivi


CANDIDATS = [_clip(0, 10), _clip(100, 20), _clip(200, 19), _clip(300, 11)]


def test_choisir_note_puis_libere_le_modele(etapes: dict, capsys) -> None:
    choisis = accroche.choisir("vod.mp4", CANDIDATS, 2, piste_audio=0, tools=TOOLS)

    assert _debuts(choisis) == [200, 300]
    assert etapes["liberations"] == 1
    sortie = capsys.readouterr().out
    assert "Notation 4/4" in sortie
    assert "Avertissement" not in sortie


def test_pas_de_notation_sans_candidat_en_trop(etapes: dict) -> None:
    choisis = accroche.choisir("vod.mp4", CANDIDATS, 4, piste_audio=0, tools=TOOLS)

    assert choisis == CANDIDATS
    assert etapes["liberations"] == 0


@pytest.mark.parametrize(
    ("etape", "erreur", "liberations"),
    [
        ("verifier_modele", accroche.AccrocheError("Ollama arrete"), 0),
        ("transcrire", transcription.TranscriptionError("whisper absent"), 0),
        ("noter_accroche", accroche.AccrocheError("note invalide"), 1),
        ("noter_accroche", RuntimeError("imprevu"), 1),
    ],
)
def test_repli_au_volume_avec_avertissement(
    etapes: dict, monkeypatch, capsys, etape: str, erreur: Exception, liberations: int
) -> None:
    def echec(*args, **kwargs):
        raise erreur

    monkeypatch.setattr(accroche, etape, echec)

    choisis = accroche.choisir("vod.mp4", CANDIDATS, 2, piste_audio=0, tools=TOOLS)

    assert _debuts(choisis) == [100, 200]
    assert etapes["liberations"] == liberations
    sortie = capsys.readouterr().out
    assert "Avertissement" in sortie and str(erreur) in sortie
    assert "volume seul" in sortie


def _lancer_clips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **options
) -> list[float]:
    """Execute clips.run sur quatre pics fictifs ; renvoie les debuts decoupes."""
    media = MediaInfo(
        path=tmp_path / "vod.mp4",
        duration=1000.0,
        audio_streams=(AudioStream(0, 1, "aac", 2, 48000),),
    )
    niveaux = [-40.0] * 2000
    for instant, niveau in ((120, -20.0), (320, -5.0), (520, -6.0), (720, -19.0)):
        niveaux[instant * 2] = niveau
    courbe = VolumeCurve(
        times=tuple(i * 0.5 for i in range(2000)),
        levels=tuple(niveaux),
        window_seconds=0.5,
    )
    coupes: list[float] = []

    def couper(video, sortie, debut, duree, **_):
        coupes.append(debut)

    monkeypatch.setattr(clips_module, "find_ffmpeg_tools", lambda: TOOLS)
    monkeypatch.setattr(clips_module, "probe_media", lambda vod, tools: media)
    monkeypatch.setattr(
        clips_module, "extract_volume_curve", lambda *args, **kwargs: courbe
    )
    monkeypatch.setattr(
        clips_module, "choose_video_encoder", lambda tools: EncoderChoice("libx264", "test")
    )
    monkeypatch.setattr(clips_module, "cut_clip", couper)
    clips_module.run(
        media.path, sortie=tmp_path / "sortie", filtrer_souffle=False, **options
    )
    return coupes


def test_run_decoupe_seulement_les_clips_retenus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, etapes: dict
) -> None:
    # Accroche 5 a partir de 200 s : les clips a 500 et 700 s passent devant.
    monkeypatch.setattr(
        accroche, "noter_accroche", lambda texte: 5 if int(texte) >= 400 else 0
    )

    assert _lancer_clips(tmp_path, monkeypatch, nombre=2) == [300.0, 500.0]
    coupes = _lancer_clips(tmp_path, monkeypatch, nombre=2, accroche=True)

    assert coupes == [500.0, 700.0]
    lignes = (tmp_path / "sortie" / "clips.csv").read_text(encoding="utf-8").splitlines()
    assert [ligne.split(",")[1] for ligne in lignes[1:]] == ["500.000", "700.000"]
    # La colonne score reste le volume.
    scores = [float(ligne.split(",")[4]) for ligne in lignes[1:]]
    assert scores[0] > scores[1] > 5


def test_repartir_ignore_l_accroche_et_le_dit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    def interdit(*args, **kwargs):
        raise AssertionError("l'accroche ne doit pas etre utilisee")

    monkeypatch.setattr(accroche, "choisir", interdit)

    sans = _lancer_clips(tmp_path, monkeypatch, nombre=5, repartir=True)
    assert "Choix selon le texte" not in capsys.readouterr().out
    avec = _lancer_clips(tmp_path, monkeypatch, nombre=5, repartir=True, accroche=True)

    assert avec == sans
    assert "Choix selon le texte ignore" in capsys.readouterr().out


def test_option_desactivee_par_defaut_en_ligne_de_commande() -> None:
    parser = clips_module.build_parser()

    assert parser.parse_args(["vod.mp4"]).accroche is False
    assert parser.parse_args(["vod.mp4", "--accroche"]).accroche is True


def test_interface_transmet_la_case(tmp_path: Path) -> None:
    manager = generation.GenerationManager(
        tmp_path, parametres=Parametres(tmp_path / "parametres")
    )

    assert "--accroche" in manager._commande("v.mp4", tmp_path, 0, None, 10, False, True)
    assert "--accroche" not in manager._commande("v.mp4", tmp_path, 0, None, 10, False)
    assert generation._valider_generation({"vod": "v.mp4", "accroche": True})[5] is True
    assert generation._valider_generation({"vod": "v.mp4"})[5] is False
    with pytest.raises(ValueError, match="accroche"):
        generation._valider_generation({"vod": "v.mp4", "accroche": "oui"})


def test_case_suit_les_parametres(tmp_path: Path) -> None:
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv")
    client = app.test_client()
    cochee = 'id="accroche" type="checkbox" checked>'
    decochee = 'id="accroche" type="checkbox">'

    html = client.get("/nouvelle-vod").get_data(as_text=True)
    assert decochee in html and "Choisir aussi selon le texte" in html
    assert 'id="decoupe-accroche"' in client.get("/parametres").get_data(as_text=True)
    for script in ("nouvelle_vod.js", "parametres.js"):
        js = client.get(f"/static/{script}").get_data(as_text=True)
        assert "accroche" in js

    client.post("/api/parametres", json={"decoupe": {"accroche": True}})
    assert cochee in client.get("/nouvelle-vod").get_data(as_text=True)
    # Enregistre sur le disque et relu ; les autres reglages ne bougent pas.
    relus = Parametres(tmp_path / "parametres").lire()["decoupe"]
    assert relus == {**DEFAUTS["decoupe"], "accroche": True}
    client.post("/api/parametres", json={"decoupe": {"accroche": False}})
    assert decochee in client.get("/nouvelle-vod").get_data(as_text=True)
    refus = client.post("/api/parametres", json={"decoupe": {"accroche": "oui"}})
    assert refus.status_code == 400


def test_le_choix_selon_le_texte_prend_le_modele_choisi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = tmp_path / "models"
    models.mkdir()
    for nom in transcription.MODELES:
        (models / nom).write_bytes(b"")
    (models / transcription.CHOIX_FILENAME).write_text(
        "ggml-small.bin", encoding="utf-8"
    )
    cli = tmp_path / "whisper" / "whisper-cli.exe"
    cli.parent.mkdir()
    cli.write_bytes(b"")
    monkeypatch.delenv("WHISPER_MODEL", raising=False)
    monkeypatch.delenv("WHISPER_CLI", raising=False)
    monkeypatch.setattr(transcription, "RACINE", tmp_path)
    commandes: list[list[str]] = []

    def executer(commande, *, env, etape):
        commandes.append(commande)
        if "-otxt" in commande:
            base = Path(commande[commande.index("-of") + 1])
            base.with_suffix(".txt").write_text("Salut", encoding="utf-8")

    monkeypatch.setattr(transcription, "_executer", executer)
    textes = accroche.transcrire(
        "vod.mp4",
        [_clip(0, 10.0)],
        piste_audio=0,
        tools=SimpleNamespace(ffmpeg="ffmpeg"),
    )
    assert textes == ["Salut"]
    assert commandes[1][:3] == [str(cli), "-m", str(models / "ggml-small.bin")]
