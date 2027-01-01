"""Voix naturelles en français, téléchargées à la demande puis lues sur ce PC.

Le programme et le modèle sont Pocket TTS, de Kyutai (code MIT, modèle CC BY 4.0). Rien
n'est téléchargé sans un clic dans la page. Chaque fichier vient d'une version fixe et son
empreinte est vérifiée. Ensuite, tout marche sans Internet et aucun serveur n'est lancé.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from typing import Any
import unicodedata
import urllib.request
import wave
import zipfile

DOSSIER = Path(__file__).resolve().parent.parent / "models" / "voix"
# Change quand la liste des fichiers change : l'installation est alors refaite.
VERSION = "pocket-tts-4.0.1/0fc18535"
PROGRAMME = "pocket-tts.exe"
MARQUE = "installation.json"
DELAI_RESEAU = 30
DELAI_LECTURE = 180
MORCEAU = 256 * 1024
# Niveau moyen et crête visés (16 bits) : environ -20 dB et -1 dB.
NIVEAU = 3277
CRETE = 29204
_MODELE = (
    "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/"
    "0fc18535ef60b43603130f82832a2b6dbbe6b04b/languages/french/"
)


class VoixErreur(RuntimeError):
    """Erreur lisible de la voix de synthèse."""


@dataclass(frozen=True)
class Fichier:
    """Fichier à télécharger, avec sa taille et son empreinte attendues."""

    nom: str
    adresse: str
    taille: int
    sha256: str


@dataclass(frozen=True)
class VoixNaturelle:
    """Voix proposée ; seules des licences qui permettent de publier sont gardées."""

    fichier: Fichier
    licence: str


def _voix(nom: str, taille: int, sha256: str, licence: str) -> VoixNaturelle:
    fichier = f"{nom}.safetensors"
    return VoixNaturelle(
        Fichier(fichier, f"{_MODELE}embeddings/{fichier}", taille, sha256), licence
    )


# Cette archive marche aussi sur les processeurs sans AVX2, à la même vitesse.
ARCHIVE = Fichier(
    "pocket-tts.zip",
    "https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.2/"
    "pocket-tts-4.0.1-x86_64-pc-windows-msvc-v2.zip",
    7_865_558,
    "90d8edeeac6a8e9855045f43c10a9f46b980d687b8931c09062b287f2aeb97f7",
)
MODELE = Fichier(
    "modele.safetensors",
    _MODELE + "model.safetensors",
    219_029_196,
    "56366cfed6c25bfcd3bf4c61e66e06efaf52e78a5d06e1dcade1c588495bc699",
)
VOCABULAIRE = Fichier(
    "vocabulaire.json",
    _MODELE + "tokenizer.json",
    246_403,
    "6211acffe9cb95172f71f0051f18e26ea305b2b32ea00b331ee976551c70887f",
)
VOIX = {
    "Estelle (naturelle)": _voix(
        "estelle", 7_571_256,
        "d9efd55657f74ba9483caec23f9fd1d155e121b058feef86af3760d54ea8aa15",
        "CC0, Kyutai",
    ),
    "Javert (naturelle)": _voix(
        "javert", 6_145_848,
        "de53da3263a749289bfed884faab4aba87541133828af506412f88becd3adbc1",
        "CC0, don de voix Unmute",
    ),
    "Éponine (naturelle)": _voix(
        "eponine", 6_932_280,
        "8e216220a7e8a69f7aa01ec85db2e63a445f9af6b907c43640a53a1889e6125b",
        "CC BY 4.0, corpus VCTK",
    ),
}  # fmt: skip

# Réglages du modèle français, repris de Pocket TTS, avec des fichiers locaux seulement.
_CONFIGURATION = """\
weights_path: {modele}
remove_semicolons: true
replace_characters:
  '"': ''
  '“': ''
  '”': ''
  '„': ''
  '«': ''
  '»': ''
  '’': "'"
  '‘': "'"
  ':': ','
  '(': ''
  ')': ''
  '[': ''
  ']': ''
  '–': ','
