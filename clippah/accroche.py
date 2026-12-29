"""Choix des clips selon le volume et l'accroche du texte.

Avec l'option ``--accroche``, ``clips.py`` prend deux fois plus de candidats au
volume. Ce module transcrit leur son avec whisper.cpp, fait noter l'accroche de
0 a 5 par un modele local Ollama, puis garde les meilleurs selon
``z(volume) + z(accroche)``.

L'invite, le modele, le contexte et les options sont ceux de l'essai de
decembre 2026 : les changer demande de refaire la mesure. Au moindre probleme,
la selection au volume seul est rendue avec un avertissement.
"""

from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path
import statistics
import tempfile
from typing import Any
import urllib.request

from avancement import signaler
from detection import Clip
from media import FFmpegTools

MODELE_DEFAUT = "qwen3.5:4b"

# Invite de la grille complète, aussi utilisée par outils/notation.py.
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

URL_OLLAMA = "http://localhost:11434"
CONTEXTE = "VOD d'une session de streaming, commentee en francais par le joueur."
FACTEUR_CANDIDATS = 2
OPTIONS = {"temperature": 0, "num_ctx": 8192, "num_predict": 400}
DELAI_CONTROLE = 5.0
DELAI_NOTE = 300.0


class AccrocheError(RuntimeError):
    """Notation de l'accroche impossible."""


def _z(valeurs: Sequence[float]) -> list[float]:
    ecart = statistics.pstdev(valeurs)
    moyenne = statistics.fmean(valeurs)
    return [(valeur - moyenne) / ecart if ecart else 0.0 for valeur in valeurs]


def meilleurs_au_volume(candidats: Sequence[Clip], nombre: int) -> list[Clip]:
    """Meme choix que ``select_clips`` avec ``nombre``, en ordre chronologique."""
    ordre = sorted(candidats, key=lambda clip: (-clip.score, clip.peak_time))
    return sorted(ordre[:nombre], key=lambda clip: clip.start)


def classer(
    candidats: Sequence[Clip], accroches: Sequence[int], nombre: int
) -> list[Clip]:
    """Meilleurs clips au volume et a l'accroche, en ordre chronologique.

    A note egale, le clip au plus fort volume passe devant.
    """
    if not candidats:
        return []
    notes = [
        volume + accroche
        for volume, accroche in zip(
            _z([clip.score for clip in candidats]), _z(accroches), strict=True
        )
    ]
    ordre = sorted(
        zip(notes, candidats, strict=True),
        key=lambda paire: (-paire[0], -paire[1].score, paire[1].peak_time),
    )
    return sorted((clip for _, clip in ordre[:nombre]), key=lambda clip: clip.start)


def _url() -> str:
    return (os.environ.get("CLIPPAH_OLLAMA_URL") or URL_OLLAMA).rstrip("/")


