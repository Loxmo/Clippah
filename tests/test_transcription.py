"""Tests de la transcription automatique des clips."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import sous_titres
import transcription
from transcription import TranscriptionError, transcrire_clips


def _preparer_clip(tmp_path: Path, clip_id: str = "clip_01") -> tuple[Path, Path]:
    dossier = tmp_path / "serie"
    clip_dir = dossier / clip_id
    clip_dir.mkdir(parents=True)
    (clip_dir / f"{clip_id}.mp4").write_bytes(b"FAKE-VIDEO")
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        f"{clip_id}.mp4,60.000,90.000,80.000,12.50\n",
        encoding="utf-8",
    )
    return dossier, clip_dir


def _outils(tmp_path: Path) -> dict[str, Path | str]:
    whisper = tmp_path / "whisper-cli.exe"
    whisper.write_bytes(b"")
    modele = tmp_path / "ggml-large-v3-turbo.bin"
    modele.write_bytes(b"")
    return {
        "whisper_cli": whisper,
        "modele": modele,
        "ffmpeg": "ffmpeg-test",
        "python": "python-test",
        "script_sous_titres": Path(transcription.__file__).with_name(
            "sous_titres.py"
        ),
    }


def _installer_faux_run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    echec: str | None = None,
    omettre_json: bool = False,
):
    appels: list[tuple[list[str], dict]] = []

    def faux_run(commande, **kwargs):
        commande = list(commande)
        appels.append((commande, dict(kwargs)))
        if "-vn" in commande and "-ar" in commande:
            if echec == "ffmpeg":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="ffmpeg boum\n"
                )
            Path(commande[-1]).write_bytes(b"WAV")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "-ojf" in commande:
            if echec == "whisper":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="whisper boum\n"
                )
            base = commande[commande.index("-of") + 1]
            if not omettre_json:
                Path(f"{base}.json").write_text(
                    json.dumps(
                        {
                            "transcription": [
                                {
                                    "text": "Bonjour tout le monde.",
                                    "offsets": {"from": 0, "to": 2000},
                                }
                            ]
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                Path(f"{base}.txt").write_text(
                    "Bonjour tout le monde.\n", encoding="utf-8"
                )
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if str(commande[1]).endswith("sous_titres.py"):
            if echec == "sous_titres":
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="srt boum\n"
                )
            sous_titres.convert_json_file(commande[2], commande[3])
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"commande inattendue : {commande}")

    monkeypatch.setattr(transcription.subprocess, "run", faux_run)
    return appels


def test_transcrire_clips_utilise_les_memes_reglages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    outils = _outils(tmp_path)
    appels = _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **outils)

    assert nombre == 1
    assert len(appels) == 3
    commande_ffmpeg, kwargs_ffmpeg = appels[0]
    assert commande_ffmpeg[:3] == ["ffmpeg-test", "-y", "-i"]
    assert commande_ffmpeg[3] == str(clip_dir / "clip_01.mp4")
    assert "-vn" in commande_ffmpeg
    assert commande_ffmpeg[commande_ffmpeg.index("-ac") + 1] == "1"
    assert commande_ffmpeg[commande_ffmpeg.index("-ar") + 1] == "16000"
    assert commande_ffmpeg[-1].endswith("clip_01.wav")

    commande_whisper, kwargs_whisper = appels[1]
    assert commande_whisper[0] == str(outils["whisper_cli"])
    assert commande_whisper[commande_whisper.index("-m") + 1] == str(
        outils["modele"]
    )
    assert commande_whisper[commande_whisper.index("-f") + 1].endswith(
        "clip_01.wav"
    )
    assert commande_whisper[commande_whisper.index("-l") + 1] == "fr"
    assert "-ojf" in commande_whisper
    assert "-otxt" in commande_whisper
    assert commande_whisper[commande_whisper.index("-of") + 1] == str(
        clip_dir / "clip_01"
    )

    commande_srt, kwargs_srt = appels[2]
    assert commande_srt == [
        "python-test",
        str(outils["script_sous_titres"]),
        str(clip_dir / "clip_01.json"),
        str(clip_dir / "clip_01.srt"),
    ]
    for kwargs in (kwargs_ffmpeg, kwargs_whisper, kwargs_srt):
        assert kwargs["shell"] is False
        assert kwargs["env"]["PYTHONUTF8"] == "1"
        assert kwargs["capture_output"] is True
        assert kwargs["encoding"] == "utf-8"

    assert (clip_dir / "clip_01.json").is_file()
    assert (clip_dir / "clip_01.txt").is_file()
    srt = (clip_dir / "clip_01.srt").read_text(encoding="utf-8")
    assert "Bonjour tout le monde." in srt
    assert "-->" in srt


def test_transcription_remplit_un_dossier_existant_sans_modifier_la_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    video = clip_dir / "clip_01.mp4"
    avant = video.read_bytes()
    _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **_outils(tmp_path))

    assert nombre == 1
    assert video.read_bytes() == avant
    srt = clip_dir / "clip_01.srt"
    assert srt.is_file()
    assert "Bonjour tout le monde." in srt.read_text(encoding="utf-8")


def test_transcrire_plusieurs_clips_dans_l_ordre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = tmp_path / "serie"
    for clip_id in ("clip_01", "clip_02"):
        clip_dir = dossier / clip_id
        clip_dir.mkdir(parents=True)
        (clip_dir / f"{clip_id}.mp4").write_bytes(b"FAKE")
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        "clip_01.mp4,60.000,90.000,80.000,12.50\n"
        "clip_02.mp4,100.000,130.000,120.000,11.00\n",
        encoding="utf-8",
    )
    _installer_faux_run(monkeypatch)

    nombre = transcrire_clips(dossier, **_outils(tmp_path))

    assert nombre == 2
    for clip_id in ("clip_01", "clip_02"):
        dossier_clip = dossier / clip_id
        assert (dossier_clip / f"{clip_id}.json").is_file()
        assert (dossier_clip / f"{clip_id}.txt").is_file()
        assert (dossier_clip / f"{clip_id}.srt").is_file()


@pytest.mark.parametrize(
    ("echec", "attendu"),
    [
        ("ffmpeg", "Extraction audio de clip_01"),
        ("whisper", "Transcription de clip_01"),
        ("sous_titres", "Ajustement des sous-titres de clip_01"),
    ],
)
def test_echec_transcription_conserve_le_clip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    echec: str,
    attendu: str,
) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    _installer_faux_run(monkeypatch, echec=echec)

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **_outils(tmp_path))

    assert attendu in str(excinfo.value)
    assert "boum" in str(excinfo.value)
    assert (clip_dir / "clip_01.mp4").read_bytes() == b"FAKE-VIDEO"
    assert not (clip_dir / "clip_01.srt").exists()
    if echec == "sous_titres":
        assert (clip_dir / "clip_01.json").is_file()
        assert (clip_dir / "clip_01.txt").is_file()


def test_json_absent_est_signale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dossier, clip_dir = _preparer_clip(tmp_path)
    _installer_faux_run(monkeypatch, omettre_json=True)

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **_outils(tmp_path))

    assert "fichier JSON absent" in str(excinfo.value)
    assert (clip_dir / "clip_01.mp4").is_file()
    assert not (clip_dir / "clip_01.srt").exists()


def test_outil_ou_modele_manquant_est_signale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier, _ = _preparer_clip(tmp_path)
    outils = _outils(tmp_path)
    appels = _installer_faux_run(monkeypatch)
    modele_absent = tmp_path / "absent.bin"

    with pytest.raises(TranscriptionError) as excinfo:
        transcrire_clips(dossier, **{**outils, "modele": modele_absent})

    assert "modèle whisper introuvable" in str(excinfo.value)
    assert appels == []

    with pytest.raises(TranscriptionError):
        transcrire_clips(tmp_path / "sans_serie", **outils)


def _serie(tmp_path: Path, nombre: int) -> Path:
    dossier = tmp_path / "serie"
    lignes = ["nom,debut,fin,pic,score"]
    for rang in range(1, nombre + 1):
        clip_id = f"clip_{rang:02d}"
        (dossier / clip_id).mkdir(parents=True)
        (dossier / clip_id / f"{clip_id}.mp4").write_bytes(b"FAKE")
        lignes.append(f"{clip_id}.mp4,{60 * rang}.0,{60 * rang + 30}.0,{60 * rang + 20}.0,9")
    (dossier / "clips.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return dossier


def _faux_whisper(monkeypatch: pytest.MonkeyPatch, echoue) -> list[list[str]]:
    """Whisper qui écrit le nom du son dans le texte ; renvoie les sons de chaque appel."""
    appels: list[list[str]] = []

    def executer(commande, *, env, etape):
        if "-of" in commande:
            sons, bases = (
                [commande[i + 1] for i, mot in enumerate(commande) if mot == option]
                for option in ("-f", "-of")
            )
            noms = [Path(son).stem for son in sons]
            appels.append(noms)
            if echoue(noms):
                raise TranscriptionError(f"{etape} a échoué")
            for nom, base in zip(noms, bases, strict=True):
                contenu = {"transcription": [{"text": nom, "offsets": {"from": 0, "to": 2000}}]}
                Path(f"{base}.json").write_text(json.dumps(contenu), encoding="utf-8")
                Path(f"{base}.txt").write_text(nom, encoding="utf-8")
        elif str(commande[1]).endswith("sous_titres.py"):
            sous_titres.convert_json_file(commande[2], commande[3])
        else:
            Path(commande[-1]).write_bytes(b"WAV")

    monkeypatch.setattr(transcription, "_executer", executer)
    return appels


def test_les_clips_sont_transcrits_par_lots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = _serie(tmp_path, transcription.LOT + 2)
    appels = _faux_whisper(monkeypatch, lambda noms: False)
    vus: list[int] = []

    transcrire_clips(dossier, lambda index, total: vus.append(index), **_outils(tmp_path))

    assert [len(noms) for noms in appels] == [transcription.LOT, 2]
    assert vus == list(range(1, transcription.LOT + 3))
    for clip in dossier.glob("clip_*"):
        assert clip.name in (clip / f"{clip.name}.srt").read_text(encoding="utf-8")


def test_un_lot_en_echec_est_repris_clip_par_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = _serie(tmp_path, 3)
    appels = _faux_whisper(monkeypatch, lambda noms: "clip_02" in noms)

    with pytest.raises(TranscriptionError, match="Transcription de clip_02"):
        transcrire_clips(dossier, **_outils(tmp_path))

    assert appels == [["clip_01", "clip_02", "clip_03"], ["clip_01"], ["clip_02"]]
    assert (dossier / "clip_01" / "clip_01.srt").is_file()


def test_un_ancien_texte_n_est_pas_pris_pour_un_nouveau(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = _serie(tmp_path, 2)
    for ext in ("json", "txt"):
        (dossier / "clip_01" / f"clip_01.{ext}").write_text("ancien", encoding="utf-8")
    _faux_whisper(monkeypatch, lambda noms: False)

    transcrire_clips(dossier, **_outils(tmp_path))

    assert (dossier / "clip_01" / "clip_01.txt").read_text(encoding="utf-8") == "clip_01"


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier de Clippah vide, sans rien de ce PC : ni variable, ni PATH, ni modèle."""
    monkeypatch.setattr(transcription, "RACINE", tmp_path)
    monkeypatch.delenv("WHISPER_MODEL", raising=False)
    monkeypatch.delenv("WHISPER_CLI", raising=False)
    monkeypatch.setattr(transcription.shutil, "which", lambda nom: None)
    monkeypatch.setattr(transcription.Path, "home", lambda: tmp_path / "utilisateur")
    (tmp_path / "models").mkdir()
    return tmp_path


