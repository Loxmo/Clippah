"""Vidéos verticales 1080 × 1920 avec sous-titres incrustés.

Part d'un clip horizontal et de son SRT. Cinq cadrages sont possibles, et le
cadrage peut changer pendant le clip :

- ``camera-jeu`` : la caméra en haut, le jeu en dessous ;
- ``jeu-large`` : une grande partie du jeu, sur un fond flou ;
- ``jeu-plein`` : le jeu recadré sur toute la hauteur ;
- ``camera-seule`` : la grande caméra en carré, sur un fond flou ;
- ``camera-pleine`` : pareil, quand la caméra remplit tout l'écran.

Un sixième, ``plein-centre``, montre le milieu de l'image : il sert aux vidéos ajoutées
à un montage qui sont déjà verticales.

Un écran de fin (logo et texte sur la dernière image floutée) peut être ajouté, et une
intro peut précéder le clip : une image, et le texte lu par la voix écrit en grand.

Le clip d'origine et la VOD ne sont jamais modifiés.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap

from media import (
    FFmpegTools,
    MediaError,
    encodeur_verifie,
    find_ffmpeg_tools,
    oublier_encodeur,
    probe_media,
)
import effets
from effets import Effet
import ordre
import polices
from polices import POLICE_DEFAUT, POLICES
from sous_titres import Caption
import voix as synthese
from voix import Voix

LARGEUR, HAUTEUR = 1080, 1920
SOURCE_LARGEUR, SOURCE_HAUTEUR = 1920, 1080
# Les zones sont écrites pour cette taille : toute autre image y est ramenée,
# entière, avec des bords noirs si sa forme est différente.
CADRE_SOURCE = (
    f"scale={SOURCE_LARGEUR}:{SOURCE_HAUTEUR}"
    ":force_original_aspect_ratio=decrease:flags=lanczos,"
    f"pad={SOURCE_LARGEUR}:{SOURCE_HAUTEUR}:-1:-1,setsar=1"
)
CADRAGES = (
    "camera-jeu",
    "jeu-large",
    "jeu-plein",
    "camera-seule",
    "camera-pleine",
)
# Le milieu de l'image : pour une vidéo ajoutée qui est déjà verticale.
CADRAGE_VERTICAL = "plein-centre"

TAILLE_TEXTE = 84
CARACTERES_PAR_LIGNE = 18

HAUTEUR_CAMERA = 608  # partie haute du cadrage « caméra + jeu »
HAUT_JEU_LARGE, HAUT_CAMERA_SEULE = 470, 300
# Écran de fin : taille maximale du logo, bas du logo et haut du texte.
OUTRO_LOGO_COTE = 640
OUTRO_LOGO_BAS = 1060
OUTRO_TEXTE_HAUT = 1130

# Titre sur fond blanc : milieu du texte, hors du visage et des boutons.
TAILLE_TITRE = 68
HAUTEUR_TITRE = {
    "camera-jeu": 730,
    "jeu-large": 330,
    "jeu-plein": 330,
    "camera-seule": 190,
    "camera-pleine": 190,
    "plein-centre": 330,
}

# Volume du clip et de la musique pendant que la voix de synthèse parle.
VOLUME_SOUS_VOIX = 0.25

# Intro : pause après la voix, fondu vers le clip, place de l'image et du texte.
INTRO_PAUSE, INTRO_FONDU = 0.1, 0.15
# Avant la voix, l'image arrive seule ; un peu plus longtemps si l'intro est longue.
INTRO_AVANCE, INTRO_AVANCE_MAX, INTRO_AVANCE_PART = 0.4, 0.9, 0.2
# Après la voix, la phrase entière est montrée si elle reste lisible.
INTRO_RELECTURE, INTRO_LIGNES, INTRO_HAUTEUR, TAILLE_RELECTURE_MIN = 0.5, 4, 400, 80
INTRO_IMAGE = (880, 740)
INTRO_IMAGE_Y, INTRO_TEXTE_Y = 1060, 470
INTRO_BORD = 12
TAILLE_INTRO = 150
INTRO_CARACTERES, INTRO_MOTS = 12, 3
INTRO_CADENCE = 60
# Petit « boing » calculé par FFmpeg, joué quand l'image arrive.
SON_INTRO = (
    "aevalsrc='0.28*sin(2*PI*(260*t+1100*t*t)+4*sin(2*PI*19*t))*exp(-9*t)"
    "*min(1,t*200)':d=0.5:s=48000,aformat=sample_rates=48000:channel_layouts=stereo"
)

MUSIQUE_MIN = 0.3  # plus courte, la musique n'a plus sa place

DUREE_MIN = 0.05  # plus court, un passage ou un texte est ignoré

# Milieu du texte, au-dessus des boutons et de la légende des applications.
HAUTEUR_TEXTE = {
    "camera-jeu": 1376,
    "jeu-large": 1430,
    "jeu-plein": 1376,
    "camera-seule": 1490,
    "camera-pleine": 1490,
    "plein-centre": 1376,
}


@dataclass(frozen=True)
class Zone:
    """Rectangle de l'image source, en pixels."""

    x: int
    y: int
    largeur: int
    hauteur: int

    def __post_init__(self) -> None:
        if min(self.x, self.y) < 0 or min(self.largeur, self.hauteur) < 16:
            raise ValueError(f"zone invalide : {self}")
        if (
            self.x + self.largeur > SOURCE_LARGEUR
            or self.y + self.hauteur > SOURCE_HAUTEUR
        ):
            raise ValueError(f"zone hors de l'image : {self}")


@dataclass(frozen=True)
class Plan:
    """Cadrage utilisé à partir de ``debut`` secondes."""

    debut: float
    cadrage: str


@dataclass(frozen=True)
class Reglages:
    """Positions propres à une VOD ; ``centre_jeu`` va de 0 à 1."""

    camera: Zone | None = None
    grande_camera: Zone | None = None
    centre_jeu: float = 0.5
    centre_camera: float = 0.5
    taille_texte: int = TAILLE_TEXTE
    police: str = POLICE_DEFAUT
    police_titre: str = POLICE_DEFAUT


