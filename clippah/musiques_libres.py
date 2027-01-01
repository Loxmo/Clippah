"""Musiques libres cherchées sur Openverse, puis téléchargées sur ce PC.

Seules les licences qui permettent de monétiser et de monter une vidéo sont gardées :
CC0, domaine public et CC BY. La page n'envoie que l'identifiant d'un morceau : son
adresse est relue chez Openverse, puis contrôlée à chaque redirection.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
import html
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from media import MediaError
from parametres import Parametres

URL_API = "https://api.openverse.org/v1/"
URL_INSCRIPTION = "https://api.openverse.org/v1/#tag/auth/operation/register"
AGENT = "Clippah"
# Ni NC (chaîne monétisée), ni ND (un montage est une adaptation), ni SA.
LICENCES = {"cc0": "CC0", "pdm": "Domaine public", "by": "CC BY"}
DELAI_RESEAU = 20
DELAI_TOTAL = 90
TAILLE_MAX = 20 * 1024 * 1024
DUREE_MAX = 15 * 60
REDIRECTIONS_MAX = 5
MORCEAU = 128 * 1024
CACHE = 24 * 3600
MORCEAUX_GARDES = 4
TEXTE_MAX = 100
SUFFIXE_CREDIT = ".credit.json"
_IDENT_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class MusiqueErreur(RuntimeError):
    """Erreur lisible pendant la recherche ou l'ajout d'une musique."""


def _texte(valeur: Any, maximum: int = 120) -> str:
    """Texte sur une ligne, sans les signes que YouTube refuse."""
    propre = html.unescape(valeur) if isinstance(valeur, str) else ""
    return " ".join(re.sub(r"[<>\x00-\x1f]", " ", propre).split())[:maximum].strip()


def _lien(valeur: Any) -> str:
    """Adresse web simple, ou rien."""
    if isinstance(valeur, str) and re.fullmatch(r"https?://[^\s<>\"']{3,500}", valeur):
        return valeur
    return ""


def fiche(brute: Any) -> dict[str, Any] | None:
    """Ce que la page affiche d'un morceau ; ``None`` s'il ne peut pas être proposé."""
    if not isinstance(brute, dict):
        return None
    ident, licence, duree = brute.get("id"), brute.get("license"), brute.get("duration")
    titre, page = _texte(brute.get("title")), _lien(brute.get("foreign_landing_url"))
    if (
        not isinstance(ident, str)
        or not _IDENT_RE.fullmatch(ident)
        or licence not in LICENCES
        or brute.get("category") != "music"
        or brute.get("mature") is True
        or not isinstance(duree, (int, float))
        or not 0 < duree <= DUREE_MAX * 1000
        or not titre
        or not page
    ):
        return None
    version = brute.get("license_version")
    nom = LICENCES[licence]
    if licence == "by" and isinstance(version, str) and re.fullmatch(r"\d\.\d", version):
        nom += f" {version}"
    adresse = _lien(brute.get("license_url"))
    if urllib.parse.urlsplit(adresse).hostname != "creativecommons.org":
        adresse = ""
    return {
        "id": ident,
        "titre": titre,
        "artiste": _texte(brute.get("creator")) or "artiste inconnu",
        "duree": round(duree / 1000),
        "licence": nom,
        "licence_url": adresse,
        "credit_obligatoire": licence == "by",
        "source": _texte(brute.get("source"), 40),
        "page": page,
    }


def ligne_credit(morceau: dict[str, Any]) -> str:
    """Crédit demandé par CC BY : auteur, titre, licence, liens et mention du montage."""
    licence = morceau["licence"]
    if morceau["licence_url"]:
        licence += f", {morceau['licence_url']}"
    return (
        f"Musique : « {morceau['titre']} » de {morceau['artiste']} ({licence}), "
        f"extrait monté. {morceau['page']}"
    )


def _adresses_publiques(hote: str) -> list[str]:
    """Adresses d'un site, refusées dès qu'une seule est locale ou privée."""
    adresses = list(
        dict.fromkeys(
            str(info[4][0])
            for info in socket.getaddrinfo(hote, 443, type=socket.SOCK_STREAM)
        )
    )
    for adresse in adresses:
        ip = ipaddress.ip_address(adresse.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise MusiqueErreur("l'adresse de ce morceau est refusée")
    return adresses


class _Connexion(http.client.HTTPSConnection):
    """Connexion HTTPS vers l'adresse qui vient d'être contrôlée, et aucune autre."""

    def connect(self) -> None:
        erreur: OSError = OSError("aucune adresse")
        for adresse in _adresses_publiques(self.host):
            try:
                brute = socket.create_connection((adresse, 443), self.timeout)
            except OSError as exc:
                erreur = exc
                continue
            self.sock = ssl.create_default_context().wrap_socket(
                brute, server_hostname=self.host
            )
            return
        raise erreur


def _telecharger(adresse: str) -> bytes:
    """Contenu d'une adresse ; chaque redirection est contrôlée comme la première."""
    limite = time.monotonic() + DELAI_TOTAL
    for _ in range(REDIRECTIONS_MAX + 1):
        try:
            parties = urllib.parse.urlsplit(adresse)
            port = parties.port
        except ValueError:
            raise MusiqueErreur("l'adresse de ce morceau est refusée") from None
        if (
            parties.scheme != "https"
            or not parties.hostname
            or port not in (None, 443)
            or parties.username is not None
        ):
            raise MusiqueErreur("l'adresse de ce morceau est refusée")
        connexion = _Connexion(parties.hostname, timeout=DELAI_RESEAU)
        try:
            chemin = urllib.parse.quote(parties.path or "/", safe="/%:@!$&'()*+,;=~-._")
            if parties.query:
                chemin += "?" + urllib.parse.quote(parties.query, safe="%/:@!$&'()*+,;=~-._?")
            connexion.request("GET", chemin, headers={"User-Agent": AGENT})
            reponse = connexion.getresponse()
            if reponse.status in (301, 302, 303, 307, 308):
                adresse = urllib.parse.urljoin(adresse, reponse.getheader("Location", ""))
                continue
            if reponse.status != 200:
                raise MusiqueErreur("le site de ce morceau ne le donne plus")
            contenu = bytearray()
            while morceau := reponse.read(MORCEAU):
                contenu += morceau
                if len(contenu) > TAILLE_MAX:
                    raise MusiqueErreur("ce morceau est trop lourd (20 Mo au plus)")
                if time.monotonic() > limite:
                    raise MusiqueErreur("ce morceau met trop de temps à arriver")
            attendu = reponse.getheader("Content-Length", "")
            if attendu.isdigit() and len(contenu) < int(attendu):
                raise MusiqueErreur("le téléchargement a été coupé ; réessaie")
            return bytes(contenu)
        except (OSError, http.client.HTTPException):
            raise MusiqueErreur("impossible de télécharger ce morceau ; réessaie") from None
        finally:
            connexion.close()
    raise MusiqueErreur("l'adresse de ce morceau est refusée")