QUALITE, EQUILIBRE, LEGER = transcription.MODELES


def _poser(racine: Path, *noms: str) -> None:
    for nom in noms:
        (racine / "models" / nom).write_bytes(b"")


def test_le_meilleur_modele_present_est_pris(racine: Path) -> None:
    assert (QUALITE, EQUILIBRE, LEGER) == (
        "ggml-large-v3-turbo.bin",
        "ggml-large-v3-turbo-q5_0.bin",
        "ggml-small.bin",
    )
    with pytest.raises(TranscriptionError, match="modèle whisper introuvable"):
        transcription._chemin_modele()
    for nom in (LEGER, EQUILIBRE, QUALITE):
        _poser(racine, nom)
        assert transcription._chemin_modele() == racine / "models" / nom


@pytest.mark.parametrize("encodage", ["utf-8", "utf-8-sig"])
def test_le_modele_choisi_a_l_installation_passe_devant(
    racine: Path, encodage: str
) -> None:
    _poser(racine, QUALITE, EQUILIBRE, LEGER)
    choix = racine / "models" / transcription.CHOIX_FILENAME
    choix.write_text(f"{LEGER}\r\n", encoding=encodage)
    assert transcription._chemin_modele().name == LEGER


@pytest.mark.parametrize("contenu", ["", "inconnu.bin", "..\\ailleurs.bin", LEGER])
def test_choix_inutilisable_revient_au_meilleur_present(
    racine: Path, contenu: str
) -> None:
    # Le dernier cas est un modèle connu, mais supprimé depuis.
    _poser(racine, EQUILIBRE)
    (racine / "models" / transcription.CHOIX_FILENAME).write_text(
        contenu, encoding="utf-8"
    )
    assert transcription._chemin_modele().name == EQUILIBRE


