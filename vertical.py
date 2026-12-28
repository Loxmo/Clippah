"""Vidéos verticales 1080 × 1920 avec sous-titres incrustés.

Part d'un clip horizontal et de son SRT. Quatre cadrages sont possibles, et le
cadrage peut changer pendant le clip :

- ``camera-jeu`` : la caméra en haut, le jeu en dessous ;
- ``jeu-large`` : une grande partie du jeu, sur un fond flou ;
- ``jeu-plein`` : le jeu recadré sur toute la hauteur ;
- ``camera-seule`` : la grande caméra en carré, sur un fond flou.

Le clip d'origine et la VOD ne sont jamais modifiés.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from media import (
    FFmpegTools,
    MediaError,
    choose_video_encoder,
    find_ffmpeg_tools,
    probe_media,
)
from sous_titres import Caption

LARGEUR, HAUTEUR = 1080, 1920
SOURCE_LARGEUR, SOURCE_HAUTEUR = 1920, 1080
CADRAGES = ("camera-jeu", "jeu-large", "jeu-plein", "camera-seule")

POLICE = Path(__file__).with_name("static") / "polices" / "Inter-ExtraBold.otf"
POLICE_NOM = "Inter ExtraBold"
TAILLE_TEXTE = 84
CARACTERES_PAR_LIGNE = 18

# Milieu du texte, au-dessus des boutons et de la légende des applications.
HAUTEUR_TEXTE = {
    "camera-jeu": 1376,
    "jeu-large": 1430,
    "jeu-plein": 1376,
    "camera-seule": 1490,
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


@dataclass(frozen=True)
class Montage:
    """Suite de cadrages d'une vidéo verticale."""

    plans: tuple[Plan, ...]
    reglages: Reglages = field(default_factory=Reglages)

    def __post_init__(self) -> None:
        if not self.plans or self.plans[0].debut != 0:
            raise ValueError("le premier cadrage doit commencer à 0")
        for precedent, suivant in zip(self.plans, self.plans[1:]):
            if suivant.debut <= precedent.debut:
                raise ValueError("les changements de cadrage doivent se suivre")
        for plan in self.plans:
            if plan.cadrage not in CADRAGES:
                raise ValueError(f"cadrage inconnu : {plan.cadrage}")
            if plan.cadrage == "camera-jeu" and self.reglages.camera is None:
                raise ValueError("position de la caméra manquante")
            if plan.cadrage == "camera-seule" and self.reglages.grande_camera is None:
                raise ValueError("position de la grande caméra manquante")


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
        return _sur_fond_flou(nom, ecran, reglages.centre_jeu, 4 / 3, 470)
    if cadrage == "camera-seule":
        assert reglages.grande_camera is not None
        return _sur_fond_flou(
            nom, reglages.grande_camera, reglages.centre_camera, 1.0, 300
        )
    if cadrage == "jeu-plein":
        image = _decouper(ecran, LARGEUR / HAUTEUR, reglages.centre_jeu)
        return [f"[{nom}]{image},scale={LARGEUR}:{HAUTEUR}:flags=lanczos[{nom}s]"]
    assert reglages.camera is not None
    haut = 608
    camera = _decouper(reglages.camera, LARGEUR / haut, 0.5)
    jeu = _decouper(ecran, LARGEUR / (HAUTEUR - haut), reglages.centre_jeu)
    return [
        f"[{nom}]split[{nom}c][{nom}i]",
        f"[{nom}c]{camera},scale={LARGEUR}:{haut}:flags=lanczos[{nom}d]",
        f"[{nom}i]{jeu},scale={LARGEUR}:{HAUTEUR - haut}:flags=lanczos[{nom}j]",
        f"[{nom}d][{nom}j]vstack[{nom}s]",
    ]


