"""Tests de l'import de clips Twitch déjà faits, sans jamais appeler Twitch."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import subprocess
import time
import urllib.error

import pytest

import envoi_youtube
import generation
import montage_auto
from bibliotheque import discover_clips
from interface import create_app
from media import find_ffmpeg_tools
import twitch
from twitch import ClipTwitch, TwitchErreur, code_du_lien

CODE = "CulturedAmazingKuduDatSheffy-TiZ_-ixAGYR3y2Uy"


def _reponse(**champs) -> dict:
    clip = {
        "title": "  Le toit   s'effondre ",
        "broadcaster": {"displayName": "Chaine"},
        "game": {"displayName": "Satisfactory"},
        "playbackAccessToken": {"signature": "sig", "value": '{"a":1}'},
        "videoQualities": [
            {"quality": "720", "frameRate": 60, "sourceURL": "https://v.test/720.mp4"},
            {"quality": "1080", "frameRate": 30, "sourceURL": "https://v.test/30.mp4"},
            {"quality": "1080", "frameRate": 60, "sourceURL": "https://v.test/60.mp4"},
            {"quality": "2160", "frameRate": 60, "sourceURL": "file:///secret"},
        ],
    }
    return {"data": {"clip": {**clip, **champs}}}


@pytest.mark.parametrize(
    "lien",
    [
        f"https://www.twitch.tv/xqc/clip/{CODE}",
        f"https://www.twitch.tv/xqc/clip/{CODE}?filter=clips&range=7d",
        f"twitch.tv/xqc/clip/{CODE}/",
        f"https://m.twitch.tv/clip/{CODE}",
        f"https://clips.twitch.tv/{CODE}",
        f"https://clips.twitch.tv/embed?clip={CODE}&parent=x",
    ],
)
def test_liens_reconnus(lien: str) -> None:
    assert code_du_lien(lien) == CODE


@pytest.mark.parametrize(
    "lien",
    [
        "",
        "bonjour",
        "https://www.twitch.tv/xqc",
        "https://www.twitch.tv/videos/123",
        f"https://www.twitch.tv.exemple.com/xqc/clip/{CODE}",
        f"https://exemple.com/xqc/clip/{CODE}",
        'https://clips.twitch.tv/a"b',
        "http://[clips.twitch.tv/abc",
        r"C:\videos\clip.mp4",
    ],
)
def test_autres_liens_refuses(lien: str) -> None:
    assert code_du_lien(lien) is None


def test_meilleure_qualite_et_titre_nettoye() -> None:
    clip = twitch.lire_reponse(_reponse())
    assert clip.titre == "Le toit s'effondre"
    assert (clip.chaine, clip.jeu) == ("Chaine", "Satisfactory")
    assert clip.adresse == "https://v.test/60.mp4?sig=sig&token=%7B%22a%22%3A1%7D"


@pytest.mark.parametrize(
    ("donnees", "message"),
    [
        ({"data": {"clip": None}}, "supprimé"),
        ({"errors": [{"message": "x"}]}, "autre chose"),
        ([], "autre chose"),
        (_reponse(videoQualities=[]), "ne donne pas la vidéo"),
        (_reponse(playbackAccessToken=None), "ne donne pas la vidéo"),
    ],
)
def test_reponses_inutilisables(donnees, message: str) -> None:
    with pytest.raises(TwitchErreur, match=message):
        twitch.lire_reponse(donnees)


class _FauxReseau(io.BytesIO):
    def __init__(self, contenu: bytes, longueur: int | None = None) -> None:
        super().__init__(contenu)
        self.headers = {} if longueur is None else {"Content-Length": str(longueur)}


def test_telechargement_incomplet_ou_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sortie = tmp_path / "clip.mp4"
    adresse = "https://v.test/60.mp4?sig=SECRET"

    def ouvrir(reponse):
        monkeypatch.setattr(twitch.urllib.request, "urlopen", reponse)

    ouvrir(lambda *a, **k: _FauxReseau(b"abcd", 4))
    twitch.telecharger(adresse, sortie)
    assert sortie.read_bytes() == b"abcd"

    ouvrir(lambda *a, **k: _FauxReseau(b"abc", 4))
    with pytest.raises(TwitchErreur, match="incomplet"):
        twitch.telecharger(adresse, sortie)

    def refus(*arguments, **options):
        raise urllib.error.HTTPError(adresse, 403, "non", {}, io.BytesIO())

    ouvrir(refus)
    with pytest.raises(TwitchErreur, match="403") as erreur:
        twitch.telecharger(adresse, sortie)
    assert "SECRET" not in str(erreur.value)

    monkeypatch.setattr(twitch, "TAILLE_MAX", 2)
    ouvrir(lambda *a, **k: _FauxReseau(b"abcd", 4))
    with pytest.raises(TwitchErreur, match="trop lourde"):
        twitch.telecharger(adresse, sortie)


@pytest.fixture(scope="module")
def video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    sortie = tmp_path_factory.mktemp("source") / "Mon clip.mp4"
    subprocess.run(
        [
            find_ffmpeg_tools().ffmpeg, "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-pix_fmt", "yuv420p", "-shortest", str(sortie),
        ],
        check=True,
    )  # fmt: skip
    return sortie


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, video: Path):
    def chercher(code: str) -> ClipTwitch:
        if code == "Absent":
            raise TwitchErreur("ce clip n'existe pas ou a été supprimé")
        return ClipTwitch(f"Titre <{code}>", "Chaine", "Satisfactory", "https://v.test/x")

    monkeypatch.setattr(twitch, "chercher", chercher)
    monkeypatch.setattr(
        twitch, "telecharger", lambda adresse, sortie: sortie.write_bytes(video.read_bytes())
    )
    monkeypatch.setattr(generation, "transcrire_clips", lambda dossier, suivi: 1)
    monkeypatch.setattr(generation, "creer_verticales", lambda dossier, suivi, reglages: 1)
    app = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube")
    app.config["TESTING"] = True
    return app.test_client()


def _importer(client, liens: str, **options) -> dict:
    reponse = client.post("/api/nouvelle-vod/importer", json={"liens": liens, **options})
    assert reponse.status_code == 200, reponse.get_json()
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        etat = client.get("/api/nouvelle-vod/etat").get_json()
        if etat["etat"] != "en_cours":
            return etat
        time.sleep(0.05)
    raise AssertionError("import trop long")


def test_clips_importes_gardes_et_prets_pour_l_export(
    client, tmp_path: Path, video: Path
) -> None:
    etat = _importer(
        client,
        f"https://clips.twitch.tv/Un\nhttps://clips.twitch.tv/Absent\n\n"
        f'"{video}"\nhttps://twitch.tv/x/clip/Un\n',
    )
    assert etat["etat"] == "termine"
    assert etat["importation"] is True
    assert "1 clip(s) non importé(s)" in etat["avertissement"]
    assert "Absent" in etat["avertissement"]
    assert [e["cle"] for e in etat["avancement"]["etapes"]] == [
        "import", "transcription", "verticales",
    ]  # fmt: skip

    clips = discover_clips(tmp_path / "clips")
    assert [clip.titre for clip in clips] == ["Titre <Un>", "Mon clip"]
    # Chaque clip a son propre moment : les choix ne se mélangent pas.
    assert clips[0].debut == 0 and clips[1].debut == clips[0].fin
    assert clips[0].fin == pytest.approx(2, abs=0.1)

    export = client.get("/api/export").get_json()["clips"]
    assert [clip["titre"] for clip in export] == ["Titre <Un>", "Mon clip"]
    assert export[0]["vod_nom"].startswith("Clips Twitch du ")
    assert envoi_youtube.lire(clips[0].video)["titre"] == "Titre Un"
    assert envoi_youtube.lire(clips[0].video)["jeu"] == "Satisfactory"
    # Pas de VOD d'origine : rien à proposer dans Best of.
    assert client.get("/api/best-of").get_json()["vods"] == []
    assert video.is_file()


def test_clip_deja_importe_n_est_pas_repris(client, tmp_path: Path) -> None:
    _importer(client, "https://clips.twitch.tv/Un")
    reponse = client.post(
        "/api/nouvelle-vod/importer", json={"liens": "https://twitch.tv/x/clip/Un"}
    )
    assert reponse.status_code == 400
    assert "déjà importé" in reponse.get_json()["erreur"]

    etat = _importer(client, "https://clips.twitch.tv/Un\nhttps://clips.twitch.tv/Deux")
    assert "1 clip(s) déjà importé(s)" in etat["avertissement"]
    assert len(discover_clips(tmp_path / "clips")) == 2


def test_import_entierement_rate_ne_laisse_rien(client, tmp_path: Path) -> None:
    etat = _importer(client, "https://clips.twitch.tv/Absent")
    assert etat["etat"] == "erreur"
    assert "supprimé" in etat["message"]
    assert list((tmp_path / "clips").iterdir()) == []


@pytest.mark.parametrize(
    "corps",
    [None, {}, {"liens": " \n"}, {"liens": 3}, {"liens": "https://exemple.com/clip"},
     {"liens": "clip.mp4"}, {"liens": "clips.twitch.tv/Un", "sans_sous_titres": "oui"}, {"liens": "\n".join(f"clips.twitch.tv/a{i}" for i in range(21))}],
)  # fmt: skip
def test_demandes_refusees(client, corps) -> None:
    assert client.post("/api/nouvelle-vod/importer", json=corps).status_code == 400


def test_video_trop_longue_refusee(
    client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(generation, "DUREE_MAX_IMPORT", 1.0)
    etat = _importer(client, "https://clips.twitch.tv/Un")
    assert etat["etat"] == "erreur"
    assert "Générer des clips" in etat["message"]


def test_titre_garde_apres_suppression_d_un_clip(client, tmp_path: Path) -> None:
    """Stockage réécrit clips.csv : la colonne du titre doit y rester."""
    _importer(client, "clips.twitch.tv/Un\nclips.twitch.tv/Deux")
    fichier = next((tmp_path / "clips").glob("*/clips.csv"))
    with fichier.open(encoding="utf-8", newline="") as lu:
        assert csv.DictReader(lu).fieldnames[-1] == "titre"
    source = json.loads((fichier.parent / "source.json").read_text(encoding="utf-8"))
    assert source["clips_twitch"] == ["Un", "Deux"]


@pytest.mark.parametrize("coche", [False, True])
def test_case_sans_sous_titres(
    client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, coche: bool
) -> None:
    """Le texte est gardé, mais ne revient pas dans la vidéo quand elle est refaite."""
    incrustes = []

    def transcrire(dossier, suivi) -> int:
        srt = Path(dossier) / "clip_01" / "clip_01.srt"
        srt.write_text("1\n00:00:00,100 --> 00:00:01,000\nBonjour\n", encoding="utf-8")
        return 1

    def creer(clip, sortie, montage, captions=(), **options) -> Path:
        incrustes.append([caption.text for caption in captions])
        sortie.write_bytes(b"video")
        return sortie

    monkeypatch.setattr(generation, "transcrire_clips", transcrire)
    monkeypatch.setattr(
        generation, "creer_verticales",
        lambda dossier, suivi, reglages: montage_auto.creer_verticales(dossier, suivi, reglages),
    )  # fmt: skip
    monkeypatch.setattr(montage_auto, "creer_vertical", creer)
    corps = {"sans_sous_titres": True} if coche else {}
    etat = _importer(client, "https://clips.twitch.tv/Un", **corps)
    assert etat["etat"] == "termine", etat["message"]

    clip = client.get("/api/export").get_json()["clips"][0]
    assert clip["phrase"] == "Bonjour"
    montage = client.get(clip["montage_url"]).get_json()
    assert montage["afficher_sous_titres"] is not coche
    assert montage["sous_titres"][0]["texte"] == "Bonjour"
    automatique = client.get(f"{clip['montage_url']}?automatique=1").get_json()
    assert automatique["afficher_sous_titres"] is not coche

    def refaire() -> None:
        nombre = len(incrustes)
        client.post(clip["creer_url"])
        limite = time.monotonic() + 30
        while len(incrustes) == nombre and time.monotonic() < limite:
            time.sleep(0.05)

    refaire()
    client.put(clip["montage_url"], json={**montage, "decalage_texte": 10})
    refaire()
    attendu = [] if coche else ["Bonjour"]
    assert incrustes == [attendu] * 3

    client.put(clip["montage_url"], json={**montage, "afficher_sous_titres": True})
    refaire()
    assert incrustes[-1] == ["Bonjour"]
    faux = client.put(clip["montage_url"], json={**montage, "afficher_sous_titres": "non"})
    assert faux.status_code == 400


def _vod(tmp_path: Path, video: Path, nom: str = "A_ma_vod") -> Path:
    """Une VOD découpée, sans source.json, avec deux clips."""
    dossier = tmp_path / "clips" / nom
    for clip in ("clip_01", "clip_02"):
        (dossier / clip).mkdir(parents=True)
        (dossier / clip / f"{clip}.mp4").write_bytes(video.read_bytes())
    (dossier / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,0,2,1,\nclip_02.mp4,5,7,6,\n", encoding="utf-8"
    )
    return dossier


def _dater(tmp_path: Path, code: str, date_ns: int) -> Path:
    """Change la date d'un import ; un nouvel identifiant demande un nouveau choix."""
    for fichier in (tmp_path / "clips").glob("*/source.json"):
        source = json.loads(fichier.read_text(encoding="utf-8"))
        if source["clips_twitch"][0] == code:
            source["date_ns"] = date_ns
            fichier.write_text(json.dumps(source), encoding="utf-8")
            return fichier.parent
    raise AssertionError(code)


