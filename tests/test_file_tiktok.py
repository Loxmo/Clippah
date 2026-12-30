"""Tests des brouillons TikTok de la file d'attente, sans joindre TikTok ni YouTube."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest

import envoi_tiktok
from file_attente import FileAttente, FileRefus
from montage_fichier import chemin_vertical
from test_file_attente import Banc, PARIS
import tiktok
import youtube

SORTIE = datetime(2026, 12, 29, 17, 0, tzinfo=timezone.utc)


class FausseConnexionTikTok:
    connecte = True

    def etat(self) -> dict:
        return {"connecte": self.connecte}

    def jeton_acces(self) -> str:
        return "faux"

    def verifier(self) -> None:
        self.connecte = False
        raise tiktok.ConnexionExpiree("expirée")


class BancTikTok(Banc):
    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.compte = FausseConnexionTikTok()
        self.tiktok = envoi_tiktok.Envois(self.compte)
        self.ouvertures = 0
        self.erreurs: list[Exception] = []
        self.statut = "SEND_TO_USER_INBOX"
        self.code = 201

        def appeler(url, **_options) -> dict:
            if url == envoi_tiktok.URL_STATUT:
                return {"data": {"status": self.statut, "fail_reason": "motif"}}
            self.ouvertures += 1
            if self.erreurs:
                raise self.erreurs.pop(0)
            adresse = "https://open-upload.tiktokapis.com/envoi"
            return {"data": {"publish_id": "v1", "upload_url": adresse}}

        monkeypatch.setattr(tiktok, "appeler", appeler)
        monkeypatch.setattr(envoi_tiktok, "_deposer", lambda *_args: self.code)
        monkeypatch.setattr(envoi_tiktok, "ATTENTES", (0,))
        monkeypatch.setattr(envoi_tiktok, "ATTENTES_STATUT", (0,))
        super().__init__(tmp_path, monkeypatch)

    def ouvrir(self) -> FileAttente:
        return FileAttente(
            self.chemin, self.envois, self.connexion, lambda: self.gardes,
            lambda clip: self.etats[clip.cle], envois_tiktok=self.tiktok,
            horloge=lambda: self.maintenant, fuseau=PARIS, automatique=False,
        )  # fmt: skip

    def programmer(self, nombre: int = 1) -> None:
        for clip in self.clips[:nombre]:
            self.file.ajouter(clip, tiktok=True)
        self.file.repartir()
        self.file.programmer(self.etat()["jeton"])
        self.vider()

    def suivi(self, rang: int = 0) -> dict:
        return self.file._elements[rang]["tiktok"]

    def brouillon(self, rang: int = 0) -> dict | None:
        return envoi_tiktok.lire(self.clips[rang].video)["brouillon"]


@pytest.fixture
def banc(tmp_path: Path, monkeypatch) -> BancTikTok:
    return BancTikTok(tmp_path, monkeypatch)


def test_le_brouillon_part_a_l_heure_du_short_et_une_seule_fois(banc) -> None:
    banc.programmer()
    banc.maintenant = SORTIE - timedelta(seconds=1)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    banc.maintenant = SORTIE
    banc.file.tiktok.avancer()
    assert banc.brouillon()["arrive"] is True
    assert banc.suivi() == {"etat": "parti", "message": None}
    banc.file.tiktok.avancer()
    banc.file = banc.ouvrir()
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 1


def test_sans_la_case_ou_sans_confirmation_rien_ne_part(banc) -> None:
    banc.confirmer(1)
    banc.vider()
    banc.file.ajouter(banc.clips[1], tiktok=True)
    banc.maintenant = SORTIE + timedelta(days=5)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0


def test_rattrapage_au_lancement_suivant(banc) -> None:
    banc.programmer(2)
    banc.maintenant = SORTIE + timedelta(days=3)
    banc.file = banc.ouvrir()
    for _ in range(3):
        banc.file.tiktok.avancer()
    assert banc.ouvertures == 2
    assert banc.brouillon(0) and banc.brouillon(1)


def test_arret_brutal_en_plein_envoi_sans_doublon(banc) -> None:
    banc.programmer()
    # Clippah s'est arrêté après le dernier morceau, avant de noter la file.
    envoi_tiktok._ecrire(
        banc.clips[0].video,
        {"legende": "", "brouillon": {"date": "x", "version": 1, "arrive": False}},
    )
    banc.maintenant = SORTIE
    banc.file = banc.ouvrir()
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    assert banc.suivi() == {"etat": "parti", "message": envoi_tiktok.INCERTAIN}


def test_coupure_a_la_fin_n_est_jamais_renvoyee(banc) -> None:
    banc.programmer()
    banc.maintenant, banc.code = SORTIE, 0
    for _ in range(3):
        banc.file.tiktok.avancer()
        banc.maintenant += timedelta(hours=2)
    assert banc.ouvertures == 1
    assert banc.suivi()["message"] == envoi_tiktok.INCERTAIN


def test_limite_de_brouillons_reessaie_une_heure_apres(banc) -> None:
    banc.programmer()
    code = "spam_risk_too_many_pending_share"
    limite = tiktok._erreur(403, {"error": {"code": code}})
    assert isinstance(limite, tiktok.LimiteBrouillons)
    banc.erreurs, banc.maintenant = [limite], SORTIE
    banc.file.tiktok.avancer()
    assert "5 brouillons" in banc.etat()["tiktok_message"]
    banc.maintenant += timedelta(minutes=59)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 1
    banc.maintenant += timedelta(minutes=1)
    banc.file.tiktok.avancer()
    assert banc.brouillon() and banc.etat()["tiktok_message"] is None


def test_pannes_et_deconnexion_attendent(banc) -> None:
    banc.programmer()
    banc.maintenant = SORTIE
    banc.erreurs = [tiktok.PanneTikTok("Panne."), tiktok.ConnexionExpiree("Expirée.")]
    banc.file.tiktok.avancer()
    assert banc.suivi()["etat"] == "prevu"
    banc.maintenant += timedelta(minutes=10)
    banc.file.tiktok.avancer()
    assert "Paramètres" in banc.etat()["tiktok_message"]
    banc.maintenant += timedelta(minutes=10)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 2
    banc.compte.connecte = True
    banc.file.tiktok.avancer()
    assert banc.suivi()["etat"] == "parti"


def test_sortie_changee_dans_youtube_studio(banc) -> None:
    banc.programmer()
    banc.maintenant = SORTIE
    banc.connexion.erreur = youtube.PanneYouTube("Coupure.")
    banc.file.tiktok.avancer()
    assert "Coupure" in banc.etat()["tiktok_message"]
    banc.connexion.erreur = None
    banc.connexion.sur_youtube["yt1"]["sortie"] = "2026-12-30T17:00:00Z"
    banc.maintenant += timedelta(minutes=10)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    banc.connexion.sur_youtube["yt1"]["sortie"] = None
    banc.maintenant = SORTIE + timedelta(days=1)
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    assert banc.resume("termines") == [("Titre 1", "annule")]


def test_video_changee_ou_refusee_arrete_ce_clip(banc) -> None:
    banc.programmer(2)
    os.utime(chemin_vertical(banc.clips[0].video), ns=(1, 1))
    banc.statut, banc.maintenant = "FAILED", SORTIE + timedelta(days=2)
    banc.file.tiktok.avancer()
    banc.file.tiktok.avancer()
    assert "changé" in banc.suivi(0)["message"] and "motif" in banc.suivi(1)["message"]
    # Recocher relance l'envoi, même quand le Short est sorti.
    banc.statut = "SEND_TO_USER_INBOX"
    banc.file.regler_tiktok(banc.file._elements[1]["id"], True)
    banc.file.tiktok.avancer()
    assert banc.suivi(1)["etat"] == "parti"


def test_case_cochee_puis_decochee(banc) -> None:
    banc.confirmer(1)
    banc.vider()
    ident = banc.etat()["partis"][0]["id"]
    assert banc.file.cles_a_garder() == {}
    banc.file.regler_tiktok(ident, True)
    # La vidéo servira encore : la suppression doit la garder.
    assert list(banc.file.cles_a_garder()) == [banc.clips[0].cle]
    assert not banc.file.retient(banc.clips[0].cle)
    banc.file.regler_tiktok(ident, False)
    banc.maintenant = SORTIE
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    with pytest.raises(FileRefus):
        banc.file.regler_tiktok(ident, "oui")


def test_deja_sur_tiktok_refuse(banc) -> None:
    banc.tiktok.marquer_publiee(banc.clips[0].video, True)
    with pytest.raises(FileRefus, match="déjà"):
        banc.file.ajouter(banc.clips[0], tiktok=True)
    assert banc.etat()["attente"] == []


def test_la_confirmation_couvre_tiktok(banc) -> None:
    banc.file.ajouter(banc.clips[0])
    banc.file.repartir()
    etat = banc.etat()
    banc.file.regler_tiktok(etat["attente"][0]["id"], True)
    with pytest.raises(FileRefus, match="changé"):
        banc.file.programmer(etat["jeton"])


def test_suivi_abime_n_envoie_rien(banc) -> None:
    banc.programmer()
    donnees = json.loads(banc.chemin.read_text(encoding="utf-8"))
    donnees["elements"][0]["tiktok"] = {"etat": "inconnu"}
    banc.chemin.write_text(json.dumps(donnees), encoding="utf-8")
    banc.file, banc.maintenant = banc.ouvrir(), SORTIE
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    assert banc.resume("partis") == [("Titre 1", "programme")]


def test_texte_a_copier_identique_a_youtube(banc) -> None:
    banc.file.ajouter(banc.clips[0], tiktok=True)
    banc.file.ajouter(banc.clips[1])
    assert [e["legende"] for e in banc.etat()["attente"]] == [
        "Titre 1\n\nTexte",
        "Titre 2\n\nTexte",
    ]
    banc.file.repartir()
    banc.file.programmer(banc.etat()["jeton"])
    banc.vider()
    # Un changement après la confirmation ne touche plus ce que YouTube a reçu.
    banc.envois.enregistrer_textes(banc.clips[0].video, "Autre", "")
    assert banc.etat()["partis"][0]["legende"] == "Titre 1\n\nTexte"


def test_publier_depuis_le_pc_annule_le_brouillon(banc) -> None:
    banc.programmer()
    banc.file.reprendre_a_la_main(banc.clips[0].cle)
    banc.maintenant = SORTIE
    banc.file.tiktok.avancer()
    assert banc.ouvertures == 0
    assert banc.resume("partis") == [("Titre 1", "programme")]
