"""Tests de la file d'attente, sans jamais joindre YouTube."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.parse

import pytest

from bibliotheque import ClipEntry
import envoi_youtube
import file_attente
from file_attente import creneaux, FileAttente, FileRefus, heures_du_jour, iso, lire_date
import interface
import youtube

UTC = timezone.utc
# Mardi, 13 h à Paris.
DEPART = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
TOUS = {"jours": [0, 1, 2, 3, 4, 5, 6], "heure": "18:00"}


class Paris(tzinfo):
    """Règle européenne, sans dépendre du fuseau du PC ni de tzdata."""

    def _ete(self, local: datetime) -> bool:
        def dernier_dimanche(mois: int) -> datetime:
            fin = datetime(local.year, mois, 31)
            return fin - timedelta(days=(fin.weekday() + 1) % 7)

        nu = local.replace(tzinfo=None)
        return (
            dernier_dimanche(3).replace(hour=2) <= nu < dernier_dimanche(10).replace(hour=3)
        )

    def utcoffset(self, local):
        return timedelta(hours=2 if self._ete(local) else 1)

    def dst(self, local):
        return timedelta(hours=1 if self._ete(local) else 0)

    def tzname(self, local):
        return "Paris"


PARIS = Paris()


class FausseConnexion:
    def __init__(self) -> None:
        self.connecte = True
        self.chaine: str | None = "Ma chaîne"
        self.expiree = False
        self.sur_youtube: dict[str, dict] = {}
        self.erreur: Exception | None = None
        self.lectures = 0

    def etat(self) -> dict:
        return {"connecte": self.connecte, "chaine": self.chaine if self.connecte else None}

    def jeton_acces(self) -> str:
        return "faux"

    def verifier(self) -> None:
        if self.expiree:
            self.connecte = False
            raise youtube.ConnexionExpiree("expirée")

    def derniers_envois(self) -> dict:
        if self.erreur:
            raise self.erreur
        return self.sur_youtube

    def toutes_les_videos(self) -> dict:
        self.lectures += 1
        if self.erreur:
            raise self.erreur
        return dict(self.sur_youtube)

    def videos(self, idents: list[str]) -> dict:
        if self.erreur:
            raise self.erreur
        return {i: self.sur_youtube[i] for i in idents if i in self.sur_youtube}


def video_youtube(titre: str, sortie: str | None, **autres) -> dict:
    return {
        "titre": titre, "visibilite": "private", "sortie": sortie, "publiee": None,
        "traitement": "processed", "motif": None, "arrivee": None, **autres,
    }  # fmt: skip


class Banc:
    """Trois clips prêts, une horloge réglable et un envoi simulé."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.dossier = tmp_path
        self.maintenant = DEPART
        self.connexion = FausseConnexion()
        self.envois = envoi_youtube.Envois(self.connexion)
        self.recus: list[dict] = []
        # Une erreur par envoi ; « fin » veut dire que toute la vidéo était partie.
        self.pannes: list[tuple[Exception, bool] | None] = []
        self.pendant = lambda: None
        banc = self

        class Transfert:
            fin_partie = False

            def __init__(self, contenu, *_args) -> None:
                self.contenu = contenu

            def executer(self, donnees: dict) -> dict:
                banc.pendant()
                panne = banc.pannes.pop(0) if banc.pannes else None
                if panne:
                    self.fin_partie = panne[1]
                    raise panne[0]
                banc.recus.append(donnees)
                ident = f"yt{len(banc.recus)}"
                banc.connexion.sur_youtube[ident] = video_youtube(
                    donnees["snippet"]["title"], donnees["status"]["publishAt"],
                    arrivee=iso(banc.maintenant),
                )  # fmt: skip
                return {"id": ident, "visibilite": "private"}

        monkeypatch.setattr(envoi_youtube, "_Transfert", Transfert)
        monkeypatch.setattr(envoi_youtube, "_maintenant", lambda: iso(banc.maintenant))
        self.clips = [self._clip(numero) for numero in (1, 2, 3)]
        self.gardes = list(self.clips)
        self.etats = {clip.cle: "prete" for clip in self.clips}
        self.file = self.ouvrir()

    def _clip(self, numero: int) -> ClipEntry:
        nom = f"clip_0{numero}"
        video = self.dossier / "clips" / "vod1" / nom / f"{nom}.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"clip")
        video.with_name(f"{nom}_vertical.mp4").write_bytes(b"vertical")
        self.envois.enregistrer_textes(video, f"Titre {numero}", "Texte")
        return ClipEntry(
            "vod1", "vod1", nom, numero * 100.0, numero * 100.0 + 30, numero * 100.0,
            1.0, video, video.with_suffix(".srt"),
        )  # fmt: skip

    @property
    def chemin(self) -> Path:
        return self.dossier / "file_attente.json"

    def ouvrir(self) -> FileAttente:
        """Comme un lancement de Clippah."""
        return FileAttente(
            self.chemin, self.envois, self.connexion, lambda: self.gardes,
            lambda clip: self.etats[clip.cle], horloge=lambda: self.maintenant,
            fuseau=PARIS, automatique=False,
        )  # fmt: skip

    def etat(self) -> dict:
        return self.file.etat(lambda clip: {})

    def confirmer(self, *numeros: int) -> None:
        for numero in numeros:
            self.file.ajouter(self.clips[numero - 1])
        self.file.repartir()
        self.file.programmer(self.etat()["jeton"])

    def poser(self, *jours: str) -> list[str]:
        """Ajoute un clip par jour donné et l'y place ; renvoie les identifiants."""
        idents = []
        for clip, jour in zip(self.clips, jours):
            self.file.ajouter(clip)
            idents.append(self.file._elements[-1]["id"])
            self.file.placer(idents[-1], jour)
        return idents

    def dates(self) -> dict[str, str | None]:
        return {e["titre"]: e["date"] for e in self.etat()["attente"]}

    def vider(self, tours: int = 20) -> None:
        for _ in range(tours):
            if self.file.avancer() != 0:
                return

    def resume(self, partie: str) -> list[tuple[str, str]]:
        return [(e["titre"], e["etat"]) for e in self.etat()[partie]]

    def sorties(self) -> list[str]:
        return [donnees["status"]["publishAt"] for donnees in self.recus]


