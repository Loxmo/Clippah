"""Tests de l'intro, des effets de voix et des voix naturelles, sans réseau ni vrai modèle."""

from __future__ import annotations

from array import array
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time
import wave
import zipfile

import pytest

from effets import Effet
from interface import create_app
from media import MediaError, find_ffmpeg_tools, probe_media
import vertical
from vertical import Montage, Outro, Plan, creer_vertical
import voix
import voix_naturelles
from voix import Voix, VoixErreur
from voix_naturelles import Fichier, VoixNaturelle


def _ffmpeg(*arguments: str) -> bytes:
    return subprocess.run(
        [find_ffmpeg_tools().ffmpeg, "-v", "error", "-y", *arguments],
        check=True, capture_output=True,
    ).stdout  # fmt: skip


def _son(sortie: Path, duree: float, frequence: int = 2000) -> Path:
    _ffmpeg("-f", "lavfi", "-i", f"sine=frequency={frequence}:duration={duree}", str(sortie))
    return sortie


def _niveau(video: Path, debut: float, duree: float = 0.3, frequence: int = 300) -> float:
    brut = _ffmpeg(
        "-ss", str(debut), "-t", str(duree), "-i", str(video), "-af",
        f"bandpass=f={frequence}:width_type=h:w=60", "-f", "s16le", "-ac", "1", "-ar", "16000", "-",
    )  # fmt: skip
    valeurs = array("h", brut)[800:]
    return (sum(v * v for v in valeurs) / len(valeurs)) ** 0.5


def _image(video: Path, instant: float) -> bytes:
    """Image réduite à 54 × 96, en couleurs."""
    return _ffmpeg(
        "-ss", str(instant), "-i", str(video), "-frames:v", "1", "-vf", "scale=54:96",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    )  # fmt: skip


def _pixel(image: bytes, x: int, y: int) -> tuple[int, int, int]:
    return tuple(image[(y * 54 + x) * 3 : (y * 54 + x) * 3 + 3])


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """3 s de vert avec un son, à 20 images par seconde."""
    sortie = tmp_path_factory.mktemp("clip") / "clip_01.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=0x00C000:size=320x180:rate=20:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=300:duration=3", "-pix_fmt", "yuv420p",
        "-ac", "2", "-shortest", str(sortie),
    )  # fmt: skip
    return sortie


def _montage(**reglages) -> Montage:
    return Montage((Plan(0, "jeu-plein"),), voix=Voix("Bonjour à tous !", mode="intro", **{"duree_intro": 2, **reglages}))


@pytest.mark.parametrize("avec_son", [True, False])
@pytest.mark.parametrize("ambiance", voix.AMBIANCES)
def test_intro_puis_clip_entier(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch, ambiance: str, avec_son: bool
) -> None:
    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 1.4))
    source = tmp_path / "clip_01.mp4"
    _ffmpeg("-i", str(clip), *([] if avec_son else ["-an"]), "-c", "copy", str(source))
    _ffmpeg("-f", "lavfi", "-i", "color=red:size=300x300", "-frames:v", "1",
            str(vertical.chemin_image(source)))  # fmt: skip
    sortie = creer_vertical(
        source, tmp_path / "v.mp4", _montage(ambiance=ambiance, image=True),
        outro=Outro(texte="Fin", duree=1), encodeur="libx264",
    )  # fmt: skip
    # 2 s d'intro, puis 3 s de clip et 1 s de fin.
    media = probe_media(sortie)
    assert media.duration == pytest.approx(6, abs=0.1)
    assert media.audio_streams
    pendant, apres = _image(sortie, 1.0), _image(sortie, 2.1)
    # L'image choisie est nette au centre, et assombrie sur les bords.
    rouge, bord = _pixel(pendant, 27, 53), _pixel(pendant, 2, 80)
    assert rouge[0] > 220 and rouge[1] < 40
    assert 130 < bord[0] < 215 and bord[1] < 40
    assert _pixel(apres, 27, 53)[1] > 150 and _pixel(apres, 27, 53)[0] < 40
    assert _pixel(apres, 2, 80)[1] > 150
    assert _niveau(sortie, 0.8, frequence=2000) > 1000
    if avec_son:
        assert _niveau(sortie, 1.1) < _niveau(clip, 1) / 20
        assert _niveau(sortie, 2.1) == pytest.approx(_niveau(clip, 0.5), rel=0.1)