flow_lm:
  insert_bos_before_voice: true
  dtype: float32
  flow: {{depth: 6, dim: 512}}
  transformer: {{d_model: 1024, hidden_scale: 4, max_period: 10000, num_heads: 16, num_layers: 6}}
  lookup_table: {{dim: 1024, n_bins: 4000, tokenizer: tokenizers, tokenizer_path: {vocabulaire}}}
mimi:
  dtype: float32
  sample_rate: 24000
  inner_dim: 32
  outer_dim: 512
  channels: 1
  frame_rate: 12.5
  seanet:
    dimension: 512
    channels: 1
    n_filters: 64
    n_residual_layers: 1
    ratios: [6, 5, 4]
    kernel_size: 7
    residual_kernel_size: 3
    last_kernel_size: 3
    dilation_base: 2
    pad_mode: constant
    compress: 2
  transformer:
    d_model: 512
    num_heads: 8
    num_layers: 2
    layer_scale: 0.01
    context: 250
    dim_feedforward: 2048
    input_dimension: 512
    output_dimensions: [512]
  quantizer: {{dimension: 32, output_dimension: 512}}
"""


def _fichiers() -> list[Fichier]:
    return [MODELE, VOCABULAIRE, *(voix.fichier for voix in VOIX.values())]


def taille_totale() -> int:
    return ARCHIVE.taille + sum(fichier.taille for fichier in _fichiers())


def _complet(fichier: Fichier) -> bool:
    try:
        return (DOSSIER / fichier.nom).stat().st_size == fichier.taille
    except OSError:
        return False


def est_installee() -> bool:
    try:
        marque = json.loads((DOSSIER / MARQUE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(marque, dict)
        and marque.get("version") == VERSION
        and (DOSSIER / PROGRAMME).is_file()
        and all(_complet(fichier) for fichier in _fichiers())
    )


def lister() -> list[dict[str, str]]:
    """Voix utilisables tout de suite ; vide avant le téléchargement."""
    if not est_installee():
        return []
    return [{"nom": nom, "langue": "fr-FR"} for nom in VOIX]


class Installation:
    """Téléchargement des voix dans un fil séparé, un seul à la fois."""

    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self._en_cours = False
        self._recu = 0
        self._erreur: str | None = None

    def etat(self) -> dict[str, Any]:
        with self._verrou:
            etat = {
                "en_cours": self._en_cours, "recu": self._recu, "erreur": self._erreur,
            }  # fmt: skip
        return {
            **etat,
            "total": taille_totale(),
            "installees": not etat["en_cours"] and est_installee(),
        }

    def lancer(self) -> None:
        with self._verrou:
            if self._en_cours:
                return
            self._en_cours, self._recu, self._erreur = True, 0, None
        threading.Thread(target=self._travailler, daemon=True).start()

    def _travailler(self) -> None:
        erreur = None
        try:
            self._installer()
        except VoixErreur as exc:
            erreur = str(exc)
        except (OSError, http.client.HTTPException):
            # Coupure d'Internet, disque plein ou fichier bloqué.
            erreur = (
                "le téléchargement s'est arrêté ; vérifie Internet et la place sur le "
                "disque, puis réessaie"
            )
        except Exception:
            erreur = "les voix téléchargées ne peuvent pas être installées"
        finally:
            with self._verrou:
                self._en_cours, self._erreur = False, erreur

    def _avancer(self, octets: int) -> None:
        with self._verrou:
            self._recu += octets

    def _installer(self) -> None:
        if os.name != "nt":
            raise VoixErreur("ces voix ont besoin de Windows")
        if est_installee():
            return
        DOSSIER.mkdir(parents=True, exist_ok=True)
        (DOSSIER / MARQUE).unlink(missing_ok=True)
        # Les fichiers déjà complets ne sont pas repris après une coupure.
        for fichier in _fichiers():
            if _complet(fichier) and _empreinte(DOSSIER / fichier.nom) == fichier.sha256:
                self._avancer(fichier.taille)
            else:
                telecharger(fichier, DOSSIER, self._avancer)
        archive = telecharger(ARCHIVE, DOSSIER, self._avancer)
        _extraire_programme(archive)
        archive.unlink(missing_ok=True)
        (DOSSIER / MARQUE).write_text(json.dumps({"version": VERSION}), encoding="utf-8")


def _empreinte(chemin: Path) -> str:
    with chemin.open("rb") as lu:
        return hashlib.file_digest(lu, "sha256").hexdigest()


def telecharger(fichier: Fichier, dossier: Path, avancer: Any) -> Path:
    """Télécharge un fichier ; il n'est gardé que si son empreinte est la bonne."""
    sortie = dossier / fichier.nom
    provisoire = dossier / f"{fichier.nom}.partiel"
    empreinte, recu = hashlib.sha256(), 0
    try:
        with (
            urllib.request.urlopen(fichier.adresse, timeout=DELAI_RESEAU) as reponse,
            provisoire.open("wb") as ecrit,
        ):
            while morceau := reponse.read(MORCEAU):
                recu += len(morceau)
                if recu > fichier.taille:
                    break
                empreinte.update(morceau)
                ecrit.write(morceau)
                avancer(len(morceau))
        if recu < fichier.taille:
            raise VoixErreur("le téléchargement a été coupé ; réessaie")
        if recu != fichier.taille or empreinte.hexdigest() != fichier.sha256:
            raise VoixErreur("un fichier téléchargé n'est pas celui attendu ; il est refusé")
        os.replace(provisoire, sortie)
    finally:
        provisoire.unlink(missing_ok=True)
    return sortie


