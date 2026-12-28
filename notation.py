"""Notation des clips par un modele local Ollama.

Grille validee (chaque critere note de 0 a 5) :
  - accroche      x2  (modele)
  - demarrage     x2  (script, a partir des horodatages SRT)
  - autonomie     x2  (modele)
  - coherence     x1  (modele)
  - reaction      x2  (modele)
  - interet       x1  (modele)

Total sur 50, ramene sur 10 (total / 5).

Demarrage : dans la fenetre [0 ; 20 s] (2/3 du clip de 30 s, avant le pic),
on mesure S = plus grand intervalle sans sous-titre, bornes comprises.
Note = max(0 ; 5 - S / 2), c'est-a-dire 5 pour 0 s de silence, 0 des 10 s.

Chaque clip unique est note deux fois (temperature 0, thinking desactive).
Les clips dont la note sur 10 varie de plus de 1 point sont signales.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
import time
from typing import Any
import urllib.error
import urllib.request

from detection import BEFORE_RATIO

MODELE_DEFAUT = "qwen3.5:4b"
URL_DEFAUT = "http://localhost:11434/api/chat"
DUREE_CLIP = 30.0
FENETRE_DEMARRAGE = DUREE_CLIP * BEFORE_RATIO  # 20 s
SILENCE_MAX_SECONDES = 10.0

SEUIL_ECART_NOTE = 1.0

POIDS = {
    "accroche": 2,
    "demarrage": 2,
    "autonomie": 2,
    "coherence": 1,
    "reaction": 2,
    "interet": 1,
}

CONTEXTES_VOD = {
    "vod1": (
        "VOD d'une session de jeu video de football (type FC / eFootball), "
        "commentee en francais par le joueur."
    ),
    "vod2": (
        "VOD d'une session de streaming : surtout du jeu video de football "
        "(type FC), parfois du talk (Claude, abonnements) ou d'autres jeux "
        "comme Satisfactory, commentee en francais."
    ),
}

_SCHEMA = {
    "type": "object",
    "properties": {
        "accroche": {"type": "integer", "minimum": 0, "maximum": 5},
        "autonomie": {"type": "integer", "minimum": 0, "maximum": 5},
        "coherence": {"type": "integer", "minimum": 0, "maximum": 5},
        "reaction": {"type": "integer", "minimum": 0, "maximum": 5},
        "interet": {"type": "integer", "minimum": 0, "maximum": 5},
        "resume": {"type": "string"},
        "raison": {"type": "string"},
    },
    "required": [
        "accroche",
        "autonomie",
        "coherence",
        "reaction",
        "interet",
        "resume",
        "raison",
    ],
}

_SYSTEME = """Tu notes des extraits de 30 secondes d'une VOD pour en faire des formats courts (YouTube Shorts, TikTok).
Contexte de la VOD : {contexte}
Tu recois uniquement la transcription automatique de l'extrait. Des erreurs de transcription sont possibles : ne penalise pas une phrase mal transcrite si le sens reste devinable.

Note chaque critere de 0 a 5 (entier) :
- accroche : les premieres phrases donnent-elles envie de rester (vanne, cri, question, tension) ? 0 = aucun interet, 5 = tres accrocheur.
- autonomie : l'extrait est-il comprehensible sans avoir vu la VOD ? 0 = necessite tout le contexte, 5 = tout est clair.
- coherence : le propos colle-t-il au jeu ou a la categorie du stream, comprend-on a quoi ca reagit ? 0 = hors sujet incomprehensible, 5 = evident.
- reaction : force de la reaction ou de la punchline (rire, colere, surprise, vanne) ? 0 = plat, 5 = marquante.
- interet : interet du propos (anecdote, avis tranche, histoire) ? 0 = banal, 5 = fort.

