"""Réglages de l'onglet Paramètres : découpe des VOD, vidéos verticales, écran de fin.

Le dossier ``parametres/`` contient ``parametres.json``, ``logo.png`` et les
musiques de ``musiques/``. Il est propre à cet ordinateur et n'est pas versionné.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from typing import Any

from detection import BEFORE_RATIO, MIN_EXCESS_ABOVE_MEDIAN_DB
from media import FFmpegTools, MediaError, find_ffmpeg_tools, probe_media
import polices
from polices import POLICE_DEFAUT
from vertical import TAILLE_TEXTE, Outro, Reglages, Zone

DOSSIER_DEFAUT = Path(__file__).resolve().parent.parent / "parametres"
LONGUEUR_TEXTE_MAX = 60
# Au-delà d'une minute, YouTube bloque un short dont la musique est réclamée. Une
# seconde de marge, écran de fin compris.
DUREE_MAX_YOUTUBE = 59.0
# TikTok ne rémunère que les vidéos d'une minute ou plus : quelques secondes de marge,
# sans compter l'écran de fin.
DUREE_MIN_TIKTOK = 65.0
DEUX_MONETISATIONS = (
    "Choisis YouTube ou TikTok : YouTube veut moins d'une minute, TikTok plus d'une minute."
)
DUREE_MIN, DUREE_MAX = 1.0, 3.0
TAILLE_LOGO_MAX = 10 * 1024 * 1024
PIXELS_IMAGE_MAX = 50_000_000
TAILLE_MUSIQUE_MAX = 50 * 1024 * 1024
MUSIQUES = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
DEFAUTS: dict[str, Any] = {
    # Écran de fin.
    "active": False,
    "texte": "",
    "duree": 2.0,
    "police": POLICE_DEFAUT,
    # Découpe des prochaines VOD (options de clips.py).
    "decoupe": {
        "duree": 30.0,
        "avant": BEFORE_RATIO,
        "nombre": 10,
        "repartir": False,
        "accroche": False,
        "youtube": True,
        "tiktok": False,
        "ecart_min": MIN_EXCESS_ABOVE_MEDIAN_DB,
        "filtrer_souffle": True,
    },
    # Vidéos verticales ; zones x, y, largeur, hauteur dans l'image 1920 x 1080.
    "video": {
        "camera": [32, 470, 352, 198],
        "grande_camera": [0, 297, 1148, 630],
        "centre_jeu": 0.5,
        "centre_camera": 0.25,
        "taille_texte": TAILLE_TEXTE,
        "decalage_texte": 0,
        "police": POLICE_DEFAUT,
        "police_titre": POLICE_DEFAUT,
    },
}
# Bornes des nombres ; un entier par défaut reste un entier.
BORNES = {
    "decoupe": {
        "duree": (10, 90),
        "avant": (0.2, 0.9),
        "nombre": (1, 50),
        "ecart_min": (3, 12),
    },
    "video": {
        "centre_jeu": (0, 1),
        "centre_camera": (0, 1),
        "taille_texte": (60, 110),
        "decalage_texte": (-1200, 350),
    },
}


def _valider(donnees: Any) -> dict[str, Any]:
    if not isinstance(donnees, dict):
        raise ValueError("réglages attendus")
    active, texte, duree = (donnees.get(cle) for cle in ("active", "texte", "duree"))
    if not isinstance(active, bool):
        raise ValueError("activation invalide")
    if not isinstance(texte, str):
        raise ValueError("texte invalide")
    texte = " ".join(texte.split())
    if len(texte) > LONGUEUR_TEXTE_MAX:
        raise ValueError(f"texte trop long ({LONGUEUR_TEXTE_MAX} caractères au plus)")
    if isinstance(duree, bool) or not isinstance(duree, (int, float)):
        raise ValueError("durée invalide")
    if not DUREE_MIN <= duree <= DUREE_MAX:
        raise ValueError(f"durée entre {DUREE_MIN:g} et {DUREE_MAX:g} secondes attendue")
    return {
        "active": active,
        "texte": texte,
        "duree": float(duree),
        "police": polices.valider(donnees.get("police", POLICE_DEFAUT)),
        **{nom: _valider_section(nom, donnees.get(nom, {})) for nom in BORNES},
    }


def _valider_section(nom: str, donnees: Any) -> dict[str, Any]:
    """Une clé absente prend sa valeur par défaut."""
    if not isinstance(donnees, dict):
        raise ValueError(f"réglages « {nom} » attendus")
    resultat: dict[str, Any] = {}
    for cle, defaut in DEFAUTS[nom].items():
        valeur = donnees.get(cle, defaut)
        if isinstance(defaut, bool):
            if not isinstance(valeur, bool):
                raise ValueError(f"{cle} : oui ou non attendu")
        elif isinstance(defaut, list):
            valeur = _valider_zone(valeur)
        elif isinstance(defaut, str):
            valeur = polices.valider(valeur)
        else:
            mini, maxi = BORNES[nom][cle]
            if (
                isinstance(valeur, bool)
                or not isinstance(valeur, (int, float))
                or not mini <= valeur <= maxi
            ):
                raise ValueError(f"{cle} : nombre entre {mini:g} et {maxi:g} attendu")
            if isinstance(defaut, int):
                if valeur != int(valeur):
                    raise ValueError(f"{cle} : nombre entier attendu")
                valeur = int(valeur)
            else:
                valeur = float(valeur)
        resultat[cle] = valeur
    if resultat.get("youtube") and resultat.get("tiktok"):
        raise ValueError(DEUX_MONETISATIONS)
    return resultat


def _valider_zone(valeur: Any) -> list[int]:
    if (
        not isinstance(valeur, list)
        or len(valeur) != 4
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in valeur)
    ):
        raise ValueError("zone de caméra invalide")
    if min(valeur[2:]) < 100:
        raise ValueError("la zone de la caméra est trop petite")
    Zone(*valeur)  # refuse une zone hors de l'image
    return list(valeur)


def reglages_video(video: dict[str, Any]) -> Reglages:
    return Reglages(
        camera=Zone(*video["camera"]),
        grande_camera=Zone(*video["grande_camera"]),
        centre_jeu=video["centre_jeu"],
        centre_camera=video["centre_camera"],
        taille_texte=video["taille_texte"],
        police=video["police"],
        police_titre=video["police_titre"],
    )


def _format_image(contenu: bytes) -> str | None:
    """Lecteur FFmpeg de l'image, d'après ses premiers octets."""
    if contenu.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png_pipe"
    if contenu.startswith(b"\xff\xd8\xff"):
        return "jpeg_pipe"
    if contenu[:4] == b"RIFF" and contenu[8:12] == b"WEBP":
        return "webp_pipe"
    return None


def enregistrer_image(
    contenu: bytes, sortie: Path, tools: FFmpegTools | None = None
) -> None:
    """Convertit une image reçue en PNG ; ``sortie`` reste intacte en cas d'échec."""
    lecteur = _format_image(contenu)
    if lecteur is None:
        raise ValueError("image PNG, JPG ou WebP attendue")
    if len(contenu) > TAILLE_LOGO_MAX:
        raise ValueError("image trop lourde (10 Mo au plus)")
    tools = tools or find_ffmpeg_tools()
    with tempfile.TemporaryDirectory(dir=sortie.parent) as temporaire:
        source, image = Path(temporaire, "source"), Path(temporaire, "image.png")
        source.write_bytes(contenu)
        commande = [tools.ffmpeg, "-v", "error", "-nostdin", "-y"]
        # Une image géante remplirait la mémoire une fois décompressée.
        commande += ["-max_pixels", str(PIXELS_IMAGE_MAX)]
        commande += ["-f", lecteur, "-i", str(source), "-frames:v", "1"]
        commande += ["-vf", "scale='min(1280,iw)':'min(1280,ih)'"]
        commande[-1] += ":force_original_aspect_ratio=decrease,format=rgba"
        commande.append(str(image))
        try:
            resultat = subprocess.run(commande, capture_output=True, check=False)
        except OSError as exc:
            raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
        if resultat.returncode != 0 or not image.is_file():
            raise ValueError("image illisible")
        os.replace(image, sortie)