def construire_filtre(montage: Montage, sous_titres: str | None = None) -> str:
    """Graphe FFmpeg complet, de ``[0:v]`` à ``[sortie]``."""
    plans = montage.plans
    noms = [f"p{index}" for index in range(len(plans))]
    filtres = [
        f"[0:v]setsar=1,split={len(plans)}" + "".join(f"[{nom}e]" for nom in noms)
    ]
    for index, (nom, plan) in enumerate(zip(noms, plans)):
        bornes = f"start={plan.debut:.3f}"
        if index + 1 < len(plans):
            bornes += f":end={plans[index + 1].debut:.3f}"
        filtres.append(f"[{nom}e]trim={bornes},setpts=PTS-STARTPTS[{nom}]")
        filtres.extend(_filtre_plan(nom, plan.cadrage, montage.reglages))
        # Les recadrages arrondis changent la forme des pixels ; concat la veut égale.
        filtres.append(f"[{nom}s]setsar=1[{nom}v]")
    entrees = "".join(f"[{nom}v]" for nom in noms)
    texte = f"ass={sous_titres}:fontsdir=." if sous_titres else "null"
    filtres.append(
        f"{entrees}concat=n={len(plans)}:v=1:a=0,{texte},"
        "format=yuv420p[sortie]"
    )
    return ";".join(filtres)


def lignes_courtes(texte: str) -> list[list[str]]:
    """Découpe un texte en écrans de deux lignes courtes au plus."""
    lignes: list[str] = []
    for mot in texte.split():
        if lignes and len(lignes[-1]) + 1 + len(mot) <= CARACTERES_PAR_LIGNE:
            lignes[-1] += f" {mot}"
        else:
            lignes.append(mot)
    return [lignes[index : index + 2] for index in range(0, len(lignes), 2)]


def decouper_captions(captions: Sequence[Caption]) -> list[Caption]:
    """Répartit chaque sous-titre en écrans courts, selon leur longueur."""
    resultat: list[Caption] = []
    for caption in captions:
        ecrans = lignes_courtes(caption.text)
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


def construire_ass(captions: Sequence[Caption], plans: Sequence[Plan]) -> str:
    """Sous-titres ASS placés selon le cadrage affiché au même moment."""
    entete = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LARGEUR}
PlayResY: {HAUTEUR}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, \
Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Texte,{POLICE_NOM},{TAILLE_TEXTE},&H00FFFFFF,&H00000000,&H00000000,\
0,0,1,7,0,5,120,120,0,1

[Events]
Format: Layer, Start, End, Style, Text
"""
    lignes: list[str] = []
    for caption in decouper_captions(captions):
        for index, plan in enumerate(plans):
            suite = plans[index + 1].debut if index + 1 < len(plans) else caption.end
            debut, fin = max(caption.start, plan.debut), min(caption.end, suite)
            if fin - debut < 0.05:
                continue
            position = rf"{{\pos({LARGEUR // 2},{HAUTEUR_TEXTE[plan.cadrage]})}}"
            lignes.append(
                f"Dialogue: 0,{_temps_ass(debut)},{_temps_ass(fin)},Texte,"
                f"{position}{_texte_ass(caption.text)}"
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


def creer_vertical(
    clip: str | Path,
    sortie: str | Path,
    montage: Montage,
    captions: Sequence[Caption] = (),
    *,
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
    encodeur = encodeur or choose_video_encoder(tools).name
    if captions and not POLICE.is_file():
        raise MediaError(f"Police des sous-titres introuvable : {POLICE}")

    provisoire = sortie.with_name(f"{sortie.stem}.en-cours{sortie.suffix}")
    with tempfile.TemporaryDirectory(prefix="clips_vertical_") as dossier:
        # FFmpeg tourne dans ce dossier : aucun chemin Windows à échapper.
        fichier_ass = None
        if captions:
            fichier_ass = "texte.ass"
            Path(dossier, fichier_ass).write_text(
                construire_ass(captions, montage.plans), encoding="utf-8"
            )
            shutil.copyfile(POLICE, Path(dossier, POLICE.name))
        commande = [
            tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(source),
            "-filter_complex", construire_filtre(montage, fichier_ass),
            "-map", "[sortie]", "-map", "0:a:0?",
            "-c:v", encodeur,
        ]  # fmt: skip
        if encodeur == "h264_amf":
            commande += ["-b:v", "10M", "-maxrate", "14M", "-bufsize", "20M"]
            commande += ["-quality", "quality"]
        else:
            commande += ["-preset", "medium", "-crf", "20"]
        commande += ["-c:a", "copy", "-movflags", "+faststart", str(provisoire)]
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
