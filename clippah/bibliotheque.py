"""Clips ranges sous ``clips/`` : decouverte, VOD d'origine, sous-titres et choix.

Un choix est identifie par (VOD, debut, fin) en secondes dans la VOD, jamais
par le dossier ni par le nom du clip.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
from typing import Any

from commun import format_hms, lire_clips_csv
from detection import BEFORE_RATIO

CHOIX_AUTORISES = ("garder", "jeter")
LONGUEUR_PHRASE = 80
MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin", "juillet",
    "août", "septembre", "octobre", "novembre", "décembre",
)  # fmt: skip
CHAMPS_CHOIX = ("vod", "debut", "fin", "choix", "horodatage")
SOURCE_FILENAME = "source.json"
# Dans source.json : clips destinés à être monétisés sur YouTube Shorts.
CLE_YOUTUBE = "monetisable_youtube"
# De même pour TikTok, qui demande des vidéos de plus d'une minute.
CLE_TIKTOK = "monetisable_tiktok"
# Dans source.json : codes des clips Twitch importés, au lieu d'une VOD découpée.
CLE_TWITCH = "clips_twitch"
# De même quand ces clips ont déjà des sous-titres dans l'image.
CLE_SANS_SOUS_TITRES = "sans_sous_titres"
# Tous les imports s'affichent ensemble. « : » est interdit dans un nom de dossier
# Windows : ce groupe ne peut pas être confondu avec une vraie série.
GROUPE_TWITCH = ":twitch"
NOM_GROUPE_TWITCH = "Clips Twitch"
ECHEC_FILENAME = "echec.json"
_TIMECODE_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)\s*-->\s*"
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)"
)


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


def _fichiers_clips_csv(racine: Path) -> list[Path]:
    """Tous les ``clips.csv`` sous ``racine``, triés, sans suivre les liens."""
    trouves: list[Path] = []
    dossiers = [str(racine)]
    while dossiers:
        try:
            with os.scandir(dossiers.pop()) as entrees:
                for entree in entrees:
                    if os.path.normcase(entree.name) == "clips.csv":
                        trouves.append(Path(entree.path))
                    if entree.is_dir(follow_symlinks=False):
                        dossiers.append(entree.path)
        except OSError:
            continue
    return sorted(trouves, key=lambda p: p.relative_to(racine).as_posix())


def _serie_en_echec(serie_dir: Path, racine: Path) -> bool:
    """Vrai si la serie ou un dossier parent sous clips/ marque un echec."""
    courant = racine
    for partie in serie_dir.relative_to(racine).parts:
        courant = courant / partie
        if (courant / ECHEC_FILENAME).exists():
            return True
    return False


def _nom_serie(serie: str, source: dict[str, Any] | None) -> str:
    """Nom du fichier de la VOD, ou sa date quand ce nom n'est qu'un numéro."""
    if source is None:
        return serie
    if isinstance(source.get("nom"), str) and source["nom"]:
        return source["nom"]
    nom = Path(str(source["chemin"]).replace("\\", "/")).stem
    # Export Twitch : un long numéro suivi d'un identifiant illisible.
    if not re.match(r"\d{8,}(\D|$)", nom):
        return nom or serie
    try:
        if source.get("date_ns") is not None:
            date = datetime.fromtimestamp(int(source["date_ns"]) // 10**9)
        else:
            date = datetime.fromisoformat(str(source["date"])).astimezone()
    except (ValueError, TypeError, OverflowError, OSError):
        return nom
    jour = "1er" if date.day == 1 else str(date.day)
    annee = "" if date.year == datetime.now().year else f" {date.year}"
    return f"VOD du {jour} {MOIS[date.month - 1]}{annee}"


def noms_series(clips_dir: str | Path) -> dict[str, str]:
    """Nom lisible de chaque dossier de clips, sans deux fois le même nom."""
    racine = Path(clips_dir)
    series = [p.parent for p in _fichiers_clips_csv(racine) if p.parent != racine]
    noms: dict[str, str] = {}
    pris: set[str] = set()
    for dossier in series:
        serie = dossier.relative_to(racine).as_posix()
        base = nom = _nom_serie(serie, _lire_source_donnees(dossier))
        rang = 2
        while nom in pris:
            nom = f"{base} ({rang})"
            rang += 1
        pris.add(nom)
        noms[serie] = nom
    return noms


def date_import(serie_dir: Path) -> int | None:
    """Date d'un import de clips Twitch, ou None pour les clips d'une VOD."""
    source = _lire_source_donnees(serie_dir)
    if source is None or CLE_TWITCH not in source:
        return None
    try:
        return int(source.get("date_ns") or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def groupe_serie(serie: str, nom: str, importee: bool) -> dict[str, str]:
    """Catégorie où ranger une série à l'écran ; son dossier ne bouge pas."""
    if importee:
        return {"groupe": GROUPE_TWITCH, "groupe_nom": NOM_GROUPE_TWITCH}
    return {"groupe": serie, "groupe_nom": nom}


def regrouper_imports(elements: list[Any], imports: list[int | None]) -> list[Any]:
    """Met les imports à la suite, le plus récent d'abord, à la place du premier.

    ``imports`` : la date de chaque élément, ou None s'il vient d'une VOD. Le reste
    garde son ordre, comme les clips d'un même import.
    """
    dates = [date for date in imports if date is not None]
    if not dates:
        return elements
    premier = next(i for i, date in enumerate(imports) if date is not None)
    places = sorted(
        range(len(elements)),
        key=lambda i: (
            (i > premier, 0) if (date := imports[i]) is None else (0.5, -date)
        ),
    )
    return [elements[i] for i in places]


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
    titre: str = ""  # titre du clip sur Twitch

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