Le demarrage est calcule par le script, ne le note pas.
Redige "resume" (une phrase) et "raison" (une seule phrase courte justifiant les notes).
Reponds uniquement en JSON."""

_USER = """Transcription de l'extrait :
{texte}"""

_CSV_HEADER = (
    "vod",
    "serie",
    "clip",
    "debut",
    "fin",
    "score_son",
    "demarrage_silence_s",
    "demarrage_note",
    "run1_accroche",
    "run1_autonomie",
    "run1_coherence",
    "run1_reaction",
    "run1_interet",
    "run1_total50",
    "run1_note10",
    "run2_accroche",
    "run2_autonomie",
    "run2_coherence",
    "run2_reaction",
    "run2_interet",
    "run2_total50",
    "run2_note10",
    "ecart_note10",
    "instable",
    "justification_run1",
    "justification_run2",
    "resume_run1",
    "resume_run2",
)


@dataclass(frozen=True)
class ClipInfo:
    vod: str
    serie: str
    clip: str
    folder: Path
    debut: float
    fin: float
    score: float
    texte: str
    srt: Path


@dataclass(frozen=True)
class ModelScore:
    accroche: int
    autonomie: int
    coherence: int
    reaction: int
    interet: int
    resume: str
    raison: str


@dataclass(frozen=True)
class ClipResult:
    clip: ClipInfo
    silence_s: float
    demarrage: float
    run1: ModelScore
    run2: ModelScore
    total1: float
    total2: float
    note1: float
    note2: float

    @property
    def ecart(self) -> float:
        return abs(self.note1 - self.note2)

    @property
    def instable(self) -> bool:
        return self.ecart > SEUIL_ECART_NOTE + 1e-9


def _horodatage_secondes(heures: str, minutes: str, secondes: str, millis: str) -> float:
    return (
        int(heures) * 3600
        + int(minutes) * 60
        + int(secondes)
        + int(millis) / 1000.0
    )


def parse_srt(text: str) -> list[tuple[float, float]]:
    """Extrait les couples (debut, fin) en secondes d'un texte SRT."""
    cues: list[tuple[float, float]] = []
    timecode = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
    )
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.splitlines()
        if len(lines) < 2:
            continue
        match = timecode.search(lines[1])
        if not match:
            continue
        start = _horodatage_secondes(*match.groups()[:4])
        end = _horodatage_secondes(*match.groups()[4:])
        if end > start:
            cues.append((start, end))
    return cues


def longest_silence(
    cues: list[tuple[float, float]],
    window_end: float = FENETRE_DEMARRAGE,
) -> float:
    """Plus grand intervalle sans sous-titre dans [0, window_end]."""
    if window_end <= 0:
        raise ValueError("window_end doit etre strictement positif")
    segments = [
        (max(0.0, start), min(window_end, end))
        for start, end in cues
        if end > 0.0 and start < window_end
    ]
    segments.sort()
    merged: list[tuple[float, float]] = []
    for start, end in segments:
        if merged and start <= merged[-1][1] + 1e-9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    if not merged:
        return float(window_end)
    gap = 0.0
    cursor = 0.0
    for start, end in merged:
        gap = max(gap, start - cursor)
        cursor = max(cursor, end)
    gap = max(gap, window_end - cursor)
    return gap


def demarrage_note(silence_s: float) -> float:
    """Note de demarrage sur 5 : 5 - 0,5 point par seconde de silence, plancher 0."""
    if silence_s < 0:
        raise ValueError("silence_s doit etre positif ou nul")
    note = 5.0 * (1.0 - min(silence_s / SILENCE_MAX_SECONDES, 1.0))
    return round(max(0.0, note), 2)


def total_sur_50(
    *,
    accroche: int,
    demarrage: float,
    autonomie: int,
    coherence: int,
    reaction: int,
    interet: int,
) -> float:
    """Somme ponderee des criteres, sur 50."""
    total = (
        POIDS["accroche"] * accroche
        + POIDS["demarrage"] * demarrage
        + POIDS["autonomie"] * autonomie
        + POIDS["coherence"] * coherence
        + POIDS["reaction"] * reaction
        + POIDS["interet"] * interet
    )
    return round(float(total), 4)


def note_sur_10(total: float) -> float:
    """Convertit un total sur 50 en note sur 10."""
    return round(total / 5.0, 2)


