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

from bibliotheque import _parse_nombre
from envoi_youtube import verifier_textes
from media import (
    FFmpegTools,
    MediaError,
    encodeur_verifie,
    find_ffmpeg_tools,
    oublier_encodeur,
    probe_media,
)
from vertical import POLICE, POLICE_NOM, _lignes, _temps_ass, _texte_ass

LARGEUR, HAUTEUR = 1920, 1080
CADENCES = tuple(
    Fraction(texte)
    for texte in ("24000/1001", "24", "25", "30000/1001", "30", "50", "60000/1001", "60")
)
TYPES = ("aucun", "ecran", "video")
TEXTE_MAX = 60
DUREE_ECRAN_MIN, DUREE_ECRAN_MAX = 1.0, 10.0
DUREE_VIDEO_MAX = 60.0
DEBIT = 12  # Mbit/s, conseillé par YouTube pour du 1080p à 60 images par seconde
TAILLE_TEXTE, LETTRES_PAR_LIGNE = 96, 28
LOGO_LARGEUR, LOGO_HAUTEUR = 900, 480
LOGO_BAS, TEXTE_HAUT = 640, 690
# Règles de YouTube pour les chapitres.
CHAPITRES_MIN, CHAPITRE_DUREE_MIN = 3, 10.0
PREFIXE_PROVISOIRE = "en-cours_"


class MontageErreur(ValueError):
    """Demande refusée, avec un message pour la page."""


class CreationAnnulee(Exception):
    """L'utilisateur a arrêté la création."""


@dataclass(frozen=True)
class Morceau:
    """Un extrait de ``source``, ou un écran posé sur son image à ``debut``."""

    source: Path
    debut: float
    duree: float
    ecran: bool = False
    texte: str = ""


# Réglages du montage


def reglages_defaut(parametres: dict[str, Any]) -> dict[str, Any]:
    """Pas d'intro ; l'outro reprend l'écran de fin des clips s'il est activé."""
    ecran = {
        "type": "aucun",
        "texte": parametres["texte"],
        "duree": parametres["duree"],
        "chemin": "",
        "duree_video": 0.0,
    }
    return {
        "intro": ecran,
        "outro": {**ecran, "type": "ecran" if parametres["active"] else "aucun"},
        "youtube": {"titre": "", "description": "", "chapitres": True},
    }


def _valider_ecran(nom: str, donnees: Any, ancien: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(donnees, dict) or donnees.get("type") not in TYPES:
        raise MontageErreur(f"Réglages de l'{nom} attendus.")
    texte, chemin = donnees.get("texte"), donnees.get("chemin")
    duree = _parse_nombre(donnees.get("duree"))
    if not isinstance(texte, str) or not isinstance(chemin, str):
        raise MontageErreur(f"Réglages de l'{nom} attendus.")
    texte = " ".join(texte.split())
    if len(texte) > TEXTE_MAX:
        raise MontageErreur(f"Le texte de l'{nom} dépasse {TEXTE_MAX} caractères.")
    if duree is None or not DUREE_ECRAN_MIN <= duree <= DUREE_ECRAN_MAX:
        raise MontageErreur(
            f"L'{nom} dure entre {DUREE_ECRAN_MIN:g} et {DUREE_ECRAN_MAX:g} secondes."
        )
    duree_video = ancien["duree_video"]
    if chemin and chemin != ancien["chemin"]:
        try:
            duree_video = _duree_video(Path(chemin))
        except MediaError as exc:
            raise MontageErreur(f"Vidéo d'{nom} illisible : {exc}") from exc
        if duree_video > DUREE_VIDEO_MAX:
            raise MontageErreur(
                f"La vidéo d'{nom} dépasse {DUREE_VIDEO_MAX:g} secondes."
            )
    if donnees["type"] == "video" and not chemin:
        raise MontageErreur(f"Choisis d'abord la vidéo d'{nom}.")
    return {
        "type": donnees["type"],
        "texte": texte,
        "duree": duree,
        "chemin": chemin,
        "duree_video": duree_video if chemin else 0.0,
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
            nom: _valider_ecran(nom, donnees[nom], anciens[nom])
            for nom in ("intro", "outro")
        },
        "youtube": {
            "titre": titre,
            "description": description,
            "chapitres": youtube["chapitres"],
        },
    }


def lire_reglages(fiche: dict[str, Any], parametres: dict[str, Any]) -> dict[str, Any]:
    """Réglages enregistrés du best of, ou ceux par défaut."""
    enregistres = fiche.get("montage")
    if enregistres is not None:
        try:
            return valider_reglages(enregistres, enregistres)
        except (KeyError, TypeError, ValueError):
            pass
    return reglages_defaut(parametres)