def test_image_du_clip_par_defaut_et_image_manquante(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 0.8))
    sortie = creer_vertical(clip, tmp_path / "v.mp4", _montage(ambiance="sobre"), encodeur="libx264")
    assert _pixel(_image(sortie, 1.0), 27, 53)[1] > 150
    with pytest.raises(MediaError, match="Image de l'intro introuvable"):
        creer_vertical(clip, tmp_path / "w.mp4", _montage(image=True), encodeur="libx264")
    assert not (tmp_path / "w.mp4").exists()


def test_le_boing_est_reserve_a_l_ambiance_drole() -> None:
    sons = {
        (mode, ambiance): ";".join(
            vertical.construire_son(
                Montage((Plan(0, "jeu-large"),), voix=Voix("a", mode=mode, ambiance=ambiance)),
                None, 5, avec_son=True, duree_voix=1.0,
            )
        )
        for mode in voix.MODES for ambiance in voix.AMBIANCES
    }  # fmt: skip
    assert [cle for cle, son in sons.items() if "boing" in son] == [("intro", "drole")]


def test_texte_en_petits_groupes_cales_sur_la_voix() -> None:
    montage = Montage(
        (Plan(0, "jeu-large"),),
        voix=Voix("Maman, tu peux m'aider s'il te plaît ? 😂 {\\b1}", mode="intro", ambiance="sobre"),
    )
    ass = vertical.construire_ass([], montage.plans, montage=montage, figee=3.5, duree_voix=3.0)
    lignes = [ligne for ligne in ass.splitlines() if ligne.startswith("Dialogue")]
    temps = [ligne.split(",")[1:4] for ligne in lignes]
    assert temps[0][0] == "0:00:00.40" and temps[-1][1] == "0:00:03.50"
    assert all(a[1] == b[0] and a[0] < a[1] for a, b in zip(temps, temps[1:]))
    textes = [ligne.split("}", 1)[1] for ligne in lignes]
    assert textes[0] == "Maman,"
    assert any("plaît\u00a0?\u00a0😂" in texte for texte in textes)
    # Une accolade tapée par l'utilisateur ne devient pas une commande.
    assert all("{" not in texte and "\\b" not in texte for texte in textes)


def test_mot_tres_long_ecrit_plus_petit() -> None:
    def taille(texte: str) -> int:
        montage = Montage((Plan(0, "jeu-large"),), voix=Voix(texte, mode="intro"))
        ligne = vertical._evenements_intro(montage, 1.0, 1.1)[0]
        return int(ligne.split("\\fs", 1)[1].split("\\", 1)[0])

    assert taille("Salut") == vertical.TAILLE_INTRO
    assert taille("Anticonstitutionnellement") < vertical.TAILLE_INTRO / 2


def test_emoji_affiche_mais_pas_lu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    textes = []

    def lancer(demande: Path) -> str:
        donnees = json.loads(demande.read_text("utf-8"))
        textes.append(donnees["texte"])
        _son(Path(donnees["sortie"]), 0.5)
        return ""

    monkeypatch.setattr(voix, "_powershell", lancer)
    voix.dire(Voix("Trop drôle 😂👍🏽 !", "Paul"), tmp_path / "a.wav")
    assert textes == ["Trop drôle !"]