def _choisir(client, clip: dict, choix: str) -> None:
    reponse = client.post("/api/choix", json={
        "vod": clip["vod"], "debut": clip["debut"], "fin": clip["fin"], "choix": choix,
    })  # fmt: skip
    assert reponse.status_code == 200, reponse.get_json()


def test_imports_ranges_ensemble(client, tmp_path: Path, video: Path) -> None:
    """Un seul groupe, le dernier import d'abord, sans toucher à ceux des VOD."""
    _vod(tmp_path, video)
    _vod(tmp_path, video, "z_autre_vod")
    _importer(client, "clips.twitch.tv/Ancien")
    _importer(client, "clips.twitch.tv/Recent1\nclips.twitch.tv/Recent2")
    _dater(tmp_path, "Ancien", 10**18)
    _dater(tmp_path, "Recent1", 2 * 10**18)

    clips = client.get("/api/clips").get_json()["clips"]
    assert [(c["groupe"], c["titre"] or c["clip"]) for c in clips] == [
        ("A_ma_vod", "clip_01"), ("A_ma_vod", "clip_02"),
        (":twitch", "Titre <Recent1>"), (":twitch", "Titre <Recent2>"),
        (":twitch", "Titre <Ancien>"),
        ("z_autre_vod", "clip_01"), ("z_autre_vod", "clip_02"),
    ]  # fmt: skip
    assert {c["groupe_nom"] for c in clips} == {"A_ma_vod", "Clips Twitch", "z_autre_vod"}
    assert len({c["cle"] for c in clips}) == 7

    for clip in clips:
        _choisir(client, clip, "garder")
    export = client.get("/api/export").get_json()["clips"]
    assert [(c["cle"], c["groupe"]) for c in export] == [(c["cle"], c["groupe"]) for c in clips]
    # Une action sur un seul clip renvoie le même groupe que la liste.
    seul = client.post(export[2]["tiktok_url"] + "/publiee", json={"publiee": True}).get_json()
    assert (seul["cle"], seul["groupe"]) == (export[2]["cle"], ":twitch")

    lives = {v["nom"]: v for v in client.get("/api/accueil").get_json()["lives"]}
    assert set(lives) == {"A_ma_vod", "Clips Twitch", "z_autre_vod"}
    assert (lives["Clips Twitch"]["total"], lives["Clips Twitch"]["publies"]) == (3, 1)


