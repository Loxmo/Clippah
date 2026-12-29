"""Intro, outro et miniature d'un best of : réglages de l'éditeur et rendu avec FFmpeg.

Un écran a un fond (la VOD, une couleur, une image ou une vidéo), des éléments
posés dessus (textes, logo, images) et une musique. Les positions vont de 0 à 1
et les tailles sont en pixels d'une image 1920 x 1080. ``best_of_ecrans.js``
dessine la même chose dans la page : les deux doivent changer ensemble.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any

from bibliotheque import _parse_nombre
from media import FFmpegTools, MediaError, find_ffmpeg_tools, probe_media
from parametres import TAILLE_LOGO_MAX, _format_image
import polices
from polices import POLICE_DEFAUT, POLICES
from vertical import _temps_ass, _texte_ass

LARGEUR, HAUTEUR = 1920, 1080
NOMS = ("intro", "outro")
FONDS = ("vod", "couleur", "image", "video")
SORTES = ("texte", "logo", "image")
STYLES = ("contour", "bande", "simple")
ANIMATIONS = ("aucune", "fondu", "monte", "glisse", "zoom")
ELEMENTS_MAX = 12
TEXTE_MAX = 200
DUREE_MIN, DUREE_MAX, DUREE_VIDEO_MAX = 1.0, 15.0, 60.0
ELEMENT_DUREE_MIN = 0.2
# Animations : durée d'arrivée et de départ, distance parcourue, taille de départ.
ARRIVEE, DEPART, DISTANCE, ZOOM = 0.4, 0.3, 160, 0.6
FLOU = 40  # pixels
LOGO_FORME = 1.875  # largeur maximale d'une image, par rapport à sa hauteur
FONDU_NOIR = 0.5

CADRE = (
    f"scale={LARGEUR}:{HAUTEUR}:force_original_aspect_ratio=decrease:flags=lanczos,"
    f"pad={LARGEUR}:{HAUTEUR}:-1:-1,setsar=1"
)
_REMPLIR = (
    f"scale={LARGEUR}:{HAUTEUR}:force_original_aspect_ratio=increase:flags=lanczos,"
    f"crop={LARGEUR}:{HAUTEUR},setsar=1"
)
_COULEUR = re.compile(r"#[0-9a-f]{6}")
_IMAGE = re.compile(r"[0-9a-f]{16}\.png")


class MontageErreur(ValueError):
    """Demande refusée, avec un message pour la page."""


@dataclass(frozen=True)
class Ressources:
    """Fichiers partagés par tous les best of."""

    logo: Path
    images: Path
    musiques: Path


# Réglages


def texte(contenu: str, y: float, taille: int, fin: float, **autres: Any) -> dict[str, Any]:
    return {
        "id": "texte", "type": "texte", "texte": contenu, "image": "", "x": 0.5, "y": y,
        "taille": taille, "couleur": "#ffffff", "couleur2": "#000000", "style": "contour",
        "police": POLICE_DEFAUT,
        "debut": 0.0, "fin": fin, "animation": "fondu", **autres,
    }  # fmt: skip


def defaut(
    contenu: str, duree: float, actif: bool, police: str = POLICE_DEFAUT
) -> dict[str, Any]:
    """Logo et texte sur l'image floutée, comme l'écran de fin des clips."""
    elements = [texte("", 0.37, 480, duree, id="logo", type="logo")]
    if contenu:
        elements.append(texte(contenu, 0.7, 96, duree, police=police))
    return {
        "actif": actif,
        "duree": duree,
        "fond": {
            "type": "vod", "couleur": "#1b1f27", "image": "", "chemin": "",
            "duree_video": 0.0, "flou": True, "sombre": 0.4, "volume": 1.0,
        },
        "elements": elements,
        "musique": "",
        "volume": 0.3,
        "fondu_noir": False,
    }  # fmt: skip


def miniature_defaut() -> dict[str, Any]:
    """Un gros titre sur une image nette de la VOD ; ``instant`` la désigne."""
    ecran = defaut("BEST OF", 1.0, False)
    ecran["fond"] |= {"flou": False, "sombre": 0.0, "instant": None}
    titre = {**ecran["elements"][-1], "y": 0.82, "taille": 240, "animation": "aucune"}
    return {**ecran, "elements": [titre]}


def depuis_ancien(ancien: dict[str, Any]) -> dict[str, Any]:
    """Réglages d'avant l'éditeur : un logo et un texte, ou une vidéo."""
    if ancien["type"] != "video":
        return defaut(ancien["texte"], ancien["duree"], ancien["type"] == "ecran")
    ecran = defaut("", ancien["duree_video"], True)
    ecran["fond"] |= {
        "type": "video", "chemin": ancien["chemin"], "flou": False, "sombre": 0.0,
        "duree_video": ancien["duree_video"],
    }  # fmt: skip
    return {**ecran, "elements": []}


def _nombre(donnees: dict[str, Any], cle: str, mini: float, maxi: float) -> float:
    valeur = donnees.get(cle)
    lu = _parse_nombre(valeur) if not isinstance(valeur, bool) else None
    if lu is None or not mini <= lu <= maxi:
        raise MontageErreur(f"{cle} : nombre entre {mini:g} et {maxi:g} attendu.")
    return round(lu, 4)


def _choix(donnees: dict[str, Any], cle: str, permis: Sequence[Any]) -> Any:
    valeur = donnees.get(cle)
    if not isinstance(valeur, type(permis[0])) or valeur not in permis:
        raise MontageErreur(f"{cle} : réglage inconnu.")
    return valeur


def _motif(donnees: dict[str, Any], cle: str, motif: re.Pattern[str], vide: bool) -> str:
    valeur = donnees.get(cle)
    if not isinstance(valeur, str) or not (motif.fullmatch(valeur) or (vide and not valeur)):
        raise MontageErreur(f"{cle} : réglage inconnu.")
    return valeur


def _objet(valeur: Any) -> dict[str, Any]:
    if not isinstance(valeur, dict):
        raise MontageErreur("Réglages de l'écran attendus.")
    return valeur


def _valider_element(donnees: Any, duree: float) -> dict[str, Any]:
    donnees = _objet(donnees)
    contenu, ident = donnees.get("texte"), donnees.get("id")
    if not isinstance(contenu, str) or not isinstance(ident, str) or len(ident) > 40:
        raise MontageErreur("Texte attendu.")
    if len(contenu) > TEXTE_MAX:
        raise MontageErreur(f"Un texte fait {TEXTE_MAX} caractères au plus.")
    sorte = _choix(donnees, "type", SORTES)
    # Un écran raccourci raccourcit ce qui est posé dessus.
    fin = min(_nombre(donnees, "fin", 0, DUREE_VIDEO_MAX), duree)
    debut = min(
        _nombre(donnees, "debut", 0, DUREE_VIDEO_MAX), max(0.0, fin - ELEMENT_DUREE_MIN)
    )
    return {
        "id": ident,
        "type": sorte,
        "texte": contenu.replace("\r\n", "\n"),
        "image": _motif(donnees, "image", _IMAGE, sorte != "image"),
        "x": _nombre(donnees, "x", 0, 1),
        "y": _nombre(donnees, "y", 0, 1),
        "taille": int(_nombre(donnees, "taille", 20, HAUTEUR)),
        "couleur": _motif(donnees, "couleur", _COULEUR, False),
        "couleur2": _motif(donnees, "couleur2", _COULEUR, False),
        "style": _choix(donnees, "style", STYLES),
        # Absente des écrans enregistrés avant le choix de la police.
        "police": _choix({"police": POLICE_DEFAUT, **donnees}, "police", tuple(POLICES)),
        "debut": debut,
        "fin": max(fin, debut + ELEMENT_DUREE_MIN),
        "animation": _choix(donnees, "animation", ANIMATIONS),
    }


def duree_video(chemin: Path) -> float:
    tools = find_ffmpeg_tools()
    commande = [tools.ffprobe, "-v", "error", "-select_streams", "v:0"]
    commande += ["-show_entries", "stream=codec_name", "-of", "csv=p=0", str(chemin)]
    if not subprocess.run(commande, capture_output=True, check=False).stdout.strip():
        raise MediaError("ce fichier n'a pas d'image")
    return round(probe_media(chemin, tools).duration, 3)


def valider(donnees: Any, ancien: dict[str, Any]) -> dict[str, Any]:
    """Réglages nettoyés ; ``ancien`` évite de relire une vidéo déjà connue."""
    donnees = _objet(donnees)
    if "type" in ancien:
        ancien = depuis_ancien(ancien)
    if "type" in donnees:
        donnees = depuis_ancien(donnees)
    fond = _objet(donnees.get("fond"))
    sorte = _choix(fond, "type", FONDS)
    chemin, musique = fond.get("chemin"), donnees.get("musique")
    if not isinstance(chemin, str) or not isinstance(musique, str):
        raise MontageErreur("Réglages de l'écran attendus.")
    connu = ancien.get("fond", {})
    longueur = 0.0
    if chemin:
        if chemin == connu.get("chemin"):
            longueur = connu["duree_video"]
        else:
            try:
                longueur = duree_video(Path(chemin))
            except MediaError as exc:
                raise MontageErreur(f"Vidéo illisible : {exc}") from exc
    if sorte == "video":
        if not chemin:
            raise MontageErreur("Choisis d'abord une vidéo.")
        if longueur < DUREE_MIN:
            raise MontageErreur(f"La vidéo dure moins de {DUREE_MIN:g} seconde.")
        # La vidéo ne peut pas durer plus longtemps qu'elle-même.
        maxi = min(longueur, DUREE_VIDEO_MAX)
        donnees = {**donnees, "duree": min(_nombre(donnees, "duree", 1, 60), maxi)}
    if sorte == "image" and not fond.get("image"):
        raise MontageErreur("Choisis d'abord une image de fond.")
    duree = _nombre(
        donnees, "duree", DUREE_MIN, DUREE_VIDEO_MAX if sorte == "video" else DUREE_MAX
    )
    elements = donnees.get("elements")
    if not isinstance(elements, list) or len(elements) > ELEMENTS_MAX:
        raise MontageErreur(f"{ELEMENTS_MAX} textes et images au plus.")
    if musique != Path(musique).name or "\\" in musique:
        raise MontageErreur("Musique inconnue.")
    return {
        "actif": _choix(donnees, "actif", (True, False)),
        "duree": duree,
        "fond": {
            "type": sorte,
            "couleur": _motif(fond, "couleur", _COULEUR, False),
            "image": _motif(fond, "image", _IMAGE, True),
            "chemin": chemin,
            "duree_video": longueur,
            "flou": _choix(fond, "flou", (True, False)),
            "sombre": _nombre(fond, "sombre", 0, 1),
            "volume": _nombre(fond, "volume", 0, 1),
        },
        "elements": [_valider_element(element, duree) for element in elements],
        "musique": musique,
        "volume": _nombre(donnees, "volume", 0, 1),
        "fondu_noir": _choix(donnees, "fondu_noir", (True, False)),
    }


def valider_miniature(donnees: Any, ancien: dict[str, Any]) -> dict[str, Any]:
    """Comme un écran, mais immobile et avec le choix de l'image de la VOD."""
    donnees = _objet(donnees)
    fond = _objet(donnees.get("fond"))
    if fond.get("type") == "video":
        raise MontageErreur("Une miniature n'a pas de vidéo de fond.")
    ecran = valider({**donnees, "duree": 1.0, "musique": "", "fondu_noir": False}, ancien)
    instant = fond.get("instant")
    if instant is not None:
        instant = _nombre(fond, "instant", 0, 1e6)
    fixe = {"debut": 0.0, "fin": 1.0, "animation": "aucune"}
    return {
        **ecran,
        "fond": {**ecran["fond"], "instant": instant},
        "elements": [{**element, **fixe} for element in ecran["elements"]],
    }