def _hauteur(fichier: Path) -> tuple[float, float]:
    """Durée et fréquence d'un son pur."""
    with wave.open(str(fichier)) as lu:
        cadence, sons = lu.getframerate(), array("h", lu.readframes(lu.getnframes()))
    milieu = sons[len(sons) // 4 : len(sons) * 3 // 4]
    passages = sum(a < 0 <= b for a, b in zip(milieu, milieu[1:]))
    return len(sons) / cadence, passages * cadence / len(milieu)


@pytest.mark.parametrize("effet", voix.EFFETS)
def test_effets_de_voix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, effet: str) -> None:
    def lire(demande: Voix, sortie: Path, fichier: Path) -> None:
        _ffmpeg("-f", "lavfi", "-i", "sine=frequency=400:duration=2", "-af", "apad=pad_dur=0.7",
                str(sortie))  # fmt: skip

    monkeypatch.setattr(voix, "_dire_windows", lire)
    duree, frequence = _hauteur(voix.dire(Voix("a", "Paul", effet=effet), tmp_path / "a.wav"))
    hauteur, rapidite = voix.EFFETS[effet]
    # Le silence de fin est coupé à 0,15 s, avec ou sans effet.
    assert duree == pytest.approx(2 / rapidite + voix.BLANC_FIN, abs=0.06)
    assert frequence == pytest.approx(400 * hauteur, rel=0.03)


def test_reglages_refuses() -> None:
    lu = voix.depuis_dict({"mode": "intro", "effet": "grave", "ambiance": "sobre", "image": True}, 9)
    assert (lu.mode, lu.effet, lu.ambiance, lu.image) == ("intro", "grave", "sobre", True)
    for faux in (
        {"effet": "robot"}, {"effet": ["grave"]}, {"ambiance": "triste"}, {"image": "C:\\a.png"},
        {"image": 1}, {"duree_intro": 1.9}, {"duree_intro": 8.1}, {"duree_intro": "3"},
        {"duree_intro": None}, {"duree_intro": True}, {"duree_intro": float("nan")},
    ):  # fmt: skip
        with pytest.raises(ValueError):
            voix.depuis_dict(faux, 9)


