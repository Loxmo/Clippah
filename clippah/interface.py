"""Interface web locale de tri des clips (Flask, 127.0.0.1 uniquement).

Lit tous les dossiers de ``clips/`` qui contiennent un ``clips.csv``, affiche
les extraits uniques (meme VOD, meme debut, meme fin une seule fois), joue la
video avec ses sous-titres SRT et enregistre les choix ``garder`` / ``jeter``
dans ``choix.csv`` a la racine du projet.

Un choix est identifie par (VOD, debut, fin) en secondes dans la VOD, jamais
par le dossier ni par le nom du clip : regenerer les clips ne peut pas
attribuer un ancien verdict a un autre moment. "Jeter" n'ecrit que le CSV :
aucun fichier de clips n'est supprime, deplace ou modifie.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Any
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, render_template, request, send_file, url_for

import avancement
from detection import BEFORE_RATIO
import envoi_youtube
import export
from media import MediaError
import montage_fichier
from parametres import DEFAUTS, TAILLE_LOGO_MAX, TAILLE_MUSIQUE_MAX, Parametres
import titres_ia
import transcription
import youtube

# Nom affiché dans les titres, le menu et le README (seul endroit à modifier
# dans le code ; un test vérifie que le README porte le même nom).
NOM_APPLICATION = "Clippah"

HOST = "127.0.0.1"
PORT_DEFAUT = 5000
CHOIX_AUTORISES = ("garder", "jeter")
CHAMPS_CHOIX = ("vod", "debut", "fin", "choix", "horodatage")
SOURCE_FILENAME = "source.json"
ECHEC_FILENAME = "echec.json"
MESSAGE_ANALYSE_EN_COURS = (
    "Une analyse de VOD est en cours. Réessaie quand elle est terminée."
)

_TIMECODE_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)\s*-->\s*"
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)"
)
_MMSS_RE = re.compile(r"^\s*(\d+):([0-5]\d)\s*$")
_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(:\d{1,5})?$", re.IGNORECASE)
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def _hote_local(valeur: str | None) -> bool:
    """Vrai si l'en-tete Host designe la boucle locale."""
    if not valeur:
        return False
    texte = valeur.strip()
    if not _HOST_RE.match(texte):
        return False
    try:
        _ = urlsplit("//" + texte).port
    except ValueError:
        return False
    return True


def _url_locale(valeur: str, hote_requete: str | None = None) -> bool:
    """Vrai si une URL d'origine ou de referent pointe vers la machine locale."""
    try:
        morceaux = urlsplit(valeur)
        port = morceaux.port
    except ValueError:
        return False
    if morceaux.scheme not in ("http", "https"):
        return False
    if morceaux.username is not None or morceaux.password is not None:
        return False
    if hote_requete:
        try:
            port_hote = urlsplit("//" + hote_requete.strip()).port
        except ValueError:
            return False
        if port_hote is not None:
            port_effectif = port
            if port_effectif is None:
                port_effectif = 443 if morceaux.scheme == "https" else 80
            if port_effectif != port_hote:
                return False
    return (morceaux.hostname or "").lower() in _LOCAL_HOSTS


class GenerationOccupee(RuntimeError):
    """Une analyse clips.py est deja en cours."""


class StockageErreur(RuntimeError):
    """Erreur lisible de la page Stockage (statut HTTP inclus)."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


_DIALOGUE_VOD_SCRIPT = r"""
import json
import tkinter as tk
from tkinter import filedialog

