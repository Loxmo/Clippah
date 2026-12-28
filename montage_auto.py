"""Choix automatique du cadrage et création des vidéos verticales d'un dossier.

Pour chaque clip rangé, dans l'ordre :

1. la scène « grande caméra » est repérée grâce à son fond rouge ;
2. ailleurs, un terrain de foot garde le cadrage large ;
3. sinon, si la petite caméra est à l'écran, elle est placée au-dessus du jeu ;
4. dans les autres cas, le cadrage large est utilisé.

Les positions des caméras viennent de l'onglet Paramètres. Celle du fond rouge
est ci-dessous, à changer si la scène du stream change.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import csv
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

from media import (
    FFmpegTools,
    MediaError,
    choose_video_encoder,
    find_ffmpeg_tools,
    probe_media,
)
import montage_fichier
from parametres import DEFAUTS, Parametres, reglages_video
from vertical import (
    SOURCE_HAUTEUR,
    SOURCE_LARGEUR,
    Montage,
    Plan,
    Reglages,
    Zone,
    creer_vertical,
    lire_srt,
)

REGLAGES = reglages_video(DEFAUTS["video"])
# Partie du fond rouge visible seulement dans la scène « grande caméra ».
FOND_ROUGE = Zone(152, 152, 268, 116)

IMAGES_PAR_SECONDE_SCENE = 10
DUREE_MIN_PLAN = 1.0
# Part d'herbe : 0,67 à 0,89 sur les clips de foot, 0,04 au plus ailleurs.
SEUIL_HERBE = 0.35
# Contraste du bord gauche et du bord haut de la caméra : 7 au moins quand elle
# est là, 3,6 au plus sinon (et jamais sur les deux bords à la fois).
SEUIL_BORD = 4.0


def _lire_images(
    video: Path,
    filtre: str,
    largeur: int,
    hauteur: int,
    canaux: int,
    tools: FFmpegTools,
) -> np.ndarray:
    commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-i", str(video)]
    commande += ["-map", "0:v:0", "-vf", filtre, "-f", "rawvideo"]
    commande += ["-pix_fmt", "gray" if canaux == 1 else "rgb24", "-"]
    try:
        resultat = subprocess.run(commande, capture_output=True, check=False)
    except OSError as exc:
        raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
    taille = largeur * hauteur * canaux
    if resultat.returncode != 0 or len(resultat.stdout) < taille:
        raise MediaError(f"Images illisibles dans {video.name}")
    nombre = len(resultat.stdout) // taille
    images = np.frombuffer(resultat.stdout[: nombre * taille], dtype=np.uint8)
    return images.reshape(nombre, hauteur, largeur, canaux).astype(np.float32)


def passages_grande_camera(couleurs: np.ndarray) -> list[tuple[float, float]]:
    """Intervalles (début, fin) où le fond rouge est affiché."""
    rouge, vert, bleu = couleurs[:, 0], couleurs[:, 1], couleurs[:, 2]
    visible = (rouge > 110) & (vert < 60) & (rouge - bleu > 50)
    passages: list[tuple[float, float]] = []
    debut: int | None = None
    for index, present in enumerate([*visible.tolist(), False]):
        if present and debut is None:
            debut = index
        elif not present and debut is not None:
            passages.append(
                (debut / IMAGES_PAR_SECONDE_SCENE, index / IMAGES_PAR_SECONDE_SCENE)
            )
            debut = None
    return passages


def construire_plans(
    passages: list[tuple[float, float]], cadrage_jeu: str, duree: float
) -> tuple[Plan, ...]:
    """Alterne jeu et grande caméra, sans plan de moins d'une seconde."""
    retenus: list[list[float]] = []
    for debut, fin in passages:
        if retenus and debut - retenus[-1][1] < DUREE_MIN_PLAN:
            retenus[-1][1] = fin
        else:
            retenus.append([debut, fin])
    plans = [Plan(0.0, cadrage_jeu)]
    for debut, fin in retenus:
        if fin - debut < DUREE_MIN_PLAN:
            continue
        if debut < DUREE_MIN_PLAN:
            plans = [Plan(0.0, "camera-seule")]
        else:
            plans.append(Plan(debut, "camera-seule"))
        if duree - fin >= DUREE_MIN_PLAN:
            plans.append(Plan(fin, cadrage_jeu))
    return tuple(plans)