def test_supprimer_un_import_laisse_les_autres(client, tmp_path: Path, video: Path) -> None:
    vod = _vod(tmp_path, video)
    for code in ("Un", "Deux\nclips.twitch.tv/Trois"):
        _importer(client, f"clips.twitch.tv/{code}")
    un, deux = _dater(tmp_path, "Un", 10**18), _dater(tmp_path, "Deux", 2 * 10**18)

    def supprimer(dossier: Path, action: str) -> dict:
        cartes = client.get("/api/stockage").get_json()["dossiers"]
        carte = next(c for c in cartes if c["serie"] == dossier.name)
        corps = {"action": action, "jeton": carte["jeton"]}
        apercu = client.post("/api/stockage/apercu", json=corps).get_json()
        corps["jeton_apercu"] = apercu["jeton_apercu"]
        assert client.post("/api/stockage/supprimer", json=corps).status_code == 200
        return apercu

    cartes = client.get("/api/stockage").get_json()["dossiers"]
    assert [(c["serie"], c["groupe"]) for c in cartes] == [
        (vod.name, vod.name), (deux.name, ":twitch"), (un.name, ":twitch"),
    ]  # fmt: skip
    assert cartes[1]["titres"] == ["Titre <Deux>", "Titre <Trois>"]

    clips = client.get("/api/clips").get_json()["clips"]
    _choisir(client, next(c for c in clips if c["titre"] == "Titre <Deux>"), "jeter")
    assert supprimer(deux, "clips_jetes")["clips"] == 1
    restants = [c.titre for c in discover_clips(tmp_path / "clips") if c.titre]
    assert sorted(restants) == ["Titre <Trois>", "Titre <Un>"]
    assert supprimer(un, "dossier")["clips"] == 1
    assert not un.exists() and deux.is_dir()
    assert [c.titre for c in discover_clips(tmp_path / "clips")] == ["", "", "Titre <Trois>"]
