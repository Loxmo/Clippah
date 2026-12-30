"""File d'attente des shorts : un calendrier, et YouTube les publie aux dates prévues.

Un clip ajouté attend un jour, choisi sur le calendrier ; l'heure se choisit toute
seule. « Tout programmer » confirme les clips placés et prêts, avec leurs dates : Clippah les envoie alors un par un, en privé, avec une date de sortie, et
YouTube les publie tout seul. Rien ne part sans cette confirmation.

La file est enregistrée dans ``parametres/file_attente.json``, que Git ignore : un
envoi confirmé reprend au prochain lancement.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime, time, timedelta, timezone, tzinfo
import hashlib
import json
import os
from pathlib import Path
import threading
import traceback
from typing import Any
import uuid

from bibliotheque import ClipEntry
import envoi_tiktok
import envoi_youtube
import file_tiktok
from montage_fichier import chemin_vertical
import youtube

# États d'un élément de la file.
ATTENTE = "attente"  # ajouté, pas encore confirmé
CONFIRME = "confirme"  # confirmé, partira tout seul
INCERTAIN = "incertain"  # envoi coupé à la fin : à chercher sur la chaîne
PROGRAMME = "programme"  # sur YouTube, avec sa date de sortie
PUBLIE = "publie"
ANNULE = "annule"  # sortie annulée dans YouTube Studio
SUPPRIME = "supprime"  # plus sur la chaîne
REFUSE = "refuse"  # refusé par YouTube après l'envoi
ETATS = (ATTENTE, CONFIRME, INCERTAIN, PROGRAMME, PUBLIE, ANNULE, SUPPRIME, REFUSE)
A_ENVOYER = (ATTENTE, CONFIRME, INCERTAIN)
ACTIFS = (*A_ENVOYER, PROGRAMME)
# Une vidéo annulée ou absente peut revenir : elle reste suivie.
SUIVIS = (PROGRAMME, ANNULE, SUPPRIME)

RYTHME_DEFAUT = {"jours": [0, 1, 2, 3, 4, 5, 6], "heure": "18:00"}
# YouTube publie tout de suite si la date est passée à la fin de l'envoi.
MARGE = timedelta(minutes=30)
# Un même jour : l'heure préférée d'abord, puis le plus loin possible des autres
# vidéos, entre midi et 21 h, sans jamais les coller.
ECART = timedelta(minutes=30)
PAS = 30
DEBUT_JOURNEE, FIN_JOURNEE = 12 * 60, 21 * 60
DELAI_VERIFICATION = timedelta(minutes=10)
DELAI_PANNE = timedelta(minutes=10)
REPOS = 30.0
# Une lecture de la chaîne plus vieille est refaite avant de confirmer ou d'envoyer.
FRAICHEUR = timedelta(minutes=1)
TERMINES_AFFICHES = 20

TROP_TARD = "Le jour choisi est passé. Choisis-en un autre sur le calendrier."
JOUR_PLEIN = "Il ne reste plus d'heure libre ce jour-là. Choisis un autre jour."
CHANGE = "Tu as changé {} depuis ta confirmation. Relis, puis programme-le à nouveau."


class FileRefus(ValueError):
    """Action impossible ; le message est destiné à l'utilisateur."""


# Dates


def iso(instant: datetime) -> str:
    """Date UTC au format de YouTube."""
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lire_date(texte: Any) -> datetime | None:
    try:
        instant = datetime.fromisoformat(texte)
    except (TypeError, ValueError):
        return None
    return instant.astimezone(timezone.utc) if instant.tzinfo else None


def verifier_rythme(donnees: Any) -> dict[str, Any]:
    donnees = donnees if isinstance(donnees, dict) else {}
    jours, heure = donnees.get("jours"), donnees.get("heure")
    if not isinstance(jours, list) or not all(
        type(jour) is int and 0 <= jour <= 6 for jour in jours
    ):
        raise FileRefus("Jours invalides.")
    if not jours:
        raise FileRefus("Choisis au moins un jour.")
    try:
        heure = datetime.strptime(heure, "%H:%M").strftime("%H:%M")
    except (TypeError, ValueError):
        raise FileRefus("Heure invalide.") from None
    return {"jours": sorted(set(jours)), "heure": heure}


def creneaux(
    rythme: dict[str, Any],
    depuis: datetime,
    pris: Iterable[datetime] = (),
    fuseau: tzinfo | None = None,
) -> Iterator[datetime]:
    """Prochains créneaux libres, en UTC : un seul short par jour.

    L'heure est celle du PC. Sans ``fuseau``, Windows donne le décalage de chaque
    date, donc l'heure d'été et d'hiver (zoneinfo n'a pas ses données sous Windows).
    """
    jours_pris = {instant.astimezone(fuseau).date() for instant in pris}
    heure = time.fromisoformat(rythme["heure"])
    jour: date = depuis.astimezone(fuseau).date()
    while True:
        if jour.weekday() in rythme["jours"] and jour not in jours_pris:
            local = datetime.combine(jour, heure, tzinfo=fuseau)
            instant = local.astimezone(timezone.utc)
            if instant >= depuis:
                yield instant
        jour += timedelta(days=1)


def heures_du_jour(
    jour: date,
    heure: str,
    nombre: int,
    depuis: datetime,
    pris: Iterable[datetime] = (),
    fuseau: tzinfo | None = None,
) -> list[datetime]:
    """Heures choisies pour ``nombre`` shorts de ce jour, en UTC et dans l'ordre.

    Il y en a moins que demandé si la journée est pleine ou presque finie.
    """
    pris = list(pris)
    preferee = time.fromisoformat(heure)
    base = preferee.hour * 60 + preferee.minute
    debut, fin = min(DEBUT_JOURNEE, base), max(FIN_JOURNEE, base)
    possibles = [
        datetime.combine(jour, time(*divmod(minute, 60)), tzinfo=fuseau).astimezone(
            timezone.utc
        )
        for minute in range(debut + (base - debut) % PAS, fin + 1, PAS)
    ]
    souhaitee = datetime.combine(jour, preferee, tzinfo=fuseau).astimezone(timezone.utc)
    du_jour = [instant for instant in pris if instant.astimezone(fuseau).date() == jour]
    choisies: list[datetime] = []
    while len(choisies) < nombre:
        libres = [
            instant
            for instant in possibles
            if instant >= depuis
            and all(abs(instant - autre) >= ECART for autre in pris + choisies)
        ]
        if not libres:
            break
        occupees = du_jour + choisies

        def merite(instant: datetime) -> tuple[bool, timedelta, timedelta]:
            espace = min((abs(instant - autre) for autre in occupees), default=ECART)
            return instant == souhaitee, espace, -abs(instant - souhaitee)

        choisies.append(max(libres, key=merite))
    return sorted(choisies)