@dataclass(frozen=True)
class Montage:
    """Suite de cadrages d'une vidéo verticale, et ajouts du montage.

    Tous les temps sont ceux du clip d'origine, même après une coupe.
    """

    plans: tuple[Plan, ...]
    reglages: Reglages = field(default_factory=Reglages)
    decalage_texte: int = 0  # en pixels, vers le bas si positif
    coupes: tuple[tuple[float, float], ...] = ()  # passages retirés
    titres: tuple[Caption, ...] = ()
    musique: Path | None = None
    volume_musique: float = 0.07
    # Polices choisies pour ce clip ; ``None`` : celles des réglages.
    police: str | None = None
    police_titre: str | None = None
    voix: Voix = field(default_factory=Voix)
    zooms: tuple[Effet, ...] = ()
    sons: tuple[Effet, ...] = ()
    # Morceaux joués, dans l'ordre ; ``None`` : tout sauf les coupes. Voir ``ordre.py``.
    passages: tuple[tuple[float, float], ...] | None = None
    # Place de la musique, comptée depuis le premier clip monté ; négative pendant l'intro.
    # ``None`` : du début, ou jusqu'à la fin. ``musique_depart`` : début du morceau retiré.
    musique_debut: float | None = None
    musique_fin: float | None = None
    musique_depart: float = 0.0

    def __post_init__(self) -> None:
        if not self.plans or self.plans[0].debut != 0:
            raise ValueError("le premier cadrage doit commencer à 0")
        for precedent, suivant in zip(self.plans, self.plans[1:]):
            if suivant.debut <= precedent.debut:
                raise ValueError("les changements de cadrage doivent se suivre")
        if any(fin <= debut or debut < 0 for debut, fin in self.coupes):
            raise ValueError("un passage retiré doit finir après son début")
        for plan in self.plans:
            if plan.cadrage not in (*CADRAGES, CADRAGE_VERTICAL):
                raise ValueError(f"cadrage inconnu : {plan.cadrage}")
            if plan.cadrage == "camera-jeu" and self.reglages.camera is None:
                raise ValueError("position de la caméra manquante")
            if plan.cadrage == "camera-seule" and self.reglages.grande_camera is None:
                raise ValueError("position de la grande caméra manquante")


@dataclass(frozen=True)
class Outro:
    """Écran de fin ajouté après le clip : un logo, un texte ou les deux."""

    logo: Path | None = None
    texte: str = ""
    duree: float = 2.0
    police: str = POLICE_DEFAUT

    def __post_init__(self) -> None:
        if self.logo is None and not self.texte.strip():
            raise ValueError("écran de fin sans logo ni texte")
        if self.duree <= 0:
            raise ValueError("durée de l'écran de fin invalide")


def passages_gardes(
    coupes: Sequence[tuple[float, float]], duree: float
) -> list[tuple[float, float]]:
    """Ce qui reste du clip, dans l'ordre, une fois les passages retirés."""
    gardes: list[tuple[float, float]] = []
    debut = 0.0
    for coupe_debut, coupe_fin in sorted(coupes):
        if coupe_debut - debut >= DUREE_MIN:
            gardes.append((debut, min(coupe_debut, duree)))
        debut = max(debut, coupe_fin)
        if debut >= duree:
            break
    if duree - debut >= DUREE_MIN:
        gardes.append((debut, duree))
    return gardes


def temps_monte(instant: float, coupes: Sequence[tuple[float, float]]) -> float:
    """Instant de la vidéo montée qui correspond à un instant du clip."""
    retire, vu = 0.0, 0.0
    for debut, fin in sorted(coupes):
        debut, fin = max(debut, vu), min(fin, instant)
        if fin > debut:
            retire += fin - debut
            vu = fin
    return instant - retire


def _pair(valeur: float) -> int:
    return int(valeur) // 2 * 2


def _decouper(zone: Zone, ratio: float, centre: float) -> str:
    """Filtre ``crop`` au format ``ratio`` (largeur / hauteur) dans une zone."""
    largeur = min(zone.largeur, zone.hauteur * ratio)
    hauteur = min(zone.hauteur, largeur / ratio)
    x = zone.x + (zone.largeur - largeur) * min(1.0, max(0.0, centre))
    y = zone.y + (zone.hauteur - hauteur) / 2
    return f"crop={_pair(largeur)}:{_pair(hauteur)}:{_pair(x)}:{_pair(y)}"


def _sur_fond_flou(
    nom: str, zone: Zone, centre: float, ratio: float, haut: int
) -> list[str]:
    fond = _decouper(zone, LARGEUR / HAUTEUR, centre)
    image = _decouper(zone, ratio, centre)
    hauteur = _pair(LARGEUR / ratio)
    return [
        f"[{nom}]split[{nom}f][{nom}i]",
        f"[{nom}f]{fond},scale=270:480,gblur=sigma=14,"
        f"scale={LARGEUR}:{HAUTEUR},lutyuv=y=val*0.55[{nom}g]",
        f"[{nom}i]{image},scale={LARGEUR}:{hauteur}:flags=lanczos[{nom}j]",
        f"[{nom}g][{nom}j]overlay=0:{haut}[{nom}s]",
    ]


def _filtre_plan(nom: str, cadrage: str, reglages: Reglages) -> list[str]:
    """Filtres qui transforment ``[nom]`` en ``[noms]`` au format vertical."""
    ecran = Zone(0, 0, SOURCE_LARGEUR, SOURCE_HAUTEUR)
    if cadrage == "jeu-large":
        return _sur_fond_flou(nom, ecran, reglages.centre_jeu, 4 / 3, HAUT_JEU_LARGE)
    if cadrage == "camera-seule":
        assert reglages.grande_camera is not None
        return _sur_fond_flou(
            nom, reglages.grande_camera, reglages.centre_camera, 1.0, HAUT_CAMERA_SEULE
        )
    if cadrage == "camera-pleine":
        return _sur_fond_flou(
            nom, ecran, reglages.centre_camera, 1.0, HAUT_CAMERA_SEULE
        )
    if cadrage in ("jeu-plein", CADRAGE_VERTICAL):
        centre = reglages.centre_jeu if cadrage == "jeu-plein" else 0.5
        image = _decouper(ecran, LARGEUR / HAUTEUR, centre)
        return [f"[{nom}]{image},scale={LARGEUR}:{HAUTEUR}:flags=lanczos[{nom}s]"]
    assert reglages.camera is not None
    haut = HAUTEUR_CAMERA
    camera = _decouper(reglages.camera, LARGEUR / haut, 0.5)
    jeu = _decouper(ecran, LARGEUR / (HAUTEUR - haut), reglages.centre_jeu)
    return [
        f"[{nom}]split[{nom}c][{nom}i]",
        f"[{nom}c]{camera},scale={LARGEUR}:{haut}:flags=lanczos[{nom}d]",
        f"[{nom}i]{jeu},scale={LARGEUR}:{HAUTEUR - haut}:flags=lanczos[{nom}j]",
        f"[{nom}d][{nom}j]vstack[{nom}s]",
    ]


def chemin_image(clip: Path) -> Path:
    """Image choisie pour l'intro d'un clip."""
    return clip.with_suffix(".intro.png")


def _avance_voix(montage: Montage, duree_voix: float) -> float:
    """Temps laissé à l'image de l'intro avant le premier mot."""
    if montage.voix.mode != synthese.INTRO:
        return 0.0
    reste = montage.voix.duree_intro - duree_voix - INTRO_PAUSE
    return min(INTRO_AVANCE_MAX, max(INTRO_AVANCE, INTRO_AVANCE_PART * reste))


def _duree_figee(montage: Montage, duree_voix: float | None) -> float:
    """Durée ajoutée avant le clip, quand la voix est lue avant lui."""
    if not duree_voix or montage.voix.mode == synthese.DESSUS:
        return 0.0
    if montage.voix.mode == synthese.AVANT:
        return duree_voix
    lecture = _avance_voix(montage, duree_voix) + duree_voix + INTRO_PAUSE
    return max(montage.voix.duree_intro, lecture)