root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.lift()
root.update()
root.focus_force()
chemin = filedialog.askopenfilename(
    parent=root,
    title="Choisir une VOD",
    filetypes=[
        ("Videos", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v"),
        ("Tous les fichiers", "*.*"),
    ],
)
root.destroy()
print(json.dumps({"chemin": chemin or None}))
"""


def parse_mmss(valeur: str, nom: str = "valeur") -> float:
    """Convertit un texte mm:ss en secondes (meme format que clips.py)."""
    if not isinstance(valeur, str):
        raise ValueError(f"{nom} doit etre au format mm:ss")
    match = _MMSS_RE.match(valeur)
    if not match:
        raise ValueError(f"{nom} doit etre au format mm:ss (secondes 00-59)")
    return float(int(match.group(1)) * 60 + int(match.group(2)))


def formater_mmss(secondes: float) -> str:
    """Convertit des secondes en mm:ss."""
    minutes, reste = divmod(max(0, int(secondes)), 60)
    return f"{minutes:02d}:{reste:02d}"


def identifiant_source(source: dict[str, Any]) -> str:
    """Identifiant stable d'une VOD a partir de son chemin, taille et date."""
    chemin = str(source.get("chemin", ""))
    taille = source.get("taille")
    date_ns = source.get("date_ns")
    date = str(date_ns) if date_ns is not None else str(source.get("date", ""))
    brut = f"{chemin}\0{taille}\0{date}"
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


def info_source_vod(chemin: str | Path) -> dict[str, Any]:
    """Chemin absolu, taille et date (mtime) d'une VOD existante."""
    try:
        path = Path(chemin).expanduser().resolve(strict=True)
    except (OSError, ValueError) as exc:
        raise ValueError(f"VOD introuvable : {chemin}") from exc
    if not path.is_file():
        raise ValueError(f"VOD introuvable : {chemin}")
    stat = path.stat()
    secondes, nanosecondes = divmod(stat.st_mtime_ns, 1_000_000_000)
    date = datetime.fromtimestamp(secondes, tz=timezone.utc).replace(
        microsecond=nanosecondes // 1000
    ).isoformat(timespec="microseconds")
    info: dict[str, Any] = {
        "chemin": str(path),
        "taille": int(stat.st_size),
        "date": date,
        "date_ns": int(stat.st_mtime_ns),
    }
    info["identifiant"] = identifiant_source(info)
    return info


def _lire_source_donnees(serie_dir: Path) -> dict[str, Any] | None:
    """Contenu valide de source.json, ou None si absent ou invalide."""
    source_path = serie_dir / SOURCE_FILENAME
    if not source_path.is_file() or _est_lien(source_path):
        return None
    try:
        donnees = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(donnees, dict):
        return None
    if not donnees.get("chemin") or donnees.get("taille") is None:
        return None
    if donnees.get("date_ns") is None and not donnees.get("date"):
        return None
    return donnees


def _lire_source_json(serie_dir: Path) -> str | None:
    """Identifiant de VOD d'une serie generee, ou None si source invalide."""
    donnees = _lire_source_donnees(serie_dir)
    if donnees is None:
        return None
    return identifiant_source(donnees)


def _serie_en_echec(serie_dir: Path, racine: Path) -> bool:
    """Vrai si la serie ou un dossier parent sous clips/ marque un echec."""
    courant = serie_dir
    while courant != racine and _est_sous(courant, racine):
        if (courant / ECHEC_FILENAME).exists():
            return True
        if courant.parent == courant:
            break
        courant = courant.parent
    return False


def _slug_vod(chemin: str | Path) -> str:
    nom = Path(chemin).stem or "vod"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", nom).strip("._-")
    return (slug or "vod")[:40]


def creer_dossier_unique(
    racine_clips: str | Path,
    vod_chemin: str | Path,
    *,
    maintenant: datetime | None = None,
) -> Path:
    """Cree un nouveau dossier sous clips/, sans jamais ecraser l'existant."""
    racine = Path(racine_clips)
    racine.mkdir(parents=True, exist_ok=True)
    horodatage = (maintenant or datetime.now()).strftime("%Y%m%d-%H%M%S")
    base = f"{_slug_vod(vod_chemin)}_{horodatage}"
    suffixe = 1
    while True:
        nom = base if suffixe == 1 else f"{base}-{suffixe}"
        dossier = racine / nom
        try:
            dossier.mkdir(exist_ok=False)
        except FileExistsError:
            suffixe += 1
            continue
        if not _est_sous(dossier, racine):
            raise ValueError("dossier de sortie hors de clips")
        return dossier


def _ecrire_json(path: Path, donnees: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(donnees, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _marquer_echec(dossier: Path, message: str, code: int | None) -> None:
    _ecrire_json(
        dossier / ECHEC_FILENAME,
        {"message": message, "code": code},
    )


def _ranger_clips(dossier: Path) -> None:
    """Range clip_XX.mp4 dans clip_XX/ pour l'interface de tri."""
    csv_path = dossier / "clips.csv"
    if not csv_path.is_file():
        raise RuntimeError("clips.csv introuvable apres l'analyse")
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        lignes = list(csv.DictReader(handle))
    for ligne in lignes:
        nom_brut = (ligne.get("nom") or "").strip()
        if not nom_brut:
            continue
        nom = Path(nom_brut.replace("\\", "/")).name
        if not nom:
            continue
        source = dossier / nom
        if not source.is_file():
            continue
        clip_id = Path(nom).stem
        if not clip_id:
            continue
        destination_dir = dossier / clip_id
        destination_dir.mkdir(exist_ok=True)
        destination = destination_dir / nom
        if destination.exists():
            raise RuntimeError(f"fichier deja present : {destination}")
        shutil.move(str(source), str(destination))


def ouvrir_dialogue_vod() -> str | None:
    """Ouvre la boite Windows de choix de VOD dans un processus separe."""
    commande = [sys.executable, "-c", _DIALOGUE_VOD_SCRIPT]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": False,
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    resultat = subprocess.run(commande, **kwargs)
    if resultat.returncode != 0:
        message = (resultat.stderr or "").strip()
        raise RuntimeError(message or "dialogue de choix indisponible")
    for ligne in reversed((resultat.stdout or "").splitlines()):
        if not ligne.strip():
            continue
        try:
            donnees = json.loads(ligne)
        except ValueError:
            continue
        if isinstance(donnees, dict) and "chemin" in donnees:
            chemin = donnees.get("chemin")
            return str(chemin) if chemin else None
    raise RuntimeError("reponse du dialogue illisible")


class GenerationManager:
    """Lance clips.py en arriere-plan, une seule analyse a la fois."""

    def __init__(
        self,
        clips_dir: str | Path,
        *,
        script: str | Path | None = None,
        python: str | None = None,
        popen: Any = None,
        parametres: Parametres | None = None,
    ) -> None:
        self.racine = Path(clips_dir)
        self.parametres = parametres or Parametres()
        self.script = (
            Path(script) if script is not None else Path(__file__).with_name("clips.py")
        )
        self.python = python or sys.executable
        self._popen = popen
        self._verrou = threading.Lock()
        self._suivi: avancement.Suivi | None = None
        self._etat: dict[str, Any] = {
            "etat": "inactif",
            "message": "",
            "dossier": None,
            "vod": None,
            "vod_nom": None,
            "clips_prets": False,
        }

    def _copie(self) -> dict[str, Any]:
        """État complet, avec l'avancement. Le verrou doit être pris."""
        suivi = self._suivi.instantane() if self._suivi else None
        return {**self._etat, "avancement": suivi}

    def etat(self) -> dict[str, Any]:
        with self._verrou:
            return self._copie()

    def est_en_cours(self) -> bool:
        with self._verrou:
            return self._etat["etat"] == "en_cours"

    def executer_si_inactive(self, action):
        """Execute une action Stockage sous le verrou si aucune analyse ne tourne."""
        with self._verrou:
            if self._etat["etat"] == "en_cours":
                raise GenerationOccupee("une analyse est deja en cours")
            return action()

    def _maj(self, **champs: Any) -> None:
        with self._verrou:
            self._etat.update(champs)
            if self._suivi and champs.get("etat") == "termine":
                self._suivi.terminer()
            elif self._suivi and champs.get("etat") == "erreur":
                self._suivi.echouer()

    def _commencer(self, etape: str) -> None:
        with self._verrou:
            if self._suivi:
                self._suivi.avancer(etape, 0.0)

    def _avancer(self, etape: str, index: int, total: int) -> None:
        with self._verrou:
            if self._suivi:
                self._suivi.clip(etape, index, total)

    def _lire_sortie(self, process: Any) -> str:
        """Lit clips.py ligne à ligne jusqu'à sa fin ; renvoie son texte.

        Les erreurs arrivent dans le même tuyau, vidé sans arrêt : rien ne bloque.
        """
        lignes: list[str] = []
        with process.stdout as sortie:
            for ligne in sortie:
                nouvelle = avancement.lire(ligne)
                if nouvelle is None:
                    lignes.append(ligne)
                    continue
                with self._verrou:
                    if self._suivi:
                        self._suivi.recevoir(nouvelle)
        process.wait()
        return "".join(lignes)

    def _commande(
        self,
        vod_chemin: str,
        dossier: Path,
        debut: float,
        fin: float | None,
        nombre: int,
        repartir: bool,
        accroche: bool = False,
    ) -> list[str]:
        commande = [
            self.python,
            str(self.script),
            vod_chemin,
            "--sortie",
            # Chemin complet : clips.py tourne dans le dossier du code.
            str(dossier.absolute()),
            "--nombre",
            str(nombre),
            "--debut",
            formater_mmss(debut),
        ]
        if fin is not None:
            commande.extend(["--fin", formater_mmss(fin)])
        if repartir:
            commande.append("--repartir")
        if accroche:
            commande.append("--accroche")
        decoupe = self.parametres.lire()["decoupe"]
        for option, cle in (
            ("--duree", "duree"),
            ("--avant", "avant"),
            ("--ecart-min", "ecart_min"),
        ):
            if decoupe[cle] != DEFAUTS["decoupe"][cle]:
                commande.extend([option, f"{decoupe[cle]:g}"])
        if not decoupe["filtrer_souffle"]:
            commande.append("--no-filtrer-souffle")
        return commande

    def lancer(
        self,
        vod: str,
        debut: float,
        fin: float | None,
        nombre: int,
        repartir: bool,
        accroche: bool = False,
    ) -> dict[str, Any]:
        info = info_source_vod(vod)
        with self._verrou:
            if self._etat["etat"] == "en_cours":
                raise GenerationOccupee("une analyse est deja en cours")
            dossier = creer_dossier_unique(self.racine, info["chemin"])
            _ecrire_json(dossier / SOURCE_FILENAME, info)
            commande = self._commande(
                info["chemin"], dossier, debut, fin, nombre, repartir, accroche
            )
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            env[avancement.VARIABLE] = "1"
            self._suivi = avancement.Suivi(
                nombre,
                texte=accroche and not repartir,
                minutes=None if fin is None else (fin - debut) / 60,
                duree_clip=self.parametres.lire()["decoupe"]["duree"],
            )
            self._etat = {
                "etat": "en_cours",
                "message": "",
                "dossier": str(dossier),
                "vod": info["identifiant"],
                "vod_nom": Path(info["chemin"]).name,
                "clips_prets": False,
            }
            try:
                fabrique = self._popen or subprocess.Popen
                process = fabrique(
                    commande,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=False,
                    env=env,
                    cwd=str(self.script.parent),
                )
            except Exception as exc:
                message = f"Impossible de lancer clips.py : {exc}"
                _marquer_echec(dossier, message, None)
                self._etat.update(
                    etat="erreur", message=message, clips_prets=False
                )
                self._suivi.echouer()
                return self._copie()
            thread = threading.Thread(
                target=self._surveiller,
                args=(process, dossier),
                daemon=True,
            )
            thread.start()
            return self._copie()

    def _surveiller(self, process: Any, dossier: Path) -> None:
        try:
            sortie = self._lire_sortie(process)
            code = process.returncode
        except Exception as exc:
            sortie = str(exc)
            code = -1
        sortie = (sortie or "").strip()
        if code == 0:
            try:
                _ranger_clips(dossier)
            except Exception as exc:
                message = f"Rangement des clips impossible : {exc}"
                _marquer_echec(dossier, message, code)
                self._maj(etat="erreur", message=message, clips_prets=False)
                return
            self._maj(
                etat="en_cours",
                message="Clips prets. Transcription des clips en cours...",
                clips_prets=True,
            )
            self._commencer("transcription")
            try:
                nombre = transcrire_clips(
                    dossier,
                    lambda index, total: self._avancer("transcription", index, total),
                )
            except Exception as exc:
                # Les clips restent en place et visibles dans le tri.
                message = (
                    f"Analyse terminee mais transcription impossible : {exc}"
                )
                if sortie:
                    message = f"{sortie}\n{message}"
                self._maj(etat="erreur", message=message, clips_prets=True)
                return
            resume = f"Transcription terminee ({nombre} clip(s))."
            message = f"{sortie}\n{resume}" if sortie else resume

            def progression(index: int, total: int) -> None:
                self._avancer("verticales", index, total)
                self._maj(
                    message=f"{resume}\nVidéo verticale {index} sur {total}..."
                )

            self._commencer("verticales")
            try:
                verticales = creer_verticales(
                    dossier, progression, self.parametres
                )
            except Exception as exc:
                # Les clips et leurs sous-titres restent utilisables.
                message = f"{message}\nVidéos verticales : {exc}"
                self._maj(etat="erreur", message=message, clips_prets=True)
                return
            message = f"{message}\nVidéos verticales prêtes ({verticales})."
            self._maj(etat="termine", message=message, clips_prets=True)
            return
        if sortie:
            message = f"clips.py a echoue (code {code}) : {sortie}"
        else:
            message = f"clips.py a echoue (code {code})."
        _marquer_echec(dossier, message, code)
        self._maj(etat="erreur", message=message, clips_prets=False)


def transcrire_clips(dossier: str | Path, progression: Any = None) -> int:
    """Transcrit les clips ranges d'un dossier (whisper.cpp + sous_titres.py)."""
    return transcription.transcrire_clips(dossier, progression)


def creer_verticales(
    dossier: str | Path,
    progression: Any = None,
    parametres: Parametres | None = None,
) -> int:
    """Cree les videos verticales sous-titrees des clips d'un dossier."""
    # Import tardif : numpy ne sert qu'a cette etape.
    import montage_auto

    return montage_auto.creer_verticales(dossier, progression, parametres)


def _valider_generation(
    donnees: Any,
) -> tuple[str, float, float | None, int, bool, bool]:
    if not isinstance(donnees, dict):
        raise ValueError("corps JSON attendu")
    vod = donnees.get("vod")
    if not isinstance(vod, str) or not vod.strip():
        raise ValueError("chemin de VOD manquant")
    debut_brut = donnees.get("debut", "00:00")
    if debut_brut is None or (isinstance(debut_brut, str) and not debut_brut.strip()):
        debut_brut = "00:00"
    debut = parse_mmss(debut_brut, "debut")
    fin_brut = donnees.get("fin")
    fin: float | None = None
    if fin_brut is not None and not (isinstance(fin_brut, str) and not fin_brut.strip()):
        fin = parse_mmss(fin_brut, "fin")
    if fin is not None and fin <= debut:
        raise ValueError("la fin doit etre posterieure au debut")
    nombre_brut = donnees.get("nombre", 10)
    if isinstance(nombre_brut, bool):
        raise ValueError("nombre de clips invalide")
    if isinstance(nombre_brut, int):
        nombre = nombre_brut
    elif isinstance(nombre_brut, str) and nombre_brut.strip().isdigit():
        nombre = int(nombre_brut.strip())
    else:
        raise ValueError("nombre de clips invalide")
    if nombre <= 0:
        raise ValueError("le nombre de clips doit etre strictement positif")
    repartir = donnees.get("repartir", False)
    if not isinstance(repartir, bool):
        raise ValueError("repartir doit etre un booleen")
    accroche = donnees.get("accroche", False)
    if not isinstance(accroche, bool):
        raise ValueError("accroche doit etre un booleen")
    return vod.strip(), debut, fin, nombre, repartir, accroche


@dataclass(frozen=True)
class ClipEntry:
    """Un extrait unique decouvert sous ``clips/``."""

    vod: str
    serie: str
    clip: str
    debut: float
    fin: float
    pic: float
    score: float | None
    video: Path
    srt: Path

    @property
    def cle(self) -> str:
        return clip_key(self.vod, self.debut, self.fin)


def clip_key(vod: str, debut: float, fin: float) -> str:
    """Cle canonique d'un moment de VOD : (vod, debut, fin) a 3 decimales."""
    return f"{vod}|{round(float(debut), 3):.3f}|{round(float(fin), 3):.3f}"


def _parse_nombre(valeur: Any) -> float | None:
    if isinstance(valeur, bool):
        return None
    try:
        nombre = float(valeur)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(nombre):
        return None
    return nombre


def _est_sous(chemin: Path, racine: Path) -> bool:
    try:
        chemin.resolve().relative_to(racine.resolve())
    except (OSError, ValueError):
        return False
    return True


def discover_clips(clips_dir: str | Path) -> list[ClipEntry]:
    """Decouvre les clips de tous les dossiers de clips contenant clips.csv.

    Chaque dossier est une serie ; la VOD est le premier dossier sous
    ``clips_dir`` (``clips/vod1/...`` -> ``vod1``, ``clips/vod2/standard`` ->
    ``vod2``). Les doublons (meme vod, meme debut, meme fin) ne sont gardes
    qu'une fois. Un dossier ou un fichier sans ``clips.csv`` est ignore.
    """
    racine = Path(clips_dir)
    if not racine.is_dir():
        return []
    fichiers = sorted(
        (p for p in racine.rglob("clips.csv") if p.is_file()),
        key=lambda p: p.relative_to(racine).as_posix(),
    )
    clips: list[ClipEntry] = []
    vus: set[str] = set()
    for csv_path in fichiers:
        serie_dir = csv_path.parent
        if serie_dir == racine:
            continue
        relatif = serie_dir.relative_to(racine)
        if not relatif.parts:
            continue
        if _serie_en_echec(serie_dir, racine):
            continue
        source_path = serie_dir / SOURCE_FILENAME
        if source_path.exists():
            vod = _lire_source_json(serie_dir)
            if vod is None:
                continue
        else:
            # Series historiques sans source.json : cle = premier dossier.
            vod = relatif.parts[0]
        serie = relatif.as_posix()
        try:
            with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                lignes = list(csv.DictReader(handle))
        except (OSError, csv.Error):
            continue
        for ligne in lignes:
            if not ligne:
                continue
            nom_brut = (ligne.get("nom") or "").strip()
            if not nom_brut:
                continue
            nom = Path(nom_brut.replace("\\", "/")).name
            if not nom:
                continue
            debut = _parse_nombre(ligne.get("debut"))
            fin = _parse_nombre(ligne.get("fin"))
            if debut is None or fin is None:
                continue
            debut = round(debut, 3)
            fin = round(fin, 3)
            if fin <= debut or debut < 0:
                continue
            clip_id = Path(nom).stem
            dossier = serie_dir / clip_id
            video = dossier / nom
            if not _est_sous(video, racine) or not video.is_file():
                continue
            cle = clip_key(vod, debut, fin)
            if cle in vus:
                continue
            vus.add(cle)
            pic = _parse_nombre(ligne.get("pic"))
            if pic is None or not (debut <= pic <= fin):
                pic = debut + (fin - debut) * BEFORE_RATIO
            pic = round(min(max(pic, debut), fin), 3)
            score = _parse_nombre(ligne.get("score"))
            clips.append(
                ClipEntry(
                    vod=vod,
                    serie=serie,
                    clip=clip_id,
                    debut=debut,
                    fin=fin,
                    pic=pic,
                    score=score,
                    video=video,
                    srt=dossier / f"{clip_id}.srt",
                )
            )
    return clips


def _est_lien(chemin: Path) -> bool:
    """Vrai pour un lien symbolique, une jonction ou un point de reparse."""
    try:
        st = os.lstat(chemin)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attributs = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if attributs and reparse and (attributs & reparse):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None:
        try:
            if isjunction(chemin):
                return True
        except OSError:
            return False
    return False


def _nom_et_identifiant_clip(nom_brut: str) -> tuple[str, str] | None:
    """Nom de fichier simple et identifiant de dossier de clip, sans chemin."""
    nom_brut = (nom_brut or "").strip()
    if not nom_brut or "\x00" in nom_brut:
        return None
    nom = Path(nom_brut.replace("\\", "/")).name
    if not nom or nom.startswith(".") or ":" in nom:
        return None
    if nom in (".", ".."):
        return None
    identifiant = Path(nom).stem
    if not identifiant or identifiant.startswith(".") or ":" in identifiant:
        return None
    if Path(identifiant).name != identifiant:
        return None
    return nom, identifiant


def _chemin_dans_racine(chemin: Path, racine: Path) -> Path | None:
    """Chemin absolu sous racine sans lien sur le trajet, ou None."""
    abs_racine = Path(os.path.abspath(racine))
    abs_chemin = Path(os.path.abspath(chemin))
    try:
        relatif = os.path.relpath(abs_chemin, abs_racine)
    except ValueError:
        return None
    if relatif == "." or relatif.startswith("..") or os.path.isabs(relatif):
        return None
    courant = abs_racine
    for partie in Path(relatif).parts:
        courant = courant / partie
        if _est_lien(courant):
            return None
    return abs_chemin


def _signature_arborescence(chemin: Path) -> tuple[int, int, list[list[Any]]]:
    """Nombre de fichiers, taille et signature sans suivre les liens."""
    fichiers = 0
    taille = 0
    signature: list[list[Any]] = []

    def visiter(courant: Path, relatif: str) -> None:
        nonlocal fichiers, taille
        try:
            st = os.lstat(courant)
        except OSError as exc:
            raise StockageErreur(
                f"Impossible de lire {courant} : {exc}", 500
            ) from exc
        if _est_lien(courant) or stat.S_ISLNK(st.st_mode):
            signature.append([relatif, "lien", st.st_size, st.st_mtime_ns])
            return
        if stat.S_ISDIR(st.st_mode):
            signature.append([relatif, "dossier", 0, st.st_mtime_ns])
            try:
                with os.scandir(courant) as entrees:
                    liste = sorted(entrees, key=lambda e: e.name)
            except OSError as exc:
                raise StockageErreur(
                    f"Impossible de lire {courant} : {exc}", 500
                ) from exc
            for entree in liste:
                chemin_enfant = Path(entree.path)
                nom_relatif = f"{relatif}/{entree.name}" if relatif else entree.name
                visiter(chemin_enfant, nom_relatif)
            return
        fichiers += 1
        taille += st.st_size
        signature.append([relatif, "fichier", st.st_size, st.st_mtime_ns])

    visiter(chemin, "")
    return fichiers, taille, signature


def _dossiers_series_stockage(racine: Path) -> list[Path]:
    """Dossiers de series sous clips/, sans suivre aucun lien."""
    if not racine.is_dir() or _est_lien(racine):
        return []
    trouves: list[Path] = []

    def parcourir(dossier: Path) -> None:
        try:
            with os.scandir(dossier) as entrees:
                liste = sorted(entrees, key=lambda e: e.name)
        except OSError:
            return
        for entree in liste:
            chemin = Path(entree.path)
            if _est_lien(chemin) or entree.is_symlink():
                continue
            if not entree.is_dir(follow_symlinks=False):
                continue
            marqueurs = (
                chemin / "clips.csv",
                chemin / ECHEC_FILENAME,
            )
            if any(m.is_file() and not _est_lien(m) for m in marqueurs):
                trouves.append(chemin)
                continue
            parcourir(chemin)

    parcourir(racine)
    return trouves


def _lire_lignes_clips(
    csv_path: Path,
) -> tuple[list[str], list[dict[str, str]]] | None:
    if not csv_path.is_file() or _est_lien(csv_path):
        return None
    try:
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            lecteur = csv.DictReader(handle)
            fieldnames = list(lecteur.fieldnames or [])
            lignes = [dict(ligne) for ligne in lecteur]
    except (OSError, csv.Error):
        return None
    if not fieldnames:
        return None
    return fieldnames, lignes


def _clips_d_une_serie(
    serie_dir: Path,
    racine: Path,
    vod: str | None,
    store: ChoiceStore,
) -> list[dict[str, Any]]:
    donnees = _lire_lignes_clips(serie_dir / "clips.csv")
    if donnees is None:
        return []
    _, lignes = donnees
    clips: list[dict[str, Any]] = []
    for ligne in lignes:
        if not ligne:
            continue
        resultat_nom = _nom_et_identifiant_clip(ligne.get("nom") or "")
        if resultat_nom is None:
            continue
        _, clip_id = resultat_nom
        debut = _parse_nombre(ligne.get("debut"))
        fin = _parse_nombre(ligne.get("fin"))
        if debut is None or fin is None or fin <= debut or debut < 0:
            continue
        dossier_clip = serie_dir / clip_id
        dossier_verifie = _chemin_dans_racine(dossier_clip, racine)
        if (
            dossier_verifie is None
            or _est_lien(dossier_verifie)
            or not dossier_verifie.is_dir()
        ):
            continue
        cle = clip_key(vod, debut, fin) if vod is not None else None
        choix = store.choix_pour(vod, debut, fin) if vod is not None else None
        clips.append(
            {
                "clip_id": clip_id,
                "dossier": dossier_verifie,
                "cle": cle,
                "choix": choix,
            }
        )
    return clips


def _vod_d_une_serie(serie: str, serie_dir: Path) -> str | None:
    source_path = serie_dir / SOURCE_FILENAME
    if source_path.exists() or _est_lien(source_path):
        return _lire_source_json(serie_dir)
    return serie.split("/", 1)[0]


def _jeton_stockage(type_: str, cle: str) -> str:
    return hashlib.sha256(f"{type_}\0{cle}".encode("utf-8")).hexdigest()[:32]


def _details_series_stockage(
    racine: Path, store: ChoiceStore
) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for serie_dir in _dossiers_series_stockage(racine):
        serie = serie_dir.relative_to(racine).as_posix()
        vod = _vod_d_une_serie(serie, serie_dir)
        clips = _clips_d_une_serie(serie_dir, racine, vod, store)
        details.append(
            {
                "serie": serie,
                "chemin": serie_dir,
                "vod": vod,
                "clips": clips,
                "jeton": _jeton_stockage("dossier", serie),
            }
        )
    return details


def _inventaire_stockage(
    racine_clips: str | Path, store: ChoiceStore
) -> dict[str, Any]:
    racine = Path(racine_clips)
    dossiers: list[dict[str, Any]] = []
    for info in _details_series_stockage(racine, store):
        fichiers, taille, _ = _signature_arborescence(info["chemin"])
        par_dossier: dict[str, dict[str, Any]] = {}
        for clip in info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier.setdefault(
                cle_chemin,
                {"choix": clip["choix"], "clip_id": clip["clip_id"]},
            )
        choix = [valeur["choix"] for valeur in par_dossier.values()]
        dossiers.append(
            {
                "jeton": info["jeton"],
                "serie": info["serie"],
                "chemin": str(info["chemin"]),
                "taille": taille,
                "fichiers": fichiers,
                "clips": len(par_dossier),
                "clips_jeter": sum(1 for c in choix if c == "jeter"),
                "clips_garder": sum(1 for c in choix if c == "garder"),
                "clips_non_tries": sum(1 for c in choix if c is None),
            }
        )
    dossiers.sort(key=lambda element: element["serie"])
    return {
        "dossiers": dossiers,
        "total_taille": sum(d["taille"] for d in dossiers),
        "total_fichiers": sum(d["fichiers"] for d in dossiers),
    }


def _verifier_cible_suppression(chemin: Path, racine: Path) -> Path:
    cible = _chemin_dans_racine(chemin, racine)
    if cible is None:
        raise StockageErreur(
            "Suppression refusee : element hors du dossier clips ou lien detecte.",
            403,
        )
    if not cible.is_dir() or _est_lien(cible):
        raise StockageErreur(
            "Suppression refusee : dossier introuvable ou lien detecte.", 409
        )
    return cible


def _verifier_csv_lisibles(infos: list[dict[str, Any]]) -> None:
    for info in infos:
        csv_path = info["chemin"] / "clips.csv"
        if not csv_path.exists() and not _est_lien(csv_path):
            continue
        if _lire_lignes_clips(csv_path) is None:
            raise StockageErreur(
                f"Suppression refusee : clips.csv illisible dans {info['serie']}.",
                409,
            )


def _construire_plan_suppression(
    action: Any,
    jeton: Any,
    racine_clips: Path,
    store: ChoiceStore,
) -> dict[str, Any]:
    if action not in ("dossier", "clips_jetes"):
        raise StockageErreur("Action inconnue.", 400)
    if not isinstance(jeton, str) or not jeton.strip():
        raise StockageErreur("Jeton manquant.", 400)
    racine = Path(racine_clips)
    infos = _details_series_stockage(racine, store)
    source_info = next((i for i in infos if i["jeton"] == jeton), None)
    if source_info is None:
        raise StockageErreur("Element inconnu du serveur.", 404)

    cibles: list[Path] = []
    signatures: list[list[list[Any]]] = []
    noms: list[str] = []
    clips_garder: list[str] = []
    clips_garder_conserves: list[str] = []
    clips_non_tries = 0
    clips_non_tries_conserves = 0
    csv_modifs: list[dict[str, Any]] = []
    empreinte: dict[str, Any] = {
        "action": action,
        "jeton": jeton,
        "cibles": [],
        "csv": [],
        "noms": [],
        "clips_garder": [],
        "clips_garder_conserves": [],
        "clips_non_tries": 0,
        "clips_non_tries_conserves": 0,
    }

    if action == "dossier":
        cible = _verifier_cible_suppression(source_info["chemin"], racine)
        total_fichiers, total_taille, signature = _signature_arborescence(
            cible
        )
        if any(entree[1] == "lien" for entree in signature):
            raise StockageErreur(
                "Suppression refusee : un lien symbolique ou une jonction est present dans ce dossier.",
                409,
            )
        par_dossier: dict[str, dict[str, Any]] = {}
        for clip in source_info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier.setdefault(cle_chemin, clip)
        for clip in par_dossier.values():
            nom_clip = f"{source_info['serie']}/{clip['clip_id']}"
            if clip["choix"] == "garder":
                clips_garder.append(nom_clip)
            elif clip["choix"] is None:
                clips_non_tries += 1
        clips_garder = sorted(set(clips_garder))
        cibles = [cible]
        signatures = [signature]
        noms = [source_info["serie"]]
        empreinte["cibles"].append(
            [str(cible), signature, len(par_dossier)]
        )
        titre = "Supprimer ce dossier"
        nombre_clips = len(par_dossier)
    else:
        _verifier_csv_lisibles(infos)
        par_dossier_source: dict[str, dict[str, Any]] = {}
        for clip in source_info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier_source.setdefault(cle_chemin, clip)
        for clip in par_dossier_source.values():
            nom_clip = f"{source_info['serie']}/{clip['clip_id']}"
            if clip["choix"] == "garder":
                clips_garder_conserves.append(nom_clip)
            elif clip["choix"] is None:
                clips_non_tries_conserves += 1
        clips_garder_conserves = sorted(set(clips_garder_conserves))

        cles_jeter = {
            clip["cle"]
            for clip in source_info["clips"]
            if clip["cle"] is not None and clip["choix"] == "jeter"
        }
        if not cles_jeter:
            raise StockageErreur(
                "Aucun clip jete dans ce dossier : rien a supprimer.", 409
            )
        cibles_uniques: dict[str, tuple[str, str, Path]] = {}
        for info in infos:
            for clip in info["clips"]:
                if clip["cle"] not in cles_jeter:
                    continue
                cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
                cibles_uniques.setdefault(
                    cle_chemin,
                    (info["serie"], clip["clip_id"], clip["dossier"]),
                )
        if not cibles_uniques:
            raise StockageErreur("Aucun clip jete a supprimer.", 409)
        cibles_ordonnees = sorted(
            cibles_uniques.values(), key=lambda element: (element[0], element[1])
        )
        total_fichiers = 0
        total_taille = 0
        for serie, clip_id, dossier_clip in cibles_ordonnees:
            cible = _verifier_cible_suppression(dossier_clip, racine)
            fichiers_cible, taille_cible, signature = _signature_arborescence(
                cible
            )
            if any(entree[1] == "lien" for entree in signature):
                raise StockageErreur(
                    "Suppression refusee : un lien symbolique ou une jonction est present dans un clip.",
                    409,
                )
            cibles.append(cible)
            signatures.append(signature)
            noms.append(f"{serie}/{clip_id}")
            total_fichiers += fichiers_cible
            total_taille += taille_cible
            empreinte["cibles"].append([str(cible), signature])

        cibles_abs = {
            os.path.normcase(os.path.abspath(cible)) for cible in cibles
        }
        retires_globaux: set[str] = set()
        for info in infos:
            csv_path = info["chemin"] / "clips.csv"
            donnees_csv = _lire_lignes_clips(csv_path)
            if donnees_csv is None:
                if csv_path.exists() or _est_lien(csv_path):
                    raise StockageErreur(
                        f"Suppression refusee : clips.csv illisible dans {info['serie']}.",
                        409,
                    )
                continue
            fieldnames, lignes = donnees_csv
            lignes_restantes: list[dict[str, str]] = []
            retires_series: set[str] = set()
            for ligne in lignes:
                resultat_nom = _nom_et_identifiant_clip(
                    ligne.get("nom") or ""
                )
                if resultat_nom is not None:
                    _, clip_id = resultat_nom
                    dossier_clip = info["chemin"] / clip_id
                    cle_chemin = os.path.normcase(
                        os.path.abspath(dossier_clip)
                    )
                    if cle_chemin in cibles_abs:
                        retires_series.add(cle_chemin)
                        retires_globaux.add(cle_chemin)
                        continue
                lignes_restantes.append(ligne)
            if retires_series:
                try:
                    octets_origine = csv_path.read_bytes()
                except OSError as exc:
                    raise StockageErreur(
                        f"Lecture de {csv_path} impossible : {exc}", 500
                    ) from exc
                empreinte_csv = hashlib.sha256(octets_origine).hexdigest()
                csv_modifs.append(
                    {
                        "chemin": csv_path,
                        "fieldnames": fieldnames,
                        "lignes": lignes_restantes,
                        "sha256_origine": empreinte_csv,
                    }
                )
                empreinte["csv"].append([str(csv_path), empreinte_csv])
        if retires_globaux != cibles_abs:
            raise StockageErreur(
                "Suppression refusee : clips.csv ne correspond plus aux clips cibles.",
                409,
            )
        titre = "Supprimer les clips jetés"
        nombre_clips = len(cibles)

    empreinte["noms"] = noms
    empreinte["clips_garder"] = clips_garder
    empreinte["clips_garder_conserves"] = clips_garder_conserves
    empreinte["clips_non_tries"] = clips_non_tries
    empreinte["clips_non_tries_conserves"] = clips_non_tries_conserves
    jeton_apercu = hashlib.sha256(
        json.dumps(empreinte, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "action": action,
        "jeton": jeton,
        "titre": titre,
        "noms": noms,
        "clips": nombre_clips,
        "clips_garder": clips_garder,
        "clips_garder_conserves": clips_garder_conserves,
        "clips_non_tries": clips_non_tries,
        "clips_non_tries_conserves": clips_non_tries_conserves,
        "fichiers": total_fichiers,
        "taille": total_taille,
        "irreversible": True,
        "jeton_apercu": jeton_apercu,
        "racine": racine,
        "cibles": cibles,
        "signatures": signatures,
        "csv_modifs": csv_modifs,
    }


def _apercu_public(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": plan["action"],
        "titre": plan["titre"],
        "noms": plan["noms"],
        "clips": plan["clips"],
        "clips_garder": plan["clips_garder"],
        "clips_garder_conserves": plan["clips_garder_conserves"],
        "clips_non_tries": plan["clips_non_tries"],
        "clips_non_tries_conserves": plan["clips_non_tries_conserves"],
        "fichiers": plan["fichiers"],
        "taille": plan["taille"],
        "irreversible": plan["irreversible"],
        "jeton_apercu": plan["jeton_apercu"],
    }


def _supprimer_dossier_sans_suivre(chemin: Path) -> None:
    with os.scandir(chemin) as entrees:
        liste = list(entrees)
    for entree in liste:
        enfant = Path(entree.path)
        if _est_lien(enfant) or entree.is_symlink():
            raise StockageErreur(
                "Suppression interrompue : lien detecte.", 409
            )
        if entree.is_dir(follow_symlinks=False):
            _supprimer_dossier_sans_suivre(enfant)
        else:
            os.unlink(enfant)
    os.rmdir(chemin)


def _nettoyer_temporaires(temporaires: list[tuple[Path, Path]]) -> None:
    for temporaire, _ in temporaires:
        try:
            if temporaire.exists():
                os.unlink(temporaire)
        except OSError:
            pass


def _preparer_reecriture_csv(modif: dict[str, Any]) -> Path:
    chemin = modif["chemin"]
    try:
        octets = chemin.read_bytes()
    except OSError as exc:
        raise StockageErreur(
            f"Lecture de {chemin} impossible : {exc}", 500
        ) from exc
    if hashlib.sha256(octets).hexdigest() != modif["sha256_origine"]:
        raise StockageErreur(
            "clips.csv a change depuis la confirmation. Relance la suppression.",
            409,
        )
    try:
        descripteur, nom = tempfile.mkstemp(
            prefix=chemin.name + ".", suffix=".tmp", dir=str(chemin.parent)
        )
    except OSError as exc:
        raise StockageErreur(
            f"Preparation de la mise a jour de clips.csv impossible : {exc}",
            500,
        ) from exc
    temporaire = Path(nom)
    try:
        with os.fdopen(
            descripteur, "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=modif["fieldnames"],
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            for ligne in modif["lignes"]:
                writer.writerow(
                    {cle: ligne.get(cle, "") for cle in modif["fieldnames"]}
                )
    except Exception as exc:
        try:
            os.unlink(temporaire)
        except OSError:
            pass
        raise StockageErreur(
            f"Preparation de la mise a jour de clips.csv impossible : {exc}",
            500,
        ) from exc
    return temporaire


def _executer_suppression(plan: dict[str, Any]) -> dict[str, Any]:
    for cible, attendue in zip(plan["cibles"], plan["signatures"]):
        verifiee = _verifier_cible_suppression(cible, plan["racine"])
        _, _, signature = _signature_arborescence(verifiee)
        if signature != attendue:
            raise StockageErreur(
                "Le contenu a change depuis la confirmation. Relance la suppression.",
                409,
            )
    temporaires: list[tuple[Path, Path]] = []
    try:
        for modif in plan["csv_modifs"]:
            temporaire = _preparer_reecriture_csv(modif)
            temporaires.append((temporaire, modif["chemin"]))
    except Exception:
        _nettoyer_temporaires(temporaires)
        raise
    try:
        for cible in plan["cibles"]:
            verifiee = _verifier_cible_suppression(cible, plan["racine"])
            _supprimer_dossier_sans_suivre(verifiee)
    except StockageErreur:
        _nettoyer_temporaires(temporaires)
        raise
    except OSError as exc:
        _nettoyer_temporaires(temporaires)
        raise StockageErreur(f"Suppression impossible : {exc}", 500) from exc
    try:
        for temporaire, destination in temporaires:
            os.replace(temporaire, destination)
    except OSError as exc:
        _nettoyer_temporaires(temporaires)
        raise StockageErreur(
            f"Mise a jour de clips.csv impossible : {exc}", 500
        ) from exc
    return {
        "ok": True,
        "action": plan["action"],
        "titre": plan["titre"],
        "clips": plan["clips"],
        "fichiers": plan["fichiers"],
        "taille": plan["taille"],
        "message": (
            f"{plan['clips']} clip(s) supprime(s) definitivement "
            f"({plan['fichiers']} fichier(s), {plan['taille']} octets)."
        ),
    }


def parse_srt_cues(texte: str) -> list[dict[str, Any]]:
    """Transforme un SRT en liste ``{debut, fin, texte}`` en secondes."""
    cues: list[dict[str, Any]] = []
    for bloc in re.split(r"\r?\n\s*\r?\n", texte.strip()):
        lignes = bloc.splitlines()
        index_timecode = next(
            (i for i, ligne in enumerate(lignes) if "-->" in ligne), None
        )
        if index_timecode is None:
            continue
        match = _TIMECODE_RE.search(lignes[index_timecode])
        if not match:
            continue
        valeurs = [int(valeur) for valeur in match.groups()]
        debut = (
            valeurs[0] * 3600
            + valeurs[1] * 60
            + valeurs[2]
            + valeurs[3] / (10 ** len(match.group(4)))
        )
        fin = (
            valeurs[4] * 3600
            + valeurs[5] * 60
            + valeurs[6]
            + valeurs[7] / (10 ** len(match.group(8)))
        )
        contenu = "\n".join(lignes[index_timecode + 1 :]).strip()
        if not contenu or fin <= debut:
            continue
        cues.append(
            {
                "debut": round(debut, 3),
                "fin": round(fin, 3),
                "texte": contenu,
            }
        )
    cues.sort(key=lambda cue: (cue["debut"], cue["fin"]))
    return cues


class ChoiceStore:
    """Choix garder/jeter persistes dans un CSV, cle (vod, debut, fin)."""

    def __init__(self, chemin: str | Path) -> None:
        self.path = Path(chemin)
        self._verrou = threading.Lock()
        self._choix: dict[str, dict[str, Any]] = {}
        self._charger()

    def _charger(self) -> None:
        if not self.path.is_file():
            return
        try:
            with self.path.open(encoding="utf-8-sig", newline="") as handle:
                lecteur = csv.DictReader(handle)
                if not lecteur.fieldnames:
                    return
                for ligne in lecteur:
                    if not ligne:
                        continue
                    vod = (ligne.get("vod") or "").strip()
                    choix = (ligne.get("choix") or "").strip().lower()
                    debut = _parse_nombre(ligne.get("debut"))
                    fin = _parse_nombre(ligne.get("fin"))
                    if (
                        not vod
                        or debut is None
                        or fin is None
                        or fin <= debut
                        or debut < 0
                        or choix not in CHOIX_AUTORISES
                    ):
                        continue
                    entree = {
                        "vod": vod,
                        "debut": round(debut, 3),
                        "fin": round(fin, 3),
                        "choix": choix,
                        "horodatage": (ligne.get("horodatage") or "").strip(),
                    }
                    self._choix[clip_key(vod, debut, fin)] = entree
        except (OSError, csv.Error):
            return

    def get(self, vod: str, debut: float, fin: float) -> dict[str, Any] | None:
        entree = self._choix.get(clip_key(vod, debut, fin))
        return dict(entree) if entree is not None else None

    def choix_pour(self, vod: str, debut: float, fin: float) -> str | None:
        entree = self.get(vod, debut, fin)
        return entree["choix"] if entree is not None else None

    def set(self, vod: str, debut: float, fin: float, choix: str) -> dict[str, Any]:
        if choix not in CHOIX_AUTORISES:
            raise ValueError(f"choix invalide : {choix!r}")
        entree = {
            "vod": vod,
            "debut": round(float(debut), 3),
            "fin": round(float(fin), 3),
            "choix": choix,
            "horodatage": datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            ),
        }
        with self._verrou:
            self._choix[clip_key(vod, debut, fin)] = entree
            self._sauvegarder()
        return dict(entree)

    def _sauvegarder(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporaire = self.path.with_name(self.path.name + ".tmp")
        with temporaire.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(CHAMPS_CHOIX)
            for entree in sorted(
                self._choix.values(),
                key=lambda e: (e["vod"], e["debut"], e["fin"]),
            ):
                writer.writerow(
                    [
                        entree["vod"],
                        f"{entree['debut']:.3f}",
                        f"{entree['fin']:.3f}",
                        entree["choix"],
                        entree["horodatage"],
                    ]
                )
        os.replace(temporaire, self.path)


def create_app(
    clips_dir: str | Path = "clips",
    choix_csv: str | Path = "choix.csv",
    dossier_youtube: Path | None = None,
) -> Flask:
    """Cree l'application Flask locale (sans analyse ni appel externe)."""
    app = Flask(__name__)
    racine_clips = Path(clips_dir)
    store = ChoiceStore(choix_csv)
    # A cote de choix.csv : une instance de test garde ses propres reglages.
    parametres = Parametres(Path(choix_csv).resolve().parent / "parametres")
    manager = GenerationManager(racine_clips, parametres=parametres)
    file_export = export.FileExport(parametres)
    connexion_youtube = youtube.Connexion(dossier_youtube)
    envois = envoi_youtube.Envois(connexion_youtube)
    # Une seule demande à l'IA à la fois : elle occupe la carte graphique.
    verrou_titres = threading.Lock()
    app.config["CLIPS_DIR"] = str(racine_clips)
    app.config["CHOIX_CSV"] = str(Path(choix_csv))
    app.extensions["choice_store"] = store
    app.extensions["generation_manager"] = manager
    app.extensions["file_export"] = file_export
    app.extensions["envois"] = envois

    @app.context_processor
    def injecter_nom() -> dict[str, str]:
        return {"nom_application": NOM_APPLICATION}

    @app.before_request
    def verifier_origine():
        if not _hote_local(request.host):
            abort(403)
        origine = request.headers.get("Origin")
        if origine is not None and not _url_locale(origine, request.host):
            abort(403)
        referer = request.headers.get("Referer")
        if referer is not None and not _url_locale(referer, request.host):
            abort(403)
        if request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site":
            abort(403)

    def trouver_clip(vod: str, debut: float, fin: float) -> ClipEntry | None:
        cle = clip_key(vod, debut, fin)
        for clip in discover_clips(racine_clips):
            if clip.cle == cle:
                return clip
        return None

    def url_video(clip: ClipEntry) -> str:
        return url_for(
            "media_clip",
            vod=clip.vod,
            debut=f"{clip.debut:.3f}",
            fin=f"{clip.fin:.3f}",
        )

    def url_sous_titres(clip: ClipEntry) -> str:
        return url_for(
            "sous_titres_clip",
            vod=clip.vod,
            debut=f"{clip.debut:.3f}",
            fin=f"{clip.fin:.3f}",
        )

    @app.get("/")
    def accueil() -> str:
        return render_template("interface.html")

    @app.get("/nouvelle-vod")
    def page_nouvelle_vod() -> str:
        return render_template(
            "nouvelle_vod.html", decoupe=parametres.lire()["decoupe"]
        )

    @app.get("/export")
    def page_export() -> str:
        return render_template("export.html")

    @app.get("/stockage")
    def page_stockage() -> str:
        return render_template("stockage.html")

    @app.get("/parametres")
    def page_parametres() -> str:
        return render_template("parametres.html", defauts=DEFAUTS)

    def _erreur_youtube(exc: Exception, code: int = 502):
        return jsonify({**connexion_youtube.etat(), "erreur": str(exc)}), code

    @app.get("/api/youtube")
    def api_youtube():
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/identifiants")
    def api_youtube_identifiants():
        if (request.content_length or 0) > youtube.TAILLE_IDENTIFIANTS_MAX:
            return _erreur_youtube(ValueError("Ce fichier est trop gros."), 413)
        try:
            connexion_youtube.enregistrer_identifiants(request.get_data())
        except ValueError as exc:
            return _erreur_youtube(exc, 400)
        except OSError:
            return _erreur_youtube(OSError("Enregistrement impossible."), 500)
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/connexion")
    def api_youtube_connexion():
        try:
            url = connexion_youtube.demarrer()
        except youtube.YouTubeErreur as exc:
            return _erreur_youtube(exc, 409)
        return jsonify({**connexion_youtube.etat(), "url": url})

    @app.post("/api/youtube/annuler")
    def api_youtube_annuler():
        connexion_youtube.annuler()
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/verifier")
    def api_youtube_verifier():
        try:
            connexion_youtube.verifier()
        except youtube.YouTubeErreur:
            pass  # L'erreur et l'état à jour sont dans la réponse.
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/deconnexion")
    def api_youtube_deconnexion():
        confirme = connexion_youtube.deconnecter()
        avertissement = None if confirme else (
            "Déconnecté ici, mais Google n'a pas confirmé. Tu peux aussi retirer "
            "l'accès dans les paramètres de ton compte Google."
        )
        return jsonify({**connexion_youtube.etat(), "avertissement": avertissement})

    def _reponse_parametres(reglages: dict[str, Any]):
        logo = None
        if parametres.logo.is_file():
            # La version change avec le fichier : l'apercu n'est jamais perime.
            version = parametres.logo.stat().st_mtime_ns
            logo = url_for("api_parametres_logo", v=version)
        return jsonify({**reglages, "logo": logo})

    @app.get("/api/parametres")
    def api_parametres():
        return _reponse_parametres(parametres.lire())

    @app.post("/api/parametres")
    def api_parametres_enregistrer():
        try:
            reglages = parametres.enregistrer(request.get_json(silent=True))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError as exc:
            return jsonify({"erreur": f"Enregistrement impossible : {exc}"}), 500
        return _reponse_parametres(reglages)

    @app.get("/api/parametres/logo")
    def api_parametres_logo():
        if not parametres.logo.is_file():
            abort(404)
        return send_file(parametres.logo.resolve(), mimetype="image/png")

    @app.post("/api/parametres/logo")
    def api_parametres_logo_enregistrer():
        if (request.content_length or 0) > TAILLE_LOGO_MAX:
            return jsonify({"erreur": "image trop lourde (10 Mo au plus)"}), 413
        try:
            parametres.enregistrer_logo(request.get_data())
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Logo non enregistré : {exc}"}), 500
        return _reponse_parametres(parametres.lire())

    @app.post("/api/parametres/logo/retirer")
    def api_parametres_logo_retirer():
        try:
            reglages = parametres.retirer_logo()
        except OSError as exc:
            return jsonify({"erreur": f"Logo non retiré : {exc}"}), 500
        return _reponse_parametres(reglages)

    @app.get("/api/musiques")
    def api_musiques():
        return jsonify({"musiques": parametres.liste_musiques()})

    @app.post("/api/musiques/<nom>")
    def api_musiques_ajouter(nom: str):
        if (request.content_length or 0) > TAILLE_MUSIQUE_MAX:
            return jsonify({"erreur": "musique trop lourde (50 Mo au plus)"}), 413
        try:
            ajoutee = parametres.ajouter_musique(nom, request.get_data())
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Musique non enregistrée : {exc}"}), 500
        return jsonify({"musiques": parametres.liste_musiques(), "ajoutee": ajoutee})

    @app.get("/media-musique/<nom>")
    def media_musique(nom: str):
        if nom not in parametres.liste_musiques():
            abort(404)
        return send_file((parametres.musiques / nom).resolve(), conditional=True)

    def _corps_json_stockage() -> dict[str, Any]:
        donnees = request.get_json(silent=True)
        if not isinstance(donnees, dict):
            raise StockageErreur("corps JSON attendu", 400)
        return donnees

    @app.get("/api/stockage")
    def api_stockage():
        try:
            inventaire = _inventaire_stockage(racine_clips, store)
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        inventaire["analyse_en_cours"] = manager.est_en_cours()
        return jsonify(inventaire)

    @app.post("/api/stockage/apercu")
    def api_stockage_apercu():
        try:
            donnees = _corps_json_stockage()
            action = donnees.get("action")
            jeton = donnees.get("jeton")
            if not isinstance(action, str) or not isinstance(jeton, str):
                raise StockageErreur("action et jeton requis", 400)
            plan = manager.executer_si_inactive(
                lambda: file_export.executer_si_inactive(
                    lambda: envois.executer_si_inactif(
                        lambda: _construire_plan_suppression(
                            action, jeton, racine_clips, store
                        )
                    )
                )
            )
        except (
            GenerationOccupee,
            export.ExportOccupe,
            envoi_youtube.EnvoiRefuse,
        ) as exc:
            return jsonify({"erreur": str(exc)}), 409
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        return jsonify(_apercu_public(plan))

    @app.post("/api/stockage/supprimer")
    def api_stockage_supprimer():
        try:
            donnees = _corps_json_stockage()
            action = donnees.get("action")
            jeton = donnees.get("jeton")
            jeton_apercu = donnees.get("jeton_apercu")
            if (
                not isinstance(action, str)
                or not isinstance(jeton, str)
                or not isinstance(jeton_apercu, str)
                or not jeton_apercu
            ):
                raise StockageErreur(
                    "action, jeton et jeton_apercu requis", 400
                )

            def executer() -> dict[str, Any]:
                plan = _construire_plan_suppression(
                    action, jeton, racine_clips, store
                )
                if plan["jeton_apercu"] != jeton_apercu:
                    raise StockageErreur(
                        "Le contenu a change depuis la confirmation. "
                        "Relance la suppression.",
                        409,
                    )
                return _executer_suppression(plan)

            resultat = manager.executer_si_inactive(
                lambda: file_export.executer_si_inactive(
                    lambda: envois.executer_si_inactif(executer)
                )
            )
        except (
            GenerationOccupee,
            export.ExportOccupe,
            envoi_youtube.EnvoiRefuse,
        ) as exc:
            return jsonify({"erreur": str(exc)}), 409
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        return jsonify(resultat)

    @app.post("/api/nouvelle-vod/parcourir")
    def api_nouvelle_vod_parcourir():
        try:
            chemin = ouvrir_dialogue_vod()
        except Exception as exc:
            return jsonify({"erreur": f"Dialogue indisponible : {exc}"}), 503
        return jsonify({"chemin": chemin})

    @app.post("/api/nouvelle-vod/generer")
    def api_nouvelle_vod_generer():
        donnees = request.get_json(silent=True)
        try:
            etat = manager.lancer(*_valider_generation(donnees))
        except GenerationOccupee as exc:
            return jsonify({"erreur": str(exc)}), 409
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        return jsonify(etat)

    @app.get("/api/nouvelle-vod/etat")
    def api_nouvelle_vod_etat():
        return jsonify(manager.etat())

    @app.get("/api/clips")
    def api_clips():
        clips = discover_clips(racine_clips)
        elements: list[dict[str, Any]] = []
        tries = 0
        for clip in clips:
            choix = store.choix_pour(clip.vod, clip.debut, clip.fin)
            if choix is not None:
                tries += 1
            elements.append(
                {
                    "vod": clip.vod,
                    "serie": clip.serie,
                    "clip": clip.clip,
                    "debut": clip.debut,
                    "fin": clip.fin,
                    "pic": clip.pic,
                    "score": clip.score,
                    "choix": choix,
                    "video_url": url_video(clip),
                    "sous_titres_url": url_sous_titres(clip),
                }
            )
        return jsonify(
            {"clips": elements, "tries": tries, "total": len(elements)}
        )

    @app.get("/media/<vod>/<debut>/<fin>")
    def media_clip(vod: str, debut: str, fin: str):
        debut_val = _parse_nombre(debut)
        fin_val = _parse_nombre(fin)
        if debut_val is None or fin_val is None:
            abort(404)
        clip = trouver_clip(vod, debut_val, fin_val)
        if clip is None:
            abort(404)
        reponse = send_file(
            clip.video, mimetype="video/mp4", conditional=True
        )
        reponse.headers["Accept-Ranges"] = "bytes"
        return reponse

    @app.get("/api/clips/<vod>/<debut>/<fin>/sous-titres")
    def sous_titres_clip(vod: str, debut: str, fin: str):
        debut_val = _parse_nombre(debut)
        fin_val = _parse_nombre(fin)
        if debut_val is None or fin_val is None:
            abort(404)
        clip = trouver_clip(vod, debut_val, fin_val)
        if clip is None:
            abort(404)
        cues: list[dict[str, Any]] = []
        if clip.srt.is_file():
            try:
                cues = parse_srt_cues(
                    clip.srt.read_text(encoding="utf-8-sig")
                )
            except OSError:
                cues = []
        return jsonify({"cues": cues})

    def clip_demande(vod: str, debut: str, fin: str) -> ClipEntry:
        debut_val, fin_val = _parse_nombre(debut), _parse_nombre(fin)
        if debut_val is None or fin_val is None:
            abort(404)
        clip = trouver_clip(vod, debut_val, fin_val)
        if clip is None:
            abort(404)
        return clip

    def etat_export(clip: ClipEntry) -> dict[str, Any]:
        def url(route: str, **valeurs: Any) -> str:
            return url_for(
                route,
                vod=clip.vod,
                debut=f"{clip.debut:.3f}",
                fin=f"{clip.fin:.3f}",
                **valeurs,
            )

        etat = file_export.etat(clip.cle, clip.video)
        version = etat.pop("version")
        return {
            "vod": clip.vod,
            "serie": clip.serie,
            "clip": clip.clip,
            "debut": clip.debut,
            "fin": clip.fin,
            **etat,
            "source_url": url_video(clip),
            "montage_url": url("api_export_montage"),
            "creer_url": url("api_export_creer"),
            "youtube_url": url("api_export_youtube"),
            "youtube": envois.etat(clip.cle, clip.video, version),
            "vertical_url": (
                url("media_vertical", v=version) if version is not None else None
            ),
        }

    def clips_gardes() -> list[ClipEntry]:
        return [
            clip
            for clip in discover_clips(racine_clips)
            if store.choix_pour(clip.vod, clip.debut, clip.fin) == "garder"
        ]

    @app.get("/api/export")
    def api_export():
        return jsonify(
            {
                "clips": [etat_export(clip) for clip in clips_gardes()],
                "youtube_connecte": connexion_youtube.etat()["connecte"],
            }
        )

    @app.post("/api/export/manquantes")
    def api_export_manquantes():
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        toutes = request.args.get("toutes") == "1"
        nombre = 0
        for clip in clips_gardes():
            etat = file_export.etat(clip.cle, clip.video)["etat"]
            if etat in export.A_CREER or (toutes and etat == "prete"):
                nombre += file_export.ajouter(clip.cle, clip.video)
        return jsonify({"ajoutees": nombre})

    @app.get("/api/export/<vod>/<debut>/<fin>")
    def api_export_montage(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        try:
            donnees = export.montage_pour(
                clip.video, parametres, automatique=request.args.get("automatique") == "1"
            )
        except (MediaError, OSError, ValueError) as exc:
            return jsonify({"erreur": f"Montage impossible : {exc}"}), 500
        return jsonify(donnees)

    @app.put("/api/export/<vod>/<debut>/<fin>")
    def api_export_enregistrer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        try:
            export.enregistrer(clip.video, parametres, request.get_json(silent=True))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Enregistrement impossible : {exc}"}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/creer")
    def api_export_creer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        file_export.ajouter(clip.cle, clip.video)
        return jsonify(etat_export(clip))

    @app.put("/api/export/<vod>/<debut>/<fin>/youtube")
    def api_export_youtube(vod: str, debut: str, fin: str):
        """Garde le titre et la description, sans rien envoyer."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            envois.enregistrer_textes(
                clip.video, donnees.get("titre"), donnees.get("description")
            )
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "Textes non enregistrés."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube")
    def api_export_youtube_envoyer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        if file_export.etat(clip.cle, clip.video)["etat"] != "prete":
            return jsonify({"erreur": "Crée ou refais d'abord la vidéo."}), 409
        try:
            envois.envoyer(
                clip.cle,
                clip.video,
                export.chemin_vertical(clip.video),
                donnees.get("titre"),
                donnees.get("description"),
                renvoyer=donnees.get("renvoyer") is True,
            )
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except envoi_youtube.EnvoiRefuse as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "La vidéo ne peut pas être lue."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube/proposer")
    def api_export_youtube_proposer(vod: str, debut: str, fin: str):
        """Titres et description écrits par l'IA locale ; rien n'est envoyé."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            jeu, contexte = titres_ia.verifier_indications(
                donnees.get("jeu"), donnees.get("contexte")
            )
            envois.enregistrer_indications(clip.video, jeu, contexte)
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "Indications non enregistrées."}), 500
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        if not verrou_titres.acquire(blocking=False):
            return jsonify({"erreur": "L'IA écrit déjà pour un autre clip."}), 409
        try:
            montage = montage_fichier.lire(clip.video, parametres)
            texte = "" if montage is None else titres_ia.paroles(
                montage.captions, montage.montage.coupes
            )
            propositions = titres_ia.proposer(
                clip.video,
                clip.pic - clip.debut,
                clip.fin - clip.debut,
                texte,
                jeu,
                contexte,
            )
        except titres_ia.TitresErreur as exc:
            return jsonify({"erreur": str(exc)}), 502
        finally:
            verrou_titres.release()
        return jsonify({**propositions, "clip": etat_export(clip)})

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube/annuler")
    def api_export_youtube_annuler(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        envois.annuler(clip.cle)
        return jsonify(etat_export(clip))

    @app.get("/media-vertical/<vod>/<debut>/<fin>")
    def media_vertical(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        video = export.chemin_vertical(clip.video)
        try:
            # Lue d'un coup : un fichier resté ouvert empêcherait Windows de le
            # remplacer quand la vidéo est refaite.
            contenu = video.read_bytes()
            date = video.stat().st_mtime
        except OSError:
            abort(404)
        return send_file(
            io.BytesIO(contenu),
            mimetype="video/mp4",
            conditional=True,
            last_modified=date,
            etag=hashlib.sha256(f"{date}-{len(contenu)}".encode()).hexdigest()[:16],
            as_attachment=request.args.get("telecharger") == "1",
            download_name=f"{clip.serie.replace('/', '_')}_{clip.clip}.mp4",
        )

    @app.post("/api/choix")
    def api_choix():
        donnees = request.get_json(silent=True)
        if not isinstance(donnees, dict):
            return jsonify({"erreur": "corps JSON attendu"}), 400
        vod = donnees.get("vod")
        choix = donnees.get("choix")
        debut = _parse_nombre(donnees.get("debut"))
        fin = _parse_nombre(donnees.get("fin"))
        if not isinstance(vod, str) or not vod.strip():
            return jsonify({"erreur": "vod manquante"}), 400
        if choix not in CHOIX_AUTORISES:
            return jsonify({"erreur": "choix invalide"}), 400
        if debut is None or fin is None or fin <= debut or debut < 0:
            return jsonify({"erreur": "bornes invalides"}), 400
        vod = vod.strip()
        clips = discover_clips(racine_clips)
        cle = clip_key(vod, debut, fin)
        if not any(clip.cle == cle for clip in clips):
            return jsonify({"erreur": "clip inconnu"}), 404
        entree = store.set(vod, debut, fin, choix)
        tries = sum(
            1
            for clip in clips
            if store.choix_pour(clip.vod, clip.debut, clip.fin) is not None
        )
        return jsonify(
            {
                "vod": entree["vod"],
                "debut": entree["debut"],
                "fin": entree["fin"],
                "choix": entree["choix"],
                "horodatage": entree["horodatage"],
                "tries": tries,
                "total": len(clips),
            }
        )

    return app


def _port_valide(texte: str) -> int:
    try:
        port = int(texte)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"port invalide : {texte!r}"
        ) from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("le port doit etre entre 1 et 65535")
    return port


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Interface web locale de tri des clips (ecoute sur 127.0.0.1)."
        )
    )
    parser.add_argument(
        "--clips",
        default="clips",
        metavar="DOSSIER",
        help="dossier racine des clips (clips par defaut)",
    )
    parser.add_argument(
        "--choix",
        default="choix.csv",
        metavar="FICHIER",
        help="CSV des choix, a la racine du projet (choix.csv par defaut)",
    )
    parser.add_argument(
        "--port",
        type=_port_valide,
        default=PORT_DEFAUT,
        metavar="PORT",
        help="port local d'ecoute (5000 par defaut)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    app = create_app(args.clips, args.choix)
    print(
        f"Interface locale : http://{HOST}:{args.port} "
        "(Ctrl+C pour arreter)"
    )
    app.run(host=HOST, port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