def ajouter_image(contenu: bytes, dossier: Path) -> str:
    """Range une image en PNG et renvoie son nom, tiré de son contenu."""
    lecteur = _format_image(contenu)
    if lecteur is None:
        raise ValueError("image PNG, JPG ou WebP attendue")
    if len(contenu) > TAILLE_LOGO_MAX:
        raise ValueError("image trop lourde (10 Mo au plus)")
    nom = hashlib.sha256(contenu).hexdigest()[:16] + ".png"
    dossier.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dossier) as temporaire:
        source, sortie = Path(temporaire, "source"), Path(temporaire, "image.png")
        source.write_bytes(contenu)
        commande = [find_ffmpeg_tools().ffmpeg, "-v", "error", "-nostdin", "-y"]
        commande += ["-f", lecteur, "-i", str(source), "-frames:v", "1", "-vf"]
        commande += [
            f"scale='min({LARGEUR},iw)':'min({LARGEUR},ih)'"
            ":force_original_aspect_ratio=decrease,format=rgba",
            str(sortie),
        ]
        resultat = subprocess.run(commande, capture_output=True, check=False)
        if resultat.returncode != 0 or not sortie.is_file():
            raise ValueError("image illisible")
        os.replace(sortie, dossier / nom)
    return nom


def fichiers_absents(ecran: dict[str, Any], ressources: Ressources) -> str | None:
    """Ce qui manque pour créer l'écran, ou ``None``."""
    fond = ecran["fond"]
    if fond["type"] == "video" and not Path(fond["chemin"]).is_file():
        return "la vidéo de fond n'est plus à sa place"
    images = [e["image"] for e in ecran["elements"] if e["type"] == "image"]
    if fond["type"] == "image":
        images.append(fond["image"])
    if any(not (ressources.images / image).is_file() for image in images):
        return "une image a disparu, ajoute-la de nouveau"
    if ecran["musique"] and not (ressources.musiques / ecran["musique"]).is_file():
        return f"la musique « {ecran['musique']} » a disparu"
    return None


