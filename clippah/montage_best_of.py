"""Vidéo 16:9 d'un best of : intro, passages de la VOD, outro.

Chaque morceau est encodé à part, puis tous sont assemblés sans réencoder
l'image. Une vidéo refaite a un nouveau nom : Windows refuse de remplacer un
fichier ouvert, par exemple pendant sa lecture ou son envoi. La VOD est
seulement lue.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any

import ecran_best_of
from ecran_best_of import CADRE, NOMS, MontageErreur, Ressources
from envoi_youtube import verifier_textes
from media import (
    FFmpegTools,
    MediaError,
    encodeur_verifie,
    find_ffmpeg_tools,
    oublier_encodeur,
    probe_media,
)
from polices import POLICE_DEFAUT

CADENCES = tuple(
    Fraction(texte)
    for texte in ("24000/1001", "24", "25", "30000/1001", "30", "50", "60000/1001", "60")
)
# Mbit/s. YouTube conseille 12 pour du 1080p à 60 images par seconde ; un de plus compense
# le réglage « balanced », presque deux fois plus rapide que « quality » (VMAF égal).
DEBIT = 13
# Règles de YouTube pour les chapitres.
CHAPITRES_MIN, CHAPITRE_DUREE_MIN = 3, 10.0
# Chapitres proposés : peu nombreux, et coupés seulement où la VOD fait un grand saut.
CHAPITRES_PROPOSES_MAX, CHAPITRE_PROPOSE_MIN, SAUT_MIN = 5, 90.0, 300.0
MINIATURE_MAX = 2_000_000  # octets : assez léger partout sur YouTube
PREFIXE_PROVISOIRE = "en-cours_"


class CreationAnnulee(Exception):
    """L'utilisateur a arrêté la création."""


@dataclass(frozen=True)
class Morceau:
    """Un extrait de ``source``, ou un écran fait à partir de son image à ``debut``."""

    source: Path
    debut: float
    duree: float
    ecran: dict[str, Any] | None = None
    nom: str = ""


# Réglages du montage


def _miniature_defaut(modeles: dict[str, Any]) -> dict[str, Any]:
    try:
        modele = modeles["miniature"]
        return ecran_best_of.valider_miniature(modele, modele)
    except (KeyError, TypeError, ValueError):
        return ecran_best_of.miniature_defaut()


def reglages_defaut(
    parametres: dict[str, Any], modeles: dict[str, Any]
) -> dict[str, Any]:
    """Écrans gardés comme modèles ; sinon l'outro reprend l'écran de fin des clips."""
    ecrans = {
        "intro": ecran_best_of.defaut("Best of du live", 3.0, False),
        "outro": ecran_best_of.defaut(
            parametres["texte"], parametres["duree"], parametres["active"],
            parametres["police"],
        ),
    }
    for nom in NOMS:
        try:
            ecrans[nom] = ecran_best_of.valider(modeles[nom], modeles[nom])
        except (KeyError, TypeError, ValueError):
            pass
    return {
        **ecrans,
        "miniature": _miniature_defaut(modeles),
        "youtube": {"titre": "", "description": "", "chapitres": False},
    }


def valider_reglages(donnees: Any, anciens: dict[str, Any]) -> dict[str, Any]:
    """Réglages nettoyés ; une partie absente garde ses réglages."""
    if not isinstance(donnees, dict):
        raise MontageErreur("Réglages attendus.")
    donnees = {**anciens, **donnees}
    youtube = donnees["youtube"]
    if not isinstance(youtube, dict) or not isinstance(youtube.get("chapitres"), bool):
        raise MontageErreur("Textes attendus.")
    try:
        titre, description = verifier_textes(
            youtube.get("titre"), youtube.get("description")
        )
    except ValueError as exc:
        raise MontageErreur(str(exc)) from exc
    return {
        **{
            nom: ecran_best_of.valider(donnees[nom], anciens[nom])
            for nom in NOMS
        },
        "miniature": ecran_best_of.valider_miniature(
            donnees["miniature"], anciens["miniature"]
        ),
        "youtube": {
            "titre": titre,
            "description": description,
            "chapitres": youtube["chapitres"],
        },
    }


