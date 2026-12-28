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
import math
import os
from pathlib import Path
import re
import threading
from typing import Any

from flask import Flask, abort, jsonify, render_template, request, send_file, url_for

from detection import BEFORE_RATIO

HOST = "127.0.0.1"
PORT_DEFAUT = 5000
CHOIX_AUTORISES = ("garder", "jeter")
CHAMPS_CHOIX = ("vod", "debut", "fin", "choix", "horodatage")

_TIMECODE_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)\s*-->\s*"
    r"(\d+):(\d{2}):(\d{2})[,.](\d+)"
)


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
) -> Flask:
    """Cree l'application Flask locale (sans analyse ni appel externe)."""
    app = Flask(__name__)
    racine_clips = Path(clips_dir)
    store = ChoiceStore(choix_csv)
    app.config["CLIPS_DIR"] = str(racine_clips)
    app.config["CHOIX_CSV"] = str(Path(choix_csv))
    app.extensions["choice_store"] = store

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