@pytest.fixture
def banc(tmp_path: Path, monkeypatch) -> Banc:
    return Banc(tmp_path, monkeypatch)


# Calendrier


def _premiers(nombre: int, *args) -> list[str]:
    suite = creneaux(*args, PARIS)
    return [iso(next(suite)) for _ in range(nombre)]


def test_heure_locale_gardee_aux_changements_d_heure() -> None:
    # 29 mars 2026 : passage à l'heure d'été ; 25 octobre : retour à l'heure d'hiver.
    assert _premiers(3, TOUS, datetime(2026, 3, 28, 12, tzinfo=UTC), ()) == [
        "2026-03-28T17:00:00Z", "2026-03-29T16:00:00Z", "2026-03-30T16:00:00Z",
    ]  # fmt: skip
    assert _premiers(2, TOUS, datetime(2026, 10, 24, 12, tzinfo=UTC), ()) == [
        "2026-10-24T16:00:00Z", "2026-10-25T17:00:00Z",
    ]  # fmt: skip


def test_fuseau_du_pc_suivi_pour_chaque_date() -> None:
    """Sans fuseau donné, 18 h reste 18 h pour le PC, été comme hiver."""
    for depuis in (datetime(2027, 1, 10, tzinfo=UTC), datetime(2027, 7, 10, tzinfo=UTC)):
        instant = next(creneaux(TOUS, depuis))
        assert f"{instant.astimezone():%H:%M}" == "18:00"


def test_jours_choisis_et_jours_pris() -> None:
    rythme = {"jours": [0, 1, 4], "heure": "18:00"}
    # Le vendredi est pris par une vidéo déplacée à une autre heure.
    pris = [datetime(2027, 1, 1, 9, tzinfo=UTC)]
    assert _premiers(3, rythme, DEPART, pris) == [
        "2026-12-29T17:00:00Z", "2027-01-04T17:00:00Z", "2027-01-05T17:00:00Z",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "rythme",
    [None, {}, {"jours": [], "heure": "18:00"}, {"jours": [7], "heure": "18:00"},
     {"jours": [True], "heure": "18:00"}, {"jours": [1], "heure": "25:00"},
     {"jours": [1], "heure": None}],
)  # fmt: skip
def test_rythme_invalide_refuse(banc: Banc, rythme) -> None:
    with pytest.raises(FileRefus):
        banc.file.regler(rythme)
    assert banc.etat()["rythme"] == TOUS


# Heures d'un même jour


def _heures(nombre: int, *pris: str, heure: str = "18:00", depuis: str = "00:00") -> list[str]:
    def a(texte: str) -> datetime:
        return datetime.fromisoformat(f"2027-01-04T{texte}:00+01:00")

    choisies = heures_du_jour(
        date(2027, 1, 4), heure, nombre, a(depuis), [a(p) for p in pris], PARIS
    )
    return [f"{instant.astimezone(PARIS):%H:%M}" for instant in choisies]


def test_heures_espacees_selon_le_nombre() -> None:
    assert _heures(1) == ["18:00"]
    assert _heures(2) == ["12:00", "18:00"]
    assert _heures(3) == ["12:00", "15:00", "18:00"]
    assert _heures(4) == ["12:00", "15:00", "18:00", "21:00"]
    assert _heures(2, heure="09:15") == ["09:15", "20:45"]


def test_heures_loin_des_videos_deja_prevues() -> None:
    assert _heures(1, "18:00") == ["12:00"]
    # 18:00 serait trop près de 17:45.
    assert _heures(1, "17:45") == ["12:00"]
    assert _heures(1, "09:00") == ["18:00"]


def test_heures_qui_restent_aujourd_hui() -> None:
    assert _heures(2, depuis="17:10") == ["18:00", "21:00"]
    assert _heures(1, depuis="18:10") == ["18:30"]
    assert _heures(1, depuis="21:10") == []
    # Journée pleine : jamais deux vidéos collées.
    assert len(_heures(50)) == 19 == len(set(_heures(50)))


# Calendrier


def test_plusieurs_shorts_le_meme_jour(banc: Banc) -> None:
    un, deux, trois = banc.poser("2027-01-04", "2027-01-04", "2027-01-04")
    assert banc.dates() == {
        "Titre 1": "2027-01-04T11:00:00Z",
        "Titre 2": "2027-01-04T14:00:00Z",
        "Titre 3": "2027-01-04T17:00:00Z",
    }
    # Rangé devant un autre, il prend son heure.
    banc.file.placer(trois, "2027-01-04", un)
    assert banc.dates()["Titre 3"] == "2027-01-04T11:00:00Z"
    # Un jour quitté : les heures des autres se refont.
    banc.file.placer(deux, "2027-01-06")
    assert banc.dates() == {
        "Titre 3": "2027-01-04T11:00:00Z",
        "Titre 1": "2027-01-04T17:00:00Z",
        "Titre 2": "2027-01-06T17:00:00Z",
    }
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    assert banc.sorties() == [
        "2027-01-04T11:00:00Z", "2027-01-04T17:00:00Z", "2027-01-06T17:00:00Z",
    ]  # fmt: skip


def test_ajout_a_un_jour_deja_programme(banc: Banc) -> None:
    banc.poser("2027-01-04")
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    banc.file.ajouter(banc.clips[1])
    ident = banc.etat()["attente"][0]["id"]
    banc.file.placer(ident, "2027-01-04")
    # Ce qui est déjà sur YouTube ne bouge pas.
    assert banc.dates() == {"Titre 2": "2027-01-04T11:00:00Z"}
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    assert banc.sorties() == ["2027-01-04T17:00:00Z", "2027-01-04T11:00:00Z"]