def duree_ecran(ecran: dict[str, Any]) -> float:
    if ecran["type"] == "aucun":
        return 0.0
    return ecran["duree"] if ecran["type"] == "ecran" else ecran["duree_video"]


def signature(fiche: dict[str, Any], reglages: dict[str, Any], logo: Path) -> str:
    """Change dès que la vidéo créée ne correspond plus au montage."""

    def ecran(donnees: dict[str, Any]) -> list[Any]:
        if donnees["type"] == "aucun":
            return []
        if donnees["type"] == "video":
            return [donnees["chemin"], donnees["duree_video"]]
        date = logo.stat().st_mtime_ns if logo.is_file() else None
        return [donnees["texte"], donnees["duree"], date]

    contenu = [
        [[p["debut"], p["fin"]] for p in fiche["passages"]],
        ecran(reglages["intro"]),
        ecran(reglages["outro"]),
    ]
    return hashlib.sha256(json.dumps(contenu).encode("utf-8")).hexdigest()[:16]


def chapitres(passages: Sequence[dict[str, Any]], reglages: dict[str, Any]) -> str:
    """Chapitres YouTube des passages nommés, ou « » si YouTube les refuserait."""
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


def _duree_video(chemin: Path) -> float:
    tools = find_ffmpeg_tools()
    duree = probe_media(chemin, tools).duration
    _sonder_image(chemin, tools)
    return round(duree, 3)