def test_whisper_model_passe_avant_tout(
    racine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poser(racine, QUALITE)
    perso = racine / "perso.bin"
    perso.write_bytes(b"")
    monkeypatch.setenv("WHISPER_MODEL", str(perso))
    assert transcription._chemin_modele() == perso


def test_ordre_de_recherche_de_whisper_cli(
    racine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def creer(chemin: Path) -> Path:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(b"")
        return chemin

    with pytest.raises(TranscriptionError, match="whisper-cli introuvable"):
        transcription._chemin_whisper_cli()
    compile_ici = creer(
        racine / "utilisateur/tools/whisper.cpp/build-vulkan/bin/whisper-cli.exe"
    )
    assert transcription._chemin_whisper_cli() == compile_ici
    dans_le_path = creer(racine / "path" / "whisper-cli.exe")
    monkeypatch.setattr(transcription.shutil, "which", lambda nom: str(dans_le_path))
    assert transcription._chemin_whisper_cli() == dans_le_path
    a_cote = creer(racine / "whisper" / "whisper-cli.exe")
    assert transcription._chemin_whisper_cli() == a_cote
    impose = creer(racine / "impose.exe")
    monkeypatch.setenv("WHISPER_CLI", str(impose))
    assert transcription._chemin_whisper_cli() == impose
