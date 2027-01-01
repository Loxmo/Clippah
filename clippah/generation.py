"""Analyse d'une nouvelle VOD : lance ``clips.py``, puis range, transcrit et monte."""

from __future__ import annotations

from collections.abc import Callable
import contextlib
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Any

import avancement
from bibliotheque import (
    CLE_SANS_SOUS_TITRES,
    CLE_TIKTOK,
    CLE_TWITCH,
    CLE_YOUTUBE,
    ECHEC_FILENAME,
    MOIS,
    SOURCE_FILENAME,
    _est_sous,
    _lire_source_donnees,
    identifiant_source,
    info_source_vod,
)
from commun import format_mmss, noms_des_clips
import envoi_youtube
from media import (
    cut_clip,
    encodeur_verifie,
    find_ffmpeg_tools,
    probe_media,
)
from parametres import DEFAUTS, DEUX_MONETISATIONS, Parametres
import transcription
import twitch

LIENS_MAX = 20
# Un clip Twitch dure une minute au plus ; un fichier du PC peut être un peu plus long.
DUREE_MAX_IMPORT = 180.0
VIDEOS = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v")

_MMSS_RE = re.compile(r"^\s*(\d+):([0-5]\d)\s*$")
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


class GenerationOccupee(RuntimeError):
    """Une analyse clips.py est deja en cours."""