def cadence(chemin: Path, tools: FFmpegTools) -> Fraction:
    """Images par seconde de la VOD, ramenées à une valeur normale."""
    try:
        lue = Fraction(_sonder_image(chemin, tools)["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError):
        return Fraction(30)
    return min(CADENCES, key=lambda valeur: abs(valeur - lue))


def morceaux(
    fiche: dict[str, Any], reglages: dict[str, Any], logo: Path
) -> list[Morceau]:
    vod = Path(fiche["chemin"])
    passages = fiche["passages"]

    def bord(nom: str, instant: float) -> list[Morceau]:
        ecran = reglages[nom]
        if ecran["type"] == "aucun":
            return []
        if ecran["type"] == "video":
            if not Path(ecran["chemin"]).is_file():
                raise MontageErreur(f"La vidéo d'{nom} n'est plus à sa place.")
            return [Morceau(Path(ecran["chemin"]), 0.0, ecran["duree_video"])]
        if not ecran["texte"] and not logo.is_file():
            raise MontageErreur(
                f"L'{nom} est vide : écris un texte, ou ajoute un logo dans Paramètres."
            )
        return [Morceau(vod, instant, ecran["duree"], True, ecran["texte"])]

    dernier = passages[-1]
    return [
        *bord("intro", passages[0]["debut"]),
        *(Morceau(vod, p["debut"], p["fin"] - p["debut"]) for p in passages),
        *bord("outro", max(dernier["debut"], dernier["fin"] - 0.2)),
    ]


_CADRE = (
    f"scale={LARGEUR}:{HAUTEUR}:force_original_aspect_ratio=decrease:flags=lanczos,"
    f"pad={LARGEUR}:{HAUTEUR}:-1:-1,setsar=1"
)


def _extraire_fond(morceau: Morceau, sortie: Path, tools: FFmpegTools) -> None:
    """Image de la VOD, floutée et assombrie comme l'écran de fin des clips."""
    commande = [
        tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{morceau.debut:.3f}",
        "-i", str(morceau.source.resolve()), "-map", "0:v:0", "-frames:v", "1", "-vf",
        f"{_CADRE},scale=480:270,gblur=sigma=10,scale={LARGEUR}:{HAUTEUR},"
        "format=yuv420p,lutyuv=y=val*0.6",
        str(sortie),
    ]  # fmt: skip
    resultat = subprocess.run(commande, capture_output=True, check=False)
    if resultat.returncode != 0 or not sortie.is_file():
        raise MediaError("Image de la VOD illisible pour l'intro ou l'outro.")


def _ass(texte: str, duree: float, avec_logo: bool, anime: bool) -> str:
    lignes = _lignes(texte, LETTRES_PAR_LIGNE)
    # Un mot très long (pseudo, adresse) est écrit plus petit pour tenir.
    longueur = max(LETTRES_PAR_LIGNE, *(len(ligne) for ligne in lignes))
    taille = TAILLE_TEXTE * LETTRES_PAR_LIGNE // longueur
    ancrage, y = (8, TEXTE_HAUT) if avec_logo else (5, HAUTEUR // 2)
    fondu = r"\fad(250,0)" if anime else ""
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LARGEUR}
PlayResY: {HAUTEUR}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, \
Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Texte,{POLICE_NOM},{taille},&H00FFFFFF,&H00000000,&H00000000,0,0,1,6,0,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,{_temps_ass(0)},{_temps_ass(duree + 1)},Texte,\
{{\\an{ancrage}\\pos({LARGEUR // 2},{y}){fondu}}}{_texte_ass(chr(10).join(lignes))}
"""


def _entrees_ecran(
    morceau: Morceau, logo: Path, ips: str, dossier: Path, tools: FFmpegTools, anime: bool
) -> tuple[list[str], str]:
    """Entrées FFmpeg et filtre d'un écran, jusqu'à une image sans étiquette."""
    _extraire_fond(morceau, dossier / "fond.png", tools)
    boucle = ["-loop", "1", "-framerate", ips, "-t", f"{morceau.duree + 1:.3f}"]
    entrees = [*boucle, "-i", "fond.png"]
    filtre, avec_logo = "[0:v]setsar=1[fond];", logo.is_file()
    if avec_logo:
        entrees += [*boucle, "-i", str(logo.resolve())]
        y = f"{LOGO_BAS}-h" if morceau.texte else "(H-h)/2"
        fondu = ",fade=in:st=0:d=0.25:alpha=1" if anime else ""
        filtre += (
            f"[1:v]format=rgba,scale={LOGO_LARGEUR}:{LOGO_HAUTEUR}"
            f":force_original_aspect_ratio=decrease:flags=lanczos{fondu}[logo];"
            f"[fond][logo]overlay=(W-w)/2:{y}"
        )
    else:
        filtre += "[fond]null"
    if morceau.texte:
        if not POLICE.is_file():
            raise MediaError(f"Police introuvable : {POLICE.name}")
        shutil.copyfile(POLICE, dossier / POLICE.name)
        (dossier / "texte.ass").write_text(
            _ass(morceau.texte, morceau.duree, avec_logo, anime), encoding="utf-8"
        )
        filtre += ",ass=texte.ass:fontsdir=."
    return entrees, filtre


def apercu(
    fiche: dict[str, Any], reglages: dict[str, Any], nom: str, logo: Path
) -> bytes:
    """Image JPEG de l'intro ou de l'outro, faite comme dans la vidéo."""
    seul = {"intro": {"type": "aucun"}, "outro": {"type": "aucun"}, nom: reglages[nom]}
    morceau = morceaux(fiche, seul, logo)[0 if nom == "intro" else -1]
    tools = find_ffmpeg_tools()
    with tempfile.TemporaryDirectory(prefix="clippah_ecran_") as temporaire:
        dossier = Path(temporaire)
        if morceau.ecran:
            entrees, filtre = _entrees_ecran(morceau, logo, "30", dossier, tools, False)
        else:
            instant = min(1.0, morceau.duree / 2)
            entrees = ["-ss", f"{instant:.3f}", "-i", str(morceau.source.resolve())]
            filtre = f"[0:v:0]{_CADRE}"
        commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-y", *entrees]
        commande += ["-filter_complex", f"{filtre},scale=960:540[v]", "-map", "[v]"]
        commande += ["-frames:v", "1", "-q:v", "3", "apercu.jpg"]
        resultat = subprocess.run(commande, cwd=dossier, capture_output=True, check=False)
        try:
            return (dossier / "apercu.jpg").read_bytes()
        except OSError:
            detail = resultat.stderr.decode("utf-8", "replace").strip().splitlines()
            raise MediaError(detail[-1] if detail else "aperçu impossible") from None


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
    logo: Path,
    dossier: Path,
    tools: FFmpegTools,
    avancer: Callable[[float], None],
    arret: threading.Event,
) -> None:
    images = max(1, round(morceau.duree * ips))
    # Image et son ont exactement la même durée : aucun décalage à l'assemblage.
    duree = float(images / ips)
    muet = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if morceau.ecran:
        entrees, image = _entrees_ecran(morceau, logo, str(ips), dossier, tools, True)
        entrees += muet
        son = f"[{entrees.count('-i') - 1}:a]anull"
    else:
        media = probe_media(morceau.source, tools)
        entrees = ["-ss", f"{morceau.debut:.3f}", "-t", f"{duree + 1:.3f}"]
        entrees += ["-i", str(morceau.source.resolve())]
        image = f"[0:v:0]{_CADRE}"
        if media.audio_streams:
            son = "[0:a:0]aresample=48000:async=1:first_pts=0"
        else:
            entrees += muet
            son = "[1:a]anull"
    fondu = min(0.02, duree / 4)  # évite un « clic » à chaque coupe
    filtre = (
        f"{image},fps={ips}:start_time=0,tpad=stop_mode=clone:stop_duration=3,"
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
        commande += ["-bufsize", f"{DEBIT * 2}M", "-quality", "quality"]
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
    logo: Path,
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
                    morceau, nom, ips, encodeur, logo, dossier, tools,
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
        logo: Path,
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
                creer(vod, liste, sortie, logo, avancer, arret)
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