def test_clip_sans_jour_ne_part_pas(banc: Banc) -> None:
    for clip in banc.clips[:2]:
        banc.file.ajouter(clip)
    assert set(banc.dates().values()) == {None}
    assert banc.file.par_clip()[banc.clips[0].cle]["a_placer"] is True
    with pytest.raises(FileRefus, match="calendrier"):
        banc.file.programmer(banc.etat()["jeton"])
    ident = banc.etat()["attente"][0]["id"]
    banc.file.placer(ident, "2026-12-31")
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    assert banc.sorties() == ["2026-12-31T17:00:00Z"]
    assert banc.resume("attente") == [("Titre 2", "attente")]


def test_placer_tout_seul_garde_les_jours_choisis(banc: Banc) -> None:
    banc.poser("2026-12-30")
    banc.file.ajouter(banc.clips[1])
    banc.file.ajouter(banc.clips[2])
    banc.file.repartir()
    assert banc.dates() == {
        "Titre 1": "2026-12-30T17:00:00Z",
        "Titre 2": "2026-12-29T17:00:00Z",
        "Titre 3": "2026-12-31T17:00:00Z",
    }


def test_jours_refuses_et_retrait(banc: Banc) -> None:
    (ident,) = banc.poser("2026-12-30")
    for jour in ("2026-12-28", "demain", 3, ""):
        with pytest.raises(FileRefus):
            banc.file.placer(ident, jour)
    with pytest.raises(FileRefus):
        banc.file.placer("inconnu", "2026-12-30")
    assert banc.etat()["attente"][0]["jour"] == "2026-12-30"
    banc.file.placer(ident, None)
    assert banc.etat()["attente"][0]["jour"] is None
    banc.file.repartir()
    banc.file.programmer(banc.etat()["jeton"])
    with pytest.raises(FileRefus, match="déjà programmé"):
        banc.file.placer(ident, "2026-12-31")


def test_jour_plein_refuse(banc: Banc) -> None:
    banc.connexion.sur_youtube = {
        f"v{n}": video_youtube(f"V{n}", iso(datetime(2027, 1, 4, 11, tzinfo=UTC) + timedelta(minutes=30 * n)))
        for n in range(19)
    }  # fmt: skip
    banc.file.relire()
    banc.file.ajouter(banc.clips[0])
    with pytest.raises(FileRefus, match="heure libre"):
        banc.file.placer(banc.etat()["attente"][0]["id"], "2027-01-04")


def test_jour_choisi_passe_revient_a_placer(banc: Banc) -> None:
    banc.poser("2026-12-30")
    banc.maintenant += timedelta(days=3)
    (element,) = banc.ouvrir().etat(lambda clip: {})["attente"]
    assert (element["jour"], element["date"]) == (None, None)
    assert "passé" in element["message"]
    banc.file.repartir()
    assert banc.dates() == {"Titre 1": "2027-01-01T17:00:00Z"}


def test_arret_garde_le_jour(banc: Banc) -> None:
    banc.poser("2027-01-04", "2027-01-04")
    banc.file.programmer(banc.etat()["jeton"])
    banc.file.arreter()
    assert [e["jour"] for e in banc.etat()["attente"]] == ["2027-01-04"] * 2


# Ajout, ordre, confirmation


def test_rien_ne_part_sans_confirmation(banc: Banc) -> None:
    banc.file.ajouter(banc.clips[0])
    assert banc.file.avancer() is None
    assert banc.ouvrir().avancer() is None
    assert banc.recus == []


def test_parcours_complet(banc: Banc) -> None:
    for clip in banc.clips:
        banc.file.ajouter(clip)
    un, deux, trois = (e["id"] for e in banc.etat()["attente"])
    banc.file.placer(trois, "2026-12-29")
    banc.file.placer(un, "2026-12-30")
    banc.file.placer(deux, "2026-12-31")
    etat = banc.etat()
    assert banc.dates() == {
        "Titre 3": "2026-12-29T17:00:00Z",
        "Titre 1": "2026-12-30T17:00:00Z",
        "Titre 2": "2026-12-31T17:00:00Z",
    }
    assert etat["derniere"] == "2026-12-31T17:00:00Z"
    banc.file.programmer(etat["jeton"])
    banc.vider()

    assert [d["snippet"]["title"] for d in banc.recus] == ["Titre 3", "Titre 1", "Titre 2"]
    assert banc.sorties() == sorted(e["date"] for e in etat["attente"])
    assert {d["status"]["privacyStatus"] for d in banc.recus} == {"private"}
    assert banc.resume("partis") == [
        ("Titre 3", "programme"), ("Titre 1", "programme"), ("Titre 2", "programme"),
    ]  # fmt: skip
    assert banc.file.avancer() is None
    assert banc.file.par_clip()[banc.clips[0].cle]["etat"] == "programme"


def test_la_suite_se_place_apres_les_videos_programmees(banc: Banc) -> None:
    banc.confirmer(1, 2)
    banc.vider()
    banc.file.ajouter(banc.clips[2])
    banc.file.repartir()
    assert banc.etat()["attente"][0]["date"] == "2026-12-31T17:00:00Z"
    # Ajouté après le clic : il attend le suivant.
    assert banc.file.avancer() is None and len(banc.recus) == 2


def test_ajouts_refuses(banc: Banc) -> None:
    premier, deuxieme, troisieme = banc.clips
    banc.file.ajouter(premier)
    with pytest.raises(FileRefus, match="déjà dans la file"):
        banc.file.ajouter(premier)
    banc.etats[deuxieme.cle] = "a-refaire"
    with pytest.raises(FileRefus, match="vidéo"):
        banc.file.ajouter(deuxieme)
    banc.envois.enregistrer_textes(troisieme.video, "", "")
    with pytest.raises(FileRefus, match="titre"):
        banc.file.ajouter(troisieme)
    banc.gardes.remove(troisieme)
    with pytest.raises(FileRefus, match="Tri"):
        banc.file.ajouter(troisieme)


