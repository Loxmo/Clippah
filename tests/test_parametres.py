"""Tests de l'onglet Paramètres et de l'écran de fin."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

import interface
from media import FFmpegTools, MediaError, find_ffmpeg_tools
from parametres import DEFAUTS, TAILLE_LOGO_MAX, Parametres
from sous_titres import Caption
import vertical
from vertical import Montage, Outro, Plan


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    try:
        return find_ffmpeg_tools()
    except MediaError as exc:
        pytest.skip(f"FFmpeg indisponible : {exc}")


def _image(chemin: Path, tools: FFmpegTools, taille: str = "400x200") -> Path:
    subprocess.run(
        [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
        + ["-i", f"color=red:size={taille}", "-frames:v", "1", str(chemin)],
        check=True,
    )
    return chemin


def _clip(chemin: Path, tools: FFmpegTools, *, son: bool = True) -> Path:
    commande = [tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi"]
    commande += ["-i", "color=green:size=1920x1080:rate=30:duration=1"]
    if son:
        commande += ["-f", "lavfi", "-i", "sine=sample_rate=48000:duration=1"]
    commande += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    subprocess.run([*commande, "-c:a", "aac", str(chemin)], check=True)
    return chemin


def _pixel(
    video: Path, instant: float, x: int, y: int, tools: FFmpegTools
) -> tuple[int, ...]:
    resultat = subprocess.run(
        [tools.ffmpeg, "-v", "error", "-ss", str(instant), "-i", str(video)]
        + ["-frames:v", "1", "-vf", f"format=rgb24,crop=2:2:{x}:{y}"]
        + ["-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    )
    return tuple(resultat.stdout[:3])


@pytest.fixture
def client(tmp_path: Path):
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv")
    app.config["TESTING"] = True
    return app.test_client()


@pytest.mark.parametrize("son", [True, False])
def test_ecran_de_fin_ajoute_apres_le_clip(
    tmp_path: Path, tools: FFmpegTools, son: bool
) -> None:
    clip = _clip(tmp_path / "clip.mp4", tools, son=son)
    logo = _image(tmp_path / "logo.png", tools)
    sortie = vertical.creer_vertical(
        clip,
        tmp_path / "vertical.mp4",
        Montage((Plan(0, "jeu-plein"),)),
        [Caption(0.2, 0.8, "Bonjour")],
        outro=Outro(logo, "En live sur Twitch", 1.5),
        encodeur="libx264",
        tools=tools,
    )

    resultat = subprocess.run(
        [tools.ffprobe, "-v", "error", "-show_streams", "-of", "json", str(sortie)],
        capture_output=True,
        check=True,
    )
    pistes = json.loads(resultat.stdout)["streams"]
    assert [piste["codec_type"] for piste in pistes] == ["video", "audio"][: 1 + son]
    assert (pistes[0]["width"], pistes[0]["height"]) == (1080, 1920)
    for piste in pistes:
        assert float(piste["duration"]) == pytest.approx(2.5, abs=0.1)

    # Logo de 640 x 320 posé juste au-dessus du texte : absent avant la fin.
    y = vertical.OUTRO_LOGO_BAS - 160
    rouge, vert, _ = _pixel(sortie, 0.5, 540, y, tools)
    assert vert > 90 and rouge < 40
    rouge, vert, _ = _pixel(sortie, 2.0, 540, y, tools)
    assert rouge > 180 and vert < 60
    # Fond assombri autour du logo.
    assert _pixel(sortie, 2.0, 60, 60, tools)[1] < 90


def test_texte_de_fin_et_sous_titre_coupe() -> None:
    plans = (Plan(0, "jeu-large"),)
    outro = Outro(texte="twitch.tv/un_pseudo_vraiment_long", duree=2)

    ass = vertical.construire_ass([Caption(9, 11, "fin")], plans, outro, 10.0)

    clip, fin = [ligne for ligne in ass.splitlines() if ligne.startswith("Dialogue")]
    assert "0:00:09.00,0:00:10.00" in clip
    assert "0:00:10.00,0:00:12.00" in fin
    taille = vertical.TAILLE_TEXTE * vertical.CARACTERES_PAR_LIGNE // len(outro.texte)
    assert rf"\fs{taille}" in fin
    assert rf"\an5\pos(540,960)" in fin


def test_sans_ecran_de_fin_le_filtre_ne_change_pas() -> None:
    filtre = vertical.construire_filtre(Montage((Plan(0, "jeu-large"),)))

    assert "tpad" not in filtre
    assert "[1:v]" not in filtre


@pytest.mark.parametrize("valeurs", [{"texte": " "}, {"texte": "a", "duree": 0}])
def test_ecran_de_fin_invalide(valeurs: dict) -> None:
    with pytest.raises(ValueError):
        Outro(**valeurs)


def test_reglages_enregistres_et_relus(client, tmp_path: Path) -> None:
    assert client.get("/api/parametres").get_json() == {**DEFAUTS, "logo": None}

    reponse = client.post(
        "/api/parametres",
        json={"active": True, "texte": "  En live   sur Twitch ", "duree": 1.5},
    )

    attendu = {"active": True, "texte": "En live sur Twitch", "duree": 1.5}
    assert reponse.get_json() == {**DEFAUTS, **attendu, "logo": None}
    parametres = Parametres(tmp_path / "parametres")
    assert parametres.lire() == {**DEFAUTS, **attendu}
    assert parametres.outro() == Outro(None, "En live sur Twitch", 1.5)
    client.post("/api/parametres", json={**attendu, "active": False})
    assert parametres.outro() is None


@pytest.mark.parametrize(
    "donnees",
    [
        None,
        [],
        {"active": "oui", "texte": "a", "duree": 2},
        {"active": True, "texte": 3, "duree": 2},
        {"active": True, "texte": "a" * 61, "duree": 2},
        {"active": True, "texte": "a", "duree": 9},
        {"active": True, "texte": "a", "duree": True},
        {"active": True, "texte": "", "duree": 2},
    ],
)
def test_reglages_refuses(client, tmp_path: Path, donnees) -> None:
    reponse = client.post("/api/parametres", json=donnees)

    assert reponse.status_code == 400
    assert reponse.get_json()["erreur"]
    assert not (tmp_path / "parametres").exists()


def test_fichier_abime_revient_aux_reglages_par_defaut(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path)
    parametres.fichier.write_text("{", encoding="utf-8")

    assert parametres.lire() == DEFAUTS
    assert parametres.outro() is None


@pytest.mark.parametrize("extension", ["png", "jpg"])
def test_logo_enregistre_puis_retire(
    client, tmp_path: Path, tools: FFmpegTools, extension: str
) -> None:
    image = _image(tmp_path / f"image.{extension}", tools, "2560x1280")

    donnees = client.post("/api/parametres/logo", data=image.read_bytes()).get_json()

    logo = client.get(donnees["logo"])
    assert logo.mimetype == "image/png"
    # Largeur et hauteur écrites dans l'en-tête PNG.
    assert int.from_bytes(logo.data[16:20]) == 1280
    assert int.from_bytes(logo.data[20:24]) == 640
    logo.close()

    client.post("/api/parametres", json={"active": True, "texte": "", "duree": 2})
    donnees = client.post("/api/parametres/logo/retirer").get_json()
    assert donnees["logo"] is None
    assert donnees["active"] is False
    assert client.get("/api/parametres/logo").status_code == 404


def test_mauvaise_image_conserve_le_logo(client, tmp_path: Path) -> None:
    logo = tmp_path / "parametres" / "logo.png"
    logo.parent.mkdir()
    logo.write_bytes(b"ANCIEN")
    trop_lourd = b"\x89PNG\r\n\x1a\n" + bytes(TAILLE_LOGO_MAX)

    for contenu, code in (
        (b"<svg/>", 400),
        (b"\x89PNG\r\n\x1a\ncasse", 400),
        (trop_lourd, 413),
    ):
        reponse = client.post("/api/parametres/logo", data=contenu)
        assert reponse.status_code == code
    assert logo.read_bytes() == b"ANCIEN"
    assert [fichier.name for fichier in logo.parent.iterdir()] == ["logo.png"]


def test_page_parametres_locale_et_protegee(client) -> None:
    html = client.get("/parametres").get_data(as_text=True)
    js = client.get("/static/parametres.js").get_data(as_text=True)

    for attendu in ("outro-active", "outro-texte", "outro-duree", "btn-logo"):
        assert f'id="{attendu}"' in html
        assert attendu in js
    assert "http://" not in js and "https://" not in js
    # La caméra est automatique : les deux emplacements vont ensemble, repliés.
    assert "Caméra : automatique" in html
    replie = html[html.index("<details") : html.index("</details>")]
    assert "<details open" not in html
    assert 'data-zone="camera"' in replie and 'data-zone="grande_camera"' in replie
    assert "zone-choix" not in html + js
    refus = client.post(
        "/api/parametres", json=DEFAUTS, headers={"Origin": "http://evil.example"}
    )
    assert refus.status_code == 403


def test_parties_enregistrees_en_meme_temps(tmp_path: Path) -> None:
    """Chaque partie s'enregistre seule : aucune ne doit effacer l'autre."""
    from concurrent.futures import ThreadPoolExecutor

    parametres = Parametres(tmp_path / "parametres")
    for numero in range(1, 21):
        envois = [
            {"decoupe": {**DEFAUTS["decoupe"], "nombre": numero}},
            {"video": {**DEFAUTS["video"], "decalage_texte": -numero}},
            {"texte": f"essai {numero}"},
        ]
        with ThreadPoolExecutor(3) as executeur:
            list(executeur.map(parametres.enregistrer, envois))
        reglages = parametres.lire()
        assert reglages["decoupe"]["nombre"] == numero
        assert reglages["video"]["decalage_texte"] == -numero
        assert reglages["texte"] == f"essai {numero}"


def test_page_parametres_sans_bouton_enregistrer(client) -> None:
    html = client.get("/parametres").get_data(as_text=True)

    assert 'type="submit"' not in html
    assert "s'enregistrent tout seuls" in html


def test_reglages_abimes_copies_avant_d_etre_remplaces(tmp_path: Path) -> None:
    parametres = Parametres(tmp_path)
    parametres.fichier.write_text('{"texte": "Abonne-toi", ', encoding="utf-8")

    parametres.enregistrer({"duree": 3})

    copie = tmp_path / "parametres.abime.json"
    assert copie.read_text(encoding="utf-8") == '{"texte": "Abonne-toi", '
    assert parametres.lire()["duree"] == 3


def test_reglages_impossibles_a_lire_ne_sont_pas_remplaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parametres = Parametres(tmp_path)
    parametres.enregistrer({"texte": "Abonne-toi"})
    avant = parametres.fichier.read_bytes()

    def refuser(chemin: Path) -> bytes:
        raise PermissionError("fichier ouvert ailleurs")

    with monkeypatch.context() as contexte:
        contexte.setattr(Path, "read_bytes", refuser)
        with pytest.raises(PermissionError):
            parametres.enregistrer({"duree": 3})

    assert parametres.fichier.read_bytes() == avant