def _entree_voix(montage: Montage, outro: Outro | None) -> int:
    """Rang de la voix dans les entrées ; les deux images de l'intro la suivent."""
    return 1 + bool(outro and outro.logo) + bool(montage.musique)


def _filtre_intro(montage: Montage, outro: Outro | None, figee: float) -> list[str]:
    """Pose l'intro sur ``[monte]``, dont le début est figé ; finit sans étiquette."""
    fond = _entree_voix(montage, outro) + 1
    images = math.ceil(figee * INTRO_CADENCE)
    video = "scale=out_color_matrix=bt709:out_range=tv,format="
    carte, x, y = "", "(W-w)/2", f"{INTRO_IMAGE_Y}-h/2"
    if montage.voix.ambiance == synthese.DROLE:
        # L'image monte, dépasse un peu sa place, puis tremble et se balance doucement.
        carte = "rotate=a='0.07*sin(17*t)*exp(-2.2*t)+0.012*sin(1.8*t)':c=black@0:ow='hypot(iw,ih)':oh=ow,"
        x += "+14*sin(41*t)*exp(-3.5*t)"
        y += "+1300*exp(-11*t)*cos(13*t)"
    return [
        f"[{fond}:v]{video}yuv444p,zoompan=z='1+0.1*on/{images}'"
        f":x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={images}"
        f":s={LARGEUR}x{HAUTEUR}:fps={INTRO_CADENCE},setsar=1[introfond]",
        f"[{fond + 1}:v]format=rgba,{carte}{video}yuva444p[introcarte]",
        f"[introfond][introcarte]overlay=x='{x}':y='{y}':eval=frame:format=yuv444,"
        f"format=yuva420p,fade=t=out:st={figee - INTRO_FONDU:.3f}:d={INTRO_FONDU}"
        ":alpha=1[intro]",
        "[monte][intro]overlay=eof_action=pass,setsar=1",
    ]


def _preparer_intro(
    clip: Path,
    montage: Montage,
    premiere: float,
    image: Path,
    dossier: Path,
    tools: FFmpegTools,
) -> None:
    """Écrit le fond flou et l'image nette de l'intro dans ``dossier``.

    Sans ``image`` choisie, l'intro montre celle de l'instant ``premiere`` du clip.
    """
    if montage.voix.image:
        if not image.is_file():
            raise MediaError("Image de l'intro introuvable : choisis-la à nouveau.")
        source = ["-i", str(image)]
    else:
        # La première image gardée, comme celle qui reste figée.
        source = ["-ss", f"{premiere:.3f}", "-i", str(clip)]
    largeur, hauteur = INTRO_IMAGE
    graphe = (
        "[0:v]scale=iw*sar:ih,setsar=1,format=rgba,split[a][b];"
        f"[a]scale={LARGEUR}:{HAUTEUR}:force_original_aspect_ratio=increase,"
        f"crop={LARGEUR}:{HAUTEUR},scale=270:480,gblur=sigma=7,"
        f"scale={LARGEUR}:{HAUTEUR}:flags=bicubic,lutrgb=r=val*0.7:g=val*0.7:b=val*0.7,"
        "format=rgb24[fond];"
        f"[b]scale={largeur}:{hauteur}:force_original_aspect_ratio=decrease"
        f":flags=lanczos,pad=iw+{2 * INTRO_BORD}:ih+{2 * INTRO_BORD}"
        f":{INTRO_BORD}:{INTRO_BORD}:white[carte]"
    )
    commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-y", *source]
    commande += ["-filter_complex", graphe]
    commande += ["-map", "[fond]", "-frames:v", "1", "fond.png"]
    commande += ["-map", "[carte]", "-frames:v", "1", "carte.png"]
    try:
        resultat = subprocess.run(
            commande, cwd=dossier, capture_output=True, check=False
        )
    except OSError as exc:
        raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
    if resultat.returncode != 0 or not Path(dossier, "carte.png").is_file():
        raise MediaError("L'image de l'intro est illisible.")


def _groupes_intro(texte: str) -> list[list[str]]:
    """Découpe un texte en groupes de quelques mots, sur deux lignes au plus."""
    mots: list[str] = []
    for mot in texte.split():
        # « ? » ou un emoji seul restent avec le mot d'avant.
        if mots and not any(c.isalnum() for c in mot):
            mots[-1] += f"\u00a0{mot}"
        else:
            mots.append(mot)
    groupes: list[list[str]] = []
    for mot in mots:
        precedent = groupes[-1] if groupes else []
        pause = bool(precedent) and precedent[-1].endswith((".", ",", "!", "?", ":", ";", "…"))
        if (
            precedent
            and not pause
            and len(precedent) < INTRO_MOTS
            and max(map(len, _deux_lignes([*precedent, mot]))) <= INTRO_CARACTERES
        ):
            precedent.append(mot)
        else:
            groupes.append([mot])
    return groupes


def _deux_lignes(mots: list[str]) -> list[str]:
    """Une ligne si elle est courte, sinon les deux lignes les plus égales."""
    entiere = " ".join(mots)
    if len(mots) == 1 or len(entiere) <= INTRO_CARACTERES:
        return [entiere]
    return min(
        ([" ".join(mots[:n]), " ".join(mots[n:])] for n in range(1, len(mots))),
        key=lambda lignes: max(map(len, lignes)),
    )


def _phrase_entiere(mots: list[str]) -> tuple[list[str], int] | None:
    """Lignes et taille de toute la phrase ; ``None`` si elle serait trop petite."""
    meilleure: tuple[list[str], int] = ([], 0)
    for nombre in range(1, min(INTRO_LIGNES, len(mots)) + 1):
        # La plus petite largeur qui fait tenir les mots sur ce nombre de lignes.
        for largeur in range(max(map(len, mots)), len(" ".join(mots)) + 1):
            lignes = textwrap.wrap(
                " ".join(mots), largeur, break_long_words=False, break_on_hyphens=False
            )
            if len(lignes) <= nombre:
                break
        taille = min(
            TAILLE_INTRO,
            TAILLE_INTRO * INTRO_CARACTERES // max(map(len, lignes)),
            int(INTRO_HAUTEUR / (1.2 * len(lignes))),
        )
        if taille > meilleure[1]:
            meilleure = lignes, taille
    return meilleure if meilleure[1] >= TAILLE_RELECTURE_MIN else None


@dataclass(frozen=True)
class PhrasesIntro:
    """Texte de l'intro mis en lignes ; les moments dépendent ensuite de la voix.

    Chaque groupe a ses lignes, sa taille et son poids dans la lecture.
    """

    groupes: list[tuple[list[str], int, int]]
    entiere: tuple[list[str], int] | None