def test_clip_deja_envoye_demande_confirmation(banc: Banc) -> None:
    clip = banc.clips[0]
    banc.envois.noter_verification(clip.video, {"id": "x", "visibilite": "private"}, 1)
    with pytest.raises(FileRefus, match="déjà été envoyé"):
        banc.file.ajouter(clip)
    banc.file.ajouter(clip, renvoyer=True)
    banc.file.repartir()
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    assert len(banc.recus) == 1


def test_recapitulatif_perime_refuse(banc: Banc) -> None:
    banc.file.ajouter(banc.clips[0])
    banc.file.repartir()
    jeton = banc.etat()["jeton"]
    banc.envois.enregistrer_textes(banc.clips[0].video, "Autre titre", "")
    with pytest.raises(FileRefus, match="Relis"):
        banc.file.programmer(jeton)
    jeton = banc.etat()["jeton"]
    banc.maintenant += timedelta(hours=5)
    with pytest.raises(FileRefus, match="Relis"):
        banc.file.programmer(jeton)
    banc.connexion.connecte = False
    with pytest.raises(FileRefus, match="Paramètres"):
        banc.file.programmer(banc.etat()["jeton"])
    assert banc.file.avancer() is None


def test_clip_pas_pret_garde_son_jour_sans_date(banc: Banc) -> None:
    for clip in banc.clips:
        banc.file.ajouter(clip)
    banc.file.repartir()
    banc.etats[banc.clips[0].cle] = "a-refaire"
    attente = banc.etat()["attente"]
    assert [e["date"] for e in attente] == [
        None, "2026-12-30T17:00:00Z", "2026-12-31T17:00:00Z",
    ]  # fmt: skip
    assert attente[0]["jour"] == "2026-12-29"
    assert "refais" in attente[0]["raison"]


# Envoi


def test_heure_trop_proche_passe_plus_tard_le_meme_jour(banc: Banc) -> None:
    banc.confirmer(1, 2)
    banc.maintenant = datetime(2026, 12, 29, 16, 31, tzinfo=UTC)
    banc.vider()
    # Le deuxième garde son jour et son heure.
    assert banc.sorties() == ["2026-12-29T17:30:00Z", "2026-12-30T17:00:00Z"]
    assert "décalée" in banc.etat()["partis"][0]["message"]
    assert all(lire_date(sortie) > banc.maintenant for sortie in banc.sorties())


def test_creneau_a_plus_de_trente_minutes_garde(banc: Banc) -> None:
    banc.confirmer(1)
    banc.maintenant = datetime(2026, 12, 29, 16, 29, tzinfo=UTC)
    banc.vider()
    assert banc.sorties() == ["2026-12-29T17:00:00Z"]


def test_reprise_au_lancement_suivant(banc: Banc) -> None:
    banc.confirmer(1, 2)
    banc.file.avancer()
    # Fermé deux jours : le deuxième clip prend le prochain créneau libre.
    banc.maintenant += timedelta(days=2)
    banc.file = banc.ouvrir()
    banc.vider()
    assert banc.sorties() == ["2026-12-29T17:00:00Z", "2026-12-31T17:00:00Z"]


@pytest.mark.parametrize("quoi", ["titre", "description", "video", "refaire", "jete"])
def test_clip_modifie_apres_confirmation_ne_part_pas(banc: Banc, quoi: str) -> None:
    banc.confirmer(1, 2)
    clip = banc.clips[0]
    if quoi == "titre":
        banc.envois.enregistrer_textes(clip.video, "Nouveau", "Texte")
    elif quoi == "description":
        banc.envois.enregistrer_textes(clip.video, "Titre 1", "Autre")
    elif quoi == "video":
        os.utime(clip.video.with_name("clip_01_vertical.mp4"), ns=(1, 1))
    elif quoi == "refaire":
        banc.etats[clip.cle] = "a-refaire"
    else:
        banc.gardes.remove(clip)
    banc.vider()

    assert [d["snippet"]["title"] for d in banc.recus] == ["Titre 2"]
    assert banc.etat()["attente"][0]["message"]


def test_erreur_d_un_clip_ne_bloque_pas_les_suivants(banc: Banc) -> None:
    banc.pannes = [(youtube.erreur_google(400, b'{"reason": "invalidTitle"}'), False)]
    banc.confirmer(1, 2)
    banc.vider()
    assert [d["snippet"]["title"] for d in banc.recus] == ["Titre 2"]
    attente = banc.etat()["attente"]
    assert attente[0]["titre"] == "Titre 1" and "invalidTitle" in attente[0]["message"]


@pytest.mark.parametrize("motif", ["quotaExceeded", "uploadLimitExceeded"])
def test_limite_du_jour_reprend_le_lendemain(banc: Banc, motif: str) -> None:
    refus = youtube.erreur_google(403, f'{{"reason": "{motif}"}}'.encode())
    banc.pannes = [(refus, False)]
    banc.confirmer(1, 2)
    banc.vider()
    assert banc.recus == [] and "demain" in banc.etat()["pause"]["message"]
    banc.maintenant += timedelta(hours=2)
    banc.file = banc.ouvrir()
    banc.vider()
    assert banc.recus == []
    banc.maintenant = datetime(2026, 12, 30, 8, 11, tzinfo=UTC)
    banc.vider()
    # Le premier a raté son jour : il passe après le deuxième, qui garde le sien.
    assert banc.sorties() == ["2026-12-31T17:00:00Z", "2026-12-30T17:00:00Z"]


def test_connexion_expiree_puis_reconnexion(banc: Banc) -> None:
    banc.pannes = [(youtube.ConnexionExpiree("expirée"), False)]
    banc.connexion.expiree = True
    banc.confirmer(1)
    banc.vider()
    assert "Reconnecte" in banc.etat()["pause"]["message"]
    assert banc.resume("partis") == [("Titre 1", "confirme")]
    banc.connexion.expiree, banc.connexion.connecte = False, True
    banc.vider()
    assert len(banc.recus) == 1 and banc.etat()["pause"] is None