def parse_mmss(valeur: str, nom: str = "valeur") -> float:
    """Convertit un texte mm:ss en secondes (meme format que clips.py)."""
    if not isinstance(valeur, str):
        raise ValueError(f"{nom} doit etre au format mm:ss")
    match = _MMSS_RE.match(valeur)
    if not match:
        raise ValueError(f"{nom} doit etre au format mm:ss (secondes 00-59)")
    return float(int(match.group(1)) * 60 + int(match.group(2)))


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
    for nom in noms_des_clips(csv_path):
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
        garder: Callable[[str, float, float], Any] | None = None,
    ) -> None:
        self.racine = Path(clips_dir)
        # Range un clip importé avec les clips gardés, sans passer par Tri.
        self._garder = garder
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
            "sans_sous_titres": False,
            "importation": False,
            "avertissement": "",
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
                if champs.get("sans_sous_titres"):
                    # Seuls les sous-titres manquent : tout le reste est fait.
                    self._suivi.terminer()
                else:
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
        youtube: bool = False,
        tiktok: bool = False,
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
            format_mmss(debut),
        ]
        if fin is not None:
            commande.extend(["--fin", format_mmss(fin)])
        if repartir:
            commande.append("--repartir")
        if accroche:
            commande.append("--accroche")
        decoupe = self.parametres.lire()["decoupe"]
        decoupe["duree"] = self.parametres.duree_clip(youtube, tiktok)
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
        youtube: bool = False,
        tiktok: bool = False,
    ) -> dict[str, Any]:
        info = info_source_vod(vod)
        info[CLE_YOUTUBE] = youtube
        info[CLE_TIKTOK] = tiktok
        with self._verrou:
            if self._etat["etat"] == "en_cours":
                raise GenerationOccupee("une analyse est deja en cours")
            dossier = creer_dossier_unique(self.racine, info["chemin"])
            _ecrire_json(dossier / SOURCE_FILENAME, info)
            commande = self._commande(
                info["chemin"], dossier, debut, fin, nombre, repartir, accroche,
                youtube, tiktok,
            )  # fmt: skip
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            env[avancement.VARIABLE] = "1"
            self._suivi = avancement.Suivi(
                nombre,
                texte=accroche and not repartir,
                minutes=None if fin is None else (fin - debut) / 60,
                duree_clip=self.parametres.duree_clip(youtube, tiktok),
            )
            self._etat = {
                "etat": "en_cours",
                "message": "",
                "dossier": str(dossier),
                "vod": info["identifiant"],
                "vod_nom": Path(info["chemin"]).name,
                "clips_prets": False,
                "sans_sous_titres": False,
                "importation": False,
                "avertissement": "",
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
            self._finir(dossier, sortie)
            return
        if sortie:
            message = f"clips.py a echoue (code {code}) : {sortie}"
        else:
            message = f"clips.py a echoue (code {code})."
        _marquer_echec(dossier, message, code)
        self._maj(etat="erreur", message=message, clips_prets=False)

    def _finir(self, dossier: Path, sortie: str) -> None:
        """Transcrit les clips rangés, puis crée leurs vidéos verticales."""
        self._maj(
            etat="en_cours",
            message="Clips prets. Transcription des clips en cours...",
            clips_prets=True,
        )
        self._commencer("transcription")
        echec_texte: str | None = None
        try:
            nombre = transcrire_clips(
                dossier,
                lambda index, total: self._avancer("transcription", index, total),
            )
        except Exception as exc:
            # Les clips restent en place : les vidéos se font sans sous-titres.
            echec_texte = str(exc)
            resume = f"Analyse terminee mais transcription impossible : {exc}"
            with self._verrou:
                if self._suivi:
                    self._suivi.rater("transcription")
        else:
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
        if echec_texte is not None:
            # Dernière ligne du journal : la page la montre comme explication.
            message = f"{message}\n{_conseil_sous_titres(echec_texte, self.etat()['importation'])}"
            self._maj(
                etat="erreur",
                message=message,
                clips_prets=True,
                sans_sous_titres=True,
            )
            return
        self._maj(etat="termine", message=message, clips_prets=True)

    def importer(
        self, elements: list[str], sans_sous_titres: bool = False
    ) -> dict[str, Any]:
        """Récupère des clips déjà faits, puis les prépare comme ceux d'une VOD.

        ``sans_sous_titres`` : ils sont écrits, mais pas incrustés dans les vidéos.
        """
        maintenant = datetime.now()
        with self._verrou:
            if self._etat["etat"] == "en_cours":
                raise GenerationOccupee("une analyse est deja en cours")
            deja = _codes_importes(self.racine)
            nouveaux = [e for e in elements if twitch.code_du_lien(e) not in deja]
            if not nouveaux:
                raise ValueError(
                    "déjà importé : cherche-le dans Export ou dans Tri"
                )
            avertissement = (
                "" if len(nouveaux) == len(elements)
                else f"{len(elements) - len(nouveaux)} clip(s) déjà importé(s), laissé(s) de côté."
            )
            dossier = creer_dossier_unique(
                self.racine, "Clips_Twitch", maintenant=maintenant
            )
            jour = "1er" if maintenant.day == 1 else str(maintenant.day)
            nom = f"Clips Twitch du {jour} {MOIS[maintenant.month - 1]}"
            self._suivi = avancement.Suivi(len(nouveaux), importation=True)
            self._etat = {
                "etat": "en_cours",
                "message": "",
                "dossier": str(dossier),
                "vod": None,
                "vod_nom": nom,
                "clips_prets": False,
                "sans_sous_titres": False,
                "importation": True,
                "avertissement": avertissement,
            }
            threading.Thread(
                target=self._importer,
                args=(nouveaux, dossier, nom, avertissement, sans_sous_titres),
                daemon=True,
            ).start()
            return self._copie()

    def _importer(
        self,
        elements: list[str],
        dossier: Path,
        nom: str,
        avertissement: str,
        sans_sous_titres: bool,
    ) -> None:
        try:
            echecs = self._recuperer(elements, dossier, nom, sans_sous_titres)
        except Exception as exc:
            # Aucun clip utilisable : le dossier, créé à l'instant, est vide.
            with contextlib.suppress(OSError):
                dossier.rmdir()
            self._maj(
                etat="erreur", message=str(exc), clips_prets=False, dossier=None
            )
            return
        if echecs:
            rates = f"{len(echecs)} clip(s) non importé(s) : " + " ; ".join(echecs) + "."
            self._maj(avertissement=f"{avertissement} {rates}".strip())
        self._finir(dossier, "\n".join(echecs))

    def _recuperer(
        self, elements: list[str], dossier: Path, nom: str, sans_sous_titres: bool
    ) -> list[str]:
        """Range les clips dans ``dossier`` ; renvoie les échecs, s'il en reste un bon."""
        tools = find_ffmpeg_tools()
        lignes: list[list[str]] = []
        codes: list[str] = []
        echecs: list[str] = []
        bornes: list[tuple[float, float]] = []
        # Les clips se suivent comme dans une VOD : chacun a ainsi son propre moment.
        debut = 0.0
        with tempfile.TemporaryDirectory(prefix="clips_import_") as temporaire:
            for index, element in enumerate(elements, start=1):
                self._avancer("import", index, len(elements))
                clip_id = f"clip_{len(lignes) + 1:02d}"
                try:
                    code = twitch.code_du_lien(element)
                    if code is None:
                        source, titre, jeu = Path(element), Path(element).stem, ""
                    else:
                        infos = twitch.chercher(code)
                        source = Path(temporaire) / "clip.mp4"
                        twitch.telecharger(infos.adresse, source)
                        titre, jeu = infos.titre, infos.jeu
                    duree = probe_media(source, tools).duration
                    if duree > DUREE_MAX_IMPORT:
                        raise ValueError(
                            f"plus de {DUREE_MAX_IMPORT / 60:g} minutes, "
                            "passe par « Générer des clips »"
                        )
                    video = dossier / clip_id / f"{clip_id}.mp4"
                    # Comme les clips d'une VOD : image et son partent de 0.
                    cut_clip(
                        source, video, 0.0, duree,
                        encoder=lambda: encodeur_verifie(tools).name, tools=tools,
                    )  # fmt: skip
                except (RuntimeError, OSError, ValueError) as exc:
                    with contextlib.suppress(OSError):
                        (dossier / clip_id / f"{clip_id}.mp4").unlink(missing_ok=True)
                        (dossier / clip_id).rmdir()
                    echecs.append(f"{element} ({exc})")
                    continue
                _preremplir(video, titre, jeu)
                fin = round(debut + duree, 3)
                lignes.append(
                    [video.name, f"{debut:.3f}", f"{fin:.3f}", f"{debut:.3f}", "", titre]
                )
                bornes.append((debut, fin))
                if code is not None:
                    codes.append(code)
                debut = fin
        if not lignes:
            raise RuntimeError("Aucun clip importé : " + " ; ".join(echecs))
        source_info: dict[str, Any] = {
            "nom": nom,
            # Pas de VOD d'origine : le dossier sert d'identité.
            "chemin": str(dossier.absolute()),
            "taille": 0,
            "date_ns": dossier.stat().st_mtime_ns,
            CLE_TWITCH: codes,
            CLE_SANS_SOUS_TITRES: sans_sous_titres,
        }
        source_info["identifiant"] = identifiant_source(source_info)
        _ecrire_json(dossier / SOURCE_FILENAME, source_info)
        with (dossier / "clips.csv").open("w", encoding="utf-8", newline="") as fichier:
            ecrivain = csv.writer(fichier, lineterminator="\n")
            ecrivain.writerow(["nom", "debut", "fin", "pic", "score", "titre"])
            ecrivain.writerows(lignes)
        if self._garder is not None:
            try:
                for bas, haut in bornes:
                    self._garder(source_info["identifiant"], bas, haut)
            except OSError as exc:
                # Les clips sont là : ils attendent simplement dans Tri.
                echecs.append(f"choix non enregistré, garde les clips dans Tri ({exc})")
        return echecs


def _codes_importes(racine: Path) -> set[str]:
    """Clips Twitch déjà importés dont la vidéo est toujours là."""
    codes: set[str] = set()
    for fichier in racine.glob(f"*/{SOURCE_FILENAME}"):
        source = _lire_source_donnees(fichier.parent) or {}
        if any(fichier.parent.glob("clip_*/clip_*.mp4")):
            codes.update(c for c in source.get(CLE_TWITCH) or [] if isinstance(c, str))
    return codes


def _preremplir(video: Path, titre: str, jeu: str) -> None:
    """Propose le titre Twitch pour YouTube ; il reste modifiable dans Export."""
    titre = titre.replace("<", "").replace(">", "")[: envoi_youtube.TITRE_MAX].strip()
    try:
        envoi_youtube.preremplir(video, titre, jeu)
    except (OSError, ValueError):
        pass  # Un titre s'écrit aussi à la main.


def _conseil_sous_titres(erreur: str, importation: bool = False) -> str:
    """Ce qui manque et quoi faire quand la transcription a échoué."""
    suite = (
        "supprime ces clips dans Stockage et importe-les à nouveau"
        if importation
        else "génère à nouveau la VOD"
    )
    return (
        "Les vidéos sont prêtes, mais il manque des sous-titres : "
        f"{erreur.rstrip('.')}. Pour en avoir, lance Installer.bat (ou suis "
        f"docs/installation.md), puis {suite}."
    )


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
) -> tuple[str, float, float | None, int, bool, bool, bool, bool]:
    if not isinstance(donnees, dict):
        raise ValueError("corps JSON attendu")
    vod = donnees.get("vod")
    if isinstance(vod, str):
        # Windows met des guillemets avec « Copier en tant que chemin d'accès ».
        vod = vod.strip().strip('"')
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
    youtube = donnees.get("youtube", True)
    if not isinstance(youtube, bool):
        raise ValueError("youtube doit etre un booleen")
    tiktok = donnees.get("tiktok", False)
    if not isinstance(tiktok, bool):
        raise ValueError("tiktok doit etre un booleen")
    if youtube and tiktok:
        raise ValueError(DEUX_MONETISATIONS)
    return vod.strip(), debut, fin, nombre, repartir, accroche, youtube, tiktok


def valider_import(donnees: Any) -> tuple[list[str], bool]:
    """Liens Twitch ou chemins de vidéos, sans doublon, et la case « Sans sous-titres »."""
    texte = donnees.get("liens") if isinstance(donnees, dict) else None
    if not isinstance(texte, str) or not texte.strip():
        raise ValueError("colle au moins un lien de clip Twitch")
    sans_sous_titres = donnees.get("sans_sous_titres", False)
    if not isinstance(sans_sous_titres, bool):
        raise ValueError("choix des sous-titres invalide")
    elements: dict[str, str] = {}
    for ligne in texte.splitlines():
        element = ligne.strip().strip('"').strip()
        if not element:
            continue
        code = twitch.code_du_lien(element)
        if code is None:
            chemin = Path(element)
            if (
                not chemin.is_absolute()
                or chemin.suffix.lower() not in VIDEOS
                or not chemin.is_file()
            ):
                raise ValueError(f"ce n'est pas un lien de clip Twitch : {element[:120]}")
        elements.setdefault(code or os.path.normcase(element), element)
    if len(elements) > LIENS_MAX:
        raise ValueError(f"{LIENS_MAX} clips au plus à la fois")
    return list(elements.values()), sans_sous_titres