class Parametres:
    """Lecture et écriture du dossier de réglages."""

    _verrou = threading.Lock()

    def __init__(self, dossier: str | Path = DOSSIER_DEFAUT) -> None:
        self.dossier = Path(dossier)
        self.fichier = self.dossier / "parametres.json"
        self.logo = self.dossier / "logo.png"
        self.musiques = self.dossier / "musiques"

    def lire(self) -> dict[str, Any]:
        """Réglages enregistrés, ou réglages par défaut s'il n'y en a pas."""
        try:
            return _valider(json.loads(self.fichier.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return copy.deepcopy(DEFAUTS)

    def enregistrer(self, donnees: Any) -> dict[str, Any]:
        # La page enregistre chaque partie séparément, parfois au même moment.
        with self._verrou:
            return self._enregistrer(donnees)

    def _proteger(self) -> None:
        """Ne laisse pas des réglages illisibles être remplacés sans copie."""
        try:
            contenu = self.fichier.read_bytes()
        except FileNotFoundError:
            return  # Une autre erreur empêche l'enregistrement : rien n'est perdu.
        try:
            _valider(json.loads(contenu.decode("utf-8")))
        except ValueError:
            self.fichier.with_name("parametres.abime.json").write_bytes(contenu)

    def _enregistrer(self, donnees: Any) -> dict[str, Any]:
        if isinstance(donnees, dict):
            # Une partie absente garde ses réglages actuels.
            self._proteger()
            donnees = {**self.lire(), **donnees}
        reglages = _valider(donnees)
        if reglages["active"] and not reglages["texte"] and not self.logo.is_file():
            raise ValueError("ajoute un logo ou un texte pour activer l'écran de fin")
        self.dossier.mkdir(parents=True, exist_ok=True)
        provisoire = self.fichier.with_suffix(".json.tmp")
        provisoire.write_text(
            json.dumps(reglages, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(provisoire, self.fichier)
        return reglages

    def enregistrer_logo(
        self, contenu: bytes, tools: FFmpegTools | None = None
    ) -> None:
        """Convertit l'image reçue en PNG ; l'ancien logo reste en cas d'échec."""
        self.dossier.mkdir(parents=True, exist_ok=True)
        enregistrer_image(contenu, self.logo, tools)

    def retirer_logo(self) -> dict[str, Any]:
        """Supprime le logo ; sans texte, l'écran de fin est aussi désactivé."""
        self.logo.unlink(missing_ok=True)
        reglages = self.lire()
        if reglages["active"] and not reglages["texte"]:
            reglages = self.enregistrer({**reglages, "active": False})
        return reglages

    def reglages(self) -> Reglages:
        """Positions des caméras et taille du texte des vidéos verticales."""
        return reglages_video(self.lire()["video"])

    def liste_musiques(self) -> list[str]:
        if not self.musiques.is_dir():
            return []
        return sorted(
            fichier.name
            for fichier in self.musiques.iterdir()
            if fichier.is_file() and fichier.suffix.lower() in MUSIQUES
        )

    def ajouter_musique(
        self, nom: str, contenu: bytes, tools: FFmpegTools | None = None
    ) -> str:
        """Range une musique et renvoie son nom ; refuse un fichier sans son."""
        nom = Path(nom.replace("\\", "/")).name
        base = re.sub(r"[^\w '()&,.-]", "_", Path(nom).stem).strip(" .")[:80]
        extension = Path(nom).suffix.lower()
        if extension not in MUSIQUES or not base:
            raise ValueError("fichier MP3, WAV, M4A, OGG ou FLAC attendu")
        if len(contenu) > TAILLE_MUSIQUE_MAX:
            raise ValueError("musique trop lourde (50 Mo au plus)")
        self.musiques.mkdir(parents=True, exist_ok=True)
        sortie = self.musiques / f"{base}{extension}"
        if sortie.exists():
            raise ValueError(f"une musique s'appelle déjà « {sortie.name} »")
        with tempfile.TemporaryDirectory(dir=self.dossier) as temporaire:
            provisoire = Path(temporaire, f"musique{extension}")
            provisoire.write_bytes(contenu)
            try:
                lisible = bool(probe_media(provisoire, tools).audio_streams)
            except MediaError:
                lisible = False
            if not lisible:
                raise ValueError("musique illisible")
            os.replace(provisoire, sortie)
        return sortie.name

    def duree_clip(self, youtube: bool, tiktok: bool = False) -> float:
        """Durée des prochains clips, ajustée s'ils doivent être monétisables."""
        duree = self.lire()["decoupe"]["duree"]
        if tiktok:
            return max(duree, DUREE_MIN_TIKTOK)
        if not youtube:
            return duree
        outro = self.outro()
        return min(duree, DUREE_MAX_YOUTUBE - (outro.duree if outro else 0))

    def outro(self) -> Outro | None:
        """Écran de fin à ajouter aux vidéos, ou ``None`` s'il est désactivé."""
        reglages = self.lire()
        logo = self.logo if self.logo.is_file() else None
        if not reglages["active"] or not (logo or reglages["texte"]):
            return None
        return Outro(logo, reglages["texte"], reglages["duree"], reglages["police"])