def _video_sure(video: Path, racine: Path, serie_sure: bool) -> bool:
    """Vrai si la vidéo existe et reste sous ``racine``, liens compris.

    ``serie_sure`` : le dossier de la série est déjà vérifié. Sans lien sur les deux
    derniers morceaux du chemin, il est alors inutile de tout résoudre à nouveau.
    """
    try:
        dossier, fichier = os.lstat(video.parent), os.lstat(video)
    except (OSError, ValueError):
        return False
    if serie_sure and not _lien(dossier) and not _lien(fichier):
        return stat.S_ISREG(fichier.st_mode)
    return _est_sous(video, racine) and video.is_file()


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
    fichiers = [p for p in _fichiers_clips_csv(racine) if p.is_file()]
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
            lignes = lire_clips_csv(csv_path)[1]
        except (OSError, csv.Error):
            continue
        serie_sure = _est_sous(serie_dir, racine)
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
            if not _video_sure(video, racine, serie_sure):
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
                    titre=(ligne.get("titre") or "").strip(),
                )
            )
    return clips


def lire_sous_titres(srt: Path) -> list[dict[str, Any]]:
    """Sous-titres d'un clip, ou une liste vide s'ils sont absents."""
    try:
        return parse_srt_cues(srt.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        return []


@lru_cache(maxsize=4096)
def _phrase(srt: Path, date_ns: int, taille: int) -> str:
    """Début des paroles ; relu dès que la date ou la taille du fichier change."""
    cues = parse_srt_cues(srt.read_text(encoding="utf-8-sig"))
    paroles = " ".join(cue["texte"] for cue in cues)
    return " ".join(paroles.split())[:LONGUEUR_PHRASE].strip()


def description_clip(clip: ClipEntry, noms: dict[str, str]) -> dict[str, str]:
    """Ce qui permet de reconnaître un clip : sa VOD, son moment, ses paroles."""
    try:
        infos = clip.srt.stat()
        phrase = _phrase(clip.srt, infos.st_mtime_ns, infos.st_size)
    except (OSError, UnicodeDecodeError):
        phrase = ""  # absent ou illisible pour l'instant : rien n'est retenu
    return {
        "vod_nom": noms.get(clip.serie, clip.serie),
        "moment": format_hms(clip.debut),
        "titre": clip.titre,
        "phrase": phrase,
    }


def _lien(st: os.stat_result) -> bool:
    """Vrai si ce ``lstat`` est celui d'un lien ou d'un point de reparse."""
    if stat.S_ISLNK(st.st_mode):
        return True
    attributs = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(attributs & reparse)


def _est_lien(chemin: Path) -> bool:
    """Vrai pour un lien symbolique, une jonction ou un point de reparse."""
    try:
        st = os.lstat(chemin)
    except OSError:
        return False
    if _lien(st):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None:
        try:
            if isjunction(chemin):
                return True
        except OSError:
            return False
    return False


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
        # Vrai si le fichier existe sans avoir pu être lu : ne jamais l'écraser.
        self._illisible = False
        self._charger()

    def _charger(self) -> None:
        self._illisible = False
        choix_lus: dict[str, dict[str, Any]] = {}
        try:
            with self.path.open(encoding="utf-8-sig", newline="") as handle:
                lecteur = csv.DictReader(handle)
                colonnes = lecteur.fieldnames
                if colonnes and not set(CHAMPS_CHOIX[:4]) <= set(colonnes):
                    # Réenregistré par Excel avec des « ; », par exemple.
                    raise csv.Error("colonnes attendues absentes")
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
                    choix_lus[clip_key(vod, debut, fin)] = entree
        except FileNotFoundError:
            pass
        except (OSError, csv.Error, UnicodeError):
            self._illisible = True
        self._choix = choix_lus

    def get(self, vod: str, debut: float, fin: float) -> dict[str, Any] | None:
        entree = self._choix.get(clip_key(vod, debut, fin))
        return dict(entree) if entree is not None else None

    def choix_pour(self, vod: str, debut: float, fin: float) -> str | None:
        entree = self.get(vod, debut, fin)
        return entree["choix"] if entree is not None else None

    def bornes(self, vod: str, choix: str) -> list[tuple[float, float]]:
        """Moments d'une VOD qui ont ce choix, même si leurs clips sont supprimés."""
        with self._verrou:
            return sorted(
                (entree["debut"], entree["fin"])
                for entree in self._choix.values()
                if entree["vod"] == vod and entree["choix"] == choix
            )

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
            self._remplacer(clip_key(vod, debut, fin), entree)
        return dict(entree)

    def retirer(self, vod: str, debut: float, fin: float) -> None:
        """Remet un clip à trier."""
        with self._verrou:
            self._remplacer(clip_key(vod, debut, fin), None)

    def _remplacer(self, cle: str, entree: dict[str, Any] | None) -> None:
        """Change un choix ; en cas d'échec, la mémoire reste comme le fichier."""
        if self._illisible:
            self._charger()  # Il était peut-être seulement ouvert ailleurs.
            if self._illisible:
                raise OSError(f"{self.path.name} est illisible, il n'a pas été modifié")
        avant = self._choix
        apres = {c: e for c, e in avant.items() if c != cle}
        if entree is not None:
            apres[cle] = entree
        elif cle not in avant:
            return
        self._choix = apres
        try:
            self._sauvegarder()
        except OSError:
            self._choix = avant
            raise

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