def _appeler(chemin: str, corps: dict[str, Any] | None, delai: float) -> Any:
    requete = urllib.request.Request(
        _url() + chemin,
        data=None if corps is None else json.dumps(corps).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(requete, timeout=delai) as reponse:
        return json.loads(reponse.read())


def verifier_modele() -> None:
    """Leve ``AccrocheError`` si Ollama ou le modele manque ; ne telecharge rien."""
    try:
        reponse = _appeler("/api/tags", None, DELAI_CONTROLE)
        modeles = {modele["name"] for modele in reponse["models"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise AccrocheError(f"Ollama ne repond pas ({exc})") from exc
    if MODELE_DEFAUT not in modeles:
        raise AccrocheError(f"modele {MODELE_DEFAUT} absent d'Ollama")


def noter_accroche(texte: str) -> int:
    """Note de 0 a 5 donnee par le modele a la transcription d'un clip."""
    corps = {
        "model": MODELE_DEFAUT,
        "stream": False,
        "think": False,
        "format": _SCHEMA,
        "options": OPTIONS,
        "messages": [
            {"role": "system", "content": _SYSTEME.format(contexte=CONTEXTE)},
            {"role": "user", "content": _USER.format(texte=texte)},
        ],
    }
    try:
        reponse = _appeler("/api/chat", corps, DELAI_NOTE)
        note = json.loads(reponse["message"]["content"])["accroche"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise AccrocheError(f"reponse d'Ollama inutilisable ({exc})") from exc
    if isinstance(note, bool) or not isinstance(note, int) or not 0 <= note <= 5:
        raise AccrocheError(f"note d'accroche invalide : {note!r}")
    return note


def liberer_modele() -> None:
    """Rend la memoire de la carte graphique, sans jamais lever d'erreur."""
    try:
        _appeler(
            "/api/generate", {"model": MODELE_DEFAUT, "keep_alive": 0}, DELAI_CONTROLE
        )
    except (OSError, ValueError):
        pass


def transcrire(
    vod: str | Path,
    candidats: Sequence[Clip],
    *,
    piste_audio: int,
    tools: FFmpegTools,
) -> list[str]:
    """Texte de chaque candidat, a partir du son de la VOD ouverte en lecture."""
    # Import tardif : seulement utile avec l'option.
    import transcription

    whisper = transcription._chemin_whisper_cli()
    modele = transcription._chemin_modele()
    env = os.environ.copy()
    textes: list[str] = []
    with tempfile.TemporaryDirectory(prefix="clips_accroche_") as temporaire:
        for depart in range(0, len(candidats), transcription.LOT):
            fichiers: list[tuple[Path, Path]] = []
            for index, clip in enumerate(
                candidats[depart : depart + transcription.LOT], start=depart + 1
            ):
                print(f"  Transcription {index}/{len(candidats)}", flush=True)
                signaler(
                    "texte",
                    part=(index - 1) / (2 * len(candidats)),
                    detail=f"écoute du moment {index} sur {len(candidats)}",
                )
                base = Path(temporaire) / f"candidat_{index:02d}"
                wav = base.with_suffix(".wav")
                transcription._executer(
                    [tools.ffmpeg, "-v", "error", "-nostdin", "-y"]
                    + ["-ss", f"{clip.start:.3f}", "-i", str(vod)]
                    + ["-t", f"{clip.duration:.3f}", "-map", f"0:a:{piste_audio}"]
                    + ["-vn", "-ac", "1", "-ar", "16000", str(wav)],
                    env=env,
                    etape=f"Extraction audio du candidat {index}",
                )
                fichiers.append((wav, base))
            # Le modèle n'est chargé qu'une fois par lot.
            transcription._executer(
                transcription.commande_whisper(whisper, modele, fichiers, "-otxt"),
                env=env,
                etape=f"Transcription des candidats {depart + 1} à {depart + len(fichiers)}",
            )
            textes += [
                base.with_suffix(".txt").read_text(encoding="utf-8").strip()
                for _, base in fichiers
            ]
    return textes


def choisir(
    vod: str | Path,
    candidats: Sequence[Clip],
    nombre: int,
    *,
    piste_audio: int,
    tools: FFmpegTools,
) -> list[Clip]:
    """Garde ``nombre`` clips au volume et au texte, ou au volume seul en repli."""
    if len(candidats) <= nombre:
        print(
            f"Choix selon le texte inutile : {len(candidats)} candidat(s) "
            f"pour {nombre} clip(s) demande(s)."
        )
        return list(candidats)
    print(f"Choix selon le volume et le texte : {len(candidats)} candidats...")
    try:
        verifier_modele()
        textes = transcrire(vod, candidats, piste_audio=piste_audio, tools=tools)
        try:
            accroches = []
            for index, texte in enumerate(textes, start=1):
                print(f"  Notation {index}/{len(textes)}", flush=True)
                signaler(
                    "texte",
                    part=0.5 + (index - 1) / (2 * len(textes)),
                    detail=f"note du moment {index} sur {len(textes)}",
                )
                accroches.append(noter_accroche(texte))
        finally:
            liberer_modele()
        choisis = classer(candidats, accroches, nombre)
    except Exception as exc:  # Cette etape ne doit jamais faire echouer l'analyse.
        print(
            f"Avertissement : choix selon le texte impossible ({exc}). "
            "Clips choisis selon le volume seul."
        )
        return meilleurs_au_volume(candidats, nombre)
    print(f"{len(choisis)} clips choisis selon le volume et le texte.")
    return choisis
