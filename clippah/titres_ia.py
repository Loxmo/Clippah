"""Titres et description proposés par un modèle local Ollama pour un clip.

Le modèle regarde quelques images du clip et résume la scène, puis écrit les titres
à partir de ce résumé, ou de ce que l'utilisateur dit du clip. L'étape des titres ne
reçoit jamais les paroles : elle ne peut donc pas les citer. Rien ne sort de
l'ordinateur.

Essais de décembre 2026 avec ``qwen3.5:4b`` : il décrit bien une scène mais se
trompe souvent de nom de jeu. Le jeu vient donc seulement de l'utilisateur, et
les hashtags sont choisis ici, pas par le modèle. Plus on lui demande de titres
d'un coup, plus il invente : il en écrit peu, deux fois, puis garde les meilleurs.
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
from accroche import MODELE_DEFAUT
from media import find_ffmpeg_tools
from sous_titres import Caption

NOMBRE_TITRES = 5
TITRE_MAX = 80
INDICATION_MAX = 200
# Un titre qui reprend autant de mots de suite dans les paroles est une citation.
MOTS_CITES = 4
LETTRES_CITEES = 12
# Ignorés pour comparer : « je peux pas fermer la porte » et « je ne peux pas
# fermer cette porte » sont la même phrase.
_PETITS_MOTS = frozenset("ne n le la les l un une des ce cet cette ces".split())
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
# Mots trop forts pour un titre qui raconte simplement le moment.
_FORT = re.compile(
    r"\b(?:sang(?:lant\w*)?|ensanglant\w*|mort(?:e|s|es|el\w*)?|tu(?:er|é|ée|és)|cadavres?"
    r"|meurtr\w*|massacr\w*|monstr\w*|horr(?:eur|ible)\w*|terreur|terrifi\w*"
    r"|cauchemar\w*|enfer|effroi|effray\w*|flipp\w*)\b",
    re.IGNORECASE,
)
# Phrases que whisper.cpp invente quand personne ne parle.
_INVENTE = re.compile(r"sous-titrage|sous-titres r|radio-canada|amara\.org|^\*", re.IGNORECASE)

_SYSTEME_IMAGES = (
    "Tu regardes des images prises dans l'ordre pendant 20 secondes d'un live de jeu "
    "vidéo. Dans 'description', dis en deux phrases ce qui se passe de précis à "
    "l'écran : lieu, personnages, action, score ou texte important. Ne donne jamais "
    "le nom du jeu et ne parle pas du visage du streamer ni du chat. Reste neutre : "
    "ne parle ni de sang ni de blessures. Dans 'genre', donne le genre du jeu. "
    "Réponds uniquement en JSON."
)
_SCHEMA_IMAGES = {
    "type": "object",
    "properties": {
        "description": {"type": "string", "maxLength": 500},
        "genre": {"type": "string", "enum": [*HASHTAGS, "autre"]},
    },
    "required": ["description", "genre"],
}

_SYSTEME_RESUME = """Tu résumes un extrait de 30 secondes d'un live de jeu vidéo, en français, pour quelqu'un qui ne l'a pas vu.
Tu reçois ce qu'on voit à l'image et les paroles transcrites automatiquement, pleines de fautes.
"resume" : une ou deux phrases neutres et précises, à la première personne (« je »), avec des mots simples, qui disent où je suis, ce que je fais et ce qui arrive. Garde seulement ce qui est sûr. N'explique pas les paroles incompréhensibles et n'en cite aucune. N'écris aucun prénom, et ne donne ni résultat ni cause qui ne sont pas écrits."""
_SCHEMA_RESUME = {
    "type": "object",
    "properties": {"resume": {"type": "string", "maxLength": 350}},
    "required": ["resume"],
}

