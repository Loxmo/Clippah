"""Tests de l'interface web locale de tri des clips."""

from __future__ import annotations

import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

import pytest

import interface
from bibliotheque import (
    ChoiceStore,
    description_clip,
    discover_clips,
    noms_series,
    parse_srt_cues,
)
from interface import create_app
from polices import POLICES

SRT_VOD1 = """1
00:00:00,500 --> 00:00:02,000
Bonjour tout le monde

2
00:00:02,500 --> 00:00:05,000
Deuxième réplique
"""


@pytest.fixture
def arbre(tmp_path: Path) -> dict[str, Path]:
    racine = tmp_path / "clips"
    lignes_par_serie: dict[str, list[tuple[str, float, float, float]]] = {}

    def ajouter(
        serie: str,
        clip: str,
        debut: float,
        fin: float,
        score: float = 10.0,
        srt: str | None = SRT_VOD1,
    ) -> None:
        dossier = racine / serie
        dossier.mkdir(parents=True, exist_ok=True)
        lignes_par_serie.setdefault(serie, []).append(
            (clip, debut, fin, score)
        )
        clip_dir = dossier / clip
        clip_dir.mkdir(exist_ok=True)
        (clip_dir / f"{clip}.mp4").write_bytes(
            b"FAKEVIDEO-" + f"{serie}/{clip}".encode("utf-8")
        )
        if srt is not None:
            (clip_dir / f"{clip}.srt").write_text(srt, encoding="utf-8")

    ajouter("vod1", "clip_01", 60.0, 90.0, 12.5)
    ajouter("vod1", "clip_02", 100.0, 130.0, 11.0)
    ajouter("vod2/standard", "clip_01", 827.0, 857.0, 29.15)
    ajouter("vod2/standard", "clip_02", 1093.0, 1123.0, 22.73)
    ajouter("vod2/reparti", "clip_01", 827.0, 857.0, 29.15)
    ajouter("vod2/reparti", "clip_02", 1057.5, 1087.5, 21.87)
    ajouter("vod3/autre", "clip_01", 10.0, 40.0, 15.0, srt=None)

    for serie, lignes in lignes_par_serie.items():
        with (racine / serie / "clips.csv").open(
            "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["nom", "debut", "fin", "score"])
            for clip, debut, fin, score in lignes:
                writer.writerow(
                    [f"{clip}.mp4", f"{debut:.3f}", f"{fin:.3f}", f"{score:.2f}"]
                )

    sans_csv = racine / "vod4" / "sans_csv" / "clip_01"
    sans_csv.mkdir(parents=True)
    (sans_csv / "clip_01.mp4").write_bytes(b"pas de clips.csv")

    return {"tmp": tmp_path, "clips": racine, "choix": tmp_path / "choix.csv"}


def _client(arbre: dict[str, Path]):
    app = create_app(arbre["clips"], arbre["choix"])
    app.config["TESTING"] = True
    return app.test_client()


def _url_clip(client, vod: str, debut: float, fin: float) -> dict:
    donnees = client.get("/api/clips").get_json()
    for clip in donnees["clips"]:
        if (
            clip["vod"] == vod
            and abs(clip["debut"] - debut) < 1e-6
            and abs(clip["fin"] - fin) < 1e-6
        ):
            return clip
    raise AssertionError(f"clip introuvable : {vod} {debut}-{fin}")


def _snapshot(dossier: Path) -> dict[str, tuple[str, int]]:
    etat = {}
    for chemin in sorted(dossier.rglob("*")):
        if chemin.is_file():
            etat[chemin.relative_to(dossier).as_posix()] = (
                hashlib.sha256(chemin.read_bytes()).hexdigest(),
                chemin.stat().st_size,
            )
    return etat


def test_decouverte_auto_des_dossiers_avec_clips_csv(arbre: dict[str, Path]) -> None:
    clips = discover_clips(arbre["clips"])

    assert len(clips) == 6
    moments = [(clip.vod, clip.debut, clip.fin) for clip in clips]
    assert moments.count(("vod2", 827.0, 857.0)) == 1
    assert ("vod3", 10.0, 40.0) in moments
    assert all(clip.serie != "vod4/sans_csv" for clip in clips)


def test_api_clips_liste_les_extraits_uniques(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    reponse = client.get("/api/clips")

    assert reponse.status_code == 200
    donnees = reponse.get_json()
    assert donnees["total"] == 6
    assert donnees["tries"] == 0
    assert len(donnees["clips"]) == 6
    for clip in donnees["clips"]:
        assert clip["choix"] is None
        assert clip["video_url"].startswith("/media/")
        assert clip["sous_titres_url"].endswith("/sous-titres")
        assert clip["pic"] == pytest.approx(
            clip["debut"] + (clip["fin"] - clip["debut"]) * 2 / 3
        )


def test_nouveau_dossier_detecte_sans_redemarrer(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    assert client.get("/api/clips").get_json()["total"] == 6

    nouveau = arbre["clips"] / "vod5" / "futur"
    clip_dir = nouveau / "clip_01"
    clip_dir.mkdir(parents=True)
    (clip_dir / "clip_01.mp4").write_bytes(b"FAKEVIDEO-futur")
    (nouveau / "clips.csv").write_text(
        "nom,debut,fin,score\nclip_01.mp4,5.000,35.000,9.50\n",
        encoding="utf-8",
    )

    donnees = client.get("/api/clips").get_json()
    assert donnees["total"] == 7
    assert any(
        clip["vod"] == "vod5" and clip["debut"] == 5.0 for clip in donnees["clips"]
    )


def test_page_unique_et_aucune_ressource_externe(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    reponse = client.get("/tri")
    html = reponse.get_data(as_text=True)

    assert reponse.status_code == 200
    for attendu in (
        "Garder",
        "Jeter",
        "lecteur",
        "sous-titres",
        "compteur",
        "data-clips-url",
        "data-choix-url",
        "static/interface.js",
        "static/interface.css",
        'id="vitesse"',
        '<option value="1">1×</option>',
        '<option value="1.5">1,5×</option>',
        '<option value="2">2×</option>',
        'id="pres-pic"',
        "Démarrer près du pic (5 s avant)",
        "relire depuis le début",
        'id="zone-video"',
        'id="btn-agrandir"',
        "Agrandir",
        "Échap : quitter le plein écran",
    ):
        assert attendu in html
    assert 'id="pres-pic" type="checkbox" checked' in html
    assert '<button id="btn-agrandir"' in html
    assert 'controlsList="nofullscreen"' in html
    assert "http://" not in html
    assert "https://" not in html

    js = client.get("/static/interface.js")
    css = client.get("/static/interface.css")
    assert js.status_code == 200
    assert css.status_code == 200
    js_text = js.get_data(as_text=True)
    css_text = css.get_data(as_text=True)
    for texte in (js_text, css_text):
        assert "http://" not in texte
        assert "https://" not in texte
    assert "keydown" in js_text
    assert '"g"' in js_text and '"j"' in js_text
    assert "prochainNonTrie" in js_text
    assert "etat.clips[index].choix === null" in js_text
    assert "prochainNonTrie()" in js_text
    assert "AVANT_PIC = 5" in js_text
    assert "localStorage" in js_text
    assert "VITESSES = [1, 1.5, 2]" in js_text
    assert "lecteur.playbackRate = " in js_text
    assert "touche === \"r\"" in js_text
    assert "lecteur.currentTime = 0" in js_text
    assert "positionDepart(clip)" in js_text
    assert "evenement.repeat" in js_text
    assert "zoneVideo.requestFullscreen" in js_text
    assert "document.fullscreenElement === zoneVideo" in js_text
    assert "touche === \"f\"" in js_text
    assert "touche === \"escape\"" in js_text
    assert "quitterPleinEcran" in js_text
    assert "fullscreenchange" in js_text
    assert 'lecteur.addEventListener("dblclick"' in js_text
    assert 'boutonAgrandir.addEventListener("click", basculerPleinEcran)' in js_text
    assert ":fullscreen" in css_text
    assert ".sous-titres" in css_text


def test_menu_commun_sur_toutes_les_pages(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    dossier_templates = Path(interface.__file__).with_name("templates")

    for nom in (
        "interface.html",
        "nouvelle_vod.html",
        "stockage.html",
        "parametres.html",
        "export.html",
        "file_attente.html",
        "accueil.html",
        "stats.html",
        "best_of.html",
    ):
        source = (dossier_templates / nom).read_text(encoding="utf-8")
        assert '{% include "_menu.html" %}' in source
        assert 'class="entete"' not in source
        assert "menu-lien" not in source

    for url, actif in (
        ("/", "accueil"),
        ("/tri", "tri"),
        ("/nouvelle-vod", "nouvelle_vod"),
        ("/stockage", "stockage"),
        ("/parametres", "parametres"),
        ("/export", "export"),
        ("/file-attente", "file_attente"),
        ("/stats", "stats"),
        ("/best-of", "best_of"),
    ):
        html = client.get(url).get_data(as_text=True)
        assert html.count('<nav class="menu-principal"') == 1
        for libelle, lien in (
            ("Accueil", 'href="/"'),
            ("Tri", 'href="/tri"'),
            ("Nouvelle VOD", 'href="/nouvelle-vod"'),
            ("Stockage", 'href="/stockage"'),
            ("Paramètres", 'href="/parametres"'),
            ("Export", 'href="/export"'),
            ("File d'attente", 'href="/file-attente"'),
            ("Best of", 'href="/best-of"'),
        ):
            assert libelle in html
            assert lien in html
        assert re.findall(r'class="menu-lien[^"]*"\s+href="([^"]+)"', html) == [
            "/", "/nouvelle-vod", "/tri", "/export", "/best-of", "/file-attente", "/stats",
            "/stockage", "/parametres", "/aide",
        ]  # fmt: skip
        assert re.findall(
            r'class="menu-lien actif"\s+href="([^"]+)"\s+aria-current="page"',
            html,
        ) == [url]
        assert html.count('aria-current="page"') == 1
        assert 'id="indicateur-analyse"' in html
        assert 'data-etat-url="/api/nouvelle-vod/etat"' in html
        assert "static/menu.js" in html
        assert "Analyse en cours" in html
        assert "http://" not in html
        assert "https://" not in html

    js_reponse = client.get("/static/menu.js")
    assert js_reponse.status_code == 200
    js = js_reponse.get_data(as_text=True)
    for attendu in (
        "indicateur-analyse",
        "etat === \"en_cours\"",
        "indicateur.hidden",
        "setTimeout",
        "visibilitychange",
    ):
        assert attendu in js
    assert "http://" not in js
    assert "https://" not in js


def test_nom_defini_a_un_seul_endroit(
    arbre: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    racine = Path(interface.__file__).parent
    nom = interface.NOM_APPLICATION
    for dossier in ("templates", "static"):
        for fichier in filter(Path.is_file, (racine / dossier).iterdir()):
            assert nom not in fichier.read_text(encoding="utf-8")
    readme = (racine.parent / "README.md").read_text(encoding="utf-8")
    assert readme.splitlines()[0] == f"# {nom}"

    monkeypatch.setattr(interface, "NOM_APPLICATION", "Autre nom")
    client = _client(arbre)
    for url, page in (
        ("/", "Accueil"),
        ("/tri", "Tri"),
        ("/nouvelle-vod", "Nouvelle VOD"),
        ("/stockage", "Stockage"),
        ("/parametres", "Paramètres"),
        ("/export", "Export"),
        ("/file-attente", "File d'attente"),
    ):
        html = client.get(url).get_data(as_text=True)
        assert f"<title>{page} · Autre nom</title>" in html
        assert '<span class="marque">Autre nom</span>' in html


def test_mode_sombre_et_polices_locales(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    html = client.get("/tri").get_data(as_text=True)
    assert 'id="btn-theme"' in html
    # Charge avant l'affichage : ni defer ni async.
    assert '<script src="/static/theme.js"></script>' in html

    js = client.get("/static/theme.js").get_data(as_text=True)
    for attendu in ("prefers-color-scheme: dark", "localStorage", "dataset.theme"):
        assert attendu in js

    css = client.get("/static/interface.css").get_data(as_text=True)
    assert '[data-theme="sombre"] .clippah' in css
    polices = re.findall(r'url\("([^"]+)"\)', css)
    assert polices == [
        "polices/inter.woff2",
        "polices/sora.woff2",
        *(f"polices/{police.fichier}" for police in POLICES.values()),
    ]
    for cle in POLICES:
        assert f'font-family: "police-{cle}"' in css
    for police in polices:
        reponse = client.get(f"/static/{police}")
        assert reponse.status_code == 200
        assert reponse.data[:4] in (b"wOF2", b"OTTO", b"\0\1\0\0")


def test_tri_progression_et_etats_visibles_sans_couleur(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    html = client.get("/tri").get_data(as_text=True)

    for attendu in (
        'id="progression-tri"',
        'role="progressbar"',
        'id="barre-progression-remplie"',
        'class="bouton garder grand"',
        'class="bouton jeter grand"',
        "<kbd>G</kbd>",
        "<kbd>J</kbd>",
        'class="cadre-video"',
    ):
        assert attendu in html

    js = client.get("/static/interface.js").get_data(as_text=True)
    for attendu in (
        "barreProgression.style.width",
        "aria-valuenow",
        "badge.textContent = \"✓ gardé\"",
        "badge.textContent = \"✕ jeté\"",
        "badge.textContent = \"• à trier\"",
    ):
        assert attendu in js

    css = client.get("/static/interface.css").get_data(as_text=True)
    for attendu in (
        ".badge.a-trier",
        ".badge.garder",
        ".badge.jeter",
        ".barre-progression-remplie",
        "@media (max-width: 900px)",
        ":fullscreen",
    ):
        assert attendu in css


def test_choix_enregistre_a_la_racine_par_vod_debut_fin(
    arbre: dict[str, Path],
) -> None:
    client = _client(arbre)
    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "garder"},
    )

    assert reponse.status_code == 200
    donnees = reponse.get_json()
    assert donnees["choix"] == "garder"
    assert donnees["tries"] == 1
    assert donnees["total"] == 6

    assert arbre["choix"].is_file()
    assert not (arbre["clips"] / "choix.csv").exists()
    with arbre["choix"].open(encoding="utf-8", newline="") as handle:
        lignes = list(csv.reader(handle))
    assert lignes[0] == ["vod", "debut", "fin", "choix", "horodatage"]
    assert len(lignes) == 2
    assert lignes[1][:4] == ["vod1", "60.000", "90.000", "garder"]
    assert lignes[1][4] != ""


def test_choix_retrouves_au_redemarrage(arbre: dict[str, Path]) -> None:
    client1 = _client(arbre)
    client1.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "garder"},
    )

    client2 = _client(arbre)
    donnees = client2.get("/api/clips").get_json()
    assert donnees["tries"] == 1
    clip = _url_clip(client2, "vod1", 60.0, 90.0)
    assert clip["choix"] == "garder"
    autre = _url_clip(client2, "vod1", 100.0, 130.0)
    assert autre["choix"] is None


def test_changer_de_choix_remplace_sans_doublon(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    payload = {"vod": "vod2", "debut": 1057.5, "fin": 1087.5}
    assert client.post("/api/choix", json={**payload, "choix": "garder"}).status_code == 200
    reponse = client.post("/api/choix", json={**payload, "choix": "jeter"})

    assert reponse.status_code == 200
    assert reponse.get_json()["tries"] == 1
    with arbre["choix"].open(encoding="utf-8", newline="") as handle:
        lignes = list(csv.reader(handle))
    assert len(lignes) == 2
    assert lignes[1][:4] == ["vod2", "1057.500", "1087.500", "jeter"]
    assert _url_clip(client, "vod2", 1057.5, 1087.5)["choix"] == "jeter"


def test_annuler_remet_le_clip_a_trier(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    clip = {"vod": "vod1", "debut": 60, "fin": 90}
    client.post("/api/choix", json={**clip, "choix": "jeter"})
    reponse = client.post("/api/choix", json={**clip, "choix": None})

    assert reponse.status_code == 200
    assert reponse.get_json()["choix"] is None
    assert reponse.get_json()["tries"] == 0
    assert ChoiceStore(arbre["choix"]).choix_pour("vod1", 60.0, 90.0) is None
    assert client.post("/api/choix", json=clip).status_code == 400


def test_cle_distincte_par_vod_pour_memes_bornes(tmp_path: Path) -> None:
    store = ChoiceStore(tmp_path / "choix.csv")
    store.set("vod1", 60.0, 90.0, "garder")
    store.set("vod3", 60.0, 90.0, "jeter")

    assert store.choix_pour("vod1", 60.0, 90.0) == "garder"
    assert store.choix_pour("vod3", 60.0, 90.0) == "jeter"
    with (tmp_path / "choix.csv").open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.reader(handle))) == 3


def test_choix_invalide_et_clip_inconnu_refuses(arbre: dict[str, Path]) -> None:
    client = _client(arbre)

    assert (
        client.post(
            "/api/choix",
            json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "supprimer"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/choix",
            json={"vod": "vod1", "debut": 0, "fin": 30, "choix": "garder"},
        ).status_code
        == 404
    )
    assert (
        client.post("/api/choix", data="pas du json", content_type="application/json").status_code
        == 400
    )
    assert client.post("/api/choix", json={"vod": "vod1"}).status_code == 400
    assert (
        client.post(
            "/api/choix",
            json={"vod": "vod1", "debut": 90, "fin": 60, "choix": "garder"},
        ).status_code
        == 400
    )
    assert not arbre["choix"].exists()


def test_jeter_ne_supprime_ni_ne_deplace_aucun_fichier(
    arbre: dict[str, Path],
) -> None:
    avant = _snapshot(arbre["clips"])
    client = _client(arbre)

    reponse = client.post(
        "/api/choix",
        json={"vod": "vod1", "debut": 60, "fin": 90, "choix": "jeter"},
    )

    assert reponse.status_code == 200
    apres = _snapshot(arbre["clips"])
    assert apres == avant
    assert (arbre["clips"] / "vod1" / "clip_01" / "clip_01.mp4").is_file()
    assert (arbre["clips"] / "vod1" / "clip_01" / "clip_01.srt").is_file()
    assert arbre["choix"].is_file()


def test_video_servie_avec_requete_range(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    clip = _url_clip(client, "vod1", 60.0, 90.0)
    contenu = (
        arbre["clips"] / "vod1" / "clip_01" / "clip_01.mp4"
    ).read_bytes()

    complet = client.get(clip["video_url"])
    assert complet.status_code == 200
    assert complet.data == contenu
    assert complet.headers.get("Accept-Ranges") == "bytes"

    partiel = client.get(clip["video_url"], headers={"Range": "bytes=0-3"})
    assert partiel.status_code == 206
    assert partiel.data == contenu[:4]
    assert "bytes 0-3/" in partiel.headers.get("Content-Range", "")


def test_video_servie_avec_un_dossier_de_clips_relatif(
    arbre: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Lancement normal : "clips" est relatif au dossier courant, pas au code.
    monkeypatch.chdir(arbre["tmp"])
    client = create_app("clips", "choix.csv").test_client()
    clip = _url_clip(client, "vod1", 60.0, 90.0)
    assert client.get(clip["video_url"]).status_code == 200


def test_sous_titres_renvoyes_en_json(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    clip = _url_clip(client, "vod1", 60.0, 90.0)
    reponse = client.get(clip["sous_titres_url"])

    assert reponse.status_code == 200
    cues = reponse.get_json()["cues"]
    assert cues == [
        {"debut": 0.5, "fin": 2.0, "texte": "Bonjour tout le monde"},
        {"debut": 2.5, "fin": 5.0, "texte": "Deuxième réplique"},
    ]

    sans_srt = _url_clip(client, "vod3", 10.0, 40.0)
    assert client.get(sans_srt["sous_titres_url"]).get_json()["cues"] == []


def test_requetes_inconnues_ou_traversee_refusees(arbre: dict[str, Path]) -> None:
    client = _client(arbre)

    assert client.get("/media/vod1/0.000/30.000").status_code == 404
    assert client.get("/media/inconnu/60.000/90.000").status_code == 404
    assert client.get("/media/vod1/abc/90.000").status_code == 404
    assert client.get("/api/clips/vod1/0.000/30.000/sous-titres").status_code == 404
    assert (
        client.get("/media/vod1/%2e%2e/60.000/90.000").status_code == 404
    )


def test_lancement_ecoute_seulement_en_local(
    arbre: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    capture: dict[str, object] = {}

    def faux_run(self, *args, **kwargs):
        capture.update(kwargs)

    monkeypatch.setattr("flask.Flask.run", faux_run)
    code = interface.main(
        [
            "--clips",
            str(arbre["clips"]),
            "--choix",
            str(arbre["choix"]),
            "--port",
            "5123",
        ]
    )

    assert code == 0
    assert capture["host"] == "127.0.0.1"
    assert capture["port"] == 5123
    assert capture["debug"] is False
    with pytest.raises(SystemExit):
        interface.build_parser().parse_args(["--host", "0.0.0.0"])
    for port in ("0", "70000", "abc"):
        with pytest.raises(SystemExit):
            interface.build_parser().parse_args(["--port", port])


def test_csv_absent_ou_lignes_invalides(tmp_path: Path) -> None:
    app_vide = create_app(tmp_path / "clips_absents", tmp_path / "choix.csv")
    client_vide = app_vide.test_client()
    donnees = client_vide.get("/api/clips").get_json()
    assert donnees == {"clips": [], "tries": 0, "total": 0}

    choix = tmp_path / "choix.csv"
    choix.write_text(
        "vod,debut,fin,choix,horodatage\n"
        "ligne,inexistante\n"
        "vod1,abc,90,garder,2026-01-01\n"
        "vod1,60,90,supprimer,2026-01-01\n"
        "vod1,60.000,90.000,garder,2026-01-01T00:00:00+00:00\n",
        encoding="utf-8",
    )
    client = create_app(tmp_path / "clips_absents", choix).test_client()
    assert client.get("/api/clips").status_code == 200
    store = ChoiceStore(choix)
    assert store.choix_pour("vod1", 60.0, 90.0) == "garder"
    assert store.choix_pour("vod1", 90.0, 60.0) is None


def test_parse_srt_cues_multilignes_et_ordre() -> None:
    srt = (
        "1\r\n00:00:05,000 --> 00:00:07,500\r\nLigne 1\r\nLigne 2\r\n\r\n"
        "2\r\n00:00:00,250 --> 00:00:02,000\r\nDébut\r\n"
    )
    assert parse_srt_cues(srt) == [
        {"debut": 0.25, "fin": 2.0, "texte": "Début"},
        {"debut": 5.0, "fin": 7.5, "texte": "Ligne 1\nLigne 2"},
    ]


def test_consulter_les_clips_ne_modifie_aucun_fichier(arbre: dict[str, Path]) -> None:
    avant = _snapshot(arbre["clips"])
    client = _client(arbre)

    assert client.get("/").status_code == 200
    clips = client.get("/api/clips").get_json()["clips"]
    for clip in clips:
        assert client.get(clip["video_url"]).status_code == 200
        assert client.get(clip["sous_titres_url"]).status_code == 200
    assert _snapshot(arbre["clips"]) == avant


def test_lecture_automatique_du_suivant_dans_le_js(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    js = client.get("/static/interface.js").get_data(as_text=True)

    assert "lecteur.play()" in js
    assert "selectionner(suivant, true)" in js
    assert "clip.choix = donnees.choix" in js
    assert "evenement.repeat" in js
    assert "compteur.textContent" in js


def test_pic_lu_dans_clips_csv_y_compris_aux_bornes_de_vod(
    tmp_path: Path,
) -> None:
    racine = tmp_path / "clips"
    serie = racine / "vod9" / "standard"
    serie.mkdir(parents=True)
    lignes = [
        # Extrait au tout début de la VOD : pic à 7 s, pas à 2/3 de 30 s.
        ("clip_01", 0.0, 30.0, 7.0, 12.0),
        # Extrait à la toute fin de la VOD : pic à 4997 s, pas à 2/3.
        ("clip_02", 4970.0, 5000.0, 4997.0, 14.0),
        # Ancien CSV sans colonne pic : repli sur 2/3 de la durée du clip.
        ("clip_03", 100.0, 130.0, None, 9.0),
    ]
    with (serie / "clips.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["nom", "debut", "fin", "pic", "score"])
        for clip, debut, fin, pic, score in lignes:
            clip_dir = serie / clip
            clip_dir.mkdir()
            (clip_dir / f"{clip}.mp4").write_bytes(b"FAKE")
            pic_txt = "" if pic is None else f"{pic:.3f}"
            writer.writerow(
                [
                    f"{clip}.mp4",
                    f"{debut:.3f}",
                    f"{fin:.3f}",
                    pic_txt,
                    f"{score:.2f}",
                ]
            )

    client = create_app(racine, tmp_path / "choix.csv").test_client()
    clips = {
        clip["clip"]: clip for clip in client.get("/api/clips").get_json()["clips"]
    }

    assert clips["clip_01"]["pic"] == pytest.approx(7.0)
    assert clips["clip_02"]["pic"] == pytest.approx(4997.0)
    assert clips["clip_03"]["pic"] == pytest.approx(120.0)
    # 5 s avant le pic, dans les bornes du clip (calcul côté JS).
    assert clips["clip_01"]["pic"] - clips["clip_01"]["debut"] - 5 == pytest.approx(2.0)
    assert clips["clip_02"]["pic"] - clips["clip_02"]["debut"] - 5 == pytest.approx(22.0)


def test_pic_invalide_ou_hors_bornes_retombe_sur_les_deux_tiers(tmp_path: Path) -> None:
    racine = tmp_path / "clips"
    serie = racine / "vod8"
    serie.mkdir(parents=True)
    clip_dir = serie / "clip_01"
    clip_dir.mkdir()
    (clip_dir / "clip_01.mp4").write_bytes(b"FAKE")
    (serie / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        "clip_01.mp4,100.000,130.000,abc,9.00\n",
        encoding="utf-8",
    )
    client = create_app(racine, tmp_path / "choix.csv").test_client()
    clip = client.get("/api/clips").get_json()["clips"][0]
    assert clip["pic"] == pytest.approx(120.0)

    (serie / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        "clip_01.mp4,100.000,130.000,999.000,9.00\n",
        encoding="utf-8",
    )
    clip = client.get("/api/clips").get_json()["clips"][0]
    assert clip["pic"] == pytest.approx(120.0)


def test_noms_lisibles_des_vod_et_des_clips(arbre: dict[str, Path]) -> None:
    annee = datetime.now().year
    numero = "2971394258-690431629-152dca72"
    for serie, chemin, date in (
        ("a", rf"D:\VOD TWITCH\{numero}.mp4", datetime(annee, 12, 28, 12)),
        ("b", rf"D:\VOD TWITCH\{numero}.mp4", datetime(annee, 12, 28, 12)),
        ("c", rf"D:\VOD TWITCH\{numero}.mp4", datetime(2020, 8, 1, 12)),
        ("d", r"D:\VOD TWITCH\LiveSatisfactory22-12-26.mp4", datetime(annee, 1, 2)),
    ):
        dossier = arbre["clips"] / serie
        dossier.mkdir()
        (dossier / "clips.csv").write_text("nom,debut,fin\n", encoding="utf-8")
        source = {
            "chemin": chemin,
            "taille": 1,
            "date_ns": int(date.timestamp()) * 10**9,
        }
        (dossier / "source.json").write_text(json.dumps(source), encoding="utf-8")

    noms = noms_series(arbre["clips"])
    assert [noms[serie] for serie in "abcd"] == [
        "VOD du 28 décembre",
        "VOD du 28 décembre (2)",
        "VOD du 1er août 2020",
        "LiveSatisfactory22-12-26",
    ]
    assert noms["vod2/standard"] == "vod2/standard"

    client = _client(arbre)
    clip = _url_clip(client, "vod2", 827.0, 857.0)
    assert clip["moment"] == "0:13:47"
    assert clip["phrase"] == "Bonjour tout le monde Deuxième réplique"
    assert _url_clip(client, "vod3", 10.0, 40.0)["phrase"] == ""
    dossiers = client.get("/api/stockage").get_json()["dossiers"]
    assert {d["serie"]: d["nom"] for d in dossiers}["a"] == "VOD du 28 décembre"


def test_clips_replies_sous_leur_vod(arbre: dict[str, Path]) -> None:
    client = create_app(arbre["clips"], arbre["choix"]).test_client()
    for page, script in (("/tri", "interface.js"), ("/export", "export.js")):
        html = client.get(page).get_data(as_text=True)
        assert html.index("liste_vod.js") < html.index(script)
        assert "ListeVod.montrer" in client.get(f"/static/{script}").get_data(as_text=True)
    assert "aria-expanded" in client.get("/static/liste_vod.js").get_data(as_text=True)


def _jonction(lien: Path, cible: Path) -> None:
    _winapi = pytest.importorskip("_winapi")
    _winapi.CreateJunction(str(cible), str(lien))


def test_un_lien_ne_fait_pas_sortir_du_dossier_clips(tmp_path: Path) -> None:
    racine, dehors = tmp_path / "clips", tmp_path / "dehors"
    (racine / "vod").mkdir(parents=True)
    for nom in ("clip_01", "clip_02"):
        (dehors / nom).mkdir(parents=True)
        (dehors / nom / f"{nom}.mp4").write_bytes(b"x")
    lignes = "nom,debut,fin,pic,score\nclip_01.mp4,0,30,20,1\nclip_02.mp4,40,70,60,1\n"
    (racine / "vod" / "clips.csv").write_text(lignes, encoding="utf-8")
    (dehors / "clips.csv").write_text(lignes, encoding="utf-8")
    # Un clip, puis une série entière, qui pointent ailleurs.
    _jonction(racine / "vod" / "clip_01", dehors / "clip_01")
    _jonction(racine / "autre", dehors)
    dans = racine / "vod" / "clip_02"
    dans.mkdir()
    (dans / "clip_02.mp4").write_bytes(b"x")

    assert [(clip.serie, clip.clip) for clip in discover_clips(racine)] == [("vod", "clip_02")]


def test_la_phrase_suit_le_fichier_de_sous_titres(arbre: dict[str, Path]) -> None:
    clip = discover_clips(arbre["clips"])[0]
    clip.srt.parent.mkdir(exist_ok=True)

    def phrase(texte: str | None) -> str:
        if texte is None:
            clip.srt.unlink()
        else:
            clip.srt.write_text(f"1\n00:00:00,000 --> 00:00:01,000\n{texte}\n", encoding="utf-8")
        return description_clip(clip, {})["phrase"]

    assert [phrase("un"), phrase("deux mots"), phrase(None), phrase("trois")] == [
        "un", "deux mots", "", "trois"
    ]  # fmt: skip


def test_choix_illisibles_jamais_ecrases(
    arbre: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    contenu = "vod,debut,fin,choix,horodatage\nvod1,1.000,2.000,garder,\n"
    arbre["choix"].write_text(contenu, encoding="utf-8")
    ouvrir = Path.open

    def bloque(self: Path, mode: str = "r", *args, **kwargs):
        if self == arbre["choix"]:
            raise PermissionError("ouvert ailleurs")
        return ouvrir(self, mode, *args, **kwargs)

    with monkeypatch.context() as blocage:
        blocage.setattr(Path, "open", bloque)
        client = create_app(arbre["clips"], arbre["choix"]).test_client()
        clip = client.get("/api/clips").get_json()["clips"][0]
        demande = {nom: clip[nom] for nom in ("vod", "debut", "fin")}
        refus = client.post("/api/choix", json={**demande, "choix": "garder"})
        assert refus.status_code == 500 and refus.get_json()["erreur"]
    assert arbre["choix"].read_text(encoding="utf-8") == contenu

    # Le fichier redevient lisible : l'ancien choix est toujours là.
    assert client.post("/api/choix", json={**demande, "choix": "garder"}).status_code == 200
    relu = ChoiceStore(arbre["choix"])
    assert relu.choix_pour("vod1", 1.0, 2.0) == "garder"
    assert relu.choix_pour(clip["vod"], clip["debut"], clip["fin"]) == "garder"


def test_un_choix_non_enregistre_n_est_pas_retenu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChoiceStore(tmp_path / "choix.csv")
    store.set("vod1", 1.0, 2.0, "garder")

    def panne(*args) -> None:
        raise PermissionError("disque plein")

    monkeypatch.setattr("bibliotheque.os.replace", panne)
    with pytest.raises(OSError):
        store.set("vod1", 1.0, 2.0, "jeter")
    with pytest.raises(OSError):
        store.retirer("vod1", 1.0, 2.0)
    assert store.choix_pour("vod1", 1.0, 2.0) == "garder"


def test_dates_de_sortie_communes(arbre: dict[str, Path]) -> None:
    client = create_app(arbre["clips"], arbre["choix"]).test_client()
    for page, script in (("/", "accueil.js"), ("/file-attente", "file_attente.js")):
        html = client.get(page).get_data(as_text=True)
        assert html.index("dates.js") < html.index(script)
        assert "Dates.tuile" in client.get(f"/static/{script}").get_data(as_text=True)


def test_aide_et_liens_vers_les_questions(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    html = client.get("/aide").get_data(as_text=True)
    assert html.count('aria-current="page"') == 1
    questions = re.findall(r'<details id="([^"]+)"', html)
    assert len(questions) == len(set(questions)) == html.count("<summary>")
    # La même adresse que celle affichée dans Paramètres.
    assert interface.tiktok.RETOUR in html
    assert interface.accroche.MODELE_DEFAUT in html
    # Les identifiants visés par les liens internes existent.
    for page, cible in re.findall(r'href="(/[a-z-]+)#([^"]+)"', html):
        assert f'id="{cible}"' in client.get(page).get_data(as_text=True)
    for page in ("/export", "/file-attente", "/parametres"):
        liens = re.findall(r'href="/aide#([^"]+)"', client.get(page).get_data(as_text=True))
        assert liens and set(liens) <= set(questions)


def test_accessibilite_commune(arbre: dict[str, Path]) -> None:
    client = _client(arbre)
    for url in (
        "/", "/nouvelle-vod", "/tri", "/export", "/best-of", "/file-attente", "/stats",
        "/stockage", "/parametres", "/aide",
    ):  # fmt: skip
        html = client.get(url).get_data(as_text=True)
        # Le lien d'évitement passe avant le menu et vise vraiment le contenu.
        cible = re.search(r'class="lien-evitement" href="#([^"]+)"', html)
        assert cible and cible.start() < html.index("<aside")
        principal = re.search(r"<main[^>]*>", html)[0]
        assert f'id="{cible[1]}"' in principal and 'tabindex="-1"' in principal
        assert '<html lang="fr">' in html
        assert html.count("<h1") == 1

    # Une lettre seule trie un clip : ces raccourcis doivent pouvoir être coupés.
    assert 'id="raccourcis" type="checkbox"' in client.get("/tri").get_data(as_text=True)
    assert "!etat.raccourcis" in client.get("/static/interface.js").get_data(as_text=True)
    # Une suppression définitive ne part pas d'un simple appui sur Entrée.
    js = client.get("/static/stockage.js").get_data(as_text=True)
    assert "boutonAnnuler.focus()" in js and "boutonConfirmer.focus()" not in js


def test_choix_reenregistre_par_excel_n_est_pas_efface(tmp_path: Path) -> None:
    chemin = tmp_path / "choix.csv"
    ChoiceStore(chemin).set("vod", 0.0, 10.0, "garder")
    contenu = chemin.read_text(encoding="utf-8").replace(",", ";")
    chemin.write_text(contenu, encoding="utf-8")

    with pytest.raises(OSError, match="illisible"):
        ChoiceStore(chemin).set("vod", 20.0, 30.0, "jeter")

    assert chemin.read_text(encoding="utf-8") == contenu


def test_un_clips_csv_abime_ne_bloque_pas_les_autres_clips(
    arbre: dict[str, Path],
) -> None:
    # Excel réenregistre en ANSI : le fichier n'est plus en UTF-8.
    abime = arbre["clips"] / "vod1" / "clips.csv"
    abime.write_bytes("nom,debut,fin\né,1,2\n".encode("cp1252"))

    reponse = _client(arbre).get("/api/clips")

    assert reponse.status_code == 200
    assert "vod3" in {clip["vod"] for clip in reponse.get_json()["clips"]}
