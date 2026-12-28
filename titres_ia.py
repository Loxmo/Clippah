"""Titres et description proposés par un modèle local Ollama pour un clip.

Le modèle regarde quelques images du clip, puis écrit à partir de ce qu'il voit,
des sous-titres et des indications de l'utilisateur. Rien ne sort de l'ordinateur.

Essais de décembre 2026 avec ``qwen3.5:4b`` : il décrit bien une scène mais se
trompe souvent de nom de jeu. Le jeu vient donc seulement de l'utilisateur, et
les hashtags sont choisis ici, pas par le modèle.
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any

import accroche
from media import find_ffmpeg_tools
from notation import MODELE_DEFAUT
from sous_titres import Caption

NOMBRE_TITRES = 8
TITRE_MAX = 80
INDICATION_MAX = 200
DELAI = 180.0
# Instants regardés, en secondes autour du moment fort.
INSTANTS = (-12, -8, -4, -2, 0, 2, 4, 8)
# Le modèle reste prêt un moment, pour redemander d'autres titres.
MAINTIEN = "2m"
HASHTAGS = {
    "horreur": ("#horreur", "#jeudhorreur"),
    "football": ("#foot", "#jeudefoot"),
    "construction": ("#construction",),
    "tir": ("#fps",),
    "course": ("#course",),
    "aventure": ("#aventure",),
}
HASHTAGS_COMMUNS = ("#gaming", "#twitchfr")

_VULGAIRE = re.compile(
    r"\b(?:put(?:e|es|ain|ains)|merd\w*|niqu\w*|encul\w*|conn?(?:s|e|es|ard\w*|asse\w*)?"
    r"|chi(?:er|é|ée|ant\w*|asse)|bais(?:e|er|é|ée|és)|bit(?:e|es)|couill\w*|salop\w*"
    r"|fdp|ntm|tg|pd|p[ée]d[ée]s?|batard\w*|bâtard\w*)\b",
    re.IGNORECASE,
)
_A_LA_TROISIEME = re.compile(r"\ble (?:joueur|streamer|streameur|clip)\b", re.IGNORECASE)
# Phrases que whisper.cpp invente quand personne ne parle.
_INVENTE = re.compile(r"sous-titrage|sous-titres r|radio-canada|amara\.org|^\*", re.IGNORECASE)

_SYSTEME_IMAGES = (
    "Tu regardes des images prises dans l'ordre pendant 20 secondes d'un live de jeu "
    "vidéo. Dans 'description', dis en deux phrases ce qui se passe de précis à "
    "l'écran : lieu, personnages, action, score ou texte important. Ne donne jamais "
    "le nom du jeu et ne parle pas du visage du streamer ni du chat. Dans 'genre', "
    "donne le genre du jeu. Réponds uniquement en JSON."
)
_SCHEMA_IMAGES = {
    "type": "object",
    "properties": {
        "description": {"type": "string", "maxLength": 500},
        "genre": {"type": "string", "enum": [*HASHTAGS, "autre"]},
    },
    "required": ["description", "genre"],
}

_SYSTEME_TITRES = """Tu écris des titres de Shorts YouTube en français parlé pour un streamer de jeux vidéo. Le titre doit donner envie de regarder, et être vrai.
Tu reçois : ce qui se passe d'après le streamer (toujours vrai), ce qu'on voit à l'image, et les paroles transcrites automatiquement, pleines de fautes. Ignore les paroles incompréhensibles.

Exemple 1
Ce qu'on voit : jeu d'horreur, couloir sombre, une silhouette au fond.
Paroles : y'a quelqu'un là / non non non / il court
{"moment":"Une silhouette au fond du couloir se met à courir vers moi","titres":["Il y a quelqu'un au fond du couloir","Pourquoi il court vers moi ?!","Je n'aurais jamais dû entrer ici","« Non non non » : il m'a vu","Le pire couloir de ma vie"],"description":"Je voulais juste traverser ce couloir tranquillement. Tu aurais fait demi-tour ?"}
Exemple 2
Ce qu'on voit : match de foot, score 2-2, 90e minute.
Paroles : allez tire / mais non / il est nul
{"moment":"Je rate une énorme occasion à la 90e minute","titres":["90e minute, 2-2, et je tire…","Comment j'ai pu rater ça ?","Tout se joue sur cette frappe","Mon attaquant me déteste","Une seule occasion pour gagner"],"description":"2-2 à la dernière minute et j'ai la balle de match. Tu la mets, toi ?"}

Règles
- 8 titres très différents, de 15 à 60 caractères, chacun sur un détail précis du moment.
- Écris « je », jamais « le joueur », « le streamer » ou « le clip ».
- Phrases simples et correctes. Aucune insulte, aucun mot vulgaire, aucun hashtag.
- N'invente ni jeu, ni nom, ni résultat, ni détail absent.
- Ne recopie pas les exemples.
- description : deux phrases courtes au plus, la dernière est une question."""
_SCHEMA_TITRES = {
    "type": "object",
    "properties": {
        "moment": {"type": "string", "maxLength": 200},
        "titres": {
            "type": "array",
            "items": {"type": "string", "maxLength": TITRE_MAX},
            "minItems": NOMBRE_TITRES,
            "maxItems": NOMBRE_TITRES,
        },
        "description": {"type": "string", "maxLength": 250},
    },
    "required": ["moment", "titres", "description"],
}


class TitresErreur(RuntimeError):
    """Proposition impossible ; le message est destiné à l'utilisateur."""