_SYSTEME_TITRES = """Tu trouves des titres pour de courts extraits de live de jeu vidéo, en français.
Un bon titre dit simplement ce qui arrive, avec des mots de tous les jours, comme si je le racontais à un ami. Il est court, détendu, parfois un peu drôle. Il n'est ni dramatique, ni poétique, ni provocateur.
Tu reçois ce qui arrive, qui est le sujet des titres, et parfois le décor, qui aide seulement à comprendre.

Exemples de scènes et de titres
Un couloir sombre, une silhouette au fond qui s'approche -> "Je n'étais pas seul dans ce couloir", "Une rencontre au fond du couloir", "Demi-tour immédiat", "La visite s'arrête ici"
Un tir manqué à la 90e minute, score 2-2 -> "Une occasion en or à la 90e", "J'étais à un tir de la victoire", "Encore un match nul", "Le but était pourtant vide"
Une voiture tombe d'un pont que je viens de construire -> "Mon pont n'a pas tenu longtemps", "Premier test du pont", "Il manquait peut-être un pilier", "Je ne serai pas architecte"
Je cherche une clé partout dans une maison -> "Toute la maison pour une clé", "J'ai encore perdu la clé", "Une clé bien cachée"

Règles
- 5 titres, chacun de 4 à 10 mots. Le premier dit exactement ce qui arrive. Les autres disent la même chose autrement, ou insistent sur un détail écrit.
- Chaque titre se comprend tout seul et parle de ce moment précis, avec un détail de ce qui arrive.
- Pas de mot fort comme horreur, terreur, sang, mort, cauchemar, enfer, fou. Pas de grossièreté.
- Pas de « ! », pas de « … », pas de guillemets, pas d'émoji, pas de hashtag.
- Ne recopie pas les exemples.
- Écris « je » si besoin, jamais « le joueur », « le streamer » ou « le clip ».
- N'invente rien. Si ce n'est pas écrit dans ce que tu reçois, ne le dis pas : ni suite, ni résultat, ni objet, ni nom.
- Phrases correctes, comme on parle vraiment.
- description : une phrase simple qui raconte la scène avec « je », puis une question courte et détendue posée aux spectateurs avec « vous »."""
_SCHEMA_TITRES = {
    "type": "object",
    "properties": {
        "titres": {
            "type": "array",
            "items": {"type": "string", "maxLength": TITRE_MAX},
            "minItems": NOMBRE_TITRES,
            "maxItems": NOMBRE_TITRES,
        },
        "description": {"type": "string", "maxLength": 250},
    },
    "required": ["titres", "description"],
}

_SYSTEME_CHOIX = """Tu relis des titres pour un court extrait de live de jeu vidéo. Donne les numéros des 5 meilleurs, du meilleur au moins bon.
Un bon titre est vrai, dit précisément ce qui arrive, se comprend sans avoir vu l'extrait et sonne comme une phrase normale en français.
Écarte ceux qui ajoutent un fait qui n'est pas écrit, qui sont vagues, bizarres, dramatiques ou mal écrits. Ne garde pas deux titres presque pareils."""


_SYSTEME_REACTION = """Tu classes un court extrait de live de jeu vidéo selon la réaction du streamer. Tu reçois son titre, parfois sa description, ce qui s'y passe et les paroles transcrites automatiquement, pleines de fautes.
Choisis une seule réaction, celle qui domine :
peur : il a peur ou sursaute.
rire : il rit, se moque ou fait une blague.
rage : il s'énerve ou crie de colère.
surprise : il est étonné par ce qu'il voit.
echec : il meurt, perd ou rate quelque chose.
reussite : il gagne ou réussit quelque chose.
discussion : il parle tranquillement, sans action forte.
autre : rien de tout cela."""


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


def _mots(texte: str) -> list[str]:
    mots = re.findall(r"\w+", texte.casefold())
    return [mot for mot in mots if mot not in _PETITS_MOTS]


def _cite(titre: str, texte: str) -> bool:
    """Vrai si le titre reprend une phrase ou un bout de phrase des paroles."""
    mots, dits = _mots(titre), f" {' '.join(_mots(texte))} "
    taille = min(MOTS_CITES, len(mots))
    for debut in range(len(mots) - taille + 1):
        # « il y a un » n'est pas une citation : on allonge jusqu'à un vrai morceau.
        fin = debut + taille
        while fin < len(mots) and len("".join(mots[debut:fin])) < LETTRES_CITEES:
            fin += 1
        if len("".join(mots[debut:fin])) < LETTRES_CITEES and fin - debut < len(mots):
            continue
        if f" {' '.join(mots[debut:fin])} " in dits:
            return True
    return False


def _nettoyer(texte: Any, contexte: str = "") -> str:
    """Texte sur une ligne, sans hashtag ; vide s'il ne faut pas le proposer.

    Un mot fort reste permis si l'utilisateur l'a lui-même écrit dans ``contexte``.
    """
    if not isinstance(texte, str):
        return ""
    propre = " ".join(re.sub(r"#\w+|[<>«»“”\"]", "", texte).split())
    if _VULGAIRE.search(propre) or _A_LA_TROISIEME.search(propre):
        return ""
    if any(mot.casefold() not in _mots(contexte) for mot in _FORT.findall(propre)):
        return ""
    return propre[:1].upper() + propre[1:]