def lire_reglages(
    fiche: dict[str, Any], parametres: dict[str, Any], modeles: dict[str, Any]
) -> dict[str, Any]:
    """Réglages enregistrés du best of, ou ceux par défaut."""
    enregistres, reglages = fiche.get("montage"), None
    if enregistres is not None:
        try:
            # Un best of d'avant les miniatures garde ses autres réglages.
            enregistres = {"miniature": _miniature_defaut(modeles), **enregistres}
            reglages = valider_reglages(enregistres, enregistres)
        except (KeyError, TypeError, ValueError):
            pass
    if reglages is None:
        reglages = reglages_defaut(parametres, modeles)
    if not any(passage.get("titre") for passage in fiche.get("passages", ())):
        # Réglage d'avant, coché d'office : aucun chapitre n'a jamais été choisi.
        reglages["youtube"]["chapitres"] = False
    fond = reglages["miniature"]["fond"]
    if fond["instant"] is None and fiche.get("passages"):
        # Au départ, le milieu du passage le plus long.
        passage = max(fiche["passages"], key=lambda p: p["fin"] - p["debut"])
        fond["instant"] = round((passage["debut"] + passage["fin"]) / 2, 2)
    return reglages


def duree_ecran(ecran: dict[str, Any]) -> float:
    return ecran["duree"] if ecran["actif"] else 0.0


def _contenu_ecran(ecran: dict[str, Any], logo: Path) -> list[Any]:
    """Tout ce qui change l'image d'un écran."""
    if not ecran["actif"]:
        return []
    avec_logo = any(element["type"] == "logo" for element in ecran["elements"])
    date = logo.stat().st_mtime_ns if avec_logo and logo.is_file() else None
    # La police de départ n'est pas comptée : les vidéos créées avant le choix de la
    # police restent à jour.
    elements = [
        {cle: valeur for cle, valeur in element.items() if (cle, valeur) != ("police", POLICE_DEFAUT)}
        for element in ecran["elements"]
    ]
    return [{**ecran, "elements": elements}, date]


def _empreinte(contenu: Any) -> str:
    return hashlib.sha256(json.dumps(contenu).encode("utf-8")).hexdigest()[:16]


def signature(fiche: dict[str, Any], reglages: dict[str, Any], logo: Path) -> str:
    """Change dès que la vidéo créée ne correspond plus au montage."""
    return _empreinte(
        [
            [[p["debut"], p["fin"]] for p in fiche["passages"]],
            _contenu_ecran(reglages["intro"], logo),
            _contenu_ecran(reglages["outro"], logo),
        ]
    )


def signature_miniature(reglages: dict[str, Any], logo: Path) -> str:
    return _empreinte(_contenu_ecran(reglages["miniature"], logo))


def proposer_chapitres(passages: Sequence[dict[str, Any]]) -> list[str]:
    """Passages où commencent les chapitres proposés ; vide s'ils ne servent à rien.

    Des clips proches dans la VOD parlent en général de la même chose : on ne coupe
    qu'aux plus grands sauts.
    """
    durees = [passage["fin"] - passage["debut"] for passage in passages]
    sauts = [
        (abs(suivant["debut"] - passage["fin"]), rang)
        for rang, (passage, suivant) in enumerate(zip(passages, passages[1:]), 1)
    ]
    debuts = [0]
    for saut, rang in sorted(sauts, key=lambda saut: (-saut[0], saut[1])):
        if saut < SAUT_MIN or len(debuts) == CHAPITRES_PROPOSES_MAX:
            break
        essai = sorted([*debuts, rang])
        if all(
            sum(durees[debut:fin]) >= CHAPITRE_PROPOSE_MIN
            for debut, fin in zip(essai, [*essai[1:], len(passages)])
        ):
            debuts = essai
    if len(debuts) < CHAPITRES_MIN:
        return []
    return [passages[debut]["id"] for debut in debuts]


def chapitres(passages: Sequence[dict[str, Any]], reglages: dict[str, Any]) -> str:
    """Un chapitre à chaque passage nommé, ou « » si YouTube les refuserait."""
    instant = duree_ecran(reglages["intro"])
    trouves: list[tuple[float, str]] = []
    for rang, passage in enumerate(passages):
        titre = passage.get("titre", "")
        # YouTube veut un premier chapitre à 0:00 : il couvre aussi l'intro.
        if rang == 0:
            trouves.append((0.0, titre or "Début"))
        elif titre and instant - trouves[-1][0] >= CHAPITRE_DUREE_MIN:
            trouves.append((instant, titre))
        instant += passage["fin"] - passage["debut"]
    fin = instant + duree_ecran(reglages["outro"])
    if trouves and fin - trouves[-1][0] < CHAPITRE_DUREE_MIN:
        trouves.pop()
    if len(trouves) < CHAPITRES_MIN:
        return ""
    return "\n".join(
        f"{int(debut) // 60}:{int(debut) % 60:02d} {titre}" for debut, titre in trouves
    )