def phrases_intro(texte: str) -> PhrasesIntro:
    """Groupes de mots montrés pendant la lecture, puis phrase entière si elle est lisible."""
    mots = _groupes_intro(texte)
    groupes = []
    for groupe in mots:
        lignes = _deux_lignes(groupe)
        longueur = max(INTRO_CARACTERES, *map(len, lignes))
        # Une ponctuation compte comme une petite pause.
        poids = sum(
            3 if c in ".,!?:;…" else c.isalnum() for c in "".join(groupe)
        ) + len(groupe)
        groupes.append((lignes, TAILLE_INTRO * INTRO_CARACTERES // longueur, poids))
    seul = len(groupes) < 2
    return PhrasesIntro(
        groupes, None if seul else _phrase_entiere([mot for g in mots for mot in g])
    )


def _evenements_intro(montage: Montage, duree_voix: float, figee: float) -> list[str]:
    """Texte lu, écrit en grand et réparti sur la voix selon sa longueur."""
    phrases = phrases_intro(montage.voix.texte)
    total = sum(poids for _, _, poids in phrases.groupes)
    debut = _avance_voix(montage, duree_voix)
    debut_voix = debut + synthese.BLANC_DEBUT
    parole = max(DUREE_MIN, duree_voix - synthese.BLANC_DEBUT - synthese.BLANC_FIN)
    textes: list[tuple[float, float, list[str], int]] = []
    lus = 0
    for lignes, taille, poids in phrases.groupes:
        lus += poids
        fin = debut_voix + parole * lus / total
        textes.append((debut, fin, lignes, taille))
        debut = fin
    if phrases.entiere and figee - debut >= INTRO_RELECTURE:
        textes.append((debut, figee, *phrases.entiere))
    elif textes:
        textes[-1] = (textes[-1][0], figee, *textes[-1][2:])
    evenements: list[str] = []
    for rang, (debut, fin, lignes, taille) in enumerate(textes):
        effets = ""
        if rang == len(textes) - 1:
            effets = rf"\fad(0,{round(INTRO_FONDU * 1000)})"
        if montage.voix.ambiance == synthese.DROLE:
            effets += r"\fscx70\fscy70\t(0,70,\fscx108\fscy108)\t(70,130,\fscx100\fscy100)"
        evenements.append(
            f"Dialogue: 1,{_temps_ass(debut)},{_temps_ass(fin)},Texte,"
            rf"{{\pos({LARGEUR // 2},{INTRO_TEXTE_Y})\fs{taille}\bord10{effets}}}"
            + _texte_ass("\n".join(lignes))
        )
    return evenements


def _filtre_outro(outro: Outro, instant: float, texte: str) -> list[str]:
    """Ajoute l'écran de fin après ``[clip]``, à partir de ``instant``."""
    fin = instant + outro.duree
    fond = "[finf]" if outro.logo else "[fins]"
    filtres = [
        # La dernière image est prolongée, puis floutée et assombrie.
        f"[clip]tpad=stop_mode=clone:stop_duration={outro.duree + 1:.3f},"
        "split[debute][fine]",
        f"[debute]trim=end={instant:.3f},setpts=PTS-STARTPTS[debut]",
        f"[fine]trim=start={instant:.3f}:end={fin:.3f},setpts=PTS-STARTPTS,"
        f"scale=270:480,gblur=sigma=14,scale={LARGEUR}:{HAUTEUR},"
        f"lutyuv=y=val*0.6,setsar=1{fond}",
    ]
    if outro.logo:
        cote = OUTRO_LOGO_COTE
        # Avec un texte, le bas du logo reste juste au-dessus de lui.
        y = f"{OUTRO_LOGO_BAS}-h" if outro.texte else "(H-h)/2"
        filtres += [
            f"[1:v]format=rgba,scale={cote}:{cote}"
            ":force_original_aspect_ratio=decrease:flags=lanczos,"
            "fade=in:st=0:d=0.25:alpha=1[logo]",
            f"[finf][logo]overlay=(W-w)/2:{y},setsar=1[fins]",
        ]
    filtres.append(
        f"[debut][fins]concat=n=2:v=1:a=0,{texte},format=yuv420p[sortie]"
    )
    return filtres


def _plans_gardes(
    montage: Montage, duree: float
) -> list[tuple[float, float | None, str]]:
    """Morceaux (début, fin, cadrage) à garder ; fin ``None`` : jusqu'au bout."""
    plans = montage.plans
    fins = [plan.debut for plan in plans[1:]]
    if not montage.coupes:
        return [
            (plan.debut, fin, plan.cadrage) for plan, fin in zip(plans, [*fins, None])
        ]
    morceaux: list[tuple[float, float | None, str]] = []
    for plan, fin_plan in zip(plans, [*fins, duree]):
        for debut, fin in passages_gardes(montage.coupes, duree):
            debut, fin = max(debut, plan.debut), min(fin, fin_plan)
            if fin - debut >= DUREE_MIN:
                morceaux.append((debut, fin, plan.cadrage))
    if not morceaux:
        raise ValueError("tout le clip est retiré")
    return morceaux


def _plans_et_zooms(
    montage: Montage, duree: float
) -> list[tuple[float, float | None, str, str | None]]:
    """Morceaux à garder, recoupés aux bords des zooms, avec le filtre de chacun."""
    resultat: list[tuple[float, float | None, str, str | None]] = []
    for debut, fin, cadrage in _plans_gardes(montage, duree):
        limite = duree if fin is None else fin
        bornes = {debut, limite}
        for zoom in montage.zooms:
            bornes |= {
                borne
                for borne in (zoom.debut, zoom.debut + zoom.duree)
                if debut + DUREE_MIN <= borne <= limite - DUREE_MIN
            }
        suite = sorted(bornes)
        for a, b in zip(suite, suite[1:]):
            milieu = (a + b) / 2
            filtre = next(
                (
                    effets.filtre_zoom(z.sorte, max(0.0, a - z.debut), z.duree)
                    for z in montage.zooms
                    if z.debut <= milieu < z.debut + z.duree
                ),
                None,
            )
            resultat.append((a, fin if b == limite else b, cadrage, filtre))
    return resultat


def _ajouter_sons(
    montage: Montage, son: list[str], entree: int, figee: float, fin: float, source: str
) -> list[str]:
    """Pose les petits sons, à partir de l'entrée ``entree``, sur le son déjà prêt."""
    nombre = len(montage.sons)
    if son:
        filtres = [*son[:-1], son[-1].removesuffix("[son]") + "[sansbruit]"]
    elif source:
        filtres = [f"{source}aformat=sample_rates=48000:channel_layouts=stereo[sansbruit]"]
    else:
        filtres = [f"anullsrc=r=48000:cl=stereo,atrim=end={fin:.3f}[sansbruit]"]
    for index, effet in enumerate(montage.sons):
        instant = figee + temps_monte(effet.debut, montage.coupes)
        filtres.append(
            f"[{entree + index}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=start={effet.depart:.3f}:end={effet.depart + effet.duree:.3f},"
            f"asetpts=PTS-STARTPTS,{_retard(instant)}[bruit{index}]"
        )
    filtres.append(
        "[sansbruit]" + "".join(f"[bruit{index}]" for index in range(nombre))
        + f"amix=inputs={nombre + 1}:duration=first:normalize=0,"
        "alimiter=limit=0.97:level=0[son]"
    )
    return filtres


def _retard(instant: float) -> str:
    # Après un « atrim » qui retire le début, « adelay » seul décale les temps sans écrire
    # de silence : « aresample » le comble.
    return f"adelay={round(instant * 1000)}:all=1,aresample=async=1:first_pts=0"


def _enchainer(
    passages: Sequence[tuple[float, float]], entree: int, avec_son: bool
) -> list[str]:
    """Met bout à bout les morceaux : le premier est l'entrée 0, les autres suivent."""
    nombre = len(passages)
    entrees = [0, *range(entree, entree + nombre - 1)]
    filtres = [
        f"[{i}:v:0]{CADRE_SOURCE},setpts=PTS-STARTPTS[morceau{i}]" for i in entrees
    ]
    filtres.append(
        "".join(f"[morceau{i}]" for i in entrees) + f"concat=n={nombre}:v=1:a=0[bande]"
    )
    if avec_son:
        filtres += [
            f"[{i}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS,apad,atrim=end={fin - debut:.6f}[bruitage{i}]"
            for i, (debut, fin) in zip(entrees, passages)
        ]
        filtres.append(
            "".join(f"[bruitage{i}]" for i in entrees)
            + f"concat=n={nombre}:v=0:a=1[bandeson]"
        )
    return filtres


def construire_son(
    montage: Montage,
    outro: Outro | None,
    duree: float,
    *,
    avec_son: bool,
    duree_voix: float | None = None,
) -> list[str]:
    """Filtres du son jusqu'à ``[son]`` ; liste vide s'il ne change pas.

    La musique puis la voix de synthèse, si elles existent, sont les dernières
    entrées de la commande. ``duree_voix`` : durée de cette voix, ou ``None``.
    """
    if duree_voix is not None:
        return _ajouter_voix(montage, outro, duree, avec_son, duree_voix)
    if not (montage.musique or (avec_son and (montage.coupes or outro))):
        return []
    return _son_du_clip(montage, outro, duree, avec_son)


def _ajouter_voix(
    montage: Montage,
    outro: Outro | None,
    duree: float,
    avec_son: bool,
    duree_voix: float,
) -> list[str]:
    """Pose la voix de synthèse ; le reste du son baisse, ou attend qu'elle ait fini."""
    entree = _entree_voix(montage, outro)
    figee = _duree_figee(montage, duree_voix)
    fin = figee + temps_monte(duree, montage.coupes) + (outro.duree if outro else 0)
    if figee:
        debut = _avance_voix(montage, duree_voix)
    else:
        debut = temps_monte(montage.voix.debut, montage.coupes)
    parole = (
        f"[{entree}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"volume={montage.voix.volume:.3f},adelay={round(debut * 1000)}:all=1,"
        f"apad,atrim=end={fin:.3f}"
    )
    boing = ""
    if figee and (montage.voix.mode, montage.voix.ambiance) == (
        synthese.INTRO, synthese.DROLE,
    ):  # fmt: skip
        boing = f"{SON_INTRO}[boing]"
    if not (avec_son or montage.musique):
        if not boing:
            return [f"{parole}[son]"]
        return [
            f"{parole}[parole]",
            boing,
            "[parole][boing]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.97:level=0[son]",
        ]
    # Le volume remonte en 0,4 s après le dernier mot.
    remontee = f"{VOLUME_SOUS_VOIX}+{1 - VOLUME_SOUS_VOIX}*(t-{debut + duree_voix:.3f})/0.4"
    # Avant le clip, la musique est baissée dès le début.
    baisse = (
        f"volume='if(lt(t,{0.0 if figee else debut:.3f}),1,"
        f"clip({remontee},{VOLUME_SOUS_VOIX},1))':eval=frame"
    )
    if figee:
        # Le clip attend la fin de la voix : seule la musique est baissée.
        filtres = _son_du_clip(montage, outro, duree, avec_son, figee, baisse)
        filtres[-1] = filtres[-1].removesuffix("[son]") + "[sousvoix]"
    else:
        filtres = _son_du_clip(montage, outro, duree, avec_son)
        filtres[-1] = filtres[-1].removesuffix("[son]") + "[avantvoix]"
        filtres.append(f"[avantvoix]{baisse}[sousvoix]")
    return [
        *filtres,
        f"{parole}[parole]",
        *([boing] if boing else []),
        f"[sousvoix][parole]{'[boing]' if boing else ''}"
        f"amix=inputs={3 if boing else 2}:duration=first:normalize=0,"
        "alimiter=limit=0.97:level=0[son]",
    ]


def place_musique(
    montage: Montage, figee: float, total: float
) -> tuple[float, float | None, float]:
    """Début et fin de la musique dans la vidéo créée, et endroit du morceau où elle part.

    ``total`` : durée des clips montés. Sans fin, elle va jusqu'au bout de la vidéo. Une
    musique qui n'aurait plus de place reprend toute la vidéo. Même calcul dans export.js.
    """
    debut, depart = -figee, montage.musique_depart
    if montage.musique_debut is not None and montage.musique_debut > -figee:
        debut = montage.musique_debut
    elif montage.musique_debut is not None:
        depart += -figee - montage.musique_debut
    fin = montage.musique_fin
    if fin is not None and fin >= total - 0.05:
        fin = None
    if (total if fin is None else fin) - debut < MUSIQUE_MIN:
        return 0.0, None, 0.0
    return figee + debut, None if fin is None else figee + fin, depart


def _son_du_clip(
    montage: Montage,
    outro: Outro | None,
    duree: float,
    avec_son: bool,
    figee: float = 0.0,
    baisse: str = "",
) -> list[str]:
    """Son du clip coupé, avec sa musique et le silence de l'écran de fin.

    ``figee`` : silence avant le clip, pendant lequel la musique suit ``baisse``.
    """
    fin_clip = temps_monte(duree, montage.coupes)
    fin = figee + fin_clip + (outro.duree if outro else 0)
    format_son = "aformat=sample_rates=48000:channel_layouts=stereo"
    filtres: list[str] = []
    if avec_son:
        gardes = passages_gardes(montage.coupes, duree)
        nombre = len(gardes)
        filtres.append(
            f"[0:a:0]{format_son},asplit={nombre}"
            + "".join(f"[a{index}e]" for index in range(nombre))
        )
        filtres += [
            f"[a{index}e]atrim=start={debut:.3f}:end={fin_garde:.3f},"
            f"asetpts=PTS-STARTPTS[a{index}]"
            for index, (debut, fin_garde) in enumerate(gardes)
        ]
        voix = "".join(f"[a{index}]" for index in range(nombre))
        voix += f"concat=n={nombre}:v=0:a=1"
        if outro:
            # Le son s'éteint à la fin du clip, puis l'écran de fin est muet.
            fondu = min(0.3, fin_clip)
            voix += f",afade=t=out:st={fin_clip - fondu:.3f}:d={fondu:.3f}"
        if figee:
            voix += f",adelay={round(figee * 1000)}:all=1"
        voix += f",apad,atrim=end={fin:.3f}"
        filtres.append(f"{voix}[{'voix' if montage.musique else 'son'}]")
    if montage.musique:
        entree = 2 if outro and outro.logo else 1
        depuis, jusqua, depart = place_musique(montage, figee, fin_clip)
        duree_musique = (fin if jusqua is None else jusqua) - depuis
        fondu = min(0.8, duree_musique)
        filtres.append(
            f"[{entree}:a:0]{format_son},"
            f"atrim=start={depart:.3f}:end={depart + duree_musique:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=out:st={duree_musique - fondu:.3f}:d={fondu:.3f},"
            f"{_retard(depuis)},apad,atrim=end={fin:.3f},"
            f"volume={montage.volume_musique:.3f}" + (f",{baisse}" if baisse else "")
            + f"[{'fondsonore' if avec_son else 'son'}]"
        )
        if avec_son:
            filtres.append(
                "[voix][fondsonore]amix=inputs=2:duration=first:normalize=0,"
                "alimiter=limit=0.97:level=0[son]"
            )
    return filtres


def construire_filtre(
    montage: Montage,
    sous_titres: str | None = None,
    outro: Outro | None = None,
    duree: float = 0.0,
    figee: float = 0.0,
) -> str:
    """Graphe FFmpeg des images, de ``[0:v]`` à ``[sortie]``.

    ``duree`` est celle du clip ; elle sert aux coupes et à l'écran de fin.
    ``figee`` : durée ajoutée au début, sur la première image gardée ou pour l'intro.
    """
    plans = _plans_et_zooms(montage, duree)
    noms = [f"p{index}" for index in range(len(plans))]
    filtres = [
        f"[0:v]{CADRE_SOURCE},split={len(plans)}" + "".join(f"[{nom}e]" for nom in noms)
    ]
    for nom, (debut, fin, cadrage, zoom) in zip(noms, plans):
        bornes = f"start={debut:.3f}"
        if fin is not None:
            bornes += f":end={fin:.3f}"
        filtres.append(f"[{nom}e]trim={bornes},setpts=PTS-STARTPTS[{nom}]")
        filtres.extend(_filtre_plan(nom, cadrage, montage.reglages))
        # Les recadrages arrondis changent la forme des pixels ; concat la veut égale.
        filtres.append(f"[{nom}s]{f'{zoom},' if zoom else ''}setsar=1[{nom}v]")
    entrees = "".join(f"[{nom}v]" for nom in noms)
    texte = f"ass={sous_titres}:fontsdir=." if sous_titres else "null"
    assemblage = f"{entrees}concat=n={len(plans)}:v=1:a=0"
    if figee:
        assemblage += f",tpad=start_mode=clone:start_duration={figee:.3f}"
        if montage.voix.mode == synthese.INTRO:
            filtres.append(f"{assemblage}[monte]")
            *intro, assemblage = _filtre_intro(montage, outro, figee)
            filtres += intro
    if outro:
        filtres.append(f"{assemblage}[clip]")
        filtres.extend(
            _filtre_outro(outro, figee + temps_monte(duree, montage.coupes), texte)
        )
    else:
        filtres.append(f"{assemblage},{texte},format=yuv420p[sortie]")
    return ";".join(filtres)


def caracteres_par_ligne(taille: int) -> int:
    """Longueur de ligne qui garde la même largeur à l'écran."""
    return CARACTERES_PAR_LIGNE * TAILLE_TEXTE // taille


def _lignes(texte: str, maximum: int = CARACTERES_PAR_LIGNE) -> list[str]:
    lignes: list[str] = []
    for mot in texte.split():
        if lignes and len(lignes[-1]) + 1 + len(mot) <= maximum:
            lignes[-1] += f" {mot}"
        else:
            lignes.append(mot)
    return lignes


def lignes_courtes(
    texte: str, maximum: int = CARACTERES_PAR_LIGNE
) -> list[list[str]]:
    """Découpe un texte en écrans de deux lignes courtes au plus."""
    lignes = _lignes(texte, maximum)
    return [lignes[index : index + 2] for index in range(0, len(lignes), 2)]


def decouper_captions(
    captions: Sequence[Caption], maximum: int = CARACTERES_PAR_LIGNE
) -> list[Caption]:
    """Répartit chaque sous-titre en écrans courts, selon leur longueur."""
    resultat: list[Caption] = []
    for caption in captions:
        ecrans = lignes_courtes(caption.text, maximum)
        total = sum(len("".join(ecran)) for ecran in ecrans)
        debut, lues = caption.start, 0
        for ecran in ecrans:
            lues += len("".join(ecran))
            fin = caption.start + (caption.end - caption.start) * lues / total
            resultat.append(Caption(debut, fin, "\n".join(ecran)))
            debut = fin
    return resultat


def _temps_ass(secondes: float) -> str:
    centiemes = round(max(0.0, secondes) * 100)
    minutes, centiemes = divmod(centiemes, 6000)
    heures, minutes = divmod(minutes, 60)
    return f"{heures}:{minutes:02d}:{centiemes // 100:02d}.{centiemes % 100:02d}"


def _texte_ass(texte: str) -> str:
    # Accolades et barres obliques inverses sont des commandes dans un ASS.
    propre = texte.replace("\\", "/").replace("{", "(").replace("}", ")")
    return propre.replace("\n", r"\N")


def _evenement_outro(outro: Outro, instant: float) -> str:
    lignes = _lignes(outro.texte)
    # Un mot très long (pseudo, adresse) est écrit plus petit pour tenir.
    longueur = max(CARACTERES_PAR_LIGNE, *(len(ligne) for ligne in lignes))
    taille = TAILLE_TEXTE * CARACTERES_PAR_LIGNE // longueur
    ancrage, y = (8, OUTRO_TEXTE_HAUT) if outro.logo else (5, HAUTEUR // 2)
    style = rf"{{\an{ancrage}\pos({LARGEUR // 2},{y})\fs{taille}\fad(250,0)}}"
    return (
        f"Dialogue: 0,{_temps_ass(instant)},{_temps_ass(instant + outro.duree)},"
        f"Fin,{style}" + _texte_ass("\n".join(lignes))
    )


def polices_utilisees(montage: Montage, outro: Outro | None) -> tuple[str, str, str]:
    """Polices des sous-titres, des titres et de l'écran de fin."""
    reglages = montage.reglages
    return (
        montage.police or reglages.police,
        montage.police_titre or reglages.police_titre,
        outro.police if outro else POLICE_DEFAUT,
    )


def construire_ass(
    captions: Sequence[Caption],
    plans: Sequence[Plan],
    outro: Outro | None = None,
    duree: float = 0.0,
    *,
    montage: Montage | None = None,
    figee: float = 0.0,
    duree_voix: float = 0.0,
) -> str:
    """Textes ASS placés selon le cadrage affiché au même moment.

    ``montage`` ajoute les titres et règle la taille, la position et les coupes.
    ``figee`` retarde tous les textes, comme le clip. ``duree_voix`` ajoute ceux de
    l'intro, s'il y en a une.
    """
    montage = montage or Montage((Plan(0, "jeu-large"),))
    taille = montage.reglages.taille_texte
    texte, titre, fin = (
        POLICES[cle].nom_ass for cle in polices_utilisees(montage, outro)
    )
    entete = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LARGEUR}
PlayResY: {HAUTEUR}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, \
Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Texte,{texte},{taille},&H00FFFFFF,&H00000000,&H00000000,\
0,0,1,7,0,5,120,120,0,1
Style: Titre,{titre},{TAILLE_TITRE},&H00000000,&H00FFFFFF,&H00FFFFFF,\
0,0,3,16,0,5,120,120,0,1
Style: Fin,{fin},{TAILLE_TEXTE},&H00FFFFFF,&H00000000,&H00000000,\
0,0,1,7,0,5,120,120,0,1

[Events]
Format: Layer, Start, End, Style, Text
"""
    textes = [
        ("Texte", HAUTEUR_TEXTE, montage.decalage_texte, caption)
        for caption in decouper_captions(captions, caracteres_par_ligne(taille))
    ] + [
        ("Titre", HAUTEUR_TITRE, 0, replace(titre, text="\n".join(_lignes(titre.text))))
        for titre in montage.titres
    ]
    lignes: list[str] = []
    if figee and duree_voix and montage.voix.mode == synthese.INTRO:
        lignes += _evenements_intro(montage, duree_voix, figee)
    for style, hauteurs, decalage, caption in textes:
        # Aucun texte ne déborde sur l'écran de fin.
        limite = min(caption.end, duree) if outro else caption.end
        for index, plan in enumerate(plans):
            suite = plans[index + 1].debut if index + 1 < len(plans) else limite
            debut = temps_monte(max(caption.start, plan.debut), montage.coupes)
            fin = temps_monte(min(limite, suite), montage.coupes)
            if fin - debut < DUREE_MIN:
                continue
            hauteur = hauteurs[plan.cadrage] + decalage
            position = rf"{{\pos({LARGEUR // 2},{hauteur})}}"
            lignes.append(
                f"Dialogue: 0,{_temps_ass(figee + debut)},{_temps_ass(figee + fin)},{style},"
                f"{position}{_texte_ass(caption.text)}"
            )
    if outro and outro.texte:
        lignes.append(
            _evenement_outro(outro, figee + temps_monte(duree, montage.coupes))
        )
    return entete + "\n".join(lignes) + "\n"


_TEMPS_SRT = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{3})")


def lire_srt(chemin: str | Path) -> list[Caption]:
    """Lit un SRT écrit par ``sous_titres.py`` ou ``calage.py``."""
    captions: list[Caption] = []
    texte = Path(chemin).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    for bloc in re.split(r"\n\s*\n", texte.strip()):
        lignes = bloc.split("\n")
        rang = next((i for i, ligne in enumerate(lignes) if "-->" in ligne), None)
        if rang is None:
            continue
        temps = [
            int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000
            for h, m, s, ms in _TEMPS_SRT.findall(lignes[rang])
        ]
        contenu = " ".join(" ".join(lignes[rang + 1 :]).split())
        if len(temps) == 2 and temps[1] > temps[0] and contenu:
            captions.append(Caption(temps[0], temps[1], contenu))
    return captions


def infos_image(video: Path, tools: FFmpegTools) -> tuple[float, int, int]:
    """Images par seconde, largeur et hauteur affichées."""
    resultat = subprocess.run(
        [
            tools.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=avg_frame_rate,width,height:stream_side_data=rotation",
            "-of", "json", str(video),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )  # fmt: skip
    try:
        flux = json.loads(resultat.stdout)["streams"][0]
        haut, bas = flux["avg_frame_rate"].split("/")
        cadence = float(haut) / float(bas)
        largeur, hauteur = int(flux["width"]), int(flux["height"])
    except (ValueError, KeyError, IndexError, ZeroDivisionError):
        raise MediaError("Ce fichier n'est pas une vidéo lisible.") from None
    tours = [d.get("rotation", 0) for d in flux.get("side_data_list") or []]
    if any(round(float(tour)) % 180 for tour in tours):
        largeur, hauteur = hauteur, largeur
    return min(60.0, max(10.0, cadence)), largeur, hauteur


def _entree_passage(
    source: Path, passage: tuple[float, float] | None, cadence: float
) -> list[str]:
    if passage is None:
        return ["-i", str(source)]
    debut, fin = passage
    # Un quart d'image plus tôt : aucun arrondi ne fait perdre la première.
    debut, duree = max(0.0, debut - 0.25 / cadence), fin - debut
    return ["-ss", f"{debut:.6f}", "-t", f"{duree:.6f}", "-i", str(source)]


def creer_vertical(
    clip: str | Path,
    sortie: str | Path,
    montage: Montage,
    captions: Sequence[Caption] = (),
    *,
    outro: Outro | None = None,
    image_intro: Path | None = None,
    encodeur: str | None = None,
    tools: FFmpegTools | None = None,
) -> Path:
    """Crée la vidéo verticale ; ``sortie`` n'est remplacée qu'en cas de succès."""
    tools = tools or find_ffmpeg_tools()
    source, sortie = Path(clip).resolve(), Path(sortie).resolve()
    if source == sortie:
        raise MediaError("La vidéo verticale ne peut pas remplacer le clip.")
    media = probe_media(source, tools)
    if montage.plans[-1].debut >= media.duration:
        raise MediaError("Un changement de cadrage est placé après la fin du clip.")
    encodeur = encodeur or encodeur_verifie(tools).name
    if montage.musique and not montage.musique.is_file():
        raise MediaError(f"Musique introuvable : {montage.musique.name}")
    if outro and outro.logo and not outro.logo.is_file():
        raise MediaError(f"Logo de l'écran de fin introuvable : {outro.logo}")
    passages, duree, cadence = montage.passages, media.duration, 30.0
    if passages and len(passages) == 1 and passages[0][0] < 0.001 and (
        duree - passages[0][1] < 0.05
    ):
        passages = None  # Tout le clip, dans l'ordre : rien à assembler.
        montage = replace(montage, passages=None, coupes=())
    if passages is not None:
        cadence = infos_image(source, tools)[0]
        # Des images entières : le son et l'image ne se décalent pas à chaque morceau.
        passages = ordre.sur_les_images(passages, cadence)
        if not passages:
            raise MediaError("Il ne reste aucune image dans ce montage.")
        montage = replace(montage, passages=passages)
        montage, captions = ordre.assembler(montage, captions)
        duree = ordre.duree_totale(passages)
    avec_intro = bool(montage.voix.texte) and montage.voix.mode == synthese.INTRO
    avec_texte = bool(
        captions or montage.titres or (outro and outro.texte) or avec_intro
    )

    provisoire = sortie.with_name(f"{sortie.stem}.en-cours{sortie.suffix}")
    with tempfile.TemporaryDirectory(prefix="clips_vertical_") as dossier:
        lecture, duree_voix = Path(dossier, "voix.wav"), None
        if montage.voix.texte:
            try:
                synthese.dire(montage.voix, lecture)
            except synthese.VoixErreur as exc:
                raise MediaError(f"Voix de synthèse : {exc}") from exc
            duree_voix = probe_media(lecture, tools).duration
        figee = _duree_figee(montage, duree_voix)
        if avec_intro:
            gardes = passages or passages_gardes(montage.coupes, duree)
            _preparer_intro(
                source,
                montage,
                gardes[0][0] if gardes else 0.0,
                image_intro or chemin_image(source),
                Path(dossier),
                tools,
            )
        # FFmpeg tourne dans ce dossier : aucun chemin Windows à échapper.
        fichier_ass = None
        if avec_texte:
            fichier_ass = "texte.ass"
            Path(dossier, fichier_ass).write_text(
                construire_ass(
                    captions,
                    montage.plans,
                    outro,
                    duree,
                    montage=montage,
                    figee=figee,
                    duree_voix=duree_voix or 0.0,
                ),
                encoding="utf-8",
            )
            polices.copier(polices_utilisees(montage, outro), Path(dossier))
        commande = [
            tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            *_entree_passage(source, passages[0] if passages else None, cadence),
        ]  # fmt: skip
        if outro and outro.logo:
            commande += ["-loop", "1", "-framerate", "30", "-t", f"{outro.duree:.3f}"]
            commande += ["-i", str(outro.logo.resolve())]
        if montage.musique:
            commande += ["-stream_loop", "-1", "-i", str(montage.musique.resolve())]
        if duree_voix is not None:
            commande += ["-i", str(lecture)]
        if avec_intro:
            commande += ["-i", "fond.png", "-loop", "1"]
            commande += ["-framerate", str(INTRO_CADENCE), "-t", f"{figee:.3f}"]
            commande += ["-i", "carte.png"]
        entree = commande.count("-i")
        for passage in (passages or ())[1:]:
            commande += _entree_passage(source, passage, cadence)
        entree_sons = commande.count("-i")
        for index, effet in enumerate(montage.sons):
            bruit = Path(dossier, f"son{index}.wav")
            bruit.write_bytes(effets.son_wav(effet.sorte))
            commande += ["-i", str(bruit)]
        filtre = construire_filtre(
            montage, fichier_ass, outro, duree, figee
        )
        son = construire_son(
            montage,
            outro,
            duree,
            avec_son=bool(media.audio_streams),
            duree_voix=duree_voix,
        )
        avec_son = bool(media.audio_streams)
        if montage.sons:
            fin = figee + temps_monte(duree, montage.coupes) + (outro.duree if outro else 0)
            son = _ajouter_sons(
                montage, son, entree_sons, figee, fin, "[0:a:0]" if avec_son else ""
            )
        elif passages is not None and avec_son and not son:
            son = ["[0:a:0]anull[son]"]
        filtres = [filtre, *son]
        if passages is not None:
            filtres = [
                f.replace("[0:v]", "[bande]").replace("[0:a:0]", "[bandeson]")
                for f in filtres
            ]
            filtres = [*_enchainer(passages, entree, avec_son), *filtres]
        commande += ["-filter_complex", ";".join(filtres)]
        commande += ["-map", "[sortie]", "-map", "[son]" if son else "0:a:0?"]
        commande += ["-c:v", encodeur]
        if encodeur == "h264_amf":
            # « balanced » à 11 Mbit/s : aussi net que « quality » à 10 (VMAF), et un
            # tiers plus rapide.
            commande += ["-b:v", "11M", "-maxrate", "15M", "-bufsize", "22M"]
            commande += ["-quality", "balanced"]
        else:
            commande += ["-preset", "medium", "-crf", "20"]
        if son:
            commande += ["-c:a", "aac", "-b:a", "192k"]
        else:
            commande += ["-c:a", "copy"]
        commande += ["-movflags", "+faststart", str(provisoire)]
        try:
            resultat = subprocess.run(
                commande,
                cwd=dossier,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if resultat.returncode != 0 or not provisoire.is_file():
                oublier_encodeur(tools)
                lignes = resultat.stderr.strip().splitlines() or ["erreur inconnue"]
                raise MediaError(f"Échec de la vidéo verticale : {lignes[-1]}")
            os.replace(provisoire, sortie)
        except OSError as exc:
            raise MediaError(f"Échec de la vidéo verticale : {exc}") from exc
        finally:
            provisoire.unlink(missing_ok=True)
    return sortie


def _zone(texte: str) -> Zone:
    try:
        return Zone(*(int(valeur) for valeur in texte.split(",")))
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(
            f"zone attendue sous la forme x,y,largeur,hauteur : {texte}"
        ) from exc


def _changement(texte: str) -> Plan:
    instant, _, cadrage = texte.partition(":")
    try:
        debut = float(instant)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"changement attendu sous la forme secondes:cadrage : {texte}"
        ) from exc
    if cadrage not in CADRAGES:
        raise argparse.ArgumentTypeError(f"cadrage inconnu : {cadrage}")
    return Plan(debut, cadrage)


def _part(texte: str) -> float:
    try:
        valeur = float(texte)
    except ValueError:
        valeur = -1.0
    if not 0 <= valeur <= 1:
        raise argparse.ArgumentTypeError(f"nombre entre 0 et 1 attendu : {texte}")
    return valeur


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crée une vidéo verticale avec sous-titres à partir d'un clip."
    )
    parser.add_argument("clip", help="clip horizontal, par exemple clip_01.mp4")
    parser.add_argument("--cadrage", choices=CADRAGES, default="jeu-large")
    parser.add_argument(
        "--changement", type=_changement, action="append", default=[],
        metavar="S:CADRAGE", help="change de cadrage à S secondes (répétable)",
    )  # fmt: skip
    parser.add_argument("--camera", type=_zone, metavar="X,Y,L,H")
    parser.add_argument("--grande-camera", type=_zone, metavar="X,Y,L,H")
    parser.add_argument("--centre-jeu", type=_part, default=0.5, metavar="0-1")
    parser.add_argument("--centre-camera", type=_part, default=0.5, metavar="0-1")
    parser.add_argument("--sans-sous-titres", action="store_true")
    parser.add_argument("--sortie", help="par défaut : <clip>_vertical.mp4")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    clip = Path(args.clip)
    sortie = Path(args.sortie or clip.with_name(f"{clip.stem}_vertical.mp4"))
    try:
        montage = Montage(
            plans=(Plan(0, args.cadrage), *args.changement),
            reglages=Reglages(
                camera=args.camera,
                grande_camera=args.grande_camera,
                centre_jeu=args.centre_jeu,
                centre_camera=args.centre_camera,
            ),
        )
        srt = clip.with_suffix(".srt")
        captions: list[Caption] = []
        if not args.sans_sous_titres:
            if not srt.is_file():
                raise MediaError(f"Sous-titres introuvables : {srt}")
            captions = lire_srt(srt)
        creer_vertical(clip, sortie, montage, captions)
    except (MediaError, ValueError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(f"Vidéo verticale créée : {sortie}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
