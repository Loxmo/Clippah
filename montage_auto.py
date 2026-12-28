"""Choix automatique du cadrage et création des vidéos verticales d'un dossier.

Dix fois par seconde, chaque clip rangé est classé dans l'un de ces états :

- ``grande`` : la grande caméra est à l'écran ;
- ``petite`` : la petite caméra est posée sur le jeu ;
- ``jeu`` : aucune caméra, ou une webcam en panne (image noire).

Une caméra se reconnaît à ses bords : des lignes nettes, droites et toujours au
même endroit. Le fond rouge de la scène « grande caméra » aide quand une vidéo
partagée cache un des bords, mais il ne suffit pas : le jeu a aussi des écrans
rouges. Le cadrage change donc tout seul pendant le clip. Un terrain de foot
garde le cadrage large, même avec la petite caméra.

Les positions des deux caméras viennent de l'onglet Paramètres.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator, Sequence
import csv
from dataclasses import dataclass, replace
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

IMAGES_PAR_SECONDE = 10
DUREE_MIN_PLAN = 1.0
# Part d'herbe : 0,67 à 0,89 sur les clips de foot, 0,13 au plus ailleurs.
SEUIL_HERBE = 0.35

# Bords d'une caméra, réglés sur 17 194 images étiquetées des cinq VOD. La note va
# de 0 à 1. Avec la caméra : 0,75 et plus (95 % des images), 0,64 et plus (99 %).
# Sans elle : 0,48 au plus (99 %), 0,54 au plus (99,9 %).
MARGE = 24  # pixels regardés de chaque côté d'un bord
MORCEAUX = 11  # un bord est jugé par morceaux, un objet peut en cacher une partie
SEUIL_PETITE = 0.55
SEUIL_GRANDE = 0.7  # tous les bords, quel que soit le fond
SEUIL_GRANDE_ROUGE = 0.45  # un bord suffit sur le fond rouge
# Part de pixels noirs d'une webcam en panne : 0,97 et plus ; 0,94 sinon.
SEUIL_WEBCAM_NOIRE = 0.97
# Il faut environ une demi-seconde d'images nettes pour changer d'état.
COUT_CHANGEMENT = 2.0

ETATS = ("jeu", "petite", "grande")
LOT = 60  # images lues à la fois
APERCU = (240, 136)  # taille des images qui servent aux couleurs


@dataclass(frozen=True)
class Passage:
    """Morceau de clip où la même caméra est à l'écran."""

    debut: float
    fin: float
    etat: str


@dataclass(frozen=True)
class Mesures:
    """Ce qui est mesuré dans un clip, une valeur par image."""

    petite: np.ndarray  # positif si la petite caméra semble à l'écran
    grande: np.ndarray
    herbe: np.ndarray  # part de l'image couverte de vert « pelouse »