# Rendu


def image_vod(source: Path, instant: float, tools: FFmpegTools, sortie: Path, filtre: str) -> None:
    commande = [
        tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{instant:.3f}",
        "-i", str(source.resolve()), "-map", "0:v:0", "-frames:v", "1",
        "-vf", filtre, "-q:v", "3", str(sortie),
    ]  # fmt: skip
    resultat = subprocess.run(commande, capture_output=True, check=False)
    if resultat.returncode != 0 or not sortie.is_file():
        raise MediaError("image de fond illisible")


def _effets(fond: dict[str, Any]) -> str:
    """Flou et assombrissement, identiques à ceux de la page."""
    effets = ""
    if fond["flou"]:
        effets += (
            f",scale=480:270,gblur=sigma={FLOU / 4:g},"
            f"scale={LARGEUR}:{HAUTEUR}:flags=bicubic"
        )
    if fond["sombre"]:
        part = 1 - fond["sombre"]
        effets += (
            f",format=yuv420p,lutyuv=y=(val-16)*{part:.3f}+16"
            f":u=(val-128)*{part:.3f}+128:v=(val-128)*{part:.3f}+128"
        )
    return effets


def _temps_animation(element: dict[str, Any]) -> tuple[float, float]:
    moitie = (element["fin"] - element["debut"]) / 2
    return min(ARRIVEE, moitie), min(DEPART, moitie)


