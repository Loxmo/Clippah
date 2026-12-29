"""Tests du best of : choix des passages, corrections et page."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import threading
import time

import pytest

import best_of
from best_of import BestOfErreur, BestOfs, choisir, duree_totale, fusionner
from best_of import trouver_candidats
from detection import Peak
from interface import create_app

DECOUPE = {"duree": 30.0, "avant": 2 / 3, "ecart_min": 6.0, "filtrer_souffle": True}


def pic(instant: float, score: float) -> Peak:
    return Peak(instant, -10.0, -10.0 - score, score, instant, instant)


def bornes(passages) -> list[tuple[float, float]]:
    return [(p["debut"], p["fin"]) for p in passages]


def test_candidats_du_meilleur_au_moins_bon_sans_toucher_aux_clips_tries() -> None:
    pics = [pic(100, 8), pic(110, 20), pic(300, 12), pic(500, 30), pic(700, 9)]
    candidats = trouver_candidats(pics, 1000, 30, 2 / 3, [(490, 520)])
    # 500 est déjà trié ; 100 montre le même moment que 110.
    assert bornes(candidats) == [(90, 120), (280, 310), (680, 710)]


def test_les_clips_gardes_d_abord_puis_la_duree_voulue() -> None:
    candidats = [{"debut": d, "fin": d + 30.0} for d in (900.0, 300.0, 600.0, 0.0)]
    passages = choisir([(500.0, 530.0)], [], candidats, 90)
    assert bornes(passages) == [(300, 330), (500, 530), (900, 930)]
    assert [p["garde"] for p in passages] == [False, True, False]


def test_les_clips_gardes_restent_meme_au_dela_de_la_duree() -> None:
    gardes = [(d, d + 30.0) for d in (0.0, 100.0, 200.0)]
    assert bornes(choisir(gardes, [], [{"debut": 400.0, "fin": 430.0}], 30)) == gardes


def test_moments_voisins_reunis_sauf_autour_d_un_clip_jete() -> None:
    a = {"debut": 0.0, "fin": 30.0, "garde": False}
    b = {"debut": 33.0, "fin": 63.0, "garde": True}
    assert fusionner([b, a]) == [{"debut": 0.0, "fin": 63.0, "garde": True}]
    assert bornes(fusionner([a, b], [(30.0, 33.0)])) == [(0, 30), (33, 63)]


def attendre(best_ofs: BestOfs, ident: str) -> dict:
    limite = time.monotonic() + 5
    while best_ofs.preparation(ident)["en_cours"]:
        assert time.monotonic() < limite
        time.sleep(0.01)
    return best_ofs.preparation(ident)


CANDIDATS = [{"debut": d, "fin": d + 30.0} for d in (100.0, 300.0, 500.0, 700.0, 900.0, 60.0)]


@pytest.fixture
def prepare(tmp_path: Path, monkeypatch) -> tuple[BestOfs, str]:
    """VOD de 1 000 s : 4 minutes voulues, 1 clip gardé et 6 candidats."""
    monkeypatch.setattr(
        best_of, "analyser", lambda *_: (1000.0, [dict(c) for c in CANDIDATS])
    )
    best_ofs = BestOfs(tmp_path / "best_of")
    best_ofs.preparer("v", "Ma VOD", tmp_path / "v.mp4", 3, [(200.0, 230.0)], [], DECOUPE)
    ident = best_of.identifiant("v")
    assert attendre(best_ofs, ident)["erreur"] is None
    return best_ofs, ident


def test_preparation_enregistree_et_relue(prepare, tmp_path: Path) -> None:
    _, ident = prepare
    fiche = BestOfs(tmp_path / "best_of").lire(ident)
    assert bornes(fiche["passages"]) == [
        (100, 130), (200, 230), (300, 330), (500, 530), (700, 730), (900, 930),
    ]  # fmt: skip
    assert duree_totale(fiche["passages"]) == 180


def test_retirer_deplacer_rallonger_puis_revenir(prepare) -> None:
    best_ofs, ident = prepare
    avant = best_ofs.lire(ident)["passages"]
    demande = [dict(p) for p in reversed(avant[1:])]
    demande[0]["fin"] = 950.0
    best_ofs.modifier(ident, demande)
    fiche = best_ofs.lire(ident)
    assert bornes(fiche["passages"])[0] == (900, 950)
    assert [p["id"] for p in fiche["retires"]] == ["p0"]
    best_ofs.modifier(ident, avant)
    fiche = best_ofs.lire(ident)
    assert fiche["passages"] == avant and fiche["retires"] == []


def test_un_moment_retire_n_est_pas_repropose(prepare) -> None:
    best_ofs, ident = prepare
    best_ofs.modifier(ident, best_ofs.lire(ident)["passages"][1:])
    ajoute = best_ofs.ajouter(ident)
    passages = best_ofs.lire(ident)["passages"]
    assert (passages[0]["id"], passages[0]["debut"]) == (ajoute, 60)
    with pytest.raises(BestOfErreur, match="plus d'autre moment"):
        best_ofs.ajouter(ident)


@pytest.mark.parametrize(
    "changement",
    [
        {"fin": 101.0},
        {"debut": -1.0},
        {"fin": 1200.0},
        {"fin": 210.0},
        {"fin": None},
        {"debut": float("nan")},
        {"id": "inconnu"},
        {"id": []},
    ],
)
def test_correction_fausse_refusee_sans_rien_changer(prepare, changement) -> None:
    best_ofs, ident = prepare
    avant = best_ofs.lire(ident)
    demande = [dict(p) for p in avant["passages"]]
    demande[0].update(changement)
    with pytest.raises(BestOfErreur):
        best_ofs.modifier(ident, demande)
    for vide in (None, [], [demande[1], demande[1]]):
        with pytest.raises(BestOfErreur):
            best_ofs.modifier(ident, vide)
    assert best_ofs.lire(ident) == avant


def test_une_preparation_ratee_garde_le_best_of(prepare, tmp_path: Path, monkeypatch) -> None:
    best_ofs, ident = prepare
    avant = best_ofs.lire(ident)

    def rater(*_):
        raise OSError("disque débranché")

    monkeypatch.setattr(best_of, "analyser", rater)
    best_ofs.preparer("v", "Ma VOD", tmp_path / "v.mp4", 12, [], [], DECOUPE)
    assert "disque débranché" in attendre(best_ofs, ident)["erreur"]
    assert best_ofs.lire(ident) == avant


def test_fichier_plus_court_que_les_clips_refuse(prepare, tmp_path: Path) -> None:
    best_ofs, ident = prepare
    best_ofs.preparer("v", "V", tmp_path / "v.mp4", 12, [(1500.0, 1530.0)], [], DECOUPE)
    assert "plus court" in attendre(best_ofs, ident)["erreur"]


def test_une_seule_preparation_a_la_fois(tmp_path: Path, monkeypatch) -> None:
    suite = threading.Event()

    def analyser(*_):
        suite.wait(5)
        return 1000.0, CANDIDATS

    monkeypatch.setattr(best_of, "analyser", analyser)
    best_ofs = BestOfs(tmp_path)
    best_ofs.preparer("v", "V", tmp_path, 12, [], [], DECOUPE)
    try:
        with pytest.raises(best_of.BestOfOccupe):
            best_ofs.preparer("w", "W", tmp_path, 12, [], [], DECOUPE)
        assert best_ofs.est_en_cours()
    finally:
        suite.set()
    attendre(best_ofs, best_of.identifiant("v"))
    assert not best_ofs.est_en_cours()


def test_fichier_abime_ignore(prepare, tmp_path: Path) -> None:
    best_ofs, ident = prepare
    fichier = tmp_path / "best_of" / f"{ident}.json"
    fiche = json.loads(fichier.read_text(encoding="utf-8"))
    for abime in ("{", "[]", json.dumps({**fiche, "passages": [{"debut": 3}]})):
        fichier.write_text(abime, encoding="utf-8")
        assert best_ofs.lire(ident) is None


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    """Une VOD de 2 000 octets, avec un clip gardé, un clip jeté et un choix."""
    vod = tmp_path / "live.mp4"
    vod.write_bytes(b"v" * 2000)
    serie = tmp_path / "clips" / "live_1"
    with_source = {"chemin": str(vod), "taille": 2000, "date_ns": 1}
    for nom in ("clip_01", "clip_02"):
        (serie / nom).mkdir(parents=True)
        (serie / nom / f"{nom}.mp4").write_bytes(b"clip")
    (serie / "clip_01" / "clip_01.srt").write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nBonjour à tous\n", encoding="utf-8"
    )
    (serie / "source.json").write_text(json.dumps(with_source), encoding="utf-8")
    with (serie / "clips.csv").open("w", encoding="utf-8", newline="") as fichier:
        csv.writer(fichier).writerows(
            [["nom", "debut", "fin"], ["clip_01.mp4", 200, 230], ["clip_02.mp4", 400, 430]]
        )
    recus: list = []

    def analyser(chemin, decoupe, interdits, progression):
        recus.append((chemin, interdits))
        return 1000.0, [dict(c) for c in CANDIDATS]

    monkeypatch.setattr(best_of, "analyser", analyser)
    app = create_app(tmp_path / "clips", tmp_path / "choix.csv")
    client = app.test_client()
    clips = client.get("/api/clips").get_json()["clips"]
    for clip, choix in zip(clips, ("garder", "jeter")):
        client.post("/api/choix", json={**clip, "choix": choix})
    client.recus = recus
    client.vod = vod
    client.best_ofs = app.extensions["best_ofs"]
    return client


def test_rien_n_est_prepare_sans_demande(client) -> None:
    (vod,) = client.get("/api/best-of").get_json()["vods"]
    assert (vod["nom"], vod["duree"]) == ("live", None)
    etat = client.get(vod["url"]).get_json()
    assert etat["passages"] is None and etat["gardes"] == 1 and etat["vod_presente"]
    assert client.recus == []
    assert client.get(f"/media-vod/{vod['id']}").status_code == 404


def test_preparer_corriger_et_lire_par_la_page(client) -> None:
    (vod,) = client.get("/api/best-of").get_json()["vods"]
    assert client.post(f"{vod['url']}/preparer", json={"minutes": 3}).status_code == 200
    attendre(client.best_ofs, vod["id"])
    assert client.recus == [(client.vod.resolve(), [(200, 230), (400, 430)])]
    etat = client.get(vod["url"]).get_json()
    garde = next(p for p in etat["passages"] if p["garde"])
    assert garde["phrase"] == "Bonjour à tous"
    reponse = client.put(vod["url"], json={"passages": etat["passages"][1:]})
    assert len(reponse.get_json()["passages"]) == len(etat["passages"]) - 1
    ajout = client.post(f"{vod['url']}/ajouter").get_json()
    assert ajout["ajoute"] in [p["id"] for p in ajout["passages"]]
    assert client.put(vod["url"], json={"passages": []}).status_code == 409
    extrait = client.get(etat["video_url"], headers={"Range": "bytes=10-19"})
    assert (extrait.status_code, extrait.data) == (206, b"v" * 10)


def test_vod_deplacee_retrouvee_mais_pas_remplacee_par_une_autre(client, tmp_path) -> None:
    (vod,) = client.get("/api/best-of").get_json()["vods"]
    ailleurs = tmp_path / "ailleurs.mp4"
    client.vod.rename(ailleurs)
    url = f"{vod['url']}/preparer"
    reponse = client.post(url, json={"minutes": 3})
    assert reponse.status_code == 409 and reponse.get_json()["vod_introuvable"]
    autre = tmp_path / "autre.mp4"
    autre.write_bytes(b"x")
    reponse = client.post(url, json={"minutes": 3, "chemin": str(autre)})
    assert "pas la même VOD" in reponse.get_json()["erreur"]
    assert client.post(url, json={"minutes": 3, "chemin": str(ailleurs)}).status_code == 200
    attendre(client.best_ofs, vod["id"])
    assert client.get(vod["url"]).get_json()["vod_presente"]


@pytest.mark.parametrize("minutes", [None, 0, 15, 12.5, True, "12"])
def test_duree_invalide_refusee(client, minutes) -> None:
    (vod,) = client.get("/api/best-of").get_json()["vods"]
    reponse = client.post(f"{vod['url']}/preparer", json={"minutes": minutes})
    assert reponse.status_code == 409 and client.recus == []


def test_vod_inconnue(client) -> None:
    for url in ("/api/best-of/0000", "/media-vod/0000", "/media-vod/..%2Fchoix"):
        assert client.get(url).status_code == 404
    assert client.post("/api/best-of/0000/preparer", json={"minutes": 12}).status_code == 404