def _bord_visible(contraste: np.ndarray, position: int) -> bool:
    """Vrai si une ligne nette se trouve à ``position`` et pas autour."""
    sur_le_bord = contraste[max(0, position - 4) : position + 4].max()
    autour = np.concatenate(
        [
            contraste[max(0, position - 20) : max(0, position - 6)],
            contraste[position + 6 : position + 20],
        ]
    )
    return bool(sur_le_bord / (autour.mean() + 0.2) > SEUIL_BORD)


def camera_visible(images: np.ndarray, x: int, y: int, zone: Zone) -> bool:
    """Cherche les bords gauche et haut de la caméra dans des images grises.

    ``x`` et ``y`` donnent la position de la caméra dans ces images. Le bas
    et la droite ne servent pas : le chat ou l'image peuvent les cacher.
    """
    colonnes = np.abs(np.diff(images, axis=2)).mean(axis=0)
    lignes = np.abs(np.diff(images, axis=1)).mean(axis=0)
    gauche = colonnes[y : y + zone.hauteur].mean(axis=0)
    haut = lignes[:, x : x + zone.largeur].mean(axis=1)
    return _bord_visible(gauche, x - 1) and _bord_visible(haut, y - 1)


def part_herbe(images: np.ndarray) -> float:
    """Part médiane de l'image couverte de vert « pelouse »."""
    rouge, vert, bleu = images[..., 0], images[..., 1], images[..., 2]
    herbe = (vert > 60) & (vert > rouge * 1.08) & (vert > bleu * 1.35)
    return float(np.median(herbe.mean(axis=(1, 2))))


def choisir_montage(
    video: str | Path,
    *,
    reglages: Reglages = REGLAGES,
    tools: FFmpegTools | None = None,
) -> Montage:
    """Choisit les cadrages d'un clip en regardant ses images."""
    tools = tools or find_ffmpeg_tools()
    video = Path(video)
    duree = probe_media(video, tools).duration
    fond = FOND_ROUGE
    couleurs = _lire_images(
        video,
        f"fps={IMAGES_PAR_SECONDE_SCENE},"
        f"crop={fond.largeur}:{fond.hauteur}:{fond.x}:{fond.y},"
        "scale=1:1:flags=area",
        1,
        1,
        3,
        tools,
    ).reshape(-1, 3)
    passages = passages_grande_camera(couleurs)

    apercus = _lire_images(video, "fps=1,scale=240:136", 240, 136, 3, tools)
    # Les images de la scène « grande caméra » ne disent rien sur le jeu.
    jeu = np.array(
        [
            not any(debut - 1 <= instant <= fin + 1 for debut, fin in passages)
            for instant in range(len(apercus))
        ]
    )
    cadrage = "jeu-large"
    if jeu.any() and part_herbe(apercus[jeu]) < SEUIL_HERBE and reglages.camera:
        zone = reglages.camera
        gauche, haut = max(0, zone.x - 32), max(0, zone.y - 40)
        largeur = min(zone.largeur + 72, SOURCE_LARGEUR - gauche)
        hauteur = min(zone.hauteur + 60, SOURCE_HAUTEUR - haut)
        gris = _lire_images(
            video,
            f"fps=1,crop={largeur}:{hauteur}:{gauche}:{haut}",
            largeur,
            hauteur,
            1,
            tools,
        )[..., 0]
        jeu = jeu[: len(gris)]
        if camera_visible(gris[: len(jeu)][jeu], zone.x - gauche, zone.y - haut, zone):
            cadrage = "camera-jeu"
    return Montage(construire_plans(passages, cadrage, duree), reglages)