def _demander(
    systeme: str,
    texte: str,
    schema: dict[str, Any],
    temperature: float,
    images: Sequence[str] = (),
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "user", "content": texte}
    if images:
        message["images"] = list(images)
    corps = {
        "model": MODELE_DEFAUT,
        "stream": False,
        "think": False,
        "format": schema,
        "keep_alive": MAINTIEN,
        "options": {"temperature": temperature, "num_ctx": 8192, "num_predict": 800},
        "messages": [{"role": "system", "content": systeme}, message],
    }
    try:
        reponse = accroche._appeler("/api/chat", corps, DELAI)
        donnees = json.loads(reponse["message"]["content"])
    except OSError as exc:
        raise TitresErreur("Ollama a arrêté de répondre. Réessaie.") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise TitresErreur("La réponse de l'IA est inutilisable. Réessaie.") from exc
    if not isinstance(donnees, dict):
        raise TitresErreur("La réponse de l'IA est inutilisable. Réessaie.")
    return donnees


def _images(clip: Path, pic: float, duree: float) -> list[str]:
    """Images du clip autour du moment fort, en JPEG et en base 64."""
    tools = find_ffmpeg_tools()
    instants = sorted({round(min(max(pic + e, 0), max(duree - 0.5, 0)), 2) for e in INSTANTS})
    images = []
    with tempfile.TemporaryDirectory(prefix="clippah_titres_") as temporaire:
        for rang, instant in enumerate(instants):
            sortie = Path(temporaire) / f"{rang}.jpg"
            subprocess.run(
                [tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{instant:.2f}"]
                + ["-i", str(clip), "-frames:v", "1", "-vf", "scale=640:-2"]
                + ["-q:v", "3", str(sortie)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            if sortie.is_file():
                images.append(base64.b64encode(sortie.read_bytes()).decode("ascii"))
    return images


def paroles(captions: Sequence[Caption], coupes: Sequence[tuple[float, float]]) -> str:
    """Sous-titres gardés au montage, sans les phrases inventées par whisper."""
    textes = []
    for caption in captions:
        milieu = (caption.start + caption.end) / 2
        if any(debut <= milieu < fin for debut, fin in coupes):
            continue
        if not _INVENTE.search(caption.text.strip()):
            textes.append(caption.text.strip())
    return " / ".join(textes)


def _nettoyer(texte: Any) -> str:
    """Texte sur une ligne, sans hashtag ; vide s'il ne faut pas le proposer."""
    if not isinstance(texte, str):
        return ""
    propre = " ".join(re.sub(r"#\w+|[<>]", "", texte).split()).strip("\"“” ")
    if _VULGAIRE.search(propre) or _A_LA_TROISIEME.search(propre):
        return ""
    return propre[:1].upper() + propre[1:]


def trier_titres(titres: Any) -> list[str]:
    """Titres à proposer : propres, différents et assez courts."""
    gardes: dict[str, str] = {}
    for titre in titres if isinstance(titres, list) else []:
        propre = _nettoyer(titre).removesuffix(".")
        if 8 <= len(propre) <= TITRE_MAX and propre not in _SYSTEME_TITRES:
            gardes.setdefault(re.sub(r"\W+", "", propre).casefold(), propre)
    return list(gardes.values())[:NOMBRE_TITRES]


def hashtags(jeu: str, genre: str) -> str:
    """Le jeu donné par l'utilisateur, le genre vu à l'image, puis les communs."""
    nom = re.sub(r"\W+", "", jeu)
    tags = [f"#{nom}"] if nom else []
    tags += [*HASHTAGS.get(genre, ()), *HASHTAGS_COMMUNS]
    return " ".join(dict.fromkeys(tags))


def verifier_indications(jeu: Any, contexte: Any) -> tuple[str, str]:
    if not isinstance(jeu, str) or not isinstance(contexte, str):
        raise ValueError("jeu et contexte attendus")
    jeu, contexte = " ".join(jeu.split()), " ".join(contexte.split())
    if max(len(jeu), len(contexte)) > INDICATION_MAX:
        raise ValueError(f"Reste sous {INDICATION_MAX} caractères.")
    return jeu, contexte


def proposer(
    clip: Path, pic: float, duree: float, texte: str, jeu: str, contexte: str
) -> dict[str, Any]:
    """Titres et description pour un clip, à relire par l'utilisateur."""
    try:
        accroche.verifier_modele()
    except accroche.AccrocheError as exc:
        raise TitresErreur(
            f"L'IA locale n'est pas prête : ouvre Ollama, avec le modèle {MODELE_DEFAUT}, "
            "puis réessaie."
        ) from exc
    try:
        images = _images(clip, pic, duree)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        images = []  # Les paroles et les indications peuvent suffire.
    vue: dict[str, Any] = {}
    if images:
        vue = _demander(
            _SYSTEME_IMAGES, f"Voici les {len(images)} images.", _SCHEMA_IMAGES, 0, images
        )
    description_image = str(vue.get("description", "")).strip()
    if not (description_image or texte or contexte):
        raise TitresErreur("Rien à raconter dans ce clip : écris ce qui se passe.")
    lignes = [
        ("Jeu", jeu),
        ("Ce qui se passe d'après le streamer", contexte),
        ("Ce qu'on voit", description_image),
        ("Paroles", texte or "aucune"),
    ]
    demande = "\n".join(f"{nom} : {valeur}" for nom, valeur in lignes if valeur)
    for temperature in (0.7, 0.9):
        reponse = _demander(_SYSTEME_TITRES, demande, _SCHEMA_TITRES, temperature)
        titres = trier_titres(reponse.get("titres"))
        if titres:
            tags = hashtags(jeu, str(vue.get("genre", "")))
            description = _nettoyer(reponse.get("description"))
            return {
                "titres": titres,
                "description": f"{description}\n\n{tags}".strip(),
            }
    raise TitresErreur("L'IA n'a rien trouvé de correct. Écris ce qui se passe et réessaie.")