def collect_unique_clips(clips_dir: str | Path) -> list[ClipInfo]:
    """Lit les clips.csv et ecarte les doublons exacts entre series."""
    racine = Path(clips_dir)
    series = (
        ("vod1", "vod1"),
        ("vod2", "vod2/standard"),
        ("vod2", "vod2/reparti"),
    )
    vus: set[tuple[str, float, float]] = set()
    clips: list[ClipInfo] = []
    for vod, serie in series:
        csv_path = racine / serie / "clips.csv"
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                clip_id = Path(row["nom"]).stem
                debut = float(row["debut"])
                fin = float(row["fin"])
                cle = (vod, round(debut, 3), round(fin, 3))
                if cle in vus:
                    continue
                vus.add(cle)
                folder = racine / serie / clip_id
                texte = (folder / f"{clip_id}.txt").read_text(
                    encoding="utf-8-sig"
                ).strip()
                clips.append(
                    ClipInfo(
                        vod=vod,
                        serie=serie,
                        clip=clip_id,
                        folder=folder,
                        debut=debut,
                        fin=fin,
                        score=float(row["score"]),
                        texte=texte,
                        srt=folder / f"{clip_id}.srt",
                    )
                )
    return clips


def construire_requete(
    modele: str, clip: ClipInfo, contexte: str
) -> dict[str, Any]:
    """Construit le corps de la requete /api/chat pour un clip."""
    return {
        "model": modele,
        "stream": False,
        "think": False,
        "format": _SCHEMA,
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
        "messages": [
            {
                "role": "system",
                "content": _SYSTEME.format(contexte=contexte),
            },
            {"role": "user", "content": _USER.format(texte=clip.texte)},
        ],
    }


def _valider_score(brut: Any) -> ModelScore:
    if not isinstance(brut, dict):
        raise ValueError("reponse JSON non objet")
    valeurs: dict[str, int] = {}
    for cle in ("accroche", "autonomie", "coherence", "reaction", "interet"):
        valeur = brut.get(cle)
        if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
            raise ValueError(f"note invalide pour {cle}: {valeur!r}")
        if int(valeur) != valeur or not 0 <= int(valeur) <= 5:
            raise ValueError(f"note hors 0-5 pour {cle}: {valeur!r}")
        valeurs[cle] = int(valeur)
    return ModelScore(
        **valeurs,
        resume=str(brut.get("resume") or "").strip(),
        raison=str(brut.get("raison") or "").strip(),
    )


def noter_clip(
    clip: ClipInfo,
    *,
    modele: str = MODELE_DEFAUT,
    url: str = URL_DEFAUT,
    timeout: float = 300.0,
    tentatives: int = 2,
) -> ModelScore:
    """Interroge Ollama pour un clip et renvoie les notes validees."""
    contexte = CONTEXTES_VOD[clip.vod]
    payload = construire_requete(modele, clip, contexte)
    data = json.dumps(payload).encode("utf-8")
    derniere_erreur: Exception | None = None
    for _ in range(tentatives):
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                answer = json.loads(response.read().decode("utf-8"))
            content = answer["message"]["content"]
            content = content.strip()
            if content.startswith("```"):
                content = content.strip("`")
                if content.lower().startswith("json"):
                    content = content[4:]
            return _valider_score(json.loads(content))
        except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError) as exc:
            derniere_erreur = exc
            time.sleep(0.5)
    raise RuntimeError(
        f"notation impossible pour {clip.serie}/{clip.clip}: {derniere_erreur}"
    )


def _une_ligne(text: str) -> str:
    return " ".join(text.split())