def _clips_ranges(dossier: Path) -> list[Path]:
    csv_path = dossier / "clips.csv"
    try:
        with csv_path.open(encoding="utf-8-sig", newline="") as fichier:
            noms = [(ligne.get("nom") or "").strip() for ligne in csv.DictReader(fichier)]
    except (OSError, csv.Error) as exc:
        raise MediaError(f"clips.csv illisible : {exc}") from exc
    noms = [Path(nom.replace("\\", "/")).name for nom in noms if nom]
    return [dossier / Path(nom).stem / nom for nom in noms]


def creer_verticale(
    clip: Path,
    parametres: Parametres,
    *,
    encodeur: str | None = None,
    tools: FFmpegTools | None = None,
) -> Path:
    """Crée la vidéo verticale d'un clip, avec ses corrections s'il y en a."""
    tools = tools or find_ffmpeg_tools()
    enregistre = montage_fichier.lire(clip, parametres)
    if enregistre is None or not enregistre.corrige:
        proposition = proposer(clip, parametres, tools=tools)
        # L'analyse prend quelques secondes : une correction a pu arriver.
        enregistre = montage_fichier.lire(clip, parametres)
        if enregistre is None or not enregistre.corrige:
            montage_fichier.ecrire(clip, proposition)
            enregistre = montage_fichier.lire(clip, parametres)
        assert enregistre is not None
    sortie = creer_vertical(
        clip,
        montage_fichier.chemin_vertical(clip),
        enregistre.montage,
        enregistre.captions,
        outro=parametres.outro(),
        encodeur=encodeur,
        tools=tools,
    )
    # La vidéo porte la date du montage utilisé : une correction faite pendant
    # l'encodage reste ainsi visible comme « à refaire ».
    os.utime(sortie, ns=(enregistre.date_ns, enregistre.date_ns))
    return sortie


def proposer(
    clip: Path, parametres: Parametres, *, tools: FFmpegTools | None = None
) -> montage_fichier.MontageClip:
    """Montage automatique d'un clip : cadrages trouvés et sous-titres du SRT."""
    srt = clip.with_suffix(".srt")
    montage = choisir_montage(clip, reglages=parametres.reglages(), tools=tools)
    decalage = parametres.lire()["video"]["decalage_texte"]
    return montage_fichier.MontageClip(
        replace(montage, decalage_texte=decalage),
        tuple(lire_srt(srt)) if srt.is_file() else (),
    )


def creer_verticales(
    dossier: str | Path,
    progression: Callable[[int, int], None] | None = None,
    parametres: Parametres | None = None,
) -> int:
    """Crée ``clip_XX_vertical.mp4`` pour chaque clip ; renvoie leur nombre.

    Un clip en échec n'empêche pas les suivants : les erreurs sont réunies et
    signalées à la fin. Une vidéo verticale existante est remplacée ; les
    corrections faites dans la page Export sont conservées.
    """
    parametres = parametres or Parametres()
    clips = _clips_ranges(Path(dossier))
    if not clips:
        return 0
    tools = find_ffmpeg_tools()
    encodeur = choose_video_encoder(tools).name
    echecs: list[str] = []
    for index, clip in enumerate(clips, start=1):
        if progression:
            progression(index, len(clips))
        try:
            creer_verticale(clip, parametres, encodeur=encodeur, tools=tools)
        except (MediaError, OSError, ValueError) as exc:
            echecs.append(f"{clip.stem} : {exc}")
    if echecs:
        raise MediaError(
            f"{len(echecs)} vidéo(s) sur {len(clips)} en échec. " + " ; ".join(echecs)
        )
    return len(clips)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Crée les vidéos verticales de tous les clips d'un dossier."
    )
    parser.add_argument("dossier", help="dossier avec clips.csv, ex. clips\\vod1")
    args = parser.parse_args(argv)
    try:
        nombre = creer_verticales(
            args.dossier,
            lambda index, total: print(f"Clip {index}/{total}..."),
        )
    except MediaError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(f"{nombre} vidéo(s) verticale(s) créée(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