def _extraire_programme(archive: Path) -> None:
    """Sort seulement le programme, sous un nom fixe."""
    provisoire = DOSSIER / f"{PROGRAMME}.partiel"
    try:
        with zipfile.ZipFile(archive) as lue:
            noms = [
                nom for nom in lue.namelist() if nom.rsplit("/", 1)[-1] == PROGRAMME
            ]
            if len(noms) != 1:
                raise VoixErreur("le programme des voix est introuvable")
            with lue.open(noms[0]) as source, provisoire.open("wb") as ecrit:
                shutil.copyfileobj(source, ecrit)
        os.replace(provisoire, DOSSIER / PROGRAMME)
    except zipfile.BadZipFile:
        raise VoixErreur("le programme des voix est illisible") from None
    finally:
        provisoire.unlink(missing_ok=True)


def texte_a_lire(texte: str) -> str:
    """Texte sans ses emojis, que le modèle ne sait pas dire."""
    garde = "".join(
        " " if unicodedata.category(c) in ("So", "Sk", "Cs", "Co", "Cn") else c
        for c in texte
        if c not in "\u200d\ufe0e\ufe0f"
    )
    return " ".join(garde.split())


_UNITES = (
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
    "quinze seize dix-sept dix-huit dix-neuf"
).split()
_DIZAINES = "_ _ vingt trente quarante cinquante soixante soixante quatre-vingt quatre-vingt".split()


def en_lettres(nombre: int) -> str:
    """Nombre en français, jusqu'à 999 999 999."""
    if nombre < 20:
        return _UNITES[nombre]
    if nombre < 100:
        dizaine, reste = divmod(nombre, 10)
        if dizaine in (7, 9):
            reste += 10
        if reste == 0:
            return _DIZAINES[dizaine] + ("s" if dizaine == 8 else "")
        liaison = " et " if reste in (1, 11) and dizaine < 8 else "-"
        return _DIZAINES[dizaine] + liaison + _UNITES[reste]
    for valeur, mot in ((1_000_000, "million"), (1000, "mille"), (100, "cent")):
        if nombre >= valeur:
            fois, reste = divmod(nombre, valeur)
            pluriel = "s" if fois > 1 and (mot == "million" or mot == "cent" and not reste) else ""
            devant = "" if fois == 1 and mot != "million" else en_lettres(fois) + " "
            return f"{devant}{mot}{pluriel}" + (f" {en_lettres(reste)}" if reste else "")
    raise AssertionError