def lire_jour(texte: Any) -> date | None:
    try:
        return date.fromisoformat(texte)
    except (TypeError, ValueError):
        return None


def demain_youtube(maintenant: datetime) -> datetime:
    """Prochaine remise à zéro du quota : minuit en Californie, 8 h UTC au plus."""
    reprise = maintenant.astimezone(timezone.utc).replace(
        hour=8, minute=10, second=0, microsecond=0
    )
    return reprise if reprise > maintenant else reprise + timedelta(days=1)


# Fichier


def _element_valide(element: Any) -> bool:
    return (
        isinstance(element, dict)
        and all(isinstance(element.get(nom), str) for nom in ("id", "cle", "titre"))
        and element.get("etat") in ETATS
        and (element["etat"] in (ATTENTE,) or lire_date(element.get("date")) is not None)
        and (element["etat"] not in SUIVIS or isinstance(element.get("video"), str))
        and (
            element["etat"] not in (CONFIRME, INCERTAIN)
            or isinstance(element.get("description"), str)
            and type(element.get("version")) is int
        )
    )


class FileAttente:
    """Liste ordonnée des clips, et fil d'exécution qui envoie ceux confirmés."""

    def __init__(
        self,
        chemin: Path,
        envois: envoi_youtube.Envois,
        connexion: Any,
        gardes: Callable[[], Iterable[ClipEntry]],
        etat_video: Callable[[ClipEntry], str],
        *,
        envois_tiktok: envoi_tiktok.Envois | None = None,
        horloge: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        fuseau: tzinfo | None = None,
        automatique: bool = True,
    ) -> None:
        """``gardes`` liste les clips gardés dans Tri ; ``etat_video`` donne l'état
        d'une vidéo verticale. ``automatique`` à faux laisse les tests avancer."""
        self._chemin = chemin
        self._envois = envois
        self._connexion = connexion
        self._gardes = gardes
        self._etat_video = etat_video
        self._maintenant = horloge
        self._fuseau = fuseau
        self._automatique = automatique
        self._verrou = threading.RLock()
        self._suivi = threading.Lock()
        self._lecture = threading.Lock()
        # Dernière lecture de toute la chaîne ; jamais enregistrée sur le disque.
        self._releve: dict[str, Any] | None = None
        self._erreur_releve: str | None = None
        self._reveil = threading.Event()
        self._fil: threading.Thread | None = None
        self._envoi_id: str | None = None
        self._illisible = False
        self.avertissement: str | None = None
        self._charger()
        self.tiktok = (
            None
            if envois_tiktok is None
            else file_tiktok.EnvoiTikTok(self, envois_tiktok)
        )
        self._demarrer()

    def _charger(self) -> None:
        self._rythme = dict(RYTHME_DEFAUT)
        self._elements: list[dict[str, Any]] = []
        self._pause: dict[str, Any] | None = None
        self._chaine: str | None = None
        self._tout_compter = True
        try:
            donnees = json.loads(self._chemin.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except OSError:
            self._illisible = True
            self.avertissement = (
                "La file d'attente ne peut pas être lue. Ferme Clippah, puis relance-le."
            )
            return
        except ValueError:
            donnees = None
        abime = not isinstance(donnees, dict)
        donnees = {} if abime else donnees
        try:
            self._rythme = verifier_rythme(donnees.get("rythme"))
        except FileRefus:
            abime = True
        elements = donnees.get("elements")
        elements = elements if isinstance(elements, list) else [None]
        self._elements = [e for e in elements if _element_valide(e)]
        abime = abime or len(self._elements) != len(elements)
        for element in self._elements:
            if "tiktok" in element and not file_tiktok.valide(element["tiktok"]):
                # Mieux vaut un brouillon oublié qu'un envoi non voulu.
                del element["tiktok"]
            if "jour" in element and lire_jour(element["jour"]) is None:
                del element["jour"]
        pause = donnees.get("pause")
        if isinstance(pause, dict) and isinstance(pause.get("message"), str):
            self._pause = pause
        if isinstance(donnees.get("chaine"), str):
            self._chaine = donnees["chaine"]
        self._tout_compter = donnees.get("tout_compter") is not False
        if abime:
            self._mettre_de_cote()

    def _mettre_de_cote(self) -> None:
        """Garde le fichier abîmé tel quel avant toute écriture."""
        copie = self._chemin.with_name(
            f"{self._chemin.name}.abime-{self._maintenant():%Y%m%d-%H%M%S}"
        )
        try:
            copie.write_bytes(self._chemin.read_bytes())
        except OSError:
            self._illisible = True
        # Une partie de la file manque : rien ne part sans une nouvelle confirmation.
        for element in self._elements:
            if element["etat"] == CONFIRME and not element.get("tentative"):
                self._attendre(element)
        self.avertissement = (
            "Le fichier de la file d'attente était abîmé. J'ai gardé ce qui était "
            f"lisible, et l'original est dans {copie.name}. Vérifie la liste."
        )

    def _enregistrer(self) -> None:
        if self._illisible:
            raise FileRefus(self.avertissement or "File d'attente illisible.")
        self._chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self._chemin.with_name(self._chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps(
                {
                    "rythme": self._rythme,
                    "tout_compter": self._tout_compter,
                    "chaine": self._chaine,
                    "pause": self._pause,
                    "elements": self._elements,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(provisoire, self._chemin)

    # Actions de la page

    def _de(self, *etats: str) -> list[dict[str, Any]]:
        """Éléments dans ces états ; ceux qui ont une date, dans l'ordre des dates."""
        choisis = [e for e in self._elements if e["etat"] in etats]
        if ATTENTE in etats:
            return choisis
        return sorted(choisis, key=lambda e: e["date"])

    def _clips(self) -> dict[str, ClipEntry]:
        return {clip.cle: clip for clip in self._gardes()}

    def par_clip(self) -> dict[str, dict[str, Any]]:
        """Ce que la page Export affiche : l'élément actif d'un clip, ou le dernier."""
        with self._verrou:
            if not self._elements:
                return {}
            # Seuls les clips en attente ont besoin d'une date prévue.
            clips = self._clips() if self._de(ATTENTE) else {}
            plan = self._plan(clips)
            resume: dict[str, dict[str, Any]] = {}
            for element in self._elements:
                deja = resume.get(element["cle"])
                if deja is not None and deja["actif"]:
                    continue
                attend = element["etat"] == ATTENTE
                resume[element["cle"]] = {
                    "etat": element["etat"],
                    "date": plan.get(element["id"]) if attend else element["date"],
                    # Prêt, mais sans jour sur le calendrier.
                    "a_placer": attend
                    and element["id"] not in plan
                    and self._raison(element, clips) is None,
                    "date_sure": not attend or self._jours_connus(),
                    "actif": element["etat"] in ACTIFS,
                    "message": element.get("message"),
                    "tiktok": element.get("tiktok"),
                }
            return resume

    def videos_envoyees(self) -> dict[str, str]:
        """Clip de chaque vidéo partie par la file."""
        with self._verrou:
            return {e["video"]: e["cle"] for e in self._elements if e.get("video")}

    def retient(self, cle: str) -> bool:
        """Vrai si la file doit encore envoyer ce clip."""
        return cle in self.cles_a_envoyer()

    def cles_a_envoyer(self) -> dict[str, str]:
        """Clips qui n'ont pas fini de partir, avec leur titre."""
        with self._verrou:
            return {e["cle"]: e["titre"] for e in self._de(*A_ENVOYER)}

    def cles_a_garder(self) -> dict[str, str]:
        """Clips dont la vidéo servira encore, sur YouTube ou sur TikTok."""
        with self._verrou:
            prevus = [e for e in self._de(PROGRAMME, PUBLIE) if self._tiktok_prevu(e)]
            return {**{e["cle"]: e["titre"] for e in prevus}, **self.cles_a_envoyer()}

    def ajouter(
        self, clip: ClipEntry, *, renvoyer: bool = False, tiktok: bool = False
    ) -> None:
        """``tiktok`` : le clip partira aussi en brouillon TikTok, à la même heure."""
        with self._verrou:
            if any(e["cle"] == clip.cle and e["etat"] in ACTIFS for e in self._elements):
                raise FileRefus("Ce clip est déjà dans la file d'attente.")
            if clip.cle not in self._clips():
                raise FileRefus("Garde d'abord ce clip dans Tri.")
            fiche = envoi_youtube.lire(clip.video)
            raison = self._pas_pret(clip, fiche)
            if raison:
                raise FileRefus(raison)
            if (fiche["video"] or fiche["a_verifier"]) and not renvoyer:
                raise FileRefus("Ce clip a déjà été envoyé sur YouTube.")
            element = {
                "id": uuid.uuid4().hex,
                "cle": clip.cle,
                "titre": fiche["titre"],
                "etat": ATTENTE,
            }
            if tiktok:
                self._prevoir_tiktok(element, clip)
            self._elements.append(element)
            self._enregistrer()

    def retirer(self, ident: str) -> None:
        with self._verrou:
            element = self._par_id(ident)
            if ident == self._envoi_id:
                raise FileRefus("Ce clip est en cours d'envoi.")
            self._refuser_pendant_tiktok(ident)
            if element["etat"] == PROGRAMME:
                raise FileRefus(
                    "Cette vidéo est déjà sur YouTube. Annule sa sortie dans YouTube Studio."
                )
            self._elements.remove(element)
            self._enregistrer()

    def placer(self, ident: Any, jour: Any, avant: Any = None) -> None:
        """Met un clip sur un jour du calendrier, ou l'en retire si ``jour`` est vide.

        ``avant`` : le clip du même jour devant lequel il se range ; sinon, il passe
        en dernier.
        """
        with self._verrou:
            element = self._par_id(ident)
            if element["etat"] != ATTENTE:
                raise FileRefus("Ce clip est déjà programmé : son jour ne change plus ici.")
            ancien = element.get("jour")
            if jour is None:
                element.pop("jour", None)
            else:
                choisi = lire_jour(jour)
                if choisi is None:
                    raise FileRefus("Jour invalide.")
                if choisi < self._jour(self._maintenant()):
                    raise FileRefus("Ce jour est déjà passé.")
                if ancien != choisi.isoformat() and not self._place_libre(choisi):
                    raise FileRefus(JOUR_PLEIN)
                element["jour"] = choisi.isoformat()
            suivant = next(
                (
                    e
                    for e in self._de(ATTENTE)
                    if e["id"] == avant and e is not element
                    and e.get("jour") == element.get("jour")
                ),
                None,
            )
            self._elements.remove(element)
            rang = len(self._elements) if suivant is None else self._elements.index(suivant)
            self._elements.insert(rang, element)
            element["message"] = None
            self._enregistrer()

    def repartir(self) -> None:
        """Place les clips prêts qui n'ont pas de jour : un par jour de sortie libre."""
        with self._verrou:
            clips = self._clips()
            plan = self._plan(clips)
            a_placer = [
                e
                for e in self._de(ATTENTE)
                if e["id"] not in plan and self._raison(e, clips) is None
            ]
            reserves = {
                e["jour"] for e in self._de(ATTENTE) if e.get("jour") and e not in a_placer
            }
            libres = (
                self._jour(instant).isoformat()
                for instant in creneaux(
                    self._rythme, self._maintenant() + MARGE, self._occupees(), self._fuseau
                )
            )
            for element in a_placer:
                element["jour"] = next(jour for jour in libres if jour not in reserves)
                element["message"] = None
            self._enregistrer()

    def _place_libre(self, jour: date) -> bool:
        """Vrai s'il reste une heure pour un clip de plus ce jour-là."""
        deja = sum(e.get("jour") == jour.isoformat() for e in self._de(ATTENTE))
        return len(self._heures(jour, deja + 1, self._occupees())) > deja

    def _heures(
        self, jour: date, nombre: int, pris: Iterable[datetime], depuis: datetime | None = None
    ) -> list[datetime]:
        limite = self._maintenant() + MARGE
        return heures_du_jour(
            jour,
            self._rythme["heure"],
            nombre,
            limite if depuis is None else max(limite, depuis),
            pris,
            self._fuseau,
        )

    def _attendre(self, element: dict[str, Any], **autres: Any) -> None:
        """Le clip attend un nouveau clic, sur le jour où il était prévu."""
        jour = self._jour(lire_date(element["date"])).isoformat()
        element.update(etat=ATTENTE, jour=jour, **autres)

    def regler(self, donnees: Any) -> None:
        with self._verrou:
            self._rythme = verifier_rythme(donnees)
            if isinstance(donnees.get("tout_compter"), bool):
                self._tout_compter = donnees["tout_compter"]
            self._enregistrer()

    def programmer(self, jeton: Any) -> None:
        """Confirme les clips du récapitulatif ; ``jeton`` prouve qu'il est à jour."""
        if self._connexion.etat()["connecte"] and self._tout_compter:
            try:
                self.relever(FRAICHEUR)
            except youtube.YouTubeErreur as exc:
                raise FileRefus(
                    f"Je n'ai pas pu voir les jours déjà pris sur ta chaîne : {exc} "
                    "Rien n'est programmé."
                ) from None
        with self._verrou:
            etat = self._connexion.etat()
            if not etat["connecte"]:
                raise FileRefus("Connecte d'abord ta chaîne YouTube dans Paramètres.")
            if not self._jours_connus():
                raise FileRefus("Ta chaîne doit être relue. Recommence.")
            clips = self._clips()
            plan = self._plan(clips)
            if not plan:
                raise FileRefus("Place d'abord un short prêt sur le calendrier.")
            if jeton != self._jeton(plan, clips):
                raise FileRefus("La file a changé. Relis le récapitulatif.")
            for element in self._elements:
                if element["id"] not in plan:
                    continue
                clip = clips[element["cle"]]
                fiche = envoi_youtube.lire(clip.video)
                element.update(
                    etat=CONFIRME,
                    date=plan[element["id"]],
                    titre=fiche["titre"],
                    description=fiche["description"],
                    version=chemin_vertical(clip.video).stat().st_mtime_ns,
                    message=None,
                    tentative=None,
                )
            self._chaine = etat["chaine"]
            self._pause = None
            self._enregistrer()
        self._demarrer()

    def arreter(self) -> None:
        """Les clips confirmés pas encore partis attendent un nouveau clic."""
        with self._verrou:
            for element in self._de(CONFIRME):
                # Une tentative en cours ou coupée doit d'abord aller à son terme.
                if element["id"] != self._envoi_id and not element.get("tentative"):
                    self._attendre(element)
            self._enregistrer()

    def reprendre(self) -> None:
        with self._verrou:
            self._pause = None
            self._enregistrer()
        self._demarrer()

    def _par_id(self, ident: Any) -> dict[str, Any]:
        for element in self._elements:
            if element["id"] == ident:
                return element
        raise FileRefus("Ce clip n'est plus dans la file.")

    # Brouillons TikTok

    @property
    def verrou(self) -> threading.RLock:
        return self._verrou

    def maintenant(self) -> datetime:
        return self._maintenant()

    def clip(self, cle: str) -> ClipEntry | None:
        return self._clips().get(cle)

    def regler_tiktok(self, ident: Any, voulu: Any) -> None:
        """Coche ou décoche « aussi sur TikTok » ; recocher relance après un échec."""
        if not isinstance(voulu, bool):
            raise FileRefus("Oui ou non attendu.")
        with self._verrou:
            element = self._par_id(ident)
            self._refuser_pendant_tiktok(ident)
            suivi = element.get("tiktok")
            if suivi and suivi["etat"] == file_tiktok.PARTI:
                raise FileRefus("Ce clip est déjà parti sur TikTok.")
            if not voulu:
                element.pop("tiktok", None)
            elif element["etat"] not in ACTIFS and not suivi:
                raise FileRefus("Ce Short est déjà sorti. Envoie-le depuis Export.")
            else:
                self._prevoir_tiktok(element, self.clip(element["cle"]))
                if self.tiktok is not None:
                    self.tiktok.relancer()
            self._enregistrer()
        self._demarrer()

    def reprendre_a_la_main(self, cle: str) -> None:
        """L'utilisateur publie ce clip depuis le PC : le brouillon ne part plus."""
        with self._verrou:
            prevus = [e for e in self._elements if e["cle"] == cle and self._tiktok_prevu(e)]
            for element in prevus:
                self._refuser_pendant_tiktok(element["id"])
            for element in prevus:
                del element["tiktok"]
            if prevus:
                self._enregistrer()

    def _prevoir_tiktok(self, element: dict[str, Any], clip: ClipEntry | None) -> None:
        if clip is None:
            raise FileRefus("Ce clip a été supprimé, ou n'est plus gardé dans Tri.")
        fiche = envoi_tiktok.lire(clip.video)
        if fiche["brouillon"] or fiche["publiee"]:
            raise FileRefus(
                "Ce clip a déjà été envoyé sur TikTok. Pour le renvoyer, passe par Export."
            )
        element["tiktok"] = {"etat": file_tiktok.PREVU, "message": None}

    def _refuser_pendant_tiktok(self, ident: Any) -> None:
        if self.tiktok is not None and self.tiktok.envoi_id == ident:
            raise FileRefus("Ce clip est en cours d'envoi sur TikTok.")

    @staticmethod
    def _tiktok_prevu(element: dict[str, Any]) -> bool:
        return (element.get("tiktok") or {}).get("etat") == file_tiktok.PREVU

    def tiktok_prevus(self) -> bool:
        """Vrai si un clip confirmé doit encore partir sur TikTok."""
        with self._verrou:
            return any(
                e["etat"] != ATTENTE and self._tiktok_prevu(e) for e in self._elements
            )

    def tiktok_a_l_heure(self, ident: str | None = None) -> dict[str, Any] | None:
        """Premier clip (ou celui demandé) dont le Short est sorti."""
        with self._verrou:
            for element in self._de(PROGRAMME, PUBLIE):
                if (
                    ident in (None, element["id"])
                    and self._tiktok_prevu(element)
                    and lire_date(element["date"]) <= self._maintenant()
                ):
                    return element
            return None

    def noter_tiktok(self, element: dict[str, Any], etat: str, message: str | None) -> None:
        with self._verrou:
            element["tiktok"] = {"etat": etat, "message": message}
            self._enregistrer()

    def verifier_sortie(self, element: dict[str, Any]) -> None:
        """Relit la vidéo sur YouTube, sauf si on sait déjà qu'elle est sortie."""
        if element["etat"] != PROGRAMME:
            return
        video = element["video"]
        try:
            videos = self._connexion.videos([video])
        except youtube.ConnexionExpiree:
            self._connexion.verifier()
            raise
        with self._verrou:
            if element["etat"] == PROGRAMME:
                self._appliquer_suivi(element, videos.get(video))
                self._enregistrer()

    # Dates prévues

    def _pas_pret(self, clip: ClipEntry | None, fiche: dict[str, Any]) -> str | None:
        """Ce qui empêche un clip de partir."""
        if clip is None:
            return "Ce clip a été supprimé, ou n'est plus gardé dans Tri."
        if self._etat_video(clip) != "prete":
            return "Crée ou refais d'abord la vidéo."
        if not fiche["titre"]:
            return "Écris d'abord un titre."
        return None

    def _raison(self, element: dict[str, Any], clips: dict[str, ClipEntry]) -> str | None:
        clip = clips.get(element["cle"])
        return self._pas_pret(clip, {} if clip is None else envoi_youtube.lire(clip.video))

    def _pris(self, *etats: str) -> list[datetime]:
        dates = (lire_date(e.get("date")) for e in self._elements if e["etat"] in etats)
        return [instant for instant in dates if instant is not None]

    def _jour(self, instant: datetime) -> date:
        return instant.astimezone(self._fuseau).date()

    # Jours pris par les autres vidéos de la chaîne

    def _releve_actuel(self) -> dict[str, Any] | None:
        """Dernière lecture, si elle vient bien de la chaîne connectée."""
        releve = self._releve
        if releve and releve["chaine"] == self._connexion.etat()["chaine"]:
            return releve
        return None

    def _jours_connus(self) -> bool:
        return not self._tout_compter or self._releve_actuel() is not None

    def _ailleurs(self) -> list[dict[str, Any]]:
        """Sorties de la chaîne, dès aujourd'hui, que la file ne compte pas déjà."""
        releve = self._releve_actuel() if self._tout_compter else None
        if releve is None:
            return []
        connues = {e.get("video") for e in self._de(PROGRAMME, PUBLIE)}
        aujourdhui = self._jour(self._maintenant())
        return [
            sortie
            for sortie in releve["sorties"]
            if sortie["video"] not in connues and self._jour(sortie["date"]) >= aujourdhui
        ]

    def relever(self, age_max: timedelta = timedelta(0)) -> None:
        """Lit toutes les sorties de la chaîne ; ne change rien sur YouTube.

        Une lecture plus récente que ``age_max`` suffit.
        """
        with self._lecture:
            etat = self._connexion.etat()
            if not etat["connecte"] or not self._tout_compter:
                return
            actuel = self._releve_actuel()
            if actuel and timedelta(0) <= self._maintenant() - actuel["lu"] < age_max:
                return
            try:
                videos = self._connexion.toutes_les_videos()
            except youtube.YouTubeErreur as exc:
                # Une vieille lecture ferait croire que des jours sont encore libres.
                self._releve, self._erreur_releve = None, str(exc)
                raise
            sorties = []
            for ident, video in videos.items():
                publique = video["visibilite"] == "public"
                quand = lire_date(video["publiee"] if publique else video["sortie"])
                if quand is not None and video["traitement"] not in ("rejected", "failed"):
                    sorties.append({"video": ident, "titre": video["titre"], "date": quand})
            with self._verrou:
                self._releve = {
                    # Le nom peut n'arriver qu'avec cette première lecture.
                    "chaine": self._connexion.etat()["chaine"],
                    "lu": self._maintenant(),
                    "sorties": sorted(sorties, key=lambda s: s["date"]),
                }
                self._erreur_releve = None
                for element in self._de(*SUIVIS):
                    # Une vidéo tout juste envoyée peut manquer : ``suivre`` tranchera.
                    if element["video"] in videos:
                        self._appliquer_suivi(element, videos[element["video"]])
                self._rendre_les_heures_prises()
                if self._elements:
                    self._enregistrer()

    def relire(self) -> None:
        """Lecture demandée par la page."""
        try:
            self.relever()
        except youtube.ConnexionExpiree:
            # Oublie un jeton mort : les pages proposent alors de se reconnecter.
            self._connexion.verifier()
            raise

    def _rendre_les_heures_prises(self) -> None:
        """Un clip confirmé dont l'heure est prise attend un nouveau clic."""
        occupants = [(sortie["date"], sortie["titre"]) for sortie in self._ailleurs()] + [
            (lire_date(e["date"]), e["titre"]) for e in self._de(INCERTAIN, PROGRAMME, PUBLIE)
        ]
        for element in self._de(CONFIRME):
            prevue = lire_date(element["date"])
            voisin = next((o for o in occupants if abs(o[0] - prevue) < ECART), None)
            # Un envoi commencé, ou coupé, va d'abord à son terme.
            if voisin is not None and not element.get("tentative"):
                quand = voisin[0].astimezone(self._fuseau)
                self._attendre(
                    element,
                    message=f"« {voisin[1]} » sort déjà le {quand:%d/%m à %H:%M}. "
                    "Relis la nouvelle heure, puis programme-le à nouveau.",
                )

    def _jours_pris(self) -> list[dict[str, Any]]:
        """Toutes les sorties dès aujourd'hui ; ``file`` : elle vient de la file."""
        aujourdhui = self._jour(self._maintenant())
        pris = [
            {
                "date": iso(sortie["date"]),
                "titre": sortie["titre"],
                "file": False,
                "studio_url": envoi_youtube.URL_STUDIO.format(sortie["video"]),
            }
            for sortie in self._ailleurs()
        ] + [
            {"date": e["date"], "titre": e["titre"], "file": True, "studio_url": None}
            for e in self._de(CONFIRME, INCERTAIN, PROGRAMME, PUBLIE)
            if self._jour(lire_date(e["date"])) >= aujourdhui
        ]
        return sorted(pris, key=lambda sortie: sortie["date"])

    def _occupees(self) -> list[datetime]:
        """Heures déjà prises, par la file ou par le reste de la chaîne."""
        return self._pris(CONFIRME, INCERTAIN, PROGRAMME, PUBLIE) + [
            sortie["date"] for sortie in self._ailleurs()
        ]

    def _plan(self, clips: dict[str, ClipEntry]) -> dict[str, str]:
        """Date de sortie prévue de chaque clip prêt et placé, par identifiant."""
        par_jour: dict[date, list[str]] = {}
        for element in self._de(ATTENTE):
            jour = lire_jour(element.get("jour"))
            if jour is not None and self._raison(element, clips) is None:
                par_jour.setdefault(jour, []).append(element["id"])
        occupees = self._occupees()
        return {
            ident: iso(instant)
            for jour, idents in par_jour.items()
            for ident, instant in zip(idents, self._heures(jour, len(idents), occupees))
        }

    def _place(
        self, element: dict[str, Any], date_prevue: str | None, raison: str | None
    ) -> tuple[str | None, str | None]:
        """Jour où le calendrier montre un clip en attente, et ce qui l'en a chassé."""
        jour = lire_jour(element.get("jour"))
        if jour is None:
            return None, None
        if jour < self._jour(self._maintenant()):
            return None, TROP_TARD
        if date_prevue is None and raison is None:
            return None, JOUR_PLEIN
        return element["jour"], None

    def _jeton(self, plan: dict[str, str], clips: dict[str, ClipEntry]) -> str:
        """Change dès qu'une date, un texte ou une vidéo du récapitulatif change."""
        contenu: list[Any] = [self._connexion.etat()["chaine"]]
        for element in self._de(ATTENTE):
            if element["id"] in plan:
                clip = clips[element["cle"]]
                fiche = envoi_youtube.lire(clip.video)
                contenu.append(
                    [
                        element["id"],
                        plan[element["id"]],
                        fiche["titre"],
                        fiche["description"],
                        chemin_vertical(clip.video).stat().st_mtime_ns,
                        self._tiktok_prevu(element),
                    ]
                )
        return hashlib.sha256(json.dumps(contenu).encode("utf-8")).hexdigest()

    def etat(self, decrire: Callable[[ClipEntry], dict[str, Any]]) -> dict[str, Any]:
        """Tout ce que la page affiche ; ``decrire`` ajoute les adresses d'un clip."""
        with self._verrou:
            clips = self._clips()
            plan = self._plan(clips)

            def public(element: dict[str, Any]) -> dict[str, Any]:
                clip = clips.get(element["cle"])
                en_envoi = element["id"] == self._envoi_id
                titre, raison = element["titre"], None
                jour, chasse = None, None
                description = element.get("description")
                if element["etat"] == ATTENTE:
                    raison = self._raison(element, clips)
                    if clip is not None:
                        fiche = envoi_youtube.lire(clip.video)
                        titre = fiche["titre"] or titre
                        description = fiche["description"]
                    jour, chasse = self._place(element, plan.get(element["id"]), raison)
                video = element.get("video")
                return {
                    "id": element["id"],
                    "etat": "envoi" if en_envoi else element["etat"],
                    "titre": titre,
                    "date": plan.get(element["id"])
                    if element["etat"] == ATTENTE
                    else element["date"],
                    "jour": jour,
                    "raison": raison,
                    "message": chasse or element.get("message"),
                    "tiktok": element.get("tiktok"),
                    # TikTok ne reçoit aucun texte : la page propose de le copier.
                    "legende": "\n\n".join(filter(None, (titre, description))),
                    "tiktok_en_cours": self.tiktok is not None
                    and self.tiktok.envoi_id == element["id"],
                    "studio_url": envoi_youtube.URL_STUDIO.format(video) if video else None,
                    **({} if clip is None else decrire(clip)),
                }

            connexion = self._connexion.etat()
            partis = self._de(CONFIRME, INCERTAIN, PROGRAMME)
            a_envoyer = len(self._de(CONFIRME, INCERTAIN))
            return {
                "rythme": self._rythme,
                "tout_compter": self._tout_compter,
                "jours_connus": self._jours_connus(),
                "erreur_lecture": self._erreur_releve if self._tout_compter else None,
                "jours_pris": self._jours_pris(),
                "partis": [public(e) for e in partis],
                "attente": [public(e) for e in self._de(ATTENTE)],
                "termines": [
                    public(e)
                    for e in self._de(PUBLIE, ANNULE, SUPPRIME, REFUSE)[::-1][
                        :TERMINES_AFFICHES
                    ]
                ],
                "jeton": self._jeton(plan, clips),
                "derniere": max([*plan.values(), *(e["date"] for e in partis)], default=None),
                "a_envoyer": a_envoyer,
                "pause": self._pause if a_envoyer else None,
                "tiktok_message": self.tiktok.message()
                if self.tiktok is not None
                and any(self._tiktok_prevu(e) for e in self._elements)
                else None,
                "connecte": connexion["connecte"],
                "chaine": connexion["chaine"],
                "avertissement": self.avertissement,
            }

    # Envoi

    def _demarrer(self) -> None:
        """Lance les fils d'envoi s'il y a quelque chose de confirmé."""
        if self._automatique and not self._illisible and self.tiktok is not None:
            self.tiktok.demarrer()
        with self._verrou:
            self._reveil.set()
            if (
                self._automatique
                and self._fil is None
                and not self._illisible
                and self._de(CONFIRME, INCERTAIN)
            ):
                self._fil = threading.Thread(target=self._travailler, daemon=True)
                self._fil.start()

    def _travailler(self) -> None:
        while True:
            self._reveil.clear()
            try:
                delai = self.avancer()
            except Exception:
                traceback.print_exc()
                delai = REPOS
            with self._verrou:
                # Décidé sous le verrou : une confirmation ne peut pas se perdre.
                if delai is None and not self._de(CONFIRME, INCERTAIN):
                    self._fil = None
                    return
            self._reveil.wait(REPOS if delai is None else delai)

    def avancer(self) -> float | None:
        """Fait une seule chose ; renvoie l'attente avant la suivante, ou ``None``."""
        with self._verrou:
            if not self._de(CONFIRME, INCERTAIN):
                return None
            maintenant = self._maintenant()
            etat = self._connexion.etat()
            if self._pause is not None:
                jusqua = lire_date(self._pause.get("jusqu_a"))
                if not etat["connecte"] or (jusqua is not None and maintenant < jusqua):
                    return REPOS
                self._pause = None
                self._enregistrer()
            if not etat["connecte"]:
                self._suspendre(
                    "Ta chaîne n'est plus connectée. Reconnecte-la dans Paramètres : "
                    "les envois reprendront tout seuls."
                )
                return REPOS
            if self._chaine and not etat["chaine"]:
                # Reconnexion pas encore vérifiée : la chaîne doit être la bonne.
                try:
                    self._connexion.verifier()
                except youtube.YouTubeErreur as exc:
                    if not self._suspendre_pour(exc):
                        self._suspendre(str(exc), maintenant + DELAI_PANNE)
                    return REPOS
                etat = self._connexion.etat()
            if self._chaine and etat["chaine"] != self._chaine:
                self._changer_de_chaine(etat["chaine"])
                return 0
            element = next(
                (
                    e
                    for e in self._de(CONFIRME, INCERTAIN)
                    if e["etat"] == CONFIRME
                    or (lire_date(e.get("verifier_apres")) or maintenant) <= maintenant
                ),
                None,
            )
            if element is None:
                return REPOS
            if element["etat"] == CONFIRME and element.get("tentative"):
                self._reprendre_tentative(element)
                return 0
        if element["etat"] == INCERTAIN:
            self._verifier(element)
            return 0
        return self._envoyer(element)

    def _changer_de_chaine(self, nouvelle: str) -> None:
        for element in self._de(CONFIRME, INCERTAIN):
            element["message"] = (
                f"Confirmé pour la chaîne « {self._chaine} », mais « {nouvelle} » est "
                "connectée maintenant. Vérifie, puis programme-le à nouveau."
            )
            if element["etat"] == INCERTAIN or element.get("tentative"):
                element["message"] += " Regarde aussi si la vidéo est déjà arrivée."
            self._attendre(element, tentative=None)
        self._enregistrer()

    def _suspendre(self, message: str, jusqu_a: datetime | None = None) -> None:
        self._pause = {
            "message": message,
            "jusqu_a": None if jusqu_a is None else iso(jusqu_a),
        }
        self._enregistrer()

    def _suspendre_pour(self, erreur: youtube.YouTubeErreur) -> bool:
        """Met la file en pause si l'erreur touche tous les clips."""
        maintenant = self._maintenant()
        if isinstance(erreur, youtube.ConnexionExpiree):
            try:
                # Oublie le jeton s'il est vraiment mort : l'état devient « déconnecté ».
                self._connexion.verifier()
            except youtube.YouTubeErreur:
                pass
            if self._connexion.etat()["connecte"]:
                self._suspendre(str(erreur), maintenant + DELAI_PANNE)
            else:
                self._suspendre(
                    "L'autorisation YouTube a expiré. Reconnecte ta chaîne dans "
                    "Paramètres : les envois reprendront tout seuls."
                )
        elif isinstance(erreur, youtube.LimiteAtteinte):
            self._suspendre(
                "La limite d'envois de YouTube est atteinte. Les envois reprendront "
                "demain si Clippah est ouvert.",
                demain_youtube(maintenant),
            )
        elif isinstance(erreur, youtube.CompteRefuse):
            self._suspendre(str(erreur), maintenant + timedelta(hours=1))
        elif isinstance(erreur, youtube.PanneYouTube):
            self._suspendre(
                f"{erreur} Nouvel essai dans quelques minutes.", maintenant + DELAI_PANNE
            )
        else:
            return False
        return True

    def _change(self, element: dict[str, Any], clip: ClipEntry | None) -> str | None:
        """Pourquoi un clip confirmé ne doit plus partir tel quel."""
        fiche = {} if clip is None else envoi_youtube.lire(clip.video)
        raison = self._pas_pret(clip, fiche)
        if raison:
            return raison
        if fiche["titre"] != element["titre"]:
            return CHANGE.format("le titre")
        if fiche["description"] != element["description"]:
            return CHANGE.format("la description")
        if chemin_vertical(clip.video).stat().st_mtime_ns != element["version"]:
            return CHANGE.format("la vidéo")
        return None

    def _remettre_en_attente(self, element: dict[str, Any], message: str) -> None:
        self._attendre(element, message=message, tentative=None)
        self._enregistrer()

    def _decaler(self) -> None:
        """Une sortie trop proche passe plus tard le même jour, ou au jour libre suivant."""
        limite = self._maintenant() + MARGE
        rates = [e for e in self._de(CONFIRME) if lire_date(e["date"]) < limite]
        pris = self._occupees()
        for element in rates:
            prevue = lire_date(element["date"])
            pris.remove(prevue)
            # Jamais plus tôt que la date confirmée.
            meme_jour = self._heures(self._jour(prevue), 1, pris, prevue)
            nouvelle = (
                meme_jour[0]
                if meme_jour
                else next(creneaux(self._rythme, max(limite, prevue), pris, self._fuseau))
            )
            element["date"] = iso(nouvelle)
            element["message"] = "Sortie décalée : l'heure prévue était trop proche."
            pris.append(nouvelle)

    def _envoyer(self, element: dict[str, Any]) -> float:
        try:
            self.relever(FRAICHEUR)
        except youtube.YouTubeErreur as exc:
            # Sans savoir quels jours sont pris, mieux vaut attendre qu'un doublon.
            with self._verrou:
                if not self._suspendre_pour(exc):
                    self._suspendre(
                        f"Je n'ai pas pu voir les jours déjà pris sur ta chaîne : {exc}",
                        self._maintenant() + DELAI_PANNE,
                    )
            return 0
        with self._verrou:
            # Même sans lecture : une vidéo de la file a pu changer d'heure.
            self._rendre_les_heures_prises()
            self._enregistrer()
            if not self._jours_connus():
                return REPOS
            if element not in self._elements or element["etat"] != CONFIRME:
                return 0
            clip = self._clips().get(element["cle"])
            raison = self._change(element, clip)
            if raison:
                self._remettre_en_attente(element, raison)
                return 0
            self._decaler()
            element["tentative"] = iso(self._maintenant())
            # Noté avant l'envoi : après une coupure, le doute reste visible.
            self._enregistrer()
            self._envoi_id = element["id"]
        video, erreur = None, None
        try:
            video = self._envois.envoyer_programme(
                element["cle"],
                clip.video,
                chemin_vertical(clip.video),
                element["titre"],
                element["description"],
                sortie=element["date"],
                version=element["version"],
            )
        except Exception as exc:
            erreur = exc
        with self._verrou:
            self._envoi_id = None
            if erreur is not None:
                return self._echec(element, clip, erreur)
            element.update(etat=PROGRAMME, video=video["id"], tentative=None)
            if video["visibilite"] != "private":
                element["message"] = (
                    "YouTube n'a pas mis la vidéo en privé. Regarde dans YouTube Studio."
                )
            self._enregistrer()
        return 0

    def _echec(self, element: dict[str, Any], clip: ClipEntry, erreur: Exception) -> float:
        refus = isinstance(erreur, envoi_youtube.EnvoiRefuse)
        if isinstance(erreur, envoi_youtube.EnvoiOccupe):
            element["tentative"] = None
            self._enregistrer()
            return 5
        if not refus and envoi_youtube.lire(clip.video)["a_verifier"]:
            self._douter(element)
        elif isinstance(erreur, youtube.YouTubeErreur) and self._suspendre_pour(erreur):
            element["tentative"] = None
            self._enregistrer()
        elif isinstance(erreur, envoi_youtube.EnvoiAnnule):
            self._remettre_en_attente(element, "Envoi annulé.")
        else:
            self._remettre_en_attente(element, f"L'envoi n'a pas marché : {erreur}")
        return 0

    # Envoi incertain

    def _douter(self, element: dict[str, Any]) -> None:
        element.update(
            etat=INCERTAIN,
            premiere_verification=None,
            verifier_apres=None,
            message="La connexion a coupé à la toute fin : je cherche la vidéo sur ta chaîne.",
        )
        self._enregistrer()

    def _reprendre_tentative(self, element: dict[str, Any]) -> None:
        """Clippah s'est arrêté pendant l'envoi de ce clip."""
        clip = self._clips().get(element["cle"])
        fiche = envoi_youtube.lire(clip.video) if clip else {"video": None, "a_verifier": True}
        video = fiche["video"]
        envoyee = lire_date(video.get("date")) if video else None
        if fiche["a_verifier"]:
            self._douter(element)
        elif envoyee is not None and envoyee >= lire_date(element["tentative"]):
            element.update(etat=PROGRAMME, video=str(video["id"]), tentative=None)
            self._enregistrer()
        else:
            element["tentative"] = None
            self._enregistrer()

    def _verifier(self, element: dict[str, Any]) -> None:
        """Cherche sur la chaîne une vidéo dont l'arrivée n'est pas sûre."""
        try:
            videos = self._connexion.derniers_envois()
        except youtube.YouTubeErreur as exc:
            with self._verrou:
                # Sans lecture possible, la vidéo n'est surtout pas renvoyée.
                element["verifier_apres"] = iso(self._maintenant() + DELAI_VERIFICATION)
                if not self._suspendre_pour(exc):
                    self._enregistrer()
            return
        with self._verrou:
            if element not in self._elements or element["etat"] != INCERTAIN:
                return
            maintenant = self._maintenant()
            connues = {e.get("video") for e in self._elements}
            debut = (lire_date(element.get("tentative")) or maintenant) - timedelta(minutes=5)

            def correspond(video: dict[str, Any]) -> bool:
                if video["titre"] != element["titre"]:
                    return False
                arrivee = lire_date(video["arrivee"])
                return lire_date(video["sortie"]) == lire_date(element["date"]) or (
                    # La date a pu être changée entre-temps dans YouTube Studio.
                    arrivee is not None and arrivee >= debut
                )

            trouvee = next(
                (i for i, v in videos.items() if i not in connues and correspond(v)), None
            )
            clip = self._clips().get(element["cle"])
            if trouvee is not None:
                video = videos[trouvee]
                if clip is not None:
                    self._envois.noter_verification(
                        clip.video,
                        {"id": trouvee, "visibilite": str(video["visibilite"])},
                        element["version"],
                    )
                element.update(etat=PROGRAMME, video=trouvee, tentative=None, message=None)
                self._appliquer_suivi(element, video)
            else:
                premiere = lire_date(element.get("premiere_verification"))
                if premiere is None or maintenant - premiere < DELAI_VERIFICATION:
                    premiere = premiere or maintenant
                    element["premiere_verification"] = iso(premiere)
                    # Une seconde de plus : les dates sont gardées sans les fractions.
                    element["verifier_apres"] = iso(
                        premiere + DELAI_VERIFICATION + timedelta(seconds=1)
                    )
                else:
                    if clip is not None:
                        self._envois.noter_verification(clip.video, None, element["version"])
                    element.update(etat=CONFIRME, tentative=None, message=None)
            self._enregistrer()

    # Suivi des vidéos programmées

    def suivre(self) -> None:
        """Relit sur YouTube les vidéos programmées ; ne change rien sur la chaîne."""
        if not self._suivi.acquire(blocking=False):
            return
        try:
            with self._verrou:
                suivis = {e["id"]: e["video"] for e in self._de(*SUIVIS)}
            if not suivis or not self._connexion.etat()["connecte"]:
                return
            try:
                videos = self._connexion.videos(list(dict.fromkeys(suivis.values())))
            except youtube.ConnexionExpiree:
                # Oublie un jeton mort : les pages proposent alors de se reconnecter.
                self._connexion.verifier()
                raise
            with self._verrou:
                for element in self._elements:
                    if element["id"] in suivis:
                        self._appliquer_suivi(element, videos.get(element["video"]))
                self._enregistrer()
        finally:
            self._suivi.release()

    @staticmethod
    def _appliquer_suivi(element: dict[str, Any], video: dict[str, Any] | None) -> None:
        if video is None:
            element.update(etat=SUPPRIME, message=None)
            return
        sortie = lire_date(video["sortie"])
        if video["traitement"] in ("rejected", "failed"):
            motif = f" ({video['motif']})" if video["motif"] else ""
            element.update(etat=REFUSE, message=f"YouTube a refusé la vidéo{motif}.")
        elif video["visibilite"] == "public":
            publiee = lire_date(video["publiee"])
            element.update(
                etat=PUBLIE,
                date=element["date"] if publiee is None else iso(publiee),
                message=None,
            )
        elif sortie is not None:
            if iso(sortie) != element["date"]:
                element["message"] = "Date changée dans YouTube Studio."
            element.update(etat=PROGRAMME, date=iso(sortie))
        else:
            element.update(etat=ANNULE, message=None)