def test_autre_chaine_connectee_demande_une_nouvelle_confirmation(banc: Banc) -> None:
    banc.confirmer(1)
    banc.connexion.chaine = "Autre chaîne"
    banc.vider()
    assert banc.recus == []
    assert "Autre chaîne" in banc.etat()["attente"][0]["message"]


def test_coupure_internet_reessaie_plus_tard(banc: Banc) -> None:
    banc.pannes = [(youtube.PanneYouTube("YouTube ne répond plus."), False)]
    banc.confirmer(1)
    banc.vider()
    assert banc.recus == [] and banc.etat()["pause"]
    banc.maintenant += timedelta(minutes=11)
    banc.vider()
    assert len(banc.recus) == 1


def test_arreter_et_retirer(banc: Banc) -> None:
    banc.confirmer(1, 2)
    banc.file.avancer()
    banc.file.arreter()
    assert banc.file.avancer() is None and len(banc.recus) == 1
    with pytest.raises(FileRefus, match="Studio"):
        banc.file.retirer(banc.etat()["partis"][0]["id"])
    banc.file.retirer(banc.etat()["attente"][0]["id"])
    assert banc.etat()["attente"] == []


def test_clip_en_cours_d_envoi_ne_se_retire_pas(banc: Banc) -> None:
    refus = []

    def pendant() -> None:
        (element,) = banc.etat()["partis"]
        assert element["etat"] == "envoi"
        banc.file.arreter()
        try:
            banc.file.retirer(element["id"])
        except FileRefus as exc:
            refus.append(str(exc))

    banc.pendant = pendant
    banc.confirmer(1)
    banc.vider()
    assert refus == ["Ce clip est en cours d'envoi."]
    assert banc.resume("partis") == [("Titre 1", "programme")]


# Envoi incertain


INCERTAIN = (envoi_youtube.EnvoiIncertain("coupure"), True)


def test_envoi_incertain_retrouve_sur_la_chaine(banc: Banc) -> None:
    banc.pannes = [INCERTAIN]
    banc.confirmer(1)
    banc.connexion.sur_youtube["abc"] = video_youtube("Titre 1", "2026-12-29T17:00:00Z")
    banc.vider()
    assert banc.recus == []
    assert banc.resume("partis") == [("Titre 1", "programme")]
    fiche = envoi_youtube.lire(banc.clips[0].video)
    assert fiche["video"]["id"] == "abc" and fiche["a_verifier"] is False


def test_envoi_incertain_dont_la_date_a_change(banc: Banc) -> None:
    banc.pannes = [INCERTAIN]
    banc.confirmer(1)
    banc.connexion.sur_youtube = {
        # Même titre, mais arrivée bien avant cet envoi : ce n'est pas elle.
        "vieille": video_youtube("Titre 1", None, arrivee="2026-12-01T10:00:00Z"),
        "abc": video_youtube("Titre 1", "2027-01-05T10:00:00Z", arrivee=iso(DEPART)),
    }
    banc.vider()
    (element,) = banc.etat()["partis"]
    assert (element["etat"], element["date"]) == ("programme", "2027-01-05T10:00:00Z")


def test_envoi_incertain_introuvable_renvoye_apres_dix_minutes(banc: Banc) -> None:
    banc.pannes = [INCERTAIN]
    banc.confirmer(1, 2)
    banc.vider()
    # Le suivant est parti ; le premier attend une deuxième vérification.
    assert [d["snippet"]["title"] for d in banc.recus] == ["Titre 2"]
    banc.maintenant += timedelta(minutes=9)
    banc.vider()
    assert len(banc.recus) == 1
    banc.maintenant += timedelta(minutes=2)
    banc.vider()
    assert [d["snippet"]["title"] for d in banc.recus] == ["Titre 2", "Titre 1"]


def test_envoi_incertain_jamais_renvoye_sans_lecture(banc: Banc) -> None:
    banc.pannes = [INCERTAIN]
    banc.confirmer(1)
    banc.connexion.erreur = youtube.YouTubeErreur("illisible")
    for _ in range(30):
        banc.vider()
        banc.maintenant += timedelta(minutes=11)
    assert banc.recus == []
    assert banc.resume("partis") == [("Titre 1", "incertain")]


@pytest.mark.parametrize("arrivee", [True, False])
def test_fermeture_pendant_un_envoi(banc: Banc, arrivee: bool) -> None:
    class Arret(BaseException):
        pass

    def couper() -> None:
        raise Arret

    banc.pendant = couper
    banc.confirmer(1)
    with pytest.raises(Arret):
        banc.file.avancer()
    banc.pendant = lambda: None
    banc.envois = envoi_youtube.Envois(banc.connexion)
    banc.file = banc.ouvrir()
    if arrivee:
        banc.connexion.sur_youtube["abc"] = video_youtube("Titre 1", "2026-12-29T17:00:00Z")
    banc.vider()
    assert banc.recus == []
    assert banc.resume("partis") == [("Titre 1", "programme" if arrivee else "incertain")]


# Suivi


def test_suivi_des_videos_programmees(banc: Banc) -> None:
    banc.confirmer(1, 2, 3)
    banc.vider()
    en_ligne = banc.connexion.sur_youtube
    en_ligne["yt1"].update(visibilite="public", sortie=None, publiee="2026-12-29T17:00:05Z")
    en_ligne["yt2"]["sortie"] = "2027-01-10T09:30:00Z"
    del en_ligne["yt3"]
    banc.file.suivre()

    etat = banc.etat()
    assert [(e["titre"], e["date"]) for e in etat["partis"]] == [
        ("Titre 2", "2027-01-10T09:30:00Z")
    ]
    assert sorted(banc.resume("termines")) == [("Titre 1", "publie"), ("Titre 3", "supprime")]
    en_ligne["yt2"]["sortie"] = None
    banc.file.suivre()
    assert ("Titre 2", "annule") in banc.resume("termines")
    en_ligne["yt2"].update(traitement="rejected", motif="duplicate")
    banc.file.suivre()
    assert ("Titre 2", "refuse") in banc.resume("termines")


