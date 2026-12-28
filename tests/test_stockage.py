"""Tests de la page Stockage (suppression definitive des clips uniquement)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

import interface
from bibliotheque import ChoiceStore, identifiant_source, info_source_vod
from interface import create_app
import stockage


def _creer_serie(
    racine: Path,
    serie: str,
    clips: list[tuple[str, float, float]],
    *,
    source: dict | None = None,
    echec: bool = False,
) -> Path:
    dossier = racine / serie
    dossier.mkdir(parents=True, exist_ok=True)
    if clips or not echec:
        with (dossier / "clips.csv").open(
            "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["nom", "debut", "fin", "pic", "score"])
            for clip_id, debut, fin in clips:
                dossier_clip = dossier / clip_id
                dossier_clip.mkdir()
                (dossier_clip / f"{clip_id}.mp4").write_bytes(
                    f"FAKEVIDEO-{serie}-{clip_id}".encode("utf-8")
                )
                (dossier_clip / f"{clip_id}.srt").write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\nSalut\n",
                    encoding="utf-8",
                )
                writer.writerow(
                    [
                        f"{clip_id}.mp4",
                        f"{debut:.3f}",
                        f"{fin:.3f}",
                        f"{debut + (fin - debut) * 2 / 3:.3f}",
                        "10.00",
                    ]
                )
    if source is not None:
        (dossier / "source.json").write_text(
            json.dumps(source, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    if echec:
        (dossier / "echec.json").write_text(
            json.dumps({"message": "analyse en echec", "code": 1}),
            encoding="utf-8",
        )
    return dossier


def _snapshot(dossier: Path) -> dict[str, str]:
    return {
        chemin.relative_to(dossier).as_posix(): hashlib.sha256(
            chemin.read_bytes()
        ).hexdigest()
        for chemin in sorted(dossier.rglob("*"))
        if chemin.is_file()
    }


def _taille_et_fichiers(dossier: Path) -> tuple[int, int]:
    fichiers = 0
    taille = 0
    for chemin in dossier.rglob("*"):
        if chemin.is_file():
            fichiers += 1
            taille += chemin.stat().st_size
    return fichiers, taille


@pytest.fixture
def arbre(tmp_path: Path) -> dict[str, Path]:
    racine = tmp_path / "clips"
    vod = tmp_path / "VOD.mp4"
    vod.write_bytes(b"VOD-INTACTE-A-NE-JAMAIS-TOUCHER")
    source = info_source_vod(vod)
    generate = "ma_vod_20261228-120000"

    _creer_serie(
        racine,
        "vod1",
        [
            ("clip_01", 60.0, 90.0),
            ("clip_02", 100.0, 130.0),
            ("clip_03", 140.0, 170.0),
        ],
    )
    _creer_serie(
        racine,
        "vod2/standard",
        [("clip_01", 827.0, 857.0), ("clip_02", 1057.5, 1087.5)],
    )
    _creer_serie(
        racine,
        "vod2/reparti",
        [("clip_01", 827.0, 857.0), ("clip_02", 1057.5, 1087.5)],
    )
    _creer_serie(
        racine,
        generate,
        [("clip_01", 10.0, 40.0), ("clip_02", 50.0, 80.0)],
        source=source,
    )
    _creer_serie(racine, "echec_20261228-130000", [], echec=True)

    choix = tmp_path / "choix.csv"
    store = ChoiceStore(choix)
    store.set("vod1", 60.0, 90.0, "jeter")
    store.set("vod1", 100.0, 130.0, "garder")
    store.set("vod2", 827.0, 857.0, "jeter")
    store.set("vod2", 1057.5, 1087.5, "garder")
    vod_id = identifiant_source(source)
    store.set(vod_id, 10.0, 40.0, "jeter")
    store.set(vod_id, 50.0, 80.0, "garder")
    return {
        "tmp": tmp_path,
        "clips": racine,
        "choix": choix,
        "vod": vod,
        "source": source,
        "generate": generate,
    }


def _app(arbre: dict[str, Path]):
    app = create_app(arbre["clips"], arbre["choix"])
    app.config["TESTING"] = True
    return app


def _client(arbre: dict[str, Path]):
    return _app(arbre).test_client()


def _dossiers(client) -> dict[str, dict]:
    reponse = client.get("/api/stockage")
    assert reponse.status_code == 200
    return {d["serie"]: d for d in reponse.get_json()["dossiers"]}


def _apercu(client, dossier: dict, action: str) -> dict:
    reponse = client.post(
        "/api/stockage/apercu",
        json={"action": action, "jeton": dossier["jeton"]},
    )
    assert reponse.status_code == 200, reponse.get_data(as_text=True)
    return reponse.get_json()


def _supprimer(client, dossier: dict, action: str, apercu: dict):
    return client.post(
        "/api/stockage/supprimer",
        json={
            "action": action,
            "jeton": dossier["jeton"],
            "jeton_apercu": apercu["jeton_apercu"],
        },
    )


def _creer_jonction(lien: Path, cible: Path) -> None:
    if os.name == "nt":
        resultat = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(lien), str(cible)],
            capture_output=True,
            text=True,
            shell=False,
        )
        if resultat.returncode != 0:
            pytest.skip("jonction Windows indisponible")
    else:
        try:
            os.symlink(cible, lien, target_is_directory=True)
        except OSError:
            pytest.skip("lien symbolique indisponible")


def _retirer_jonction(lien: Path) -> None:
    try:
        if os.name == "nt":
            os.rmdir(lien)
        else:
            os.unlink(lien)
    except OSError:
        pass


def test_page_stockage_boutons_et_liens(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    reponse = client.get("/stockage")
    html = reponse.get_data(as_text=True)

    assert reponse.status_code == 200
    for attendu in (
        "Stockage",
        "Supprimer les clips jetés",
        "Supprimer ce dossier",
        "irréversible",
        "définitive",
        "sans passage par la Corbeille",
        "Les VOD ne sont jamais modifiées",
        "choix.csv",
        "data-inventaire-url",
        "data-apercu-url",
        "data-supprimer-url",
        "static/stockage.js",
        "static/interface.css",
        'id="dialogue-suppression"',
        'id="btn-confirmer"',
        'id="btn-annuler"',
    ):
        assert attendu in html
    assert "http://" not in html
    assert "https://" not in html
    assert "Supprimer la VOD" not in html

    for page in ("/", "/nouvelle-vod"):
        contenu = client.get(page).get_data(as_text=True)
        assert "/stockage" in contenu
        assert "Stockage" in contenu

    for fichier in ("static/stockage.js", "static/interface.css"):
        reponse = client.get("/" + fichier)
        assert reponse.status_code == 200
        texte = reponse.get_data(as_text=True)
        assert "http://" not in texte
        assert "https://" not in texte

    js = client.get("/static/stockage.js").get_data(as_text=True)
    for attendu in (
        'method: "POST"',
        "jeton_apercu",
        "clips_garder",
        "clips_garder_conserves",
        "analyse_en_cours",
        "Content-Type",
        "Suppression définitive",
        "irréversible",
    ):
        assert attendu in js

    source = "".join(
        Path(interface.__file__).with_name(nom).read_text(encoding="utf-8")
        for nom in ("interface.py", "bibliotheque.py", "generation.py", "stockage.py")
    )
    assert "send2trash" not in source.lower()
    assert "shutil.rmtree" not in source
    assert 'action not in ("dossier", "clips_jetes")' in source


def test_inventaire_tailles_et_compteurs(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    reponse = client.get("/api/stockage")
    donnees = reponse.get_json()

    assert reponse.status_code == 200
    assert donnees["analyse_en_cours"] is False
    dossiers = {d["serie"]: d for d in donnees["dossiers"]}
    assert set(dossiers) == {
        "vod1",
        "vod2/standard",
        "vod2/reparti",
        arbre["generate"],
        "echec_20261228-130000",
    }
    for serie, dossier in dossiers.items():
        fichiers, taille = _taille_et_fichiers(arbre["clips"] / serie)
        assert dossier["taille"] == taille
        assert dossier["fichiers"] == fichiers
        assert isinstance(dossier["jeton"], str) and len(dossier["jeton"]) == 32

    vod1 = dossiers["vod1"]
    assert vod1["clips"] == 3
    assert vod1["clips_jeter"] == 1
    assert vod1["clips_garder"] == 1
    assert vod1["clips_non_tries"] == 1

    echec = dossiers["echec_20261228-130000"]
    assert echec["clips"] == 0
    assert echec["fichiers"] == 1
    assert donnees["total_taille"] == sum(d["taille"] for d in dossiers.values())
    assert donnees["total_fichiers"] == sum(
        d["fichiers"] for d in dossiers.values()
    )


def test_apercus_sans_suppression_et_garder_signale(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    dossiers = _dossiers(client)
    avant = _snapshot(arbre["clips"])
    choix_avant = arbre["choix"].read_bytes()

    dossier_vod1 = dossiers["vod1"]
    apercu_dossier = _apercu(client, dossier_vod1, "dossier")
    assert apercu_dossier["action"] == "dossier"
    assert apercu_dossier["titre"] == "Supprimer ce dossier"
    assert apercu_dossier["noms"] == ["vod1"]
    assert apercu_dossier["clips"] == 3
    assert apercu_dossier["clips_garder"] == ["vod1/clip_02"]
    assert apercu_dossier["clips_non_tries"] == 1
    assert apercu_dossier["irreversible"] is True
    attendus_fichiers, attendue_taille = _taille_et_fichiers(
        arbre["clips"] / "vod1"
    )
    assert apercu_dossier["fichiers"] == attendus_fichiers
    assert apercu_dossier["taille"] == attendue_taille
    assert apercu_dossier["jeton_apercu"]

    apercu_jetes = _apercu(client, dossier_vod1, "clips_jetes")
    assert apercu_jetes["action"] == "clips_jetes"
    assert apercu_jetes["noms"] == ["vod1/clip_01"]
    assert apercu_jetes["clips"] == 1
    assert apercu_jetes["clips_garder"] == []
    assert apercu_jetes["clips_garder_conserves"] == ["vod1/clip_02"]
    assert apercu_jetes["clips_non_tries_conserves"] == 1
    assert apercu_jetes["irreversible"] is True
    attendus_fichiers, attendue_taille = _taille_et_fichiers(
        arbre["clips"] / "vod1" / "clip_01"
    )
    assert apercu_jetes["fichiers"] == attendus_fichiers
    assert apercu_jetes["taille"] == attendue_taille

    # Toutes les copies d'un clip jete sont visees ensemble.
    apercu_doublon = _apercu(
        client, dossiers["vod2/standard"], "clips_jetes"
    )
    assert apercu_doublon["clips"] == 2
    assert apercu_doublon["noms"] == [
        "vod2/reparti/clip_01",
        "vod2/standard/clip_01",
    ]

    assert _snapshot(arbre["clips"]) == avant
    assert arbre["choix"].read_bytes() == choix_avant


def test_supprimer_clips_jetes_toutes_copies_et_csv(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    dossiers = _dossiers(client)
    avant_autres = {
        "vod1": _snapshot(arbre["clips"] / "vod1"),
        "generated": _snapshot(arbre["clips"] / arbre["generate"]),
    }
    choix_avant = arbre["choix"].read_bytes()

    dossier_standard = dossiers["vod2/standard"]
    apercu = _apercu(client, dossier_standard, "clips_jetes")
    reponse = _supprimer(client, dossier_standard, "clips_jetes", apercu)

    assert reponse.status_code == 200
    resultat = reponse.get_json()
    assert resultat["ok"] is True
    assert resultat["action"] == "clips_jetes"
    assert resultat["clips"] == 2

    for serie in ("vod2/standard", "vod2/reparti"):
        dossier = arbre["clips"] / serie
        assert dossier.is_dir()
        assert not (dossier / "clip_01").exists()
        assert (dossier / "clip_02" / "clip_02.mp4").is_file()
        assert (dossier / "clip_02" / "clip_02.srt").is_file()
        lignes = list(
            csv.DictReader(
                (dossier / "clips.csv").open(encoding="utf-8", newline="")
            )
        )
        assert [ligne["nom"] for ligne in lignes] == ["clip_02.mp4"]
        assert lignes[0]["debut"] == "1057.500"
        assert lignes[0]["fin"] == "1087.500"
        assert not list(dossier.glob("*.tmp"))

    assert _snapshot(arbre["clips"] / "vod1") == avant_autres["vod1"]
    assert (
        _snapshot(arbre["clips"] / arbre["generate"])
        == avant_autres["generated"]
    )
    assert arbre["choix"].read_bytes() == choix_avant

    clips_restants = client.get("/api/clips").get_json()["clips"]
    assert not any(
        clip["vod"] == "vod2" and clip["debut"] == 827.0
        for clip in clips_restants
    )
    assert any(
        clip["vod"] == "vod2" and clip["debut"] == 1057.5
        for clip in clips_restants
    )

    apres = _dossiers(client)
    assert apres["vod2/standard"]["clips"] == 1
    assert apres["vod2/reparti"]["clips"] == 1
    assert apres["vod2/standard"]["clips_jeter"] == 0
    assert apres["vod2/reparti"]["clips_jeter"] == 0

    # Plus rien a supprimer : refuse sans toucher au clip garder.
    reponse = client.post(
        "/api/stockage/apercu",
        json={"action": "clips_jetes", "jeton": apres["vod2/standard"]["jeton"]},
    )
    assert reponse.status_code == 409
    assert (arbre["clips"] / "vod2" / "standard" / "clip_02").is_dir()


def test_supprimer_dossier_avec_garder_signale_et_vod_intacte(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    dossiers = _dossiers(client)
    vod_avant = arbre["vod"].read_bytes()
    choix_avant = arbre["choix"].read_bytes()
    vod1_avant = _snapshot(arbre["clips"] / "vod1")

    dossier_gen = dossiers[arbre["generate"]]
    apercu = _apercu(client, dossier_gen, "dossier")
    assert apercu["clips"] == 2
    assert apercu["clips_garder"] == [f"{arbre['generate']}/clip_02"]
    assert apercu["clips_garder_conserves"] == []

    reponse = _supprimer(client, dossier_gen, "dossier", apercu)
    assert reponse.status_code == 200
    assert reponse.get_json()["action"] == "dossier"
    assert not (arbre["clips"] / arbre["generate"]).exists()
    assert arbre["vod"].read_bytes() == vod_avant
    assert arbre["choix"].read_bytes() == choix_avant
    assert _snapshot(arbre["clips"] / "vod1") == vod1_avant

    # Un dossier en echec (sans clips) peut aussi etre supprime.
    apres = _dossiers(client)
    dossier_echec = apres["echec_20261228-130000"]
    apercu_echec = _apercu(client, dossier_echec, "dossier")
    assert apercu_echec["clips"] == 0
    assert apercu_echec["fichiers"] == 1
    assert _supprimer(client, dossier_echec, "dossier", apercu_echec).status_code == 200
    assert not (arbre["clips"] / "echec_20261228-130000").exists()


def test_refuse_les_liens_sans_les_suivre(
    arbre: dict[str, Path], tmp_path: Path
) -> None:
    client = _client(arbre)
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    sentinelle = ailleurs / "sentinelle.txt"
    sentinelle.write_text("intacte", encoding="utf-8")

    # Une serie qui est elle-meme une jonction n'est pas inventoriee.
    serie_liee = arbre["clips"] / "vod_liee"
    _creer_jonction(serie_liee, ailleurs)
    try:
        noms = set(_dossiers(client))
        assert "vod_liee" not in noms
        assert sentinelle.read_text(encoding="utf-8") == "intacte"
    finally:
        _retirer_jonction(serie_liee)

    # Un lien a l'interieur d'un dossier empeche sa suppression.
    dossier_vod1 = arbre["clips"] / "vod1"
    lien_interne = dossier_vod1 / "lien_interne"
    _creer_jonction(lien_interne, ailleurs)
    try:
        avant_dossier = _snapshot(dossier_vod1)
        dossiers = _dossiers(client)
        vod1 = dossiers["vod1"]
        reponse = client.post(
            "/api/stockage/apercu",
            json={"action": "dossier", "jeton": vod1["jeton"]},
        )
        assert reponse.status_code == 409
        reponse = client.post(
            "/api/stockage/supprimer",
            json={
                "action": "dossier",
                "jeton": vod1["jeton"],
                "jeton_apercu": "0" * 64,
            },
        )
        assert reponse.status_code == 409
        assert dossier_vod1.is_dir()
        assert _snapshot(dossier_vod1) == avant_dossier
        assert sentinelle.read_text(encoding="utf-8") == "intacte"
    finally:
        _retirer_jonction(lien_interne)


def test_jetons_invalides_chemins_et_apercu_perime(
    arbre: dict[str, Path], tmp_path: Path
) -> None:
    client = _client(arbre)
    dossier_vod1 = _dossiers(client)["vod1"]
    dehors = tmp_path / "dehors"
    dehors.mkdir()
    sentinelle = dehors / "garde.txt"
    sentinelle.write_text("garde", encoding="utf-8")
    avant = _snapshot(arbre["clips"])

    # Corps invalide, action inconnue (dont une action VOD), jeton inconnu.
    assert client.post("/api/stockage/apercu", data="x").status_code == 400
    assert (
        client.post(
            "/api/stockage/apercu",
            json={"action": "vod", "jeton": dossier_vod1["jeton"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/stockage/supprimer",
            json={
                "action": "vod",
                "jeton": dossier_vod1["jeton"],
                "jeton_apercu": "x",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/stockage/apercu",
            json={"action": "dossier"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/stockage/apercu",
            json={"action": "dossier", "jeton": "inconnu"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/stockage/apercu",
            json={"action": "dossier", "jeton": str(dehors)},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/stockage/apercu",
            json={
                "action": "dossier",
                "jeton": dossier_vod1["jeton"],
                "chemin": str(dehors),
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/stockage/supprimer",
            json={
                "action": "dossier",
                "jeton": "inconnu",
                "chemin": str(dehors),
                "jeton_apercu": "x",
            },
        ).status_code
        == 404
    )
    assert _snapshot(arbre["clips"]) == avant
    assert sentinelle.read_text(encoding="utf-8") == "garde"

    # Un apercu perime (contenu modifie) est refuse et rien n'est supprime.
    apercu = _apercu(client, dossier_vod1, "dossier")
    cible = arbre["clips"] / "vod1" / "clip_03" / "clip_03.mp4"
    cible.write_bytes(cible.read_bytes() + b"X")
    contenu_modifie = cible.read_bytes()
    reponse = _supprimer(client, dossier_vod1, "dossier", apercu)
    assert reponse.status_code == 409
    assert (arbre["clips"] / "vod1").is_dir()
    assert cible.read_bytes() == contenu_modifie

    # Un mauvais jeton d'apercu est refuse.
    apercu = _apercu(client, dossier_vod1, "dossier")
    faux = dict(apercu)
    faux["jeton_apercu"] = "0" * 64
    assert _supprimer(client, dossier_vod1, "dossier", faux).status_code == 409
    assert (arbre["clips"] / "vod1").is_dir()

    # Un clips.csv modifie apres l'apercu empeche la suppression des jetes.
    apercu = _apercu(client, dossier_vod1, "clips_jetes")
    csv_vod1 = arbre["clips"] / "vod1" / "clips.csv"
    csv_vod1.write_text(
        csv_vod1.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )
    contenu_csv = csv_vod1.read_bytes()
    reponse = _supprimer(client, dossier_vod1, "clips_jetes", apercu)
    assert reponse.status_code == 409
    assert (arbre["clips"] / "vod1" / "clip_01").is_dir()
    assert csv_vod1.read_bytes() == contenu_csv
    assert sentinelle.read_text(encoding="utf-8") == "garde"


def test_changement_de_choix_invalide_la_confirmation_dossier(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    dossier_vod1 = _dossiers(client)["vod1"]
    apercu = _apercu(client, dossier_vod1, "dossier")
    assert apercu["clips_garder"] == ["vod1/clip_02"]

    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 100.0, "fin": 130.0, "choix": "jeter"},
    )
    assert reponse.status_code == 200

    reponse = _supprimer(client, dossier_vod1, "dossier", apercu)
    assert reponse.status_code == 409
    assert (arbre["clips"] / "vod1").is_dir()
    assert (arbre["clips"] / "vod1" / "clip_02").is_dir()


def test_refuse_pendant_une_analyse(arbre: dict[str, Path]) -> None:
    app = _app(arbre)
    manager = app.extensions["generation_manager"]
    client = app.test_client()
    dossier_vod1 = _dossiers(client)["vod1"]
    apercu = _apercu(client, dossier_vod1, "dossier")
    avant = _snapshot(arbre["clips"])
    choix_avant = arbre["choix"].read_bytes()

    manager._maj(etat="en_cours", message="en cours")
    try:
        assert client.get("/api/stockage").get_json()["analyse_en_cours"] is True
        reponse = client.post(
            "/api/stockage/apercu",
            json={"action": "dossier", "jeton": dossier_vod1["jeton"]},
        )
        assert reponse.status_code == 409
        reponse = _supprimer(client, dossier_vod1, "dossier", apercu)
        assert reponse.status_code == 409
        assert "analyse" in reponse.get_json()["erreur"]
        assert _snapshot(arbre["clips"]) == avant
        assert arbre["choix"].read_bytes() == choix_avant
    finally:
        manager._maj(etat="termine", message="")


def test_securite_et_echec_sans_fallback(
    arbre: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(arbre)
    dossier_vod1 = _dossiers(client)["vod1"]
    apercu = _apercu(client, dossier_vod1, "clips_jetes")
    avant = _snapshot(arbre["clips"])
    choix_avant = arbre["choix"].read_bytes()

    for headers in (
        {"Origin": "https://evil.example"},
        {"Referer": "https://evil.example/page"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        reponse = client.post(
            "/api/stockage/apercu",
            json={"action": "dossier", "jeton": dossier_vod1["jeton"]},
            headers=headers,
        )
        assert reponse.status_code == 403
        reponse = client.post(
            "/api/stockage/supprimer",
            json={
                "action": "clips_jetes",
                "jeton": dossier_vod1["jeton"],
                "jeton_apercu": apercu["jeton_apercu"],
            },
            headers=headers,
        )
        assert reponse.status_code == 403
        assert "Access-Control-Allow-Origin" not in reponse.headers
    assert client.get("/api/stockage", headers={"Host": "evil.example"}).status_code == 403
    assert _snapshot(arbre["clips"]) == avant
    assert arbre["choix"].read_bytes() == choix_avant

    # Echec de preparation du CSV avant toute suppression : rien ne change.
    def echec_mkstemp(*args, **kwargs):
        raise OSError("disque occupe")

    monkeypatch.setattr(stockage.tempfile, "mkstemp", echec_mkstemp)
    reponse = _supprimer(client, dossier_vod1, "clips_jetes", apercu)
    assert reponse.status_code == 500
    assert "erreur" in reponse.get_json()
    assert _snapshot(arbre["clips"]) == avant
    assert arbre["choix"].read_bytes() == choix_avant
    assert not list((arbre["clips"] / "vod1").glob("*.tmp"))

    # Echec pendant la suppression : erreur affichee, CSV inchange, pas de .tmp.
    monkeypatch.undo()

    def echec_suppression(chemin):
        raise OSError("fichier verrouille")

    monkeypatch.setattr(stockage, "_supprimer_dossier_sans_suivre", echec_suppression)
    reponse = _supprimer(client, dossier_vod1, "clips_jetes", apercu)
    assert reponse.status_code == 500
    assert "erreur" in reponse.get_json()
    assert _snapshot(arbre["clips"]) == avant
    assert arbre["choix"].read_bytes() == choix_avant
    assert not list((arbre["clips"] / "vod1").glob("*.tmp"))


def test_jeter_ne_supprime_toujours_rien(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    avant = _snapshot(arbre["clips"])

    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 140.0, "fin": 170.0, "choix": "jeter"},
    )
    assert reponse.status_code == 200
    assert _snapshot(arbre["clips"]) == avant
    assert (arbre["clips"] / "vod1" / "clip_03" / "clip_03.mp4").is_file()