def _extension(contenu: bytes) -> str:
    """Extension d'après les premiers octets, jamais d'après le nom annoncé."""
    if contenu[:3] == b"ID3" or (
        len(contenu) > 1 and contenu[0] == 0xFF and contenu[1] & 0xE0 == 0xE0
    ):
        return ".mp3"
    if contenu[:4] == b"OggS":
        return ".ogg"
    if contenu[:4] == b"fLaC":
        return ".flac"
    if contenu[:4] == b"RIFF" and contenu[8:12] == b"WAVE":
        return ".wav"
    if contenu[4:8] == b"ftyp":
        return ".m4a"
    raise MusiqueErreur("ce fichier n'est pas une musique")


class MusiquesLibres:
    """Recherche, écoute et ajout ; ``dossier`` garde la clé facultative."""

    def __init__(self, parametres: Parametres, dossier: Path) -> None:
        self._parametres = parametres
        self._identifiants = dossier / "identifiants.json"
        self._verrou = threading.Lock()
        self._telechargement = threading.Lock()
        self._recherches: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
        self._morceaux: OrderedDict[str, tuple[dict[str, Any], bytes]] = OrderedDict()
        self._jeton: tuple[str, float] | None = None
        self._restantes: int | None = None  # recherches encore permises aujourd'hui

    # Clé facultative

    def _cle(self) -> dict[str, str] | None:
        try:
            donnees = json.loads(self._identifiants.read_text(encoding="utf-8"))
            return {nom: str(donnees[nom]) for nom in ("client_id", "client_secret")}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def etat(self) -> dict[str, Any]:
        """État affiché dans Paramètres ; ne contient jamais la clé."""
        return {"cle": self._cle() is not None, "inscription": URL_INSCRIPTION}

    def enregistrer_cle(self, donnees: Any) -> None:
        """Vérifie la clé auprès d'Openverse, puis la range hors du projet."""
        donnees = donnees if isinstance(donnees, dict) else {}
        cle = {}
        for nom in ("client_id", "client_secret"):
            valeur = donnees.get(nom)
            valeur = valeur.strip() if isinstance(valeur, str) else ""
            if not re.fullmatch(r"[\x21-\x7e]{8,300}", valeur):
                raise ValueError("client_id et client_secret attendus")
            cle[nom] = valeur
        jeton = self._demander_jeton(cle)
        self._identifiants.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self._identifiants.with_suffix(".tmp")
        provisoire.write_text(json.dumps(cle), encoding="utf-8")
        os.replace(provisoire, self._identifiants)
        with self._verrou:
            self._jeton = jeton

    def retirer_cle(self) -> None:
        self._identifiants.unlink(missing_ok=True)
        with self._verrou:
            self._jeton = None

    def _demander_jeton(self, cle: dict[str, str]) -> tuple[str, float]:
        corps = urllib.parse.urlencode({**cle, "grant_type": "client_credentials"})
        try:
            donnees, _ = self._appeler("auth_tokens/token/", corps=corps.encode("ascii"))
            return str(donnees["access_token"]), time.time() + float(donnees["expires_in"]) - 60
        except (KeyError, TypeError, ValueError):
            raise MusiqueErreur("Openverse a donné une réponse inattendue") from None

    def _jeton_acces(self) -> str | None:
        cle = self._cle()
        if cle is None:
            return None
        with self._verrou:
            jeton = self._jeton
        if jeton is None or jeton[1] < time.time():
            jeton = self._demander_jeton(cle)
            with self._verrou:
                self._jeton = jeton
        return jeton[0]

    def _appeler(
        self, chemin: str, *, corps: bytes | None = None, jeton: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        """Réponse d'Openverse et ses en-têtes ; aucune erreur ne cite la clé."""
        entetes = {"User-Agent": AGENT, "Accept": "application/json"}
        if jeton:
            entetes["Authorization"] = f"Bearer {jeton}"
        requete = urllib.request.Request(URL_API + chemin, data=corps, headers=entetes)
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_RESEAU) as reponse:
                donnees = json.loads(reponse.read(5 * 1024 * 1024))
                entetes_lus = reponse.headers
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 429:
                raise MusiqueErreur(
                    "la limite de recherches d'Openverse est atteinte ; réessaie demain, "
                    "ou ajoute une clé gratuite dans Paramètres"
                ) from None
            if exc.code == 404:
                raise MusiqueErreur("ce morceau n'existe plus sur Openverse") from None
            if exc.code in (400, 401, 403) and (corps or jeton):
                raise MusiqueErreur(
                    "Openverse refuse la clé ; vérifie-la dans Paramètres, et ton e-mail"
                ) from None
            raise MusiqueErreur("Openverse ne répond pas bien ; réessaie plus tard") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise MusiqueErreur("Openverse est injoignable ; vérifie Internet") from None
        if not isinstance(donnees, dict):
            raise MusiqueErreur("Openverse a donné une réponse inattendue")
        return donnees, entetes_lus

    # Recherche, écoute et ajout

    def chercher(self, texte: Any, page: Any = 1) -> dict[str, Any]:
        """Une page de résultats ; la même recherche n'est pas refaite avant un jour."""
        texte = " ".join(texte.split()) if isinstance(texte, str) else ""
        if not 2 <= len(texte) <= TEXTE_MAX:
            raise ValueError("écris quelques mots à chercher")
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= 12:
            raise ValueError("page invalide")
        cle = texte.casefold(), page
        with self._verrou:
            date_cache, connu = self._recherches.get(cle, (0.0, {}))
        if not connu or time.time() - date_cache > CACHE:
            requete = urllib.parse.urlencode(
                {
                    "q": texte, "category": "music", "license": ",".join(LICENCES),
                    "page_size": 20, "page": page,
                }
            )  # fmt: skip
            jeton = self._jeton_acces()
            donnees, entetes = self._appeler(f"audio/?{requete}", jeton=jeton)
            bruts, pages = donnees.get("results"), donnees.get("page_count")
            restantes = None if jeton else entetes.get("x-ratelimit-available-anon_search")
            connu = {
                "morceaux": [
                    morceau
                    for brut in (bruts if isinstance(bruts, list) else [])
                    if (morceau := fiche(brut)) is not None
                ],
                "suite": isinstance(pages, int) and page < min(pages, 12),
            }
            with self._verrou:
                self._recherches[cle] = time.time(), connu
                self._restantes = (
                    int(restantes) if restantes and restantes.isdigit() else None
                )
        ajoutes = self._ajoutes()
        return {
            **connu,
            "restantes": self._restantes,
            "morceaux": [
                {**morceau, "ajoute": ajoutes.get(morceau["id"])}
                for morceau in connu["morceaux"]
            ],
        }

    def ecouter(self, ident: str) -> tuple[dict[str, Any], bytes]:
        """Fiche relue chez Openverse et contenu du morceau, gardé un moment en mémoire."""
        if not _IDENT_RE.fullmatch(ident):
            raise ValueError("morceau invalide")
        with self._telechargement:
            if ident not in self._morceaux:
                brute, _ = self._appeler(f"audio/{ident}/", jeton=self._jeton_acces())
                morceau = fiche(brute)
                if morceau is None or morceau["id"] != ident:
                    raise MusiqueErreur("la licence de ce morceau ne convient pas")
                contenu = _telecharger(str(brute.get("url") or ""))
                _extension(contenu)
                self._morceaux[ident] = morceau, contenu
                while len(self._morceaux) > MORCEAUX_GARDES:
                    self._morceaux.popitem(last=False)
            self._morceaux.move_to_end(ident)
            return self._morceaux[ident]

    def ajouter(self, ident: str) -> str:
        """Range le morceau avec les autres musiques ; renvoie son nom."""
        if nom := self._ajoutes().get(ident):
            return nom
        morceau, contenu = self.ecouter(ident)
        with self._telechargement:
            if nom := self._ajoutes().get(ident):
                return nom
            base = f"{morceau['titre'][:50]} - {morceau['artiste'][:25]}".replace("/", "_")
            base = base.replace("\\", "_")
            presents = {nom.casefold() for nom in self._parametres.liste_musiques()}
            extension, essai, rang = _extension(contenu), base, 1
            while f"{essai}{extension}".casefold() in presents:
                rang += 1
                essai = f"{base} ({rang})"
            try:
                nom = self._parametres.ajouter_musique(f"{essai}{extension}", contenu)
            except ValueError as exc:
                raise MusiqueErreur(str(exc)) from None
            except MediaError:
                raise MusiqueErreur("ce fichier n'est pas une musique") from None
            musique = self._parametres.musiques / nom
            try:
                credit = {**morceau, "ajoute_le": date.today().isoformat()}
                musique.with_name(nom + SUFFIXE_CREDIT).write_text(
                    json.dumps(credit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            except OSError:
                # Sans son crédit, le morceau ne pourrait pas être publié correctement.
                musique.unlink(missing_ok=True)
                raise
        return nom

    def credits(self) -> dict[str, dict[str, Any]]:
        """Crédit de chaque musique venue d'Openverse, par nom de fichier."""
        resultat = {}
        for nom in self._parametres.liste_musiques():
            try:
                lu = json.loads(
                    (self._parametres.musiques / (nom + SUFFIXE_CREDIT)).read_text("utf-8")
                )
                resultat[nom] = {
                    "id": str(lu["id"]),
                    "ligne": ligne_credit(lu),
                    "obligatoire": lu["credit_obligatoire"] is True,
                }
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return resultat

    def _ajoutes(self) -> dict[str, str]:
        return {credit["id"]: nom for nom, credit in self.credits().items()}