def test_suivi_impossible_ne_change_rien(banc: Banc) -> None:
    banc.confirmer(1)
    banc.vider()
    banc.connexion.erreur = youtube.PanneYouTube("Google ne répond pas.")
    with pytest.raises(youtube.YouTubeErreur):
        banc.file.suivre()
    assert banc.resume("partis") == [("Titre 1", "programme")]
    banc.connexion.connecte = False
    banc.file.suivre()


# Fichier


@pytest.mark.parametrize("contenu", [b"{pas du json", b"[]", b'{"elements": 3}', b"\xff\xfe"])
def test_fichier_abime_mis_de_cote(banc: Banc, contenu: bytes) -> None:
    banc.chemin.write_bytes(contenu)
    banc.file = banc.ouvrir()
    assert "abîmé" in banc.etat()["avertissement"]
    banc.file.ajouter(banc.clips[0])
    (copie,) = banc.dossier.glob("file_attente.json.abime-*")
    assert copie.read_bytes() == contenu
    assert len(banc.ouvrir().etat(lambda clip: {})["attente"]) == 1


def test_fichier_en_partie_abime_ne_fait_rien_partir(banc: Banc) -> None:
    banc.confirmer(1, 2)
    donnees = json.loads(banc.chemin.read_text(encoding="utf-8"))
    del donnees["elements"][1]["etat"]
    banc.chemin.write_text(json.dumps(donnees), encoding="utf-8")
    banc.file = banc.ouvrir()
    assert banc.file.avancer() is None
    assert banc.resume("attente") == [("Titre 1", "attente")]


# Jours pris par les autres vidéos de la chaîne


def _publique(titre: str, publiee: str) -> dict:
    return video_youtube(titre, None, visibilite="public", publiee=publiee)


def test_video_deja_sortie_aujourd_hui_prend_le_jour(banc: Banc) -> None:
    """Sortie à 13 h 40 hors de la file : le créneau de 18 h n'est plus libre."""
    banc.maintenant = datetime(2026, 12, 29, 13, 0, tzinfo=UTC)
    banc.connexion.sur_youtube = {"autre": _publique("Sortie ailleurs", "2026-12-29T12:40:00Z")}
    banc.file.relire()
    banc.confirmer(1)
    banc.vider()
    assert banc.sorties() == ["2026-12-30T17:00:00Z"]
    (pris, _) = banc.etat()["jours_pris"]
    assert (pris["titre"], pris["file"]) == ("Sortie ailleurs", False)


def test_placer_tout_seul_saute_les_jours_programmes_ailleurs(banc: Banc) -> None:
    banc.connexion.sur_youtube = {
        "a": video_youtube("Mercredi", "2026-12-30T08:00:00Z"),
        # 23 h 30 UTC le 30 : déjà le 31 à Paris.
        "b": video_youtube("Jeudi", "2026-12-30T23:30:00Z"),
        "vieille": _publique("Hier", "2026-12-28T12:00:00Z"),
        "brouillon": video_youtube("Privée sans date", None),
        "refusee": video_youtube("Refusée", "2027-01-01T17:00:00Z", traitement="rejected"),
    }
    for clip in banc.clips:
        banc.file.ajouter(clip)
    banc.file.relire()
    banc.file.repartir()
    etat = banc.etat()
    assert [e["date"] for e in etat["attente"]] == [
        "2026-12-29T17:00:00Z", "2027-01-01T17:00:00Z", "2027-01-02T17:00:00Z",
    ]  # fmt: skip
    assert [s["titre"] for s in etat["jours_pris"]] == ["Mercredi", "Jeudi"]


def test_videos_de_la_file_comptees_une_seule_fois(banc: Banc) -> None:
    banc.confirmer(1)
    banc.vider()
    banc.file.relire()
    etat = banc.etat()
    assert [(s["titre"], s["file"]) for s in etat["jours_pris"]] == [("Titre 1", True)]


def test_option_decochee_ne_lit_pas_la_chaine(banc: Banc) -> None:
    banc.connexion.sur_youtube = {"a": video_youtube("Ailleurs", "2026-12-29T09:00:00Z")}
    assert banc.etat()["tout_compter"] is True
    banc.file.regler({**TOUS, "tout_compter": False})
    banc.file = banc.ouvrir()
    assert banc.etat()["tout_compter"] is False
    banc.confirmer(1)
    banc.vider()
    assert banc.sorties() == ["2026-12-29T17:00:00Z"]
    assert banc.connexion.lectures == 0


def test_lecture_impossible_avant_la_confirmation(banc: Banc) -> None:
    banc.file.ajouter(banc.clips[0])
    banc.file.repartir()
    assert banc.etat()["jours_connus"] is False
    assert banc.file.par_clip()[banc.clips[0].cle]["date_sure"] is False
    banc.connexion.erreur = youtube.PanneYouTube("YouTube est injoignable.")
    with pytest.raises(youtube.PanneYouTube):
        banc.file.relire()
    assert "injoignable" in banc.etat()["erreur_lecture"]
    with pytest.raises(FileRefus, match="Rien n'est programmé"):
        banc.file.programmer(banc.etat()["jeton"])
    assert banc.resume("attente") == [("Titre 1", "attente")]