def executer_notation(
    clips: list[ClipInfo],
    *,
    modele: str = MODELE_DEFAUT,
    url: str = URL_DEFAUT,
) -> list[ClipResult]:
    """Note chaque clip deux fois (deux passes independantes, temperature 0)."""
    passes: list[list[ModelScore]] = []
    for numero in (1, 2):
        scores: list[ModelScore] = []
        for index, clip in enumerate(clips, start=1):
            print(
                f"[passe {numero}] {index}/{len(clips)} {clip.serie}/{clip.clip}...",
                flush=True,
            )
            scores.append(noter_clip(clip, modele=modele, url=url))
        passes.append(scores)

    resultats: list[ClipResult] = []
    for clip, score1, score2 in zip(clips, passes[0], passes[1]):
        cues = parse_srt(clip.srt.read_text(encoding="utf-8-sig"))
        silence = longest_silence(cues)
        demarrage = demarrage_note(silence)
        total1 = total_sur_50(
            accroche=score1.accroche,
            demarrage=demarrage,
            autonomie=score1.autonomie,
            coherence=score1.coherence,
            reaction=score1.reaction,
            interet=score1.interet,
        )
        total2 = total_sur_50(
            accroche=score2.accroche,
            demarrage=demarrage,
            autonomie=score2.autonomie,
            coherence=score2.coherence,
            reaction=score2.reaction,
            interet=score2.interet,
        )
        resultats.append(
            ClipResult(
                clip=clip,
                silence_s=round(silence, 2),
                demarrage=demarrage,
                run1=score1,
                run2=score2,
                total1=total1,
                total2=total2,
                note1=note_sur_10(total1),
                note2=note_sur_10(total2),
            )
        )
    return resultats


def write_results_csv(csv_path: str | Path, results: list[ClipResult]) -> None:
    """Ecrit le CSV des notes (ordre source, sans classement)."""
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(_CSV_HEADER)
        for result in results:
            clip = result.clip
            writer.writerow(
                [
                    clip.vod,
                    clip.serie,
                    clip.clip,
                    f"{clip.debut:.3f}",
                    f"{clip.fin:.3f}",
                    f"{clip.score:.2f}",
                    f"{result.silence_s:.2f}",
                    f"{result.demarrage:.2f}",
                    result.run1.accroche,
                    result.run1.autonomie,
                    result.run1.coherence,
                    result.run1.reaction,
                    result.run1.interet,
                    f"{result.total1:.2f}",
                    f"{result.note1:.2f}",
                    result.run2.accroche,
                    result.run2.autonomie,
                    result.run2.coherence,
                    result.run2.reaction,
                    result.run2.interet,
                    f"{result.total2:.2f}",
                    f"{result.note2:.2f}",
                    f"{result.ecart:.2f}",
                    "oui" if result.instable else "non",
                    _une_ligne(result.run1.raison),
                    _une_ligne(result.run2.raison),
                    _une_ligne(result.run1.resume),
                    _une_ligne(result.run2.resume),
                ]
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Note deux fois chaque clip unique avec Ollama et ecrit le CSV."
        )
    )
    parser.add_argument(
        "--dossier", default="clips", metavar="DOSSIER", help="dossier des clips"
    )
    parser.add_argument(
        "--sortie",
        default=None,
        metavar="FICHIER",
        help="CSV de sortie (clips/selection_notes.csv par defaut)",
    )
    parser.add_argument(
        "--modele", default=MODELE_DEFAUT, help="modele Ollama (qwen3.5:4b par defaut)"
    )
    parser.add_argument(
        "--url", default=URL_DEFAUT, help="URL /api/chat d'Ollama"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dossier = Path(args.dossier)
    sortie = Path(args.sortie) if args.sortie else dossier / "selection_notes.csv"
    clips = collect_unique_clips(dossier)
    print(f"{len(clips)} clip(s) unique(s) a noter deux fois avec {args.modele}.")
    try:
        resultats = executer_notation(clips, modele=args.modele, url=args.url)
    except (RuntimeError, urllib.error.URLError, OSError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    write_results_csv(sortie, resultats)
    instables = [r for r in resultats if r.instable]
    print(f"CSV ecrit : {sortie}")
    print(
        f"Notes stables (ecart <= {SEUIL_ECART_NOTE:g} pt/10) : "
        f"{len(resultats) - len(instables)}/{len(resultats)}"
    )
    for result in instables:
        print(
            f"  ECART {result.clip.serie}/{result.clip.clip} : "
            f"{result.note1:.2f} -> {result.note2:.2f} "
            f"(ecart {result.ecart:.2f})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