def _couleur_ass(couleur: str) -> str:
    return f"&H00{couleur[5:7]}{couleur[3:5]}{couleur[1:3]}".upper()


def construire_ass(element: dict[str, Any]) -> str:
    """Un seul texte, avec son style et son animation."""
    taille, style = element["taille"], element["style"]
    bord = {"contour": taille * 0.07, "bande": taille * 0.2, "simple": 0}[style]
    x, y = round(element["x"] * LARGEUR), round(element["y"] * HAUTEUR)
    arrivee, depart = (round(1000 * part) for part in _temps_animation(element))
    animation = element["animation"]
    commandes = rf"\an5\pos({x},{y})"
    if animation == "monte":
        commandes = rf"\an5\move({x},{y + DISTANCE},{x},{y},0,{arrivee})"
    elif animation == "glisse":
        commandes = rf"\an5\move({x - DISTANCE},{y},{x},{y},0,{arrivee})"
    elif animation == "zoom":
        petit = round(ZOOM * 100)
        commandes += rf"\fscx{petit}\fscy{petit}\t(0,{arrivee},\fscx100\fscy100)"
    if animation != "aucune":
        commandes += rf"\fad({arrivee},{depart})"
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LARGEUR}
PlayResY: {HAUTEUR}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, \
Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Texte,{POLICES[element["police"]].nom_ass},{taille},{_couleur_ass(element["couleur"])},\
{_couleur_ass(element["couleur2"])},{_couleur_ass(element["couleur2"])},\
0,0,{3 if style == "bande" else 1},{bord:.1f},0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,{_temps_ass(element["debut"])},{_temps_ass(element["fin"])},Texte,\
{{{commandes}}}{_texte_ass(element["texte"].strip())}
"""


def _poser_image(entree: int, rang: int, element: dict[str, Any]) -> tuple[str, str]:
    """Filtre de l'image, et options de ``overlay`` pour la placer."""
    debut, fin, animation = element["debut"], element["fin"], element["animation"]
    arrivee, depart = _temps_animation(element)
    taille = element["taille"]
    x, y = f"{element['x'] * LARGEUR:.1f}-w/2", f"{element['y'] * HAUTEUR:.1f}-h/2"
    filtre = f"[{entree}:v]format=rgba,scale={round(taille * LOGO_FORME)}:{taille}"
    filtre += ":force_original_aspect_ratio=decrease:flags=lanczos"
    # Avant le zoom : le fondu refuse une image qui change de taille.
    if animation != "aucune":
        filtre += (
            f",fade=t=in:st={debut:.3f}:d={arrivee:.3f}:alpha=1"
            f",fade=t=out:st={fin - depart:.3f}:d={depart:.3f}:alpha=1"
        )
    # Va de 0 à 1 pendant l'arrivée.
    part = f"min(max((t-{debut:.3f})/{arrivee:.3f},0),1)"
    if animation == "monte":
        y += f"+{DISTANCE}*(1-{part})"
    elif animation == "glisse":
        x += f"-{DISTANCE}*(1-{part})"
    elif animation == "zoom":
        facteur = f"({ZOOM}+{1 - ZOOM:g}*{part})"
        filtre += f",scale=w='max(2,iw*{facteur})':h='max(2,ih*{facteur})':eval=frame"
    return (
        f"{filtre}[i{rang}]",
        f"overlay=x='{x}':y='{y}':enable='between(t,{debut:.3f},{fin:.3f})'",
    )