def test_heure_prise_entre_le_recapitulatif_et_le_clic(banc: Banc) -> None:
    banc.file.ajouter(banc.clips[0])
    banc.file.relire()
    banc.file.repartir()
    jeton = banc.etat()["jeton"]
    banc.connexion.sur_youtube = {"a": video_youtube("Entre-temps", "2026-12-29T17:10:00Z")}
    banc.maintenant += timedelta(minutes=2)
    with pytest.raises(FileRefus, match="Relis"):
        banc.file.programmer(jeton)
    # Même jour, à une autre heure.
    assert banc.etat()["attente"][0]["date"] == "2026-12-29T13:00:00Z"


def test_lecture_impossible_apres_la_confirmation(banc: Banc) -> None:
    banc.confirmer(1)
    banc.maintenant += timedelta(minutes=2)
    banc.connexion.erreur = youtube.YouTubeErreur("Réponse illisible.")
    banc.vider()
    assert banc.recus == [] and "jours déjà pris" in banc.etat()["pause"]["message"]
    banc.connexion.erreur = None
    banc.maintenant += timedelta(minutes=11)
    banc.vider()
    assert banc.sorties() == ["2026-12-29T17:00:00Z"]


def test_heure_prise_apres_la_confirmation_demande_un_clic(banc: Banc) -> None:
    banc.confirmer(1, 2)
    banc.connexion.sur_youtube = {"a": video_youtube("Ajoutée", "2026-12-29T17:10:00Z")}
    banc.maintenant += timedelta(minutes=2)
    banc.vider()
    # Le deuxième garde son jour ; le premier n'est pas déplacé en silence.
    assert banc.sorties() == ["2026-12-30T17:00:00Z"]
    (rendu,) = banc.etat()["attente"]
    assert "« Ajoutée » sort déjà le 29/12 à 18:10" in rendu["message"]
    assert rendu["date"] == "2026-12-29T13:00:00Z"


def test_autre_video_le_meme_jour_ne_bloque_pas(banc: Banc) -> None:
    banc.confirmer(1)
    banc.connexion.sur_youtube = {"a": video_youtube("Le matin", "2026-12-29T14:00:00Z")}
    banc.maintenant += timedelta(minutes=2)
    banc.vider()
    assert banc.sorties() == ["2026-12-29T17:00:00Z"]


def test_deux_videos_programmees_le_meme_jour(banc: Banc) -> None:
    banc.confirmer(1)
    banc.vider()
    banc.connexion.sur_youtube["a"] = video_youtube("Doublon", "2026-12-29T09:00:00Z")
    banc.file.relire()
    (parti,) = banc.etat()["partis"]
    assert parti["etat"] == "programme"
    assert [s["titre"] for s in banc.etat()["jours_pris"]] == ["Doublon", "Titre 1"]
    assert parti["date"] == "2026-12-29T17:00:00Z" and parti["studio_url"]


def test_autre_chaine_oublie_les_jours_lus(banc: Banc) -> None:
    banc.file.relire()
    assert banc.etat()["jours_connus"] is True
    banc.connexion.chaine = "Autre chaîne"
    assert banc.etat()["jours_connus"] is False


def test_envoi_occupe_ne_relit_pas_sans_fin(banc: Banc) -> None:
    banc.confirmer(1)
    banc.pannes = [(envoi_youtube.EnvoiOccupe("occupé"), False)] * 5
    for _ in range(5):
        banc.file.avancer()
    assert banc.connexion.lectures == 1


# Lecture de YouTube


def test_toute_la_chaine_est_lue_page_par_page(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "jeton.json").write_text(
        json.dumps({"acces": "a", "expire": time.time() + 3600, "renouvellement": "r"}),
        encoding="utf-8",
    )
    pages = {None: (range(0, 50), "p2"), "p2": (range(50, 100), "p3"), "p3": ([100], None)}

    def appeler(url: str, *, jeton=None, formulaire=None) -> dict:
        adresse = urllib.parse.urlsplit(url)
        requete = dict(urllib.parse.parse_qsl(adresse.query))
        if adresse.path.endswith("channels"):
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
        if adresse.path.endswith("playlistItems"):
            numeros, suite = pages[requete.get("pageToken")]
            page = {"items": [{"contentDetails": {"videoId": f"v{n}"}} for n in numeros]}
            return page | ({"nextPageToken": suite} if suite else {})
        return {"items": [
            {"id": ident, "snippet": {"title": ident}, "status": {"privacyStatus": "private"}}
            for ident in requete["id"].split(",")
        ]}  # fmt: skip

    monkeypatch.setattr(youtube, "_appeler", appeler)
    connexion = youtube.Connexion(tmp_path)
    assert list(connexion.toutes_les_videos()) == [f"v{n}" for n in range(101)]
    # Une liste qui ne finit pas est une erreur, jamais une lecture incomplète.
    pages["p3"] = ([100], "p3")
    with pytest.raises(youtube.YouTubeErreur, match="en entier"):
        connexion.toutes_les_videos()


def test_lecture_de_la_chaine(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "jeton.json").write_text(
        json.dumps({"acces": "a", "expire": time.time() + 3600, "renouvellement": "r"}),
        encoding="utf-8",
    )
    demandes = []

    def appeler(url: str, *, jeton=None, formulaire=None) -> dict:
        assert jeton == "a" and formulaire is None
        ressource, _, requete = url.removeprefix(youtube.URL_API).partition("?")
        demandes.append((ressource, requete))
        if ressource == "channels":
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
        if ressource == "playlistItems":
            return {"items": [{"snippet": {
                "resourceId": {"videoId": "abc"}, "publishedAt": "2026-12-29T12:00:00Z",
            }}]}  # fmt: skip
        return {"items": [{"id": "abc", "snippet": {"title": "T"}, "status": {
            "privacyStatus": "private", "publishAt": "2026-12-29T17:00:00Z",
        }}]}  # fmt: skip

    monkeypatch.setattr(youtube, "_appeler", appeler)
    connexion = youtube.Connexion(tmp_path)
    video = connexion.derniers_envois()["abc"]
    assert (video["titre"], video["sortie"]) == ("T", "2026-12-29T17:00:00Z")
    assert video["arrivee"] == "2026-12-29T12:00:00Z"
    demandes.clear()
    connexion.videos([f"v{numero}" for numero in range(120)])
    assert [requete.count("v") for _, requete in demandes] == [50, 50, 20]