def trier_titres(titres: Any, texte: str = "", contexte: str = "") -> list[str]:
    """Titres à proposer : propres, sobres, différents et sans phrase du clip."""
    gardes: dict[str, str] = {}
    for titre in titres if isinstance(titres, list) else []:
        propre = re.sub(r"\s*(?:!|…|\.{2,})", "", _nettoyer(titre, contexte))
        propre = re.sub(r"(?<!\w)'([^']+)'(?!\w)", r"\1", propre).rstrip(". ")
        if not 8 <= len(propre) <= TITRE_MAX or propre in _SYSTEME_TITRES:
            continue
        if not _cite(propre, texte):
            gardes.setdefault(re.sub(r"\W+", "", propre).casefold(), propre)
    return list(gardes.values())


def _choisir(titres: list[str], scene: str) -> list[str]:
    """Les meilleurs titres selon le modèle ; les premiers s'il n'y arrive pas."""
    if len(titres) <= NOMBRE_TITRES:
        return titres
    numero = {"type": "integer", "minimum": 1, "maximum": len(titres)}
    choix = {"type": "array", "items": numero}
    choix |= {"minItems": NOMBRE_TITRES, "maxItems": NOMBRE_TITRES}
    schema = {"type": "object", "properties": {"choix": choix}, "required": ["choix"]}
    liste = "\n".join(f"{rang}. {titre}" for rang, titre in enumerate(titres, 1))
    try:
        numeros = _demander(_SYSTEME_CHOIX, f"{scene}\n\n{liste}", schema, 0).get("choix")
    except TitresErreur:
        numeros = None
    gardes = [
        titres[rang - 1]
        for rang in dict.fromkeys(numeros if isinstance(numeros, list) else [])
        if isinstance(rang, int) and 1 <= rang <= len(titres)
    ]
    return gardes[:NOMBRE_TITRES] or titres[:NOMBRE_TITRES]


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
    clip: Path,
    pic: float,
    duree: float,
    texte: str,
    jeu: str,
    contexte: str,
    consignes: Sequence[str] = (),
) -> dict[str, Any]:
    """Titres et description pour un clip, à relire par l'utilisateur.

    ``consignes`` vient des stats de la chaîne et passe avant les règles de base.
    """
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
    if contexte:
        lignes = [("Ce qui arrive", contexte), ("Décor", description_image)]
    else:
        # Sans les insultes, que le modèle prendrait pour ce qui se passe.
        dites = " / ".join(p for p in texte.split(" / ") if not _VULGAIRE.search(p))
        demande = f"Ce qu'on voit : {description_image or 'rien'}\nParoles : {dites or 'aucune'}"
        resume = _demander(_SYSTEME_RESUME, demande, _SCHEMA_RESUME, 0).get("resume")
        lignes = [("Ce qui arrive", str(resume or description_image).strip())]
    scene = "\n".join(
        f"{nom} : {valeur}" for nom, valeur in [("Jeu", jeu), *lignes] if valeur
    )
    systeme = _SYSTEME_TITRES
    if consignes:
        systeme += "\n\nCe qui marche sur cette chaîne, à suivre en priorité\n"
        systeme += "\n".join(f"- {consigne}" for consigne in consignes)
    candidats: list[Any] = []
    description = ""
    for essai, temperature in enumerate((0.3, 0.6, 0.8)):
        if essai == 2 and trier_titres(candidats, texte, contexte):
            break  # Le troisième essai ne sert que si tout a été écarté.
        reponse = _demander(systeme, scene, _SCHEMA_TITRES, temperature)
        recus = reponse.get("titres")
        candidats += recus if isinstance(recus, list) else []
        description = description or _nettoyer(reponse.get("description"), contexte)
    titres = trier_titres(candidats, texte, contexte)
    if not titres:
        raise TitresErreur(
            "L'IA n'a rien trouvé de correct. Écris ce qui se passe et réessaie."
        )
    tags = hashtags(jeu, str(vue.get("genre", "")))
    return {
        "titres": _choisir(titres, scene),
        "description": f"{description}\n\n{tags}".strip(),
    }


def classer_reaction(short: dict[str, Any], reactions: Sequence[str]) -> str | None:
    """Réaction qui domine dans un short, ou ``None`` si l'IA n'est pas prête."""
    schema = {
        "type": "object",
        "properties": {"reaction": {"type": "string", "enum": list(reactions)}},
        "required": ["reaction"],
    }
    texte = "\n".join(
        f"{nom} : {short[cle]}"
        for nom, cle in (
            ("Titre", "titre"),
            ("Description", "description"),
            ("Ce qui se passe", "contexte"),
            ("Paroles", "paroles"),
        )
        if short.get(cle)
    )
    try:
        accroche.verifier_modele()
        return _demander(_SYSTEME_REACTION, texte, schema, 0).get("reaction")
    except (accroche.AccrocheError, TitresErreur):
        return None
