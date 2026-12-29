"""Tests de l'ecran Nouvelle VOD et de l'identite des sources."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
import sys
import threading
import time

import pytest

from bibliotheque import discover_clips, info_source_vod
import generation
from generation import creer_dossier_unique
import interface
from interface import create_app
import transcription


@pytest.fixture(autouse=True)
def _stub_transcription(monkeypatch: pytest.MonkeyPatch):
    def reussite(dossier, progression=None):
        return 0

    monkeypatch.setattr(generation, "transcrire_clips", reussite)
    monkeypatch.setattr(generation, "creer_verticales", lambda dossier, suivi, parametres: 0)


def _ecrire_serie(
    racine: Path,
    serie: str,
    clips: list[tuple[str, float, float, float]] | None = None,
    *,
    source: dict | None = None,
    echec: bool = False,
) -> Path:
    dossier = racine / serie
    dossier.mkdir(parents=True, exist_ok=True)
    if source is not None:
        (dossier / "source.json").write_text(
            json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if echec:
        (dossier / "echec.json").write_text(
            json.dumps({"message": "echec", "code": 1}), encoding="utf-8"
        )
    lignes = clips or [("clip_01", 60.0, 90.0, 12.5)]
    with (dossier / "clips.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["nom", "debut", "fin", "pic", "score"])
        for clip, debut, fin, score in lignes:
            clip_dir = dossier / clip
            clip_dir.mkdir(exist_ok=True)
            (clip_dir / f"{clip}.mp4").write_bytes(b"FAKEVIDEO")
            writer.writerow(
                [
                    f"{clip}.mp4",
                    f"{debut:.3f}",
                    f"{fin:.3f}",
                    f"{debut + (fin - debut) * 2 / 3:.3f}",
                    f"{score:.2f}",
                ]
            )
    return dossier


def _fake_popen(
    monkeypatch: pytest.MonkeyPatch,
    *,
    code: int = 0,
    sortie: str = "",
    action=None,
    attente: threading.Event | None = None,
):
    lances: list[object] = []

    class FauxPopen:
        def __init__(self, commande, **kwargs):
            self.commande = list(commande)
            self.kwargs = dict(kwargs)
            self.returncode = code
            self.stdout = self
            lances.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *erreur):
            return None

        def wait(self):
            return self.returncode

        def __iter__(self):
            if attente is not None:
                assert attente.wait(timeout=5)
            if action is not None:
                action(self.commande)
            return iter(sortie.splitlines(keepends=True))

    monkeypatch.setattr(generation.subprocess, "Popen", FauxPopen)
    return lances


def _action_succes(commande: list[str]):
    dossier = Path(commande[commande.index("--sortie") + 1])
    with (dossier / "clips.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["nom", "debut", "fin", "pic", "score"])
        writer.writerow(["clip_01.mp4", "60.000", "90.000", "80.000", "12.50"])
        writer.writerow(["clip_02.mp4", "100.000", "130.000", "120.000", "11.00"])
    (dossier / "clip_01.mp4").write_bytes(b"FAKE-CLIP-1")
    (dossier / "clip_02.mp4").write_bytes(b"FAKE-CLIP-2")


def _attendre(
    client,
    etats: tuple[str, ...] = ("termine", "erreur"),
    timeout: float = 5.0,
) -> dict:
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        donnees = client.get("/api/nouvelle-vod/etat").get_json()
        if donnees["etat"] in etats:
            return donnees
        time.sleep(0.01)
    raise AssertionError("etat de generation non atteint")


def _client(tmp_path: Path, clips: Path | None = None, choix: Path | None = None):
    racine = clips or tmp_path / "clips"
    app = create_app(racine, choix or tmp_path / "choix.csv")
    app.config["TESTING"] = True
    return app.test_client()


def _snapshot_fichiers(dossier: Path) -> dict[str, bytes]:
    return {
        p.relative_to(dossier).as_posix(): p.read_bytes()
        for p in sorted(dossier.rglob("*"))
        if p.is_file()
    }


def test_page_nouvelle_vod_et_lien_depuis_le_tri(tmp_path: Path) -> None:
    client = _client(tmp_path)

    reponse = client.get("/nouvelle-vod")
    html = reponse.get_data(as_text=True)
    assert reponse.status_code == 200
    for attendu in (
        "Nouvelle VOD",
        'id="vod-chemin"',
        'id="btn-parcourir"',
        "Parcourir",
        'id="debut"',
        'value="00:00"',
        'id="fin"',
        'id="nombre"',
        'value="10"',
        'id="repartir"',
        "type=\"checkbox\"",
        'id="btn-generer"',
        "Générer",
        "static/nouvelle_vod.js",
        "static/interface.css",
        "data-parcourir-url",
        "data-generer-url",
        "data-etat-url",
        "ni copiée ni modifiée",
        "transcrit chaque clip en",
        "whisper.cpp",
        "sous-titres SRT",
        "les clips sont conservés et l'erreur s'affiche",
    ):
        assert attendu in html
    # Seule la monétisation YouTube est cochée au départ.
    assert html.count("checked") == 1
    assert 'id="youtube" type="checkbox" checked>' in html
    assert "http://" not in html
    assert "https://" not in html

    accueil = client.get("/").get_data(as_text=True)
    assert "Nouvelle VOD" in accueil
    assert '/nouvelle-vod' in accueil

    js = client.get("/static/nouvelle_vod.js")
    assert js.status_code == 200
    texte_js = js.get_data(as_text=True)
    assert "http://" not in texte_js
    assert "https://" not in texte_js
    for attendu in (
        "parcourirUrl",
        "genererUrl",
        "etatUrl",
        "method: \"POST\"",
        "en_cours",
        "termine",
        "erreur",
        "setTimeout",
        "repartir",
    ):
        assert attendu in texte_js


def test_parcourir_ouvre_un_processus_separe_au_premier_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture: dict[str, object] = {}

    class Resultat:
        returncode = 0
        stdout = 'bruit eventuel\n{"chemin": "C:\\\\videos\\\\ma vod.mp4"}\n'
        stderr = ""

    def faux_run(commande, **kwargs):
        capture["commande"] = list(commande)
        capture["kwargs"] = dict(kwargs)
        return Resultat()

    monkeypatch.setattr(generation.subprocess, "run", faux_run)

    chemin = generation.ouvrir_dialogue_vod()

    assert chemin == r"C:\videos\ma vod.mp4"
    commande = capture["commande"]
    assert commande[0] == sys.executable
    assert commande[1] == "-c"
    script = commande[2]
    assert "tkinter" in script
    assert "askopenfilename" in script
    assert '"-topmost", True' in script
    assert "focus_force" in script
    kwargs = capture["kwargs"]
    assert kwargs["shell"] is False
    assert kwargs["env"]["PYTHONUTF8"] == "1"
    assert kwargs["encoding"] == "utf-8"


def test_parcourir_annulation_et_erreur(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(tmp_path)
    monkeypatch.setattr(interface, "ouvrir_dialogue_vod", lambda: None)
    reponse = client.post("/api/nouvelle-vod/parcourir", json={})
    assert reponse.status_code == 200
    assert reponse.get_json() == {"chemin": None}

    def echec():
        raise RuntimeError("tkinter absent")

    monkeypatch.setattr(interface, "ouvrir_dialogue_vod", echec)
    reponse = client.post("/api/nouvelle-vod/parcourir", json={})
    assert reponse.status_code == 503
    assert "tkinter absent" in reponse.get_json()["erreur"]


def test_parcourir_ne_copie_pas_la_vod(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "source" / "VOD.mp4"
    vod.parent.mkdir()
    vod.write_bytes(b"CONTENU-VOD")
    client = _client(tmp_path)
    monkeypatch.setattr(interface, "ouvrir_dialogue_vod", lambda: str(vod))

    reponse = client.post("/api/nouvelle-vod/parcourir", json={})

    assert reponse.get_json()["chemin"] == str(vod)
    assert vod.read_bytes() == b"CONTENU-VOD"
    assert not (tmp_path / "clips").exists()
    copies = [p for p in tmp_path.rglob("VOD.mp4") if p != vod]
    assert copies == []


@pytest.mark.parametrize(
    "corps",
    [
        {},
        {"vod": ""},
        {"vod": "   "},
        {"vod": "fichier/inexistant.mp4"},
        "pas un objet",
        {"vod": "__VOD__", "debut": "10:99"},
        {"vod": "__VOD__", "debut": "abc"},
        {"vod": "__VOD__", "fin": "12:60"},
        {"vod": "__VOD__", "debut": "10:00", "fin": "10:00"},
        {"vod": "__VOD__", "debut": "10:00", "fin": "09:59"},
        {"vod": "__VOD__", "nombre": 0},
        {"vod": "__VOD__", "nombre": -3},
        {"vod": "__VOD__", "nombre": "abc"},
        {"vod": "__VOD__", "nombre": 1.5},
        {"vod": "__VOD__", "nombre": True},
        {"vod": "__VOD__", "repartir": "oui"},
    ],
)
def test_validation_refuse_avant_lancement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, corps
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    lances = _fake_popen(monkeypatch)
    if isinstance(corps, dict) and corps.get("vod") == "__VOD__":
        corps = {**corps, "vod": str(vod)}

    reponse = client.post("/api/nouvelle-vod/generer", json=corps)

    assert reponse.status_code == 400
    assert "erreur" in reponse.get_json()
    assert lances == []
    assert not (tmp_path / "clips").exists()


def test_generation_sans_shell_et_source_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "dossier source" / "ma vod test.mp4"
    vod.parent.mkdir()
    vod.write_bytes(b"CONTENU-VOD-ORIGINAL")
    client = _client(tmp_path)
    lances = _fake_popen(
        monkeypatch, code=0, sortie="Analyse terminee.\n", action=_action_succes
    )

    reponse = client.post(
        "/api/nouvelle-vod/generer",
        json={
            "vod": str(vod),
            "debut": "01:02",
            "fin": "12:30",
            "nombre": 7,
            "repartir": True,
        },
    )

    assert reponse.status_code == 200
    etat = _attendre(client)
    assert etat["etat"] == "termine"
    assert etat["clips_prets"] is True
    assert "Analyse terminee" in etat["message"]
    dossier = Path(etat["dossier"])
    assert dossier.parent == tmp_path / "clips"
    assert dossier.is_dir()
    assert len(lances) == 1
    lance = lances[0]
    assert lance.commande == [
        sys.executable,
        str(Path(interface.__file__).with_name("clips.py")),
        str(vod.resolve()),
        "--sortie",
        str(dossier),
        "--nombre",
        "7",
        "--debut",
        "01:02",
        "--fin",
        "12:30",
        "--repartir",
    ]
    assert lance.kwargs["shell"] is False
    assert lance.kwargs["env"]["PYTHONUTF8"] == "1"
    assert lance.kwargs["cwd"] == str(Path(interface.__file__).parent)

    source = json.loads((dossier / "source.json").read_text(encoding="utf-8"))
    assert source["chemin"] == str(vod.resolve())
    assert source["taille"] == len(b"CONTENU-VOD-ORIGINAL")
    assert source["date"]
    assert source["date_ns"] == vod.stat().st_mtime_ns
    assert source["identifiant"] == info_source_vod(vod)["identifiant"]
    assert vod.read_bytes() == b"CONTENU-VOD-ORIGINAL"

    # Rangement post-generation : visible directement dans le tri, sans SRT.
    clips = client.get("/api/clips").get_json()
    assert clips["total"] == 2
    assert {clip["vod"] for clip in clips["clips"]} == {source["identifiant"]}
    assert (dossier / "clip_01" / "clip_01.mp4").is_file()
    assert not (dossier / "clip_01.mp4").exists()
    assert (dossier / "clips.csv").is_file()
    premier = clips["clips"][0]
    assert client.get(premier["video_url"]).data == b"FAKE-CLIP-1"
    assert client.get(premier["sous_titres_url"]).get_json()["cues"] == []


def test_generation_transcrit_et_sert_les_sous_titres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)
    vus: list[Path] = []

    def transcrire(dossier, progression):
        vus.append(Path(dossier))
        for clip_id in ("clip_01", "clip_02"):
            (Path(dossier) / clip_id / f"{clip_id}.srt").write_text(
                "1\n00:00:00,500 --> 00:00:02,000\nBonjour\n",
                encoding="utf-8",
            )
        return 2

    monkeypatch.setattr(generation, "transcrire_clips", transcrire)

    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)}).status_code == 200
    etat = _attendre(client)

    assert etat["etat"] == "termine"
    assert etat["clips_prets"] is True
    assert "Transcription terminee (2 clip(s))." in etat["message"]
    assert vus == [Path(etat["dossier"])]
    clips = client.get("/api/clips").get_json()["clips"]
    assert len(clips) == 2
    for clip in clips:
        cues = client.get(clip["sous_titres_url"]).get_json()["cues"]
        assert cues == [
            {"debut": 0.5, "fin": 2.0, "texte": "Bonjour"}
        ]


def test_echec_transcription_garde_les_clips_et_affiche_erreur(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)

    def echec(dossier, progression):
        raise transcription.TranscriptionError(
            "whisper-cli introuvable (test)"
        )

    monkeypatch.setattr(generation, "transcrire_clips", echec)

    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)}).status_code == 200
    etat = _attendre(client)

    assert etat["etat"] == "erreur"
    assert etat["clips_prets"] is True
    assert "transcription impossible" in etat["message"]
    assert "whisper-cli introuvable (test)" in etat["message"]
    dossier = Path(etat["dossier"])
    assert not (dossier / "echec.json").exists()
    assert (dossier / "clip_01" / "clip_01.mp4").is_file()
    assert (dossier / "clip_02" / "clip_02.mp4").is_file()
    # Les clips restent visibles dans le tri malgré l'échec de transcription.
    clips = client.get("/api/clips").get_json()
    assert clips["total"] == 2
    for clip in clips["clips"]:
        assert client.get(clip["video_url"]).status_code == 200
        assert client.get(clip["sous_titres_url"]).get_json()["cues"] == []


def test_generation_sans_fin_ni_repartir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    lances = _fake_popen(monkeypatch, action=_action_succes)

    reponse = client.post(
        "/api/nouvelle-vod/generer", json={"vod": str(vod), "nombre": "3"}
    )
    assert reponse.status_code == 200
    _attendre(client)

    commande = lances[0].commande
    assert "--debut" in commande
    assert commande[commande.index("--debut") + 1] == "00:00"
    assert "--fin" not in commande
    assert "--repartir" not in commande
    assert commande[commande.index("--nombre") + 1] == "3"


def test_une_seule_analyse_a_la_fois(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    liberation = threading.Event()
    lances = _fake_popen(
        monkeypatch,
        action=_action_succes,
        attente=liberation,
        sortie="ok",
    )

    premiere = client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    assert premiere.status_code == 200
    assert premiere.get_json()["etat"] == "en_cours"
    assert client.get("/api/nouvelle-vod/etat").get_json()["etat"] == "en_cours"
    assert len(list((tmp_path / "clips").iterdir())) == 1

    deuxieme = client.post(
        "/api/nouvelle-vod/generer",
        json={"vod": str(vod), "nombre": 3},
    )
    assert deuxieme.status_code == 409
    assert len(lances) == 1
    assert len(list((tmp_path / "clips").iterdir())) == 1

    liberation.set()
    etat = _attendre(client)
    assert etat["etat"] == "termine"


def test_echec_etat_erreur_et_dossier_absent_du_tri(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)

    def action_echec(commande: list[str]):
        dossier = Path(commande[commande.index("--sortie") + 1])
        _action_succes(commande)
        (dossier / "clip_01").mkdir()
        (dossier / "clip_01" / "clip_01.mp4").write_bytes(b"FAUX")
        # Meme avec des fichiers presents, le dossier echoue doit rester masque.

    _fake_popen(
        monkeypatch,
        code=1,
        sortie="clips.py a echoue sur la VOD",
        action=action_echec,
    )

    reponse = client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    assert reponse.status_code == 200
    etat = _attendre(client)
    assert etat["etat"] == "erreur"
    assert "code 1" in etat["message"]
    assert "clips.py a echoue sur la VOD" in etat["message"]

    dossier = Path(etat["dossier"])
    assert (dossier / "echec.json").is_file()
    assert (dossier / "source.json").is_file()
    assert client.get("/api/clips").get_json() == {
        "clips": [],
        "tries": 0,
        "total": 0,
    }


def test_echec_de_lancement_marque_le_dossier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)

    def refus(*args, **kwargs):
        raise OSError("exec introuvable")

    monkeypatch.setattr(generation.subprocess, "Popen", refus)
    reponse = client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    assert reponse.status_code == 200
    etat = reponse.get_json()
    assert etat["etat"] == "erreur"
    assert "exec introuvable" in etat["message"]
    dossier = Path(etat["dossier"])
    assert (dossier / "echec.json").is_file()
    assert client.get("/api/clips").get_json()["total"] == 0


def test_dossiers_uniques_sans_ecrasement(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    maintenant = datetime(2026, 12, 28, 12, 0, 0)
    premier = creer_dossier_unique(
        racine, r"C:\videos\VOD.mp4", maintenant=maintenant
    )
    (premier / "TEMOIN.txt").write_text("ne pas ecraser", encoding="utf-8")

    deuxieme = creer_dossier_unique(
        racine, r"C:\videos\VOD.mp4", maintenant=maintenant
    )
    troisieme = creer_dossier_unique(
        racine, r"C:\videos\VOD.mp4", maintenant=maintenant
    )

    assert premier.name == "VOD_20261228-120000"
    assert deuxieme.name == "VOD_20261228-120000-2"
    assert troisieme.name == "VOD_20261228-120000-3"
    assert (premier / "TEMOIN.txt").read_text(encoding="utf-8") == "ne pas ecraser"
    assert len({premier, deuxieme, troisieme}) == 3


def test_deux_vod_de_meme_nom_choix_separes_et_relance_retrouve_les_choix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod_a = tmp_path / "dossierA" / "VOD.mp4"
    vod_b = tmp_path / "dossierB" / "VOD.mp4"
    vod_a.parent.mkdir()
    vod_b.parent.mkdir()
    vod_a.write_bytes(b"VOD-A")
    vod_b.write_bytes(b"VOD-B")
    client = _client(tmp_path)
    lances = _fake_popen(monkeypatch, action=_action_succes)

    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod_a)}).status_code == 200
    etat_a = _attendre(client)
    assert etat_a["etat"] == "termine"
    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod_b)}).status_code == 200
    etat_b = _attendre(client)
    assert etat_b["etat"] == "termine"
    assert len(lances) == 2

    ident_a = json.loads(
        (Path(etat_a["dossier"]) / "source.json").read_text(encoding="utf-8")
    )["identifiant"]
    ident_b = json.loads(
        (Path(etat_b["dossier"]) / "source.json").read_text(encoding="utf-8")
    )["identifiant"]
    assert ident_a != ident_b
    assert Path(etat_a["dossier"]).name != Path(etat_b["dossier"]).name

    clips = client.get("/api/clips").get_json()
    assert clips["total"] == 4
    assert {clip["vod"] for clip in clips["clips"]} == {ident_a, ident_b}

    # Un choix sur A n'apparait pas sur B, meme aux memes bornes.
    reponse = client.post(
        "/api/choix",
        json={"vod": ident_a, "debut": 60.0, "fin": 90.0, "choix": "garder"},
    )
    assert reponse.status_code == 200
    assert reponse.get_json()["tries"] == 1
    clips = client.get("/api/clips").get_json()["clips"]
    par_cle = {(clip["vod"], clip["debut"]): clip["choix"] for clip in clips}
    assert par_cle[(ident_a, 60.0)] == "garder"
    assert par_cle[(ident_b, 60.0)] is None

    reponse = client.post(
        "/api/choix",
        json={"vod": ident_b, "debut": 60.0, "fin": 90.0, "choix": "jeter"},
    )
    assert reponse.status_code == 200
    assert reponse.get_json()["tries"] == 2

    # Relancer la meme VOD cree un nouveau dossier mais retrouve les memes choix.
    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod_a)}).status_code == 200
    etat_relance = _attendre(client)
    assert etat_relance["etat"] == "termine"
    assert etat_relance["dossier"] != etat_a["dossier"]
    assert len(list((tmp_path / "clips").iterdir())) == 3
    donnees = client.get("/api/clips").get_json()
    assert donnees["total"] == 4
    assert donnees["tries"] == 2
    par_cle = {
        (clip["vod"], clip["debut"]): clip["choix"]
        for clip in donnees["clips"]
    }
    assert par_cle[(ident_a, 60.0)] == "garder"
    assert par_cle[(ident_b, 60.0)] == "jeter"

    # Persistance apres redemarrage.
    donnees = _client(tmp_path).get("/api/clips").get_json()
    assert donnees["tries"] == 2


def test_choix_historiques_vod1_et_vod2_restent_valides(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    _ecrire_serie(racine, "vod1")
    _ecrire_serie(racine, "vod2/standard")
    choix = tmp_path / "choix.csv"
    choix.write_text(
        "vod,debut,fin,choix,horodatage\n"
        "vod1,60.000,90.000,garder,2026-12-28T10:00:00+00:00\n"
        "vod2,60.000,90.000,jeter,2026-12-28T10:00:01+00:00\n",
        encoding="utf-8",
    )
    client = _client(tmp_path, racine, choix)

    clips = client.get("/api/clips").get_json()["clips"]
    assert {(clip["vod"], clip["choix"]) for clip in clips} == {
        ("vod1", "garder"),
        ("vod2", "jeter"),
    }
    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 60.0, "fin": 90.0, "choix": "jeter"},
    )
    assert reponse.status_code == 200
    with choix.open(encoding="utf-8", newline="") as handle:
        lignes = list(csv.DictReader(handle))
    assert {ligne["vod"]: ligne["choix"] for ligne in lignes} == {
        "vod1": "jeter",
        "vod2": "jeter",
    }


def test_source_json_invalide_ou_echec_cache_le_dossier(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    _ecrire_serie(racine, "ok_1")
    _ecrire_serie(racine, "echec_1", echec=True)
    dossier_invalide = _ecrire_serie(
        racine, "source_invalide", source={"chemin": "", "taille": 1, "date": "x"}
    )
    assert (dossier_invalide / "source.json").is_file()
    _ecrire_serie(
        racine,
        "source_absente",
        source=None,
    )
    # Un dossier parent marque en echec masque aussi ses sous-series.
    parent = racine / "parent_echec"
    _ecrire_serie(parent, "sous_serie", echec=False)
    (parent / "echec.json").write_text("{}", encoding="utf-8")

    clips = discover_clips(racine)
    assert [clip.serie for clip in clips] == [
        "ok_1",
        "source_absente",
    ]
    assert {clip.vod for clip in clips} == {"ok_1", "source_absente"}


def test_source_json_absent_garde_le_nom_de_dossier(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    _ecrire_serie(racine, "vod1")
    _ecrire_serie(racine, "vod2/standard")
    clips = discover_clips(racine)
    assert {(clip.serie, clip.vod) for clip in clips} == {
        ("vod1", "vod1"),
        ("vod2/standard", "vod2"),
    }


def test_securite_hote_origine_referer_et_fetch_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    racine = tmp_path / "clips"
    _ecrire_serie(racine, "vod1")
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path, racine)
    avant = _snapshot_fichiers(racine)
    lances = _fake_popen(monkeypatch)
    avant_dossier = set(racine.iterdir())

    for headers in (
        {"Host": "evil.example"},
        {"Host": "127.0.0.1.evil.example"},
        {"Origin": "https://evil.example"},
        {"Referer": "https://evil.example/page"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "null"},
        {"Origin": "http://localhost.evil.example"},
        {"Host": "127.0.0.1:99999"},
    ):
        reponse = client.get("/api/clips", headers=headers)
        assert reponse.status_code == 403, headers
        assert "Access-Control-Allow-Origin" not in reponse.headers

    # POST depuis un autre site refuse et aucun choix n'est ecrit.
    for headers in (
        {"Origin": "https://evil.example"},
        {"Referer": "https://evil.example/page"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        reponse = client.post(
            "/api/choix",
            json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "garder"},
            headers=headers,
        )
        assert reponse.status_code == 403, headers
    assert not (tmp_path / "choix.csv").exists()
    assert _snapshot_fichiers(racine) == avant

    # Un autre port local est refuse quand le Host en precise un.
    assert (
        client.post(
            "/api/choix",
            json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "garder"},
            headers={
                "Host": "127.0.0.1:5000",
                "Origin": "http://127.0.0.1:5001",
            },
        ).status_code
        == 403
    )
    assert not (tmp_path / "choix.csv").exists()

    # Une origine locale explicite reste acceptee, sans en-tete CORS ouvert.
    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "garder"},
        headers={
            "Host": "127.0.0.1:5000",
            "Origin": "http://127.0.0.1:5000",
            "Referer": "http://localhost:5000/",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert reponse.status_code == 200
    assert "Access-Control-Allow-Origin" not in reponse.headers

    # Le refus s'applique aussi au lancement d'une generation.
    reponse = client.post(
        "/api/nouvelle-vod/generer",
        json={"vod": str(vod)},
        headers={"Origin": "https://evil.example"},
    )
    assert reponse.status_code == 403
    assert lances == []
    assert set(racine.iterdir()) == avant_dossier


def test_aucun_fichier_existant_modifie_par_nouvelle_vod(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    racine = tmp_path / "clips"
    _ecrire_serie(racine, "vod1")
    avant = _snapshot_fichiers(racine)
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD-INTACTE")
    client = _client(tmp_path, racine)
    _fake_popen(monkeypatch, action=_action_succes)

    assert client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)}).status_code == 200
    _attendre(client)

    apres = _snapshot_fichiers(racine)
    for relatif, contenu in avant.items():
        assert apres[relatif] == contenu
    assert vod.read_bytes() == b"VOD-INTACTE"
    assert len(list(racine.iterdir())) == 2


@pytest.mark.parametrize("echec", [False, True])
def test_generation_enchaine_les_videos_verticales(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, echec: bool
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)
    ordre: list[str] = []

    def transcrire(dossier, progression):
        ordre.append("transcription")
        return 2

    def verticales(dossier, progression, parametres):
        ordre.append("verticales")
        assert parametres.outro().texte == "En live"
        progression(1, 2)
        assert "Vidéo verticale 1 sur 2" in client.get(
            "/api/nouvelle-vod/etat"
        ).get_json()["message"]
        if echec:
            raise RuntimeError("encodage impossible (test)")
        return 2

    monkeypatch.setattr(generation, "transcrire_clips", transcrire)
    monkeypatch.setattr(generation, "creer_verticales", verticales)

    reglages = {"active": True, "texte": "En live", "duree": 2}
    assert client.post("/api/parametres", json=reglages).status_code == 200
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    etat = _attendre(client)

    assert ordre == ["transcription", "verticales"]
    assert etat["clips_prets"] is True
    assert "Transcription terminee (2 clip(s))." in etat["message"]
    if echec:
        assert etat["etat"] == "erreur"
        assert "encodage impossible (test)" in etat["message"]
    else:
        assert etat["etat"] == "termine"
        assert "Vidéos verticales prêtes (2)." in etat["message"]
    assert len(client.get("/api/clips").get_json()["clips"]) == 2


def test_avancement_visible_pendant_apres_et_en_cas_d_erreur(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "ma VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    assert client.get("/api/nouvelle-vod/etat").get_json()["avancement"] is None
    sortie = (
        "Analyse du volume...\n"
        '@avancement {"etape": "son", "part": 0.5, "minutes": 60}\n'
        "@avancement pas du json\n"
        '@avancement {"etape": "decoupe", "index": 2, "total": 2}\n'
        "Termine : 2 clip(s) cree(s).\n"
    )
    lances = _fake_popen(monkeypatch, sortie=sortie, action=_action_succes)
    vus: list[dict] = []

    def etat():
        # Chaque lecture est celle d'une page rechargee.
        vus.append(client.get("/api/nouvelle-vod/etat").get_json())

    def transcrire(dossier, progression):
        etat()
        progression(2, 2)
        etat()
        return 2

    def verticales(dossier, progression, parametres):
        progression(2, 2)
        etat()
        raise RuntimeError("encodage impossible (test)")

    monkeypatch.setattr(generation, "transcrire_clips", transcrire)
    monkeypatch.setattr(generation, "creer_verticales", verticales)
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    fin = _attendre(client)

    assert lances[0].kwargs["env"]["CLIPPAH_AVANCEMENT"] == "1"
    assert lances[0].kwargs["env"]["PYTHONUNBUFFERED"] == "1"
    assert fin["vod_nom"] == "ma VOD.mp4"
    assert "@avancement" not in fin["message"]
    assert "Termine : 2 clip(s) cree(s)." in fin["message"]
    pourcentages = [vu["avancement"]["pourcentage"] for vu in [*vus, fin]]
    assert pourcentages == sorted(pourcentages)
    assert 0 < pourcentages[0] and pourcentages[-1] < 100
    transcription_en_cours = vus[1]["avancement"]["etapes"]
    assert [etape["etat"] for etape in transcription_en_cours] == [
        "fait",
        "fait",
        "fait",
        "en_cours",
        "a_venir",
    ]
    assert transcription_en_cours[3]["detail"] == "clip 2 sur 2"
    assert fin["etat"] == "erreur"
    assert fin["avancement"]["etapes"][-1]["etat"] == "erreur"
    assert fin["avancement"]["etapes"][-1]["detail"] == "clip 2 sur 2"
    assert fin["avancement"]["reste"] is None

    monkeypatch.setattr(generation, "creer_verticales", lambda *arguments: 2)
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    fin = _attendre(client)
    assert fin["avancement"]["pourcentage"] == 100
    assert {etape["etat"] for etape in fin["avancement"]["etapes"]} == {"fait"}


def test_echec_avant_le_premier_clip_montre_la_bonne_etape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)

    def echec(*arguments):
        raise RuntimeError("modele absent (test)")

    monkeypatch.setattr(generation, "transcrire_clips", echec)
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    etapes = _attendre(client)["avancement"]["etapes"]
    assert [e["cle"] for e in etapes if e["etat"] == "erreur"] == ["transcription"]


def test_sortie_volumineuse_ne_bloque_pas(tmp_path: Path) -> None:
    script = tmp_path / "bavard.py"
    script.write_text(
        "import sys\n"
        "for _ in range(3000):\n"
        "    print('o' * 100)\n"
        "    print('e' * 100, file=sys.stderr)\n"
        "sys.exit(3)\n",
        encoding="utf-8",
    )
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    manager = generation.GenerationManager(tmp_path / "clips", script=script)
    manager.lancer(str(vod), 0, None, 2, False)
    limite = time.monotonic() + 20
    while manager.est_en_cours() and time.monotonic() < limite:
        time.sleep(0.02)
    etat = manager.etat()
    assert etat["etat"] == "erreur"
    assert "code 3" in etat["message"]
    assert etat["message"].count("e" * 100) == 3000
    assert etat["avancement"]["etapes"][0]["etat"] == "erreur"


def test_page_montre_l_avancement(tmp_path: Path) -> None:
    client = _client(tmp_path)
    html = client.get("/nouvelle-vod").get_data(as_text=True)
    for attendu in (
        'role="progressbar"',
        'aria-valuemax="100"',
        'id="suivi-etape"',
        'id="suivi-etapes"',
        'id="suivi-temps"',
        'id="suivi-raison"',
        'id="indicateur-pourcentage"',
    ):
        assert attendu in html


def test_sans_transcription_les_videos_verticales_sont_faites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)
    vus: list[dict] = []

    def echec(dossier, progression):
        progression(1, 2)
        raise transcription.TranscriptionError("modèle whisper introuvable (test)")

    def verticales(dossier, progression, parametres):
        progression(1, 2)
        vus.append(client.get("/api/nouvelle-vod/etat").get_json())
        return 2

    monkeypatch.setattr(generation, "transcrire_clips", echec)
    monkeypatch.setattr(generation, "creer_verticales", verticales)
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    fin = _attendre(client)

    def etapes(etat: dict) -> dict[str, str]:
        return {e["cle"]: e["etat"] for e in etat["avancement"]["etapes"]}

    assert vus[0]["etat"] == "en_cours"
    assert etapes(vus[0])["transcription"] == "erreur"
    assert etapes(vus[0])["verticales"] == "en_cours"
    assert fin["sans_sous_titres"] is True
    assert fin["clips_prets"] is True
    assert etapes(fin)["transcription"] == "erreur"
    assert etapes(fin)["verticales"] == "fait"
    assert "Vidéos verticales prêtes (2)." in fin["message"]
    derniere = fin["message"].splitlines()[-1]
    assert "manque des sous-titres" in derniere
    assert "modèle whisper introuvable (test)" in derniere
    assert "Installer.bat" in derniere

    # Une analyse suivante complète repart de zéro.
    monkeypatch.setattr(generation, "transcrire_clips", lambda *arguments: 2)
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    fin = _attendre(client)
    assert fin["etat"] == "termine"
    assert fin["sans_sous_titres"] is False
    assert set(etapes(fin).values()) == {"fait"}


def test_deux_echecs_sont_tous_les_deux_signales(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD")
    client = _client(tmp_path)
    _fake_popen(monkeypatch, action=_action_succes)

    def echec(raison: str):
        def lever(*arguments):
            raise RuntimeError(raison)

        return lever

    monkeypatch.setattr(generation, "transcrire_clips", echec("sans modele (test)"))
    monkeypatch.setattr(generation, "creer_verticales", echec("sans encodeur (test)"))
    client.post("/api/nouvelle-vod/generer", json={"vod": str(vod)})
    fin = _attendre(client)
    assert fin["etat"] == "erreur"
    assert fin["sans_sous_titres"] is False
    assert "sans modele (test)" in fin["message"]
    assert "sans encodeur (test)" in fin["message"]


def test_chemin_colle_avec_les_guillemets_de_windows(tmp_path: Path) -> None:
    vod = tmp_path / "ma vod.mp4"

    assert generation._valider_generation({"vod": f' "{vod}" '})[0] == str(vod)