def test_image_envoyee_par_la_page(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dossier = tmp_path / "clips" / "vod1" / "clip_01"
    dossier.mkdir(parents=True)
    video = dossier / "clip_01.mp4"
    video.write_bytes(clip.read_bytes())
    (dossier.parent / "clips.csv").write_text(
        "nom,debut,fin,pic,score\nclip_01.mp4,60,63,61,9\n", encoding="utf-8"
    )
    client = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube").test_client()
    adresse = "/api/export/vod1/60/63/intro"
    image = vertical.chemin_image(video)
    assert client.get(adresse).status_code == 404

    png = _ffmpeg("-f", "lavfi", "-i", "color=blue:size=2000x100", "-frames:v", "1", "-f",
                  "image2pipe", "-c:v", "png", "-")  # fmt: skip
    assert client.post(adresse, data=png).status_code == 200
    assert image.read_bytes() == client.get(adresse).data
    assert int.from_bytes(image.read_bytes()[16:20]) == 1280  # largeur écrite dans le PNG
    avant = image.read_bytes()
    monkeypatch.setattr("parametres.PIXELS_IMAGE_MAX", 1000)
    for faux in (b"GIF89a", png[:60], png):  # mauvais format, coupée, trop de pixels
        assert client.post(adresse, data=faux).status_code == 400
    assert client.post(adresse, data=b"x" * (10 * 1024 * 1024 + 1)).status_code == 413
    assert image.read_bytes() == avant
    assert sorted(f.name for f in dossier.iterdir()) == ["clip_01.intro.png", "clip_01.mp4"]


@pytest.fixture
def fausses_voix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    """Petits fichiers servis à la place des vrais ; le réseau n'est jamais utilisé."""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as ecrite:
        ecrite.writestr("../../pocket/pocket-tts.exe", b"programme")
        ecrite.writestr("../../pocket/autre.dll", b"autre")
    contenus = {"https://a/zip": archive.getvalue(), "https://a/modele": b"m" * 5000,
                "https://a/vocabulaire": b"{}", "https://a/estelle": b"e" * 300}  # fmt: skip

    def fichier(nom: str, adresse: str) -> Fichier:
        contenu = contenus[adresse]
        return Fichier(nom, adresse, len(contenu), hashlib.sha256(contenu).hexdigest())

    monkeypatch.setattr(voix_naturelles, "DOSSIER", tmp_path / "models" / "voix")
    monkeypatch.setattr(voix_naturelles, "ARCHIVE", fichier("a.zip", "https://a/zip"))
    monkeypatch.setattr(voix_naturelles, "MODELE", fichier("modele.safetensors", "https://a/modele"))
    monkeypatch.setattr(voix_naturelles, "VOCABULAIRE", fichier("v.json", "https://a/vocabulaire"))
    monkeypatch.setattr(voix_naturelles, "VOIX", {
        "Estelle (naturelle)": VoixNaturelle(fichier("estelle.safetensors", "https://a/estelle"), "CC0"),
    })  # fmt: skip
    monkeypatch.setattr(
        voix_naturelles.urllib.request, "urlopen",
        lambda adresse, timeout: io.BytesIO(contenus[adresse]),
    )  # fmt: skip
    monkeypatch.setattr(voix_naturelles.os, "name", "nt")
    monkeypatch.setattr(voix, "_lister_windows", lambda: [{"nom": "Paul", "langue": "fr-FR"}])
    return contenus


def _installer() -> dict:
    installation = voix_naturelles.Installation()
    installation.lancer()
    limite = time.time() + 10
    while (etat := installation.etat())["en_cours"] and time.time() < limite:
        time.sleep(0.01)
    return etat


def test_voix_naturelles_telechargees_puis_proposees(fausses_voix: dict[str, bytes]) -> None:
    assert [v["nom"] for v in voix.lister()] == ["Paul"]
    etat = _installer()
    assert etat["installees"] and etat["erreur"] is None
    assert etat["recu"] == etat["total"] == sum(map(len, fausses_voix.values()))
    assert [v["nom"] for v in voix.lister()] == ["Estelle (naturelle)", "Paul"]
    dossier = voix_naturelles.DOSSIER
    assert (dossier / "pocket-tts.exe").read_bytes() == b"programme"
    assert not list(dossier.glob("*.partiel")) and not list(dossier.glob("*.zip"))
    assert not list(dossier.parent.parent.rglob("autre.dll"))


@pytest.mark.parametrize("faux", [b"x" * 5000, b"m" * 6000, b"m" * 10])
def test_fichier_different_refuse(fausses_voix: dict[str, bytes], faux: bytes) -> None:
    fausses_voix["https://a/modele"] = faux
    etat = _installer()
    assert etat["erreur"] and not etat["installees"]
    assert not list(voix_naturelles.DOSSIER.iterdir())
    assert [v["nom"] for v in voix.lister()] == ["Paul"]


def test_coupure_d_internet_lisible(
    fausses_voix: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    def coupe(adresse, timeout):
        raise OSError("hors ligne")

    monkeypatch.setattr(voix_naturelles.urllib.request, "urlopen", coupe)
    assert "Internet" in _installer()["erreur"]


def test_texte_naturel_hors_de_la_commande(
    fausses_voix: dict[str, bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    demande = Voix("--voice C:\\secret.wav 😂", "Estelle (naturelle)", vitesse=1.6)
    with pytest.raises(VoixErreur, match="ne sont pas installées"):
        voix.dire(demande, tmp_path / "a.wav")
    _installer()
    vues = []

    def lancer(commande, **options):
        if "generate" not in commande:
            return vrai(commande, **options)
        vues.append((commande, options))
        _son(Path(commande[commande.index("--output-path") + 1]), 1.6)
        return subprocess.CompletedProcess(commande, 0, b"", b"")

    vrai = subprocess.run
    monkeypatch.setenv("HF_TOKEN", "secret")
    monkeypatch.setattr(voix_naturelles.subprocess, "run", lancer)
    duree, _ = _hauteur(voix.dire(demande, tmp_path / "a.wav"))
    commande, options = vues[0]
    assert "secret.wav" not in " ".join(commande)
    assert options["input"] == "--voice C:\\secret.wav".encode()
    assert "HF_TOKEN" not in options["env"] and options["env"]["HF_HUB_OFFLINE"] == "1"
    # Ce modèle ne règle pas sa vitesse : elle est appliquée après.
    assert duree == pytest.approx(1.6 / 1.6, abs=0.06)
    with pytest.raises(VoixErreur, match="aucun mot"):
        voix.dire(Voix("😂 !", "Estelle (naturelle)"), tmp_path / "b.wav")


def test_routes_des_voix_naturelles(
    fausses_voix: dict[str, bytes], tmp_path: Path
) -> None:
    client = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube").test_client()
    etat = client.get("/api/voix").get_json()["naturelles"]
    assert not etat["installees"] and not etat["en_cours"]
    assert not voix_naturelles.DOSSIER.exists()
    assert client.post("/api/voix/naturelles").status_code == 200
    limite = time.time() + 10
    while not client.get("/api/voix/naturelles").get_json()["installees"] and time.time() < limite:
        time.sleep(0.02)
    assert client.get("/api/voix").get_json()["voix"][0]["nom"] == "Estelle (naturelle)"


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("raté à 3 mètres, 1v1 !", "raté à trois mètres, un v un !"),
        ("71, 80, 81, 91 et 99", "soixante et onze, quatre-vingts, quatre-vingt-un, quatre-vingt-onze et quatre-vingt-dix-neuf"),
        ("200 puis 1 250 points", "deux cents puis mille deux cent cinquante points"),
        ("2000000", "deux millions"),
        ("2,5 et 50%", "deux virgule cinq et cinquante pour cent"),
        ("007", "zéro zéro sept"),
        ("Aucun nombre ici.", "Aucun nombre ici."),
    ],
)
def test_nombres_lus_en_lettres(texte: str, attendu: str) -> None:
    assert voix_naturelles.nombres_en_lettres(texte) == attendu


@pytest.mark.parametrize("amplitude", [300, 30000])
def test_voix_naturelles_au_meme_niveau(tmp_path: Path, amplitude: int) -> None:
    fichier = tmp_path / "voix.wav"
    with wave.open(str(fichier), "wb") as ecrit:
        ecrit.setparams((1, 2, 24000, 0, "NONE", ""))
        ecrit.writeframes(array("h", [amplitude, -amplitude] * 500).tobytes())
    voix_naturelles.egaliser(fichier)
    with wave.open(str(fichier)) as lu:
        assert abs(array("h", lu.readframes(1))[0] - voix_naturelles.NIVEAU) <= 30


def _rythme(texte: str, duree_voix: float, duree_intro: float) -> tuple[float, list[list]]:
    """Durée de l'intro, puis début, fin et texte de chaque groupe."""
    montage = Montage(
        (Plan(0, "jeu-large"),), voix=Voix(texte, mode="intro", duree_intro=duree_intro)
    )
    figee = vertical._duree_figee(montage, duree_voix)
    lignes = vertical._evenements_intro(montage, duree_voix, figee)
    temps = [ligne.split(",")[1:3] + [ligne.split("}", 1)[1]] for ligne in lignes]
    return figee, [[float(a[5:]), float(b[5:]), texte] for a, b, texte in temps]


PHRASE = "Maman, tu peux me SUB s'il te plaît ?"


@pytest.mark.parametrize(("duree", "avance"), [(3, 0.4), (4, 0.44), (8, 0.9)])
def test_duree_demandee_bien_remplie(duree: float, avance: float) -> None:
    figee, textes = _rythme(PHRASE, 1.7, duree)
    assert figee == duree
    assert textes[0][0] == pytest.approx(avance, abs=0.011)
    assert all(a[1] == b[0] for a, b in zip(textes, textes[1:]))
    # Les groupes suivent la voix, puis la phrase entière reste jusqu'au clip.
    assert textes[-1][0] == pytest.approx(avance + 1.7 - voix.BLANC_FIN, abs=0.02)
    assert textes[-1][1] == duree
    entiere = textes[-1][2].replace("\\N", " ").replace("\u00a0", " ")
    assert entiere == PHRASE and textes[-1][2].count("\\N") <= 3


def test_voix_plus_longue_que_la_duree_demandee() -> None:
    figee, textes = _rythme(PHRASE, 5.0, 3)
    assert figee == pytest.approx(5.5)
    assert textes[0][0] == 0.4 and textes[-1][1] == 5.5
    assert "Maman" not in textes[-1][2]  # pas le temps de relire


def test_phrase_trop_longue_garde_le_dernier_groupe() -> None:
    _, textes = _rythme("Cette phrase continue encore et encore " * 4 + "fin", 4.0, 8)
    assert "Cette" not in textes[-1][2] and textes[-1][1] == 8


def test_ancienne_intro_sans_duree() -> None:
    assert voix.depuis_dict({"texte": "a", "mode": "intro"}, 9).duree_intro == 3
    for mode, attendu in (("avant", 1.7), ("dessus", 0)):
        montage = Montage((Plan(0, "jeu-large"),), voix=Voix("a", mode=mode, duree_intro=8))
        assert vertical._duree_figee(montage, 1.7) == attendu


def test_textes_du_clip_decales_de_toute_l_intro(
    tmp_path: Path, clip: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sous_titres import Caption

    monkeypatch.setattr(voix, "dire", lambda demande, sortie: _son(sortie, 0.8))
    montage = _montage(duree_intro=4)
    ass = vertical.construire_ass(
        [Caption(1, 2, "salut")], montage.plans, montage=montage, figee=4, duree_voix=0.8
    )
    assert "0:00:05.00,0:00:06.00,Texte" in ass
    sortie = creer_vertical(clip, tmp_path / "v.mp4", montage, encodeur="libx264")
    assert probe_media(sortie).duration == pytest.approx(7, abs=0.1)
    # Rien avant la voix, puis elle, puis le clip entier.
    assert _niveau(sortie, 1.0, frequence=2000) > 1000
    assert _niveau(sortie, 3.5) < _niveau(clip, 1) / 20
    assert _niveau(sortie, 4.1) == pytest.approx(_niveau(clip, 0.5), rel=0.1)


def test_volumes_des_nouveaux_montages_seulement() -> None:
    nouveau = Montage((Plan(0, "jeu-large"),))
    assert (nouveau.volume_musique, nouveau.voix.volume) == (0.07, 0.7)
    # Un montage déjà enregistré garde les siens, même écrits avant ces réglages.
    assert voix.depuis_dict({"texte": "a", "volume": 1}, 9).volume == 1
    assert voix.depuis_dict({"texte": "a"}, 9).volume == 1


def test_voix_jamais_reglee_proposee_en_intro(tmp_path: Path) -> None:
    depart = voix.proposer(voix.Voix(volume=1.0))
    assert (depart.mode, depart.effet, depart.ambiance) == ("intro", "normal", "drole")
    assert (depart.vitesse, depart.volume, depart.duree_intro) == (1.0, 0.7, 3.0)
    # Une voix déjà réglée ne change pas, même sans texte pour l'instant.
    for reglee in (
        voix.Voix("Bonjour", "Microsoft Hortense", volume=1.0),
        voix.Voix("Bonjour"),
        voix.Voix(nom="Microsoft Hortense", mode="avant"),
    ):
        assert voix.proposer(reglee) is reglee


def test_sans_nom_la_voix_lue_est_la_premiere_de_la_liste(
    fausses_voix: dict[str, bytes], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lues: list[str] = []

    def naturelle(texte: str, nom: str, sortie: Path) -> None:
        lues.append(nom)
        _ecrire_son(sortie)

    def windows(demandee: voix.Voix, sortie: Path, demande: Path) -> None:
        lues.append(demandee.nom)
        _ecrire_son(sortie)

    monkeypatch.setattr(voix_naturelles, "lire", naturelle)
    monkeypatch.setattr(voix, "_dire_windows", windows)
    voix.dire(Voix("a"), tmp_path / "a.wav")
    _installer()
    voix.dire(Voix("a"), tmp_path / "b.wav")
    voix.dire(Voix("a", "Microsoft Hortense"), tmp_path / "c.wav")
    assert lues == ["Paul", "Estelle (naturelle)", "Microsoft Hortense"]


def _ecrire_son(sortie: Path) -> None:
    with wave.open(str(sortie), "wb") as son:
        son.setparams((1, 2, 16000, 0, "NONE", ""))
        son.writeframes(b"\x00\x10\x00\xf0" * 8000)


def test_apercu_de_lintro_comme_la_video(tmp_path: Path) -> None:
    client = create_app(tmp_path / "clips", tmp_path / "choix.csv", tmp_path / "youtube").test_client()
    reponse = client.post("/api/voix/intro", json={"texte": PHRASE})
    assert reponse.status_code == 200
    phrases = reponse.get_json()
    # La page reçoit les mêmes lignes que celles écrites dans la vidéo.
    _, textes = _rythme(PHRASE, 1.7, 4)
    lignes = [groupe[0] for groupe in phrases["groupes"]] + [phrases["entiere"][0]]
    assert ["\\N".join(groupe) for groupe in lignes] == [texte for _, _, texte in textes]
    assert all(taille > 0 and poids > 0 for _, taille, poids in phrases["groupes"])

    seul = client.post("/api/voix/intro", json={"texte": "Panique !"}).get_json()
    assert len(seul["groupes"]) == 1 and seul["entiere"] is None
    vide = client.post("/api/voix/intro", json={"texte": ""}).get_json()
    assert vide == {"groupes": [], "entiere": None}
    for faux in (None, [], {"texte": 3}, {"texte": "a" * (voix.TEXTE_MAX + 1)}):
        assert client.post("/api/voix/intro", json=faux).status_code == 400


def test_musique_placee_et_raccourcie(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=6",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(clip),
    )  # fmt: skip
    # Une seconde de grave, puis de l'aigu : on entend où le morceau commence.
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=2000:duration=9",
        "-filter_complex", "concat=n=2:v=0:a=1", str(tmp_path / "m.wav"),
    )  # fmt: skip
    montage = Montage(
        (Plan(0, "jeu-large"),), musique=tmp_path / "m.wav", volume_musique=1.0,
        musique_debut=2.0, musique_fin=4.5, musique_depart=0.5,
    )
    sortie = creer_vertical(clip, tmp_path / "v.mp4", montage, encodeur="libx264")
    assert probe_media(sortie).duration == pytest.approx(6, abs=0.1)
    grave = [_niveau(sortie, t) for t in (1.5, 2.1, 3.0, 4.8)]
    aigu = [_niveau(sortie, t, frequence=2000) for t in (1.5, 2.1, 3.0, 4.8)]
    assert grave[1] > 10 * max(grave[0], grave[3], 1)
    assert aigu[2] > 10 * max(aigu[0], aigu[3], 1)
    assert grave[1] > aigu[1] and aigu[2] > grave[2]


@pytest.mark.parametrize("depart", [0.0, 0.3])
def test_petit_son_place_et_raccourci(tmp_path: Path, depart: float) -> None:
    clip = tmp_path / "c.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", str(clip),
    )  # fmt: skip
    bip = Effet("bip", 2.0, 0.4, depart)
    sortie = creer_vertical(
        clip, tmp_path / "v.mp4", Montage((Plan(0, "jeu-large"),), sons=(bip,)),
        encodeur="libx264",
    )  # fmt: skip
    avant, pendant, apres = (_niveau(sortie, t, 0.25, 1000) for t in (1.6, 2.1, 2.6))
    assert pendant > 10 * max(avant, apres, 1)


def test_place_de_la_musique() -> None:
    def place(figee: float = 0.0, total: float = 10.0, **valeurs: float) -> tuple:
        montage = Montage((Plan(0, "jeu-large"),), **valeurs)
        return vertical.place_musique(montage, figee, total)

    assert place() == (0.0, None, 0.0)
    assert place(3.0) == (0.0, None, 0.0)
    assert place(3.0, musique_debut=2.0, musique_fin=5.0) == (5.0, 8.0, 0.0)
    # L'intro a raccourci : la musique garde son calage.
    assert place(1.0, musique_debut=-2.0, musique_depart=0.5) == (0.0, None, 1.5)
    # Les clips ont raccourci : elle va jusqu'au bout, ou reprend toute la vidéo.
    assert place(total=4.0, musique_debut=2.0, musique_fin=5.0) == (2.0, None, 0.0)
    assert place(total=4.0, musique_debut=6.0, musique_depart=1.0) == (0.0, None, 0.0)