def preparer(
    ecran: dict[str, Any],
    nom: str,
    vod: Path,
    instant: float,
    ips: Fraction,
    ressources: Ressources,
    dossier: Path,
    tools: FFmpegTools,
) -> tuple[list[str], str, str, str]:
    """Entrées, filtres préparatoires, puis fin des filtres d'image et de son.

    Les fichiers utiles sont écrits dans ``dossier``, où FFmpeg est lancé : aucun
    chemin Windows n'est à échapper dans les filtres.
    """
    absent = fichiers_absents(ecran, ressources)
    if absent:
        raise MediaError(f"{nom} : {absent}")
    duree, fond = ecran["duree"], ecran["fond"]
    boucle = ["-loop", "1", "-framerate", str(ips), "-t", f"{duree + 1:.3f}"]
    entrees: list[str] = []
    nombre = 0

    def entree(*options: str) -> int:
        nonlocal nombre
        entrees.extend(options)
        nombre += 1
        return nombre - 1

    son = None
    if fond["type"] == "couleur":
        entree(
            "-f", "lavfi", "-i",
            f"color=c=0x{fond['couleur'][1:]}:s={LARGEUR}x{HAUTEUR}:r={ips}:d={duree + 1:.3f}",
        )  # fmt: skip
        image = "[0:v]setsar=1"
    elif fond["type"] == "video":
        chemin = Path(fond["chemin"])
        entree("-t", f"{duree + 1:.3f}", "-i", str(chemin.resolve()))
        image = (
            f"[0:v:0]{CADRE}{_effets(fond)},fps={ips}:start_time=0,"
            "tpad=stop_mode=clone:stop_duration=3"
        )
        if probe_media(chemin, tools).audio_streams:
            son = f"[0:a:0]aresample=48000:async=1:first_pts=0,volume={fond['volume']:.3f}"
    else:
        # Une image fixe : le flou n'est calculé qu'une fois.
        if fond["type"] == "vod":
            image_vod(vod, instant, tools, dossier / "fond.png", CADRE + _effets(fond))
        else:
            source = ressources.images / fond["image"]
            image_vod(source, 0, tools, dossier / "fond.png", _REMPLIR + _effets(fond))
        entree(*boucle, "-i", "fond.png")
        image = "[0:v]setsar=1"
    if son is None:
        son = f"[{entree('-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo')}:a]anull"

    prealables: list[str] = []
    for rang, element in enumerate(ecran["elements"]):
        if element["type"] == "texte":
            if not element["texte"].strip():
                continue
            polices.copier([element["police"]], dossier)
            (dossier / f"texte_{rang}.ass").write_text(
                construire_ass(element), encoding="utf-8"
            )
            image += f",ass=texte_{rang}.ass:fontsdir=."
            continue
        logo = element["type"] == "logo"
        source = ressources.logo if logo else ressources.images / element["image"]
        if not source.is_file():
            continue  # Pas de logo choisi dans Paramètres.
        filtre, pose = _poser_image(entree(*boucle, "-i", str(source.resolve())), rang, element)
        prealables += [filtre, f"{image}[f{rang}]"]
        image = f"[f{rang}][i{rang}]{pose}"
    if ecran["fondu_noir"]:
        image += f",fade=t=in:st=0:d={FONDU_NOIR}" if nom == "intro" else (
            f",fade=t=out:st={duree - FONDU_NOIR:.3f}:d={FONDU_NOIR}"
        )
    if ecran["musique"]:
        rang = entree(
            "-stream_loop", "-1", "-i", str((ressources.musiques / ecran["musique"]).resolve())
        )
        fondu = min(0.6, duree / 2)
        stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
        prealables += [
            f"{son},{stereo},apad[base]",
            f"[{rang}:a:0]{stereo},volume={ecran['volume']:.3f},atrim=end={duree:.3f},"
            f"afade=t=out:st={duree - fondu:.3f}:d={fondu:.3f},apad[musique]",
        ]
        son = (
            "[base][musique]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.97:level=0"
        )
    return entrees, "".join(f"{filtre};" for filtre in prealables), image, son