def nombres_en_lettres(texte: str) -> str:
    """Écrit les nombres en lettres : le modèle lit mal les chiffres."""

    def mot(trouve: re.Match[str]) -> str:
        chiffres = re.sub(r"\s", "", trouve[0])
        if len(chiffres) > 9 or (chiffres[0] == "0" and len(chiffres) > 1):
            dit = " ".join(_UNITES[int(chiffre)] for chiffre in chiffres)
        else:
            dit = en_lettres(int(chiffres))
        return f" {dit} "

    texte = re.sub(r"(?<=\d)[.,](?=\d)", " virgule ", texte)
    texte = re.sub(r"(?<=\d)\s?%", " pour cent", texte)
    texte = re.sub(r"[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?![0-9])|[0-9]+", mot, texte)
    return re.sub(r"\s+([,.])", r"\1", " ".join(texte.split()))


def egaliser(chemin: Path) -> None:
    """Met toutes les voix au même niveau : elles sont enregistrées très différemment."""
    with wave.open(str(chemin), "rb") as lu:
        reglages, sons = lu.getparams(), array("h", lu.readframes(lu.getnframes()))
    crete = max(map(abs, sons), default=0)
    if reglages.sampwidth != 2 or not crete:
        return
    niveau = math.sqrt(sum(son * son for son in sons) / len(sons))
    gain = min(NIVEAU / niveau, CRETE / crete)
    with wave.open(str(chemin), "wb") as ecrit:
        ecrit.setparams(reglages)
        ecrit.writeframes(array("h", (round(son * gain) for son in sons)).tobytes())


def lire(texte: str, nom: str, sortie: Path) -> None:
    """Lit un texte dans ``sortie`` (WAV mono, 24 kHz)."""
    if not est_installee():
        raise VoixErreur(
            "les voix naturelles ne sont pas installées : télécharge-les dans l'onglet "
            "Voix, ou choisis une voix de Windows"
        )
    propre = nombres_en_lettres(texte_a_lire(texte))
    if not any(c.isalnum() for c in propre):
        raise VoixErreur("il n'y a aucun mot à lire")
    env = {
        cle: valeur
        for cle, valeur in os.environ.items()
        if not cle.upper().startswith(("HF_", "HUGGING"))
    }
    env["HF_HUB_OFFLINE"] = "1"
    options: dict[str, Any] = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    with tempfile.TemporaryDirectory(prefix="clips_voix_") as dossier:
        configuration = Path(dossier) / "modele.yaml"
        # Une chaîne JSON est aussi une chaîne YAML : aucun chemin à échapper.
        configuration.write_text(
            _CONFIGURATION.format(
                modele=json.dumps(str(DOSSIER / MODELE.nom)),
                vocabulaire=json.dumps(str(DOSSIER / VOCABULAIRE.nom)),
            ),
            encoding="utf-8",
        )
        try:
            # Le texte passe par l'entrée standard : il ne peut pas devenir une option.
            resultat = subprocess.run(
                [
                    str(DOSSIER / PROGRAMME), "generate", "--quiet", "--text", "-",
                    "--voice", str(DOSSIER / VOIX[nom].fichier.nom),
                    "--config", str(configuration),
                    "--output-path", str(sortie.resolve()),
                ],
                input=propre.encode("utf-8"),
                capture_output=True,
                timeout=DELAI_LECTURE,
                env=env,
                cwd=dossier,
                check=False,
                **options,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            raise VoixErreur("la voix naturelle ne répond pas") from None
    if resultat.returncode != 0:
        raise VoixErreur("la voix naturelle n'a pas pu lire ce texte")