def description_complete(passages: Sequence[dict[str, Any]], reglages: dict[str, Any]) -> str:
    textes = reglages["youtube"]
    ajout = chapitres(passages, reglages) if textes["chapitres"] else ""
    return "\n\n".join(texte for texte in (textes["description"], ajout) if texte)


# FFmpeg


def _sonder_image(chemin: Path, tools: FFmpegTools) -> dict[str, Any]:
    commande = [
        tools.ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate", "-of", "json", str(chemin),
    ]  # fmt: skip
    try:
        resultat = subprocess.run(commande, capture_output=True, check=False)
        return json.loads(resultat.stdout)["streams"][0]
    except (OSError, ValueError, KeyError, IndexError) as exc:
        raise MediaError("ce fichier n'a pas d'image") from exc


def cadence(chemin: Path, tools: FFmpegTools) -> Fraction:
    """Images par seconde de la VOD, ramenées à une valeur normale."""
    try:
        lue = Fraction(_sonder_image(chemin, tools)["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError):
        return Fraction(30)
    return min(CADENCES, key=lambda valeur: abs(valeur - lue))


def morceaux(
    fiche: dict[str, Any], reglages: dict[str, Any], ressources: Ressources
) -> list[Morceau]:
    vod = Path(fiche["chemin"])
    passages = fiche["passages"]

    def bord(nom: str) -> list[Morceau]:
        ecran = reglages[nom]
        if not ecran["actif"]:
            return []
        absent = ecran_best_of.fichiers_absents(ecran, ressources)
        if absent:
            raise MontageErreur(f"Dans l'{nom}, {absent}.")
        return [Morceau(vod, instant_fond(fiche, nom), ecran["duree"], ecran, nom)]

    return [
        *bord("intro"),
        *(Morceau(vod, p["debut"], p["fin"] - p["debut"]) for p in passages),
        *bord("outro"),
    ]


def instant_fond(fiche: dict[str, Any], nom: str) -> float:
    """Première image du premier passage, ou dernière image du dernier."""
    if nom == "intro":
        return fiche["passages"][0]["debut"]
    dernier = fiche["passages"][-1]
    return max(dernier["debut"], dernier["fin"] - 0.2)


def image_fond(fiche: dict[str, Any], nom: str) -> bytes:
    """Image JPEG de la VOD, que la page floute et assombrit elle-même."""
    with tempfile.TemporaryDirectory(prefix="clippah_fond_") as temporaire:
        sortie = Path(temporaire) / "fond.jpg"
        ecran_best_of.image_vod(
            Path(fiche["chemin"]), instant_fond(fiche, nom), find_ffmpeg_tools(),
            sortie, f"{CADRE},scale=960:540",
        )  # fmt: skip
        return sortie.read_bytes()


def image_passage(fiche: dict[str, Any], instant: float) -> bytes:
    """Petite image JPEG de la VOD, pour choisir celle de la miniature."""
    with tempfile.TemporaryDirectory(prefix="clippah_fond_") as temporaire:
        sortie = Path(temporaire) / "image.jpg"
        ecran_best_of.image_vod(
            Path(fiche["chemin"]), instant, find_ffmpeg_tools(), sortie,
            f"{CADRE},scale=256:144",
        )  # fmt: skip
        return sortie.read_bytes()


def creer_miniature(
    fiche: dict[str, Any], ecran: dict[str, Any], ressources: Ressources
) -> bytes:
    """Miniature JPEG de 1920 x 1080."""
    tools = find_ffmpeg_tools()
    with tempfile.TemporaryDirectory(prefix="clippah_miniature_") as temporaire:
        dossier = Path(temporaire)
        entrees, prealables, image, _son = ecran_best_of.preparer(
            ecran, "miniature", Path(fiche["chemin"]), ecran["fond"]["instant"],
            Fraction(25), ressources, dossier, tools,
        )  # fmt: skip
        contenu = b""
        for qualite in ("2", "5", "10"):
            commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-y", *entrees]
            commande += ["-filter_complex", f"{prealables}{image},format=yuvj420p[v]"]
            commande += ["-map", "[v]", "-frames:v", "1", "-q:v", qualite, "image.jpg"]
            resultat = subprocess.run(
                commande, cwd=dossier, capture_output=True, check=False
            )
            if resultat.returncode != 0:
                raise MediaError("image illisible")
            contenu = (dossier / "image.jpg").read_bytes()
            if len(contenu) <= MINIATURE_MAX:
                break
        return contenu


def _executer(
    commande: list[str],
    dossier: Path,
    avancer: Callable[[float], None],
    arret: threading.Event,
) -> None:
    """Lance FFmpeg ; ``avancer`` reçoit les secondes déjà faites."""
    with (dossier / "erreurs.txt").open("w+b") as erreurs:
        with subprocess.Popen(
            commande, cwd=dossier, stdout=subprocess.PIPE, stderr=erreurs
        ) as processus:
            assert processus.stdout is not None
            try:
                for ligne in processus.stdout:
                    if arret.is_set():
                        raise CreationAnnulee
                    cle, _, valeur = ligne.decode("ascii", "replace").partition("=")
                    if cle == "out_time_us" and valeur.strip().isdigit():
                        avancer(int(valeur) / 1e6)
            except BaseException:
                processus.kill()
                raise
        if processus.returncode != 0:
            erreurs.seek(0)
            detail = erreurs.read().decode("utf-8", "replace").strip().splitlines()
            raise MediaError(detail[-1] if detail else "FFmpeg s'est arrêté")


def _debut_commande(tools: FFmpegTools) -> list[str]:
    return [
        tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats",
        "-progress", "pipe:1", "-nostdin", "-y",
    ]  # fmt: skip


def _encoder_morceau(
    morceau: Morceau,
    sortie: str,
    ips: Fraction,
    encodeur: str,
    ressources: Ressources,
    dossier: Path,
    tools: FFmpegTools,
    avancer: Callable[[float], None],
    arret: threading.Event,
) -> None:
    images = max(1, round(morceau.duree * ips))
    # Image et son ont exactement la même durée : aucun décalage à l'assemblage.
    duree = float(images / ips)
    prealables = ""
    if morceau.ecran is not None:
        entrees, prealables, image, son = ecran_best_of.preparer(
            morceau.ecran, morceau.nom, morceau.source, morceau.debut, ips, ressources,
            dossier, tools,
        )  # fmt: skip
    else:
        media = probe_media(morceau.source, tools)
        entrees = ["-ss", f"{morceau.debut:.3f}", "-t", f"{duree + 1:.3f}"]
        entrees += ["-i", str(morceau.source.resolve())]
        image = f"[0:v:0]{CADRE}"
        if media.audio_streams:
            son = "[0:a:0]aresample=48000:async=1:first_pts=0"
        else:
            entrees += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            son = "[1:a]anull"
    fondu = min(0.02, duree / 4)  # évite un « clic » à chaque coupe
    filtre = (
        f"{prealables}{image},fps={ips}:start_time=0,tpad=stop_mode=clone:stop_duration=3,"
        f"format=yuv420p[v];"
        f"{son},aformat=sample_fmts=s16:sample_rates=48000:channel_layouts=stereo,"
        f"apad,atrim=end={duree:.6f},afade=t=in:d={fondu:.3f},"
        f"afade=t=out:st={duree - fondu:.6f}:d={fondu:.3f}[a]"
    )
    commande = [*_debut_commande(tools), *entrees, "-filter_complex", filtre]
    commande += ["-map", "[v]", "-map", "[a]", "-frames:v", str(images)]
    commande += ["-c:v", encodeur]
    if encodeur == "h264_amf":
        commande += ["-b:v", f"{DEBIT}M", "-maxrate", f"{DEBIT + 4}M"]
        commande += ["-bufsize", f"{DEBIT * 2}M", "-quality", "balanced"]
    else:
        commande += ["-preset", "veryfast", "-crf", "20"]
        commande += ["-maxrate", f"{DEBIT + 4}M", "-bufsize", f"{DEBIT * 2}M"]
    # Le son reste brut ici : il n'est compressé qu'une fois, à l'assemblage.
    commande += ["-video_track_timescale", str(ips.numerator * 100)]
    commande += ["-c:a", "pcm_s16le", sortie]
    _executer(commande, dossier, avancer, arret)


def creer(
    vod: Path,
    liste: Sequence[Morceau],
    sortie: Path,
    ressources: Ressources,
    avancer: Callable[[float], None],
    arret: threading.Event,
    *,
    encodeur: str | None = None,
    tools: FFmpegTools | None = None,
) -> None:
    """Crée ``sortie`` ; rien ne reste sur le disque après un échec."""
    tools = tools or find_ffmpeg_tools()
    sortie = sortie.resolve()
    sortie.parent.mkdir(parents=True, exist_ok=True)
    for reste in sortie.parent.glob(f"{PREFIXE_PROVISOIRE}*"):
        # Laissé par une création coupée net, par exemple une panne de courant.
        shutil.rmtree(reste, ignore_errors=True)
    total = sum(morceau.duree for morceau in liste)
    # Les morceaux et la vidéo existent en même temps ; le son brut compte aussi.
    besoin = int(total * (2 * (DEBIT + 1) + 2) * 1e6 / 8)
    if shutil.disk_usage(sortie.parent).free < besoin:
        raise MediaError(
            f"il faut environ {besoin / 1e9:.1f} Go libres sur le disque de Clippah"
        )
    ips = cadence(vod, tools)
    encodeur = encodeur or encodeur_verifie(tools).name
    with tempfile.TemporaryDirectory(
        prefix=PREFIXE_PROVISOIRE, dir=sortie.parent
    ) as temporaire:
        dossier = Path(temporaire)
        fait = 0.0
        noms = []
        for rang, morceau in enumerate(liste):
            nom = f"morceau_{rang:03d}.mov"
            try:
                _encoder_morceau(
                    morceau, nom, ips, encodeur, ressources, dossier, tools,
                    lambda lu, fait=fait, duree=morceau.duree: avancer(
                        0.95 * (fait + min(lu, duree)) / total
                    ),
                    arret,
                )  # fmt: skip
            except MediaError:
                oublier_encodeur(tools)
                raise
            noms.append(nom)
            fait += morceau.duree
        (dossier / "liste.txt").write_text(
            "".join(f"file '{nom}'\n" for nom in noms), encoding="utf-8"
        )
        _executer(
            [
                *_debut_commande(tools), "-f", "concat", "-i", "liste.txt",
                "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "video.mp4",
            ],
            dossier,
            lambda lu: avancer(0.95 + 0.05 * min(1.0, lu / total)),
            arret,
        )  # fmt: skip
        os.replace(dossier / "video.mp4", sortie)


# Vidéos créées


class Creations:
    """Création des vidéos en arrière-plan, une à la fois."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier
        self._verrou = threading.Lock()
        self._en_cours: str | None = None
        self._part = 0.0
        self._arret = threading.Event()
        self._erreurs: dict[str, str] = {}

    def fiche_youtube(self, ident: str) -> Path:
        """Nom stable, à côté duquel l'envoi YouTube est noté."""
        return self.dossier / f"{ident}.mp4"

    def est_en_cours(self) -> bool:
        with self._verrou:
            return self._en_cours is not None

    def etat(self, ident: str) -> dict[str, Any]:
        with self._verrou:
            en_cours = self._en_cours == ident
            return {
                "en_cours": en_cours,
                "pourcentage": int(self._part * 100) if en_cours else None,
                "erreur": self._erreurs.get(ident),
            }

    def annuler(self, ident: str) -> None:
        with self._verrou:
            if self._en_cours == ident:
                self._arret.set()

    def lancer(
        self,
        ident: str,
        vod: Path,
        liste: Sequence[Morceau],
        ressources: Ressources,
        noter: Callable[[str], None],
    ) -> None:
        """``noter`` reçoit le nom du fichier, une fois la vidéo réussie."""
        with self._verrou:
            if self._en_cours is not None:
                raise MontageErreur("Une vidéo de best of est déjà en création.")
            self._en_cours, self._part = ident, 0.0
            self._arret = arret = threading.Event()
            self._erreurs.pop(ident, None)

        def avancer(part: float) -> None:
            self._part = min(1.0, max(self._part, part))

        def travailler() -> None:
            erreur = None
            try:
                self.dossier.mkdir(parents=True, exist_ok=True)
                sortie = self.dossier / f"{ident}-{time.time_ns()}.mp4"
                creer(vod, liste, sortie, ressources, avancer, arret)
                noter(sortie.name)
                self._oublier_anciennes(ident, sortie)
            except CreationAnnulee:
                erreur = "Création annulée."
            except Exception as exc:
                erreur = f"Création impossible : {exc}"
            with self._verrou:
                self._en_cours = None
                if erreur:
                    self._erreurs[ident] = erreur

        threading.Thread(target=travailler, daemon=True).start()

    def _oublier_anciennes(self, ident: str, actuelle: Path) -> None:
        for video in self.dossier.glob(f"{ident}-*.mp4"):
            if video != actuelle:
                try:
                    video.unlink()
                except OSError:
                    pass  # Encore lue ou envoyée : effacée la prochaine fois.