def _lire_lots(
    video: Path, filtre: str, largeur: int, hauteur: int, tools: FFmpegTools
) -> Iterator[np.ndarray]:
    """Images grises filtrées, par petits lots pour garder peu de mémoire."""
    commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-i", str(video)]
    commande += ["-filter_complex", filtre, "-map", "[sortie]"]
    commande += ["-f", "rawvideo", "-pix_fmt", "gray", "-"]
    taille = hauteur * largeur
    try:
        # Les erreurs ne sont pas lues : un tuyau plein bloquerait FFmpeg.
        processus = subprocess.Popen(
            commande, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
    except OSError as exc:
        raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
    assert processus.stdout is not None
    vues = 0
    try:
        while nombre := len(donnees := processus.stdout.read(taille * LOT)) // taille:
            vues += nombre
            images = np.frombuffer(donnees[: nombre * taille], dtype=np.uint8)
            yield images.reshape(nombre, hauteur, largeur)
        if processus.wait() != 0 or not vues:
            raise MediaError(f"Images illisibles dans {video.name}")
    finally:
        processus.stdout.close()
        if processus.poll() is None:
            processus.kill()
        processus.wait()


def note_bord(images: np.ndarray, position: int) -> np.ndarray:
    """Part du bord vertical visible à ``position``, pour chaque image grise.

    Chaque morceau du bord compte s'il est plus net que ce qui l'entoure.
    """
    nombre, hauteur, largeur = images.shape
    pas = hauteur // MORCEAUX
    morceaux = images[:, : pas * MORCEAUX].astype(np.float32)
    morceaux = morceaux.reshape(nombre, MORCEAUX, pas, largeur).mean(axis=2)
    ecarts = np.abs(np.diff(morceaux, axis=2))
    bord = ecarts[:, :, position - 2 : position + 1].max(axis=2)
    autour = np.concatenate(
        [
            ecarts[:, :, position - 18 : position - 4],
            ecarts[:, :, position + 3 : position + 17],
        ],
        axis=2,
    )
    autour = np.sort(autour, axis=2)[:, :, autour.shape[2] * 3 // 4]
    return (bord > 1.5 * autour + 0.1).mean(axis=1)


def _notes_bords(cadre: np.ndarray, zone: Zone) -> np.ndarray:
    """Notes des bords gauche, droit et haut ; ``cadre`` a une marge autour.

    Le bas ne sert pas : le chat ou la barre d'objectif le cachent. Un bord collé
    à celui de l'écran est toujours net, il ne compte donc pas non plus.
    """
    droite, bas = MARGE + zone.largeur, MARGE + zone.hauteur
    notes = []
    if zone.x > 2:
        notes.append(note_bord(cadre[:, MARGE:bas, : 2 * MARGE], MARGE))
    if zone.x + zone.largeur < SOURCE_LARGEUR - 2:
        notes.append(note_bord(cadre[:, MARGE:bas, droite - MARGE :], MARGE))
    if zone.y > 2:
        haut = cadre[:, : 2 * MARGE, MARGE:droite].transpose(0, 2, 1)
        notes.append(note_bord(haut, MARGE))
    return np.stack(notes) if notes else np.zeros((1, len(cadre)))


def fond_rouge(couleurs: np.ndarray) -> np.ndarray:
    """Vrai pour chaque aperçu où le fond rouge est affiché."""
    x, y = FOND_ROUGE.x * APERCU[0], FOND_ROUGE.y * APERCU[1]
    droite = (FOND_ROUGE.x + FOND_ROUGE.largeur) * APERCU[0]
    bas = (FOND_ROUGE.y + FOND_ROUGE.hauteur) * APERCU[1]
    lignes = slice(y // SOURCE_HAUTEUR, bas // SOURCE_HAUTEUR)
    colonnes = slice(x // SOURCE_LARGEUR, droite // SOURCE_LARGEUR)
    rouge, vert, bleu = couleurs[:, :, lignes, colonnes].mean(axis=(2, 3))
    return (rouge > 110) & (vert < 60) & (rouge - bleu > 50)


def suivre_etats(petite: np.ndarray, grande: np.ndarray) -> list[Passage]:
    """Suite d'états la plus vraisemblable, sans clignotement.

    ``petite`` et ``grande`` disent, image par image, si la caméra semble là
    (positif) ou absente (négatif). Changer d'état a un coût : une image douteuse
    ou une scène trop sombre garde donc l'état voisin.
    """
    gains = np.stack([-petite - grande, petite - grande, grande - petite], axis=1)
    total = gains[0]
    origines = np.zeros(gains.shape, dtype=int)
    for index in range(1, len(gains)):
        # Lignes : état précédent ; colonnes : nouvel état.
        choix = total[:, None] - COUT_CHANGEMENT * (1 - np.eye(len(ETATS)))
        origines[index] = choix.argmax(axis=0)
        total = choix.max(axis=0) + gains[index]
    suite = [int(total.argmax())]
    for index in range(len(gains) - 1, 0, -1):
        suite.append(int(origines[index][suite[-1]]))
    suite.reverse()
    limites = [0, *(i for i in range(1, len(suite)) if suite[i] != suite[i - 1])]
    return [
        Passage(debut / IMAGES_PAR_SECONDE, fin / IMAGES_PAR_SECONDE, ETATS[suite[debut]])
        for debut, fin in zip(limites, [*limites[1:], len(suite)])
    ]


def construire_plans(
    passages: Sequence[tuple[float, float]],
    cadrage_jeu: str | Sequence[Plan],
    duree: float,
) -> tuple[Plan, ...]:
    """Alterne jeu et grande caméra, sans plan de moins d'une seconde.

    ``passages`` sont ceux de la grande caméra. ``cadrage_jeu`` est le cadrage du
    reste, ou une suite de cadrages si la petite caméra va et vient.
    """
    jeu = [Plan(0.0, cadrage_jeu)] if isinstance(cadrage_jeu, str) else cadrage_jeu
    grandes = [Plan(debut, "camera-seule") for debut, _ in passages]
    # Le cadrage du jeu reprend après chaque passage de la grande caméra.
    reprises = [
        Plan(fin, [plan.cadrage for plan in jeu if plan.debut <= fin][-1])
        for _, fin in passages
    ]
    libres = [
        plan
        for plan in jeu
        if not any(debut <= plan.debut <= fin for debut, fin in passages)
    ]
    plans = sorted(
        (plan for plan in [*libres, *grandes, *reprises] if plan.debut < duree),
        key=lambda plan: plan.debut,
    )
    while True:
        # Deux plans identiques qui se suivent n'en font qu'un.
        plans = [
            plan
            for index, plan in enumerate(plans)
            if index == 0 or plan.cadrage != plans[index - 1].cadrage
        ]
        fins = [*(plan.debut for plan in plans[1:]), duree]
        durees = [fin - plan.debut for plan, fin in zip(plans, fins)]
        court = min(range(len(plans)), key=durees.__getitem__)
        if len(plans) == 1 or durees[court] >= DUREE_MIN_PLAN - 1e-6:
            return tuple(plans)
        # Le plan trop court est absorbé par le précédent, sinon par le suivant.
        if court == 0:
            plans[1] = Plan(0.0, plans[1].cadrage)
        del plans[court]


def part_herbe(couleurs: np.ndarray) -> np.ndarray:
    """Part de chaque image couverte de vert « pelouse »."""
    rouge, vert, bleu = couleurs
    herbe = (vert > 60) & (vert > rouge * 1.08) & (vert > bleu * 1.35)
    return herbe.mean(axis=(1, 2))


def mesurer(video: Path, reglages: Reglages, tools: FFmpegTools) -> Mesures:
    """Cherche les caméras et l'herbe en lisant le clip une seule fois."""
    zones = [zone for zone in (reglages.camera, reglages.grande_camera) if zone]
    tailles = [(z.largeur + 2 * MARGE, z.hauteur + 2 * MARGE) for z in zones]
    colonnes = max([3 * APERCU[0], *(largeur for largeur, _ in tailles)])
    # Chaque image lue empile : l'aperçu (rouge, vert, bleu), puis les caméras.
    filtre = (
        f"[0:v:0]fps={IMAGES_PAR_SECONDE},split={1 + len(zones)}[a]"
        + "".join(f"[z{index}]" for index in range(len(zones)))
        + f";[a]scale={APERCU[0]}:{APERCU[1]},format=gbrp,extractplanes=r+g+b"
        f"[r][v][b];[r][v][b]hstack=3,pad={colonnes}:{APERCU[1]}[m0]"
    )
    for index, (zone, (largeur, hauteur)) in enumerate(zip(zones, tailles)):
        filtre += (
            f";[z{index}]format=gray,"
            f"pad={SOURCE_LARGEUR + 2 * MARGE}:{SOURCE_HAUTEUR + 2 * MARGE}"
            f":{MARGE}:{MARGE},crop={largeur}:{hauteur}:{zone.x}:{zone.y},"
            f"pad={colonnes}:{hauteur}[m{index + 1}]"
        )
    pieces = "".join(f"[m{index}]" for index in range(len(zones) + 1))
    filtre += f";{pieces}" + (f"vstack={len(zones) + 1}" if zones else "null")
    filtre += "[sortie]"
    lignes = APERCU[1] + sum(hauteur for _, hauteur in tailles)

    petite, grande, herbe = [], [], []
    for lot in _lire_lots(video, filtre, colonnes, lignes, tools):
        couleurs = np.stack(
            np.split(lot[:, : APERCU[1], : 3 * APERCU[0]].astype(np.float32), 3, 2)
        )
        herbe.append(part_herbe(couleurs))
        signaux = {}
        haut = APERCU[1]
        for zone, (largeur, hauteur) in zip(zones, tailles):
            cadre = lot[:, haut : haut + hauteur, :largeur]
            haut += hauteur
            notes = _notes_bords(cadre, zone)
            if zone is reglages.camera:
                signal = notes.mean(axis=0) - SEUIL_PETITE
                interieur = cadre[:, MARGE + 6 : -MARGE - 6, MARGE + 6 : -MARGE - 6]
                noir = (interieur < 6).mean(axis=(1, 2))
                signal[noir > SEUIL_WEBCAM_NOIRE] = -SEUIL_PETITE
            else:
                signal = notes.min(axis=0) - SEUIL_GRANDE
                un_bord = notes.max(axis=0) - SEUIL_GRANDE_ROUGE
                rouge = fond_rouge(couleurs)
                signal[rouge] = np.maximum(signal, un_bord)[rouge]
            signaux[zone is reglages.camera] = signal
        absente = np.full(len(lot), -1.0)
        petite.append(signaux.get(True, absente))
        grande.append(signaux.get(False, absente))
    return Mesures(*(np.concatenate(valeurs) for valeurs in (petite, grande, herbe)))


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
    mesures = mesurer(video, reglages, tools)
    etats = suivre_etats(mesures.petite, mesures.grande)
    grandes = [(p.debut, p.fin) for p in etats if p.etat == "grande"]
    jeu: str | list[Plan] = "jeu-large"
    if any(passage.etat == "petite" for passage in etats):
        # Les images de la scène « grande caméra » ne disent rien sur le jeu.
        instants = np.arange(len(mesures.herbe)) / IMAGES_PAR_SECONDE
        utiles = np.ones(len(instants), dtype=bool)
        for debut, fin in grandes:
            utiles &= (instants < debut) | (instants >= fin)
        if np.median(mesures.herbe[utiles]) < SEUIL_HERBE:
            jeu = _plans_jeu(etats)
    return Montage(construire_plans(grandes, jeu, duree), reglages)


def _plans_jeu(etats: Sequence[Passage]) -> list[Plan]:
    """Cadrages du jeu selon que la petite caméra est là ou non."""
    cadrages = {"petite": "camera-jeu", "jeu": "jeu-large"}
    plans = [Plan(p.debut, cadrages[p.etat]) for p in etats if p.etat in cadrages]
    plans[0] = Plan(0.0, plans[0].cadrage)
    return plans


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