# Pages et adresses


@pytest.fixture
def client(banc: Banc, tmp_path: Path, monkeypatch):
    (tmp_path / "clips" / "vod1" / "clips.csv").write_text(
        "nom,debut,fin,pic,score\n"
        "clip_01.mp4,100,130,100,9\nclip_02.mp4,200,230,200,8\nclip_03.mp4,300,330,300,7\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(youtube, "Connexion", lambda _dossier: banc.connexion)
    app = interface.create_app(tmp_path / "clips", tmp_path / "choix.csv")
    for numero in (1, 2, 3):
        app.extensions["choice_store"].set("vod1", numero * 100, numero * 100 + 30, "garder")
    return app.test_client()


def _url(numero: int) -> str:
    return f"/api/export/vod1/{numero}00.000/{numero}30.000"


def _ajouter(client, numero: int):
    return client.post(
        f"{_url(numero)}/file", json={"titre": f"Court {numero}", "description": ""}
    )


def test_page_et_script_vont_ensemble(client) -> None:
    html = client.get("/file-attente").get_data(as_text=True)
    js = client.get("/static/file_attente.js").get_data(as_text=True)
    for identifiant in set(re.findall(r'element\("([^"]+)"\)', js)):
        assert html.count(f'id="{identifiant}"') == 1, identifiant
    assert "deviendront publiques toutes seules" in html


def test_de_l_export_a_youtube(client, banc: Banc) -> None:
    assert _ajouter(client, 1).get_json()["file"]["etat"] == "attente"
    assert _ajouter(client, 1).status_code == 409
    assert _ajouter(client, 2).status_code == 200
    # L'envoi privé d'un clip en file ferait un doublon.
    refus = client.post(f"{_url(1)}/youtube", json={"titre": "Court 1", "description": ""})
    assert refus.status_code == 409 and "file" in refus.get_json()["erreur"]

    etat = client.get("/api/file").get_json()
    assert [e["titre"] for e in etat["attente"]] == ["Court 1", "Court 2"]
    assert client.get(etat["attente"][0]["apercu_url"]).data == b"vertical"
    un, deux = (e["id"] for e in etat["attente"])
    jour = f"{datetime.now() + timedelta(days=3):%Y-%m-%d}"
    client.post("/api/file/placer", json={"id": un, "jour": jour})
    etat = client.post("/api/file/placer", json={"id": deux, "jour": jour, "avant": un}).get_json()
    assert client.post("/api/file/programmer", json={"jeton": "faux"}).status_code == 409
    assert banc.recus == []

    # Ici, le vrai fil d'exécution fait les envois.
    client.post("/api/file/programmer", json={"jeton": etat["jeton"]})
    limite = time.monotonic() + 10
    while client.get("/api/file").get_json()["a_envoyer"]:
        assert time.monotonic() < limite
        time.sleep(0.02)
    assert [d["snippet"]["title"] for d in banc.recus] == ["Court 2", "Court 1"]
    clips = client.get("/api/export").get_json()["clips"]
    assert [(c["file"] or {}).get("etat") for c in clips] == ["programme", "programme", None]
    assert client.post("/api/file/suivre").status_code == 200
    assert client.post("/api/file/relire").get_json()["jours_connus"] is True


def test_erreurs_des_adresses(client) -> None:
    assert client.post(f"{_url(1)}/file", json={}).status_code == 400
    assert client.post(f"{_url(1)}/file", json={"titre": "", "description": ""}).status_code == 409
    assert client.post("/api/file/inconnu").status_code == 404
    assert client.post("/api/file/retirer", json={"id": "x"}).status_code == 409
    assert client.post("/api/file/rythme", json={"jours": []}).status_code == 409
    rythme = client.post("/api/file/rythme", json={"jours": [4, 0], "heure": "19:30"})
    assert rythme.get_json()["rythme"] == {"jours": [0, 4], "heure": "19:30"}


@pytest.mark.parametrize("action", ["dossier", "clips_jetes"])
def test_stockage_previent_pour_un_clip_en_file(client, action: str) -> None:
    _ajouter(client, 1)
    choix = client.application.extensions["choice_store"]
    choix.set("vod1", 100, 130, "jeter")
    choix.set("vod1", 200, 230, "jeter")
    (dossier,) = client.get("/api/stockage").get_json()["dossiers"]
    corps = {"action": action, "jeton": dossier["jeton"]}
    apercu = client.post("/api/stockage/apercu", json=corps).get_json()
    assert apercu["clips_file"] == ["vod1/clip_01"]
    corps["jeton_apercu"] = apercu["jeton_apercu"]
    assert client.post("/api/stockage/supprimer", json=corps).status_code == 200
    (element,) = client.get("/api/file").get_json()["attente"]
    assert "supprimé" in element["raison"] and element["date"] is None


def test_confirmation_pendant_que_le_fil_s_arrete(client, banc: Banc) -> None:
    """Des confirmations rapprochées partent toutes."""
    for numero in (1, 2, 3):
        _ajouter(client, numero)
        jeton = client.post("/api/file/repartir").get_json()["jeton"]
        assert client.post("/api/file/programmer", json={"jeton": jeton}).status_code == 200
    limite = time.monotonic() + 10
    while len(banc.recus) < 3:
        assert time.monotonic() < limite, threading.enumerate()
        time.sleep(0.02)
    assert len(set(banc.sorties())) == 3


def test_quota_remis_a_zero_le_matin() -> None:
    assert iso(file_attente.demain_youtube(DEPART)) == "2026-12-30T08:10:00Z"
    matin = datetime(2026, 12, 29, 5, tzinfo=UTC)
    assert iso(file_attente.demain_youtube(matin)) == "2026-12-29T08:10:00Z"
