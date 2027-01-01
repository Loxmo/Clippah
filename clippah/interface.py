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
from collections.abc import Callable
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any
from urllib.parse import urlsplit

from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)

import accroche
import bande
import best_of
from bibliotheque import (
    CHOIX_AUTORISES,
    CLE_TIKTOK,
    CLE_TWITCH,
    CLE_YOUTUBE,
    _lire_source_donnees,
    _parse_nombre,
    ChoiceStore,
    clip_key,
    ClipEntry,
    date_import,
    description_clip,
    discover_clips,
    groupe_serie,
    lire_sous_titres,
    noms_series,
    regrouper_imports,
)
import ecran_best_of
import envoi_tiktok
import envoi_youtube
import effets
import export
import file_attente
from generation import (
    _valider_generation,
    valider_import,
    GenerationManager,
    GenerationOccupee,
    ouvrir_dialogue_vod,
)
from media import MediaError
import montage_best_of
import montage_fichier
import musique
import musiques_libres
from parametres import (
    DEFAUTS,
    TAILLE_LOGO_MAX,
    TAILLE_MUSIQUE_MAX,
    Parametres,
    enregistrer_image,
)
from polices import POLICES
from stockage import (
    _apercu_public,
    _construire_plan_suppression,
    _executer_suppression,
    _inventaire_stockage,
    StockageErreur,
)
import statistiques
import tiktok
import titres_ia
import vertical
import voix
import voix_naturelles
import youtube

# Nom affiché dans les titres, le menu et le README (seul endroit à modifier
# dans le code ; un test vérifie que le README porte le même nom).
NOM_APPLICATION = "Clippah"

HOST = "127.0.0.1"
PORT_DEFAUT = 5000
MESSAGE_ANALYSE_EN_COURS = (
    "Une analyse de VOD est en cours. Réessaie quand elle est terminée."
)

_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(:\d{1,5})?$", re.IGNORECASE)
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def _hote_local(valeur: str | None) -> bool:
    """Vrai si l'en-tete Host designe la boucle locale."""
    if not valeur:
        return False
    texte = valeur.strip()
    if not _HOST_RE.match(texte):
        return False
    try:
        _ = urlsplit("//" + texte).port
    except ValueError:
        return False
    return True


def _url_locale(valeur: str, hote_requete: str | None = None) -> bool:
    """Vrai si une URL d'origine ou de referent pointe vers la machine locale."""
    try:
        morceaux = urlsplit(valeur)
        port = morceaux.port
    except ValueError:
        return False
    if morceaux.scheme not in ("http", "https"):
        return False
    if morceaux.username is not None or morceaux.password is not None:
        return False
    if hote_requete:
        try:
            port_hote = urlsplit("//" + hote_requete.strip()).port
        except ValueError:
            return False
        if port_hote is not None:
            port_effectif = port
            if port_effectif is None:
                port_effectif = 443 if morceaux.scheme == "https" else 80
            if port_effectif != port_hote:
                return False
    return (morceaux.hostname or "").lower() in _LOCAL_HOSTS


def create_app(
    clips_dir: str | Path = "clips",
    choix_csv: str | Path = "choix.csv",
    dossier_youtube: Path | None = None,
) -> Flask:
    """Cree l'application Flask locale (sans analyse ni appel externe)."""
    app = Flask(__name__)
    # Chemin complet : send_file part du dossier du code, pas du dossier courant.
    racine_clips = Path(clips_dir).resolve()
    store = ChoiceStore(choix_csv)
    # A cote de choix.csv : une instance de test garde ses propres reglages.
    parametres = Parametres(Path(choix_csv).resolve().parent / "parametres")
    manager = GenerationManager(
        racine_clips,
        parametres=parametres,
        garder=lambda vod, debut, fin: store.set(vod, debut, fin, "garder"),
    )
    file_export = export.FileExport(parametres)
    connexion_youtube = youtube.Connexion(dossier_youtube)
    envois = envoi_youtube.Envois(connexion_youtube)
    connexion_tiktok = tiktok.Connexion(
        (dossier_youtube or youtube.dossier_defaut()).with_name("tiktok")
    )
    envois_tiktok = envoi_tiktok.Envois(connexion_tiktok)

    def clips_gardes() -> list[ClipEntry]:
        return [
            clip
            for clip in discover_clips(racine_clips)
            if store.choix_pour(clip.vod, clip.debut, clip.fin) == "garder"
        ]

    file_youtube = file_attente.FileAttente(
        Path(choix_csv).resolve().parent / "parametres" / "file_attente.json",
        envois,
        connexion_youtube,
        clips_gardes,
        lambda clip: file_export.etat(clip.cle, clip.video)["etat"],
        envois_tiktok=envois_tiktok,
    )
    best_ofs = best_of.BestOfs(
        Path(choix_csv).resolve().parent / "parametres" / "best_of"
    )
    analyses_musique = musique.Analyses(
        Path(choix_csv).resolve().parent / "parametres" / "musique.json"
    )
    libres = musiques_libres.MusiquesLibres(
        parametres,
        (dossier_youtube or youtube.dossier_defaut()).with_name("openverse"),
    )
    ressources_best_of = ecran_best_of.Ressources(
        logo=parametres.logo,
        images=parametres.dossier / "best_of" / "images",
        musiques=parametres.musiques,
    )
    creations = montage_best_of.Creations(Path(choix_csv).resolve().parent / "best_of")
    # Une seule demande à l'IA à la fois : elle occupe la carte graphique.
    verrou_titres = threading.Lock()

    def infos_videos() -> dict[str, dict[str, Any]]:
        """Clip, jeu et paroles de chaque vidéo envoyée par Clippah."""
        clips = {clip.cle: clip for clip in discover_clips(racine_clips)}
        videos = {
            ident: clips[cle]
            for ident, cle in file_youtube.videos_envoyees().items()
            if cle in clips
        }
        fiches = {cle: envoi_youtube.lire(clip.video) for cle, clip in clips.items()}
        for cle, fiche in fiches.items():
            if fiche["video"] is not None:
                videos[str(fiche["video"]["id"])] = clips[cle]
        infos = {}
        for ident, clip in videos.items():
            montage = montage_fichier.lire(clip.video, parametres)
            infos[ident] = {
                "cle": clip.cle,
                "jeu": fiches[clip.cle]["jeu"],
                "contexte": fiches[clip.cle]["contexte"],
                "paroles": ""
                if montage is None
                else titres_ia.paroles(montage.captions, montage.montage.coupes),
            }
        return infos

    def deviner_reaction(short: dict[str, Any]) -> str | None:
        if manager.est_en_cours():
            return None
        with verrou_titres:
            return titres_ia.classer_reaction(short, list(statistiques.REACTIONS))

    stats = statistiques.Statistiques(
        Path(choix_csv).resolve().parent / "parametres" / "stats.json",
        connexion_youtube,
        infos_videos,
        deviner=deviner_reaction,
    )
    app.config["CLIPS_DIR"] = str(racine_clips)
    app.config["CHOIX_CSV"] = str(Path(choix_csv))
    app.extensions["choice_store"] = store
    app.extensions["generation_manager"] = manager
    app.extensions["file_export"] = file_export
    app.extensions["envois"] = envois
    app.extensions["envois_tiktok"] = envois_tiktok
    app.extensions["file_youtube"] = file_youtube
    app.extensions["best_ofs"] = best_ofs
    app.extensions["stats"] = stats
    app.extensions["analyses_musique"] = analyses_musique
    app.extensions["creations_best_of"] = creations

    @app.context_processor
    def injecter_nom() -> dict[str, Any]:
        return {
            "nom_application": NOM_APPLICATION,
            "resume_nouveau": stats.nouveau_resume(),
        }

    @app.before_request
    def verifier_origine():
        if not _hote_local(request.host):
            abort(403)
        origine = request.headers.get("Origin")
        if origine is not None and not _url_locale(origine, request.host):
            abort(403)
        referer = request.headers.get("Referer")
        if referer is not None and not _url_locale(referer, request.host):
            abort(403)
        if request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site":
            abort(403)

    def trouver_clip(vod: str, debut: float, fin: float) -> ClipEntry | None:
        cle = clip_key(vod, debut, fin)
        for clip in discover_clips(racine_clips):
            if clip.cle == cle:
                return clip
        return None

    def dates_imports(clips: list[ClipEntry]) -> dict[str, int | None]:
        """Date d'import de chaque série, None pour celles d'une VOD."""
        return {
            serie: date_import(racine_clips / serie)
            for serie in dict.fromkeys(clip.serie for clip in clips)
        }

    def ranger(clips: list[ClipEntry], dates: dict[str, int | None]) -> list[ClipEntry]:
        return regrouper_imports(clips, [dates[clip.serie] for clip in clips])

    def groupe_clip(
        clip: ClipEntry, noms: dict[str, str], dates: dict[str, int | None]
    ) -> dict[str, str]:
        nom = noms.get(clip.serie, clip.serie)
        return groupe_serie(clip.serie, nom, dates[clip.serie] is not None)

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
    def page_accueil() -> str:
        return render_template("accueil.html")

    @app.get("/tri")
    def page_tri() -> str:
        return render_template("interface.html")

    @app.get("/nouvelle-vod")
    def page_nouvelle_vod() -> str:
        return render_template(
            "nouvelle_vod.html",
            decoupe=parametres.lire()["decoupe"],
            duree_youtube=parametres.duree_clip(True),
            duree_tiktok=parametres.duree_clip(False, True),
        )

    @app.get("/export")
    def page_export() -> str:
        return render_template(
            "export.html",
            zooms=json.dumps(effets.catalogue(effets.ZOOMS, effets.DUREES_ZOOMS)),
            sons=json.dumps(effets.catalogue(effets.SONS, effets.DUREES_SONS)),
            polices=POLICES,
            texte_voix_max=voix.TEXTE_MAX,
            vitesse_min=voix.VITESSE_MIN,
            vitesse_max=voix.VITESSE_MAX,
            intro_min=voix.INTRO_MIN,
            intro_max=voix.INTRO_MAX,
        )

    @app.get("/file-attente")
    def page_file_attente() -> str:
        return render_template("file_attente.html")

    @app.get("/stats")
    def page_stats() -> str:
        try:
            stats.noter_vue()
        except OSError:
            pass  # Sans gravité : la pastille « nouveau » reste affichée.
        return render_template("stats.html")

    @app.get("/best-of")
    def page_best_of() -> str:
        return render_template(
            "best_of.html",
            polices=POLICES,
            minutes_defaut=best_of.MINUTES_DEFAUT,
            minutes_min=best_of.MINUTES_MIN,
            minutes_max=best_of.MINUTES_MAX,
            duree_max=best_of.DUREE_MAX,
            duree_min=best_of.DUREE_MIN,
            titre_max=best_of.TITRE_MAX,
            texte_max=ecran_best_of.TEXTE_MAX,
        )

    @app.get("/stockage")
    def page_stockage() -> str:
        return render_template("stockage.html")

    @app.get("/parametres")
    def page_parametres() -> str:
        return render_template("parametres.html", defauts=DEFAUTS, polices=POLICES)

    @app.get("/aide")
    def page_aide() -> str:
        return render_template(
            "aide.html", retour_tiktok=tiktok.RETOUR, modele_ollama=accroche.MODELE_DEFAUT
        )

    def _erreur_youtube(exc: Exception, code: int = 502):
        return jsonify({**connexion_youtube.etat(), "erreur": str(exc)}), code

    @app.get("/api/youtube")
    def api_youtube():
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/identifiants")
    def api_youtube_identifiants():
        if (request.content_length or 0) > youtube.TAILLE_IDENTIFIANTS_MAX:
            return _erreur_youtube(ValueError("Ce fichier est trop gros."), 413)
        try:
            connexion_youtube.enregistrer_identifiants(request.get_data())
        except ValueError as exc:
            return _erreur_youtube(exc, 400)
        except OSError:
            return _erreur_youtube(OSError("Enregistrement impossible."), 500)
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/connexion")
    def api_youtube_connexion():
        try:
            url = connexion_youtube.demarrer()
        except youtube.YouTubeErreur as exc:
            return _erreur_youtube(exc, 409)
        return jsonify({**connexion_youtube.etat(), "url": url})

    @app.post("/api/youtube/annuler")
    def api_youtube_annuler():
        connexion_youtube.annuler()
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/verifier")
    def api_youtube_verifier():
        try:
            connexion_youtube.verifier()
        except youtube.YouTubeErreur:
            pass  # L'erreur et l'état à jour sont dans la réponse.
        return jsonify(connexion_youtube.etat())

    @app.post("/api/youtube/deconnexion")
    def api_youtube_deconnexion():
        confirme = connexion_youtube.deconnecter()
        avertissement = None if confirme else (
            "Déconnecté ici, mais Google n'a pas confirmé. Tu peux aussi retirer "
            "l'accès dans les paramètres de ton compte Google."
        )
        return jsonify({**connexion_youtube.etat(), "avertissement": avertissement})

    @app.get("/api/tiktok")
    def api_tiktok():
        return jsonify(connexion_tiktok.etat())

    @app.post("/api/tiktok/<action>")
    def api_tiktok_action(action: str):
        avertissement = url = None
        try:
            if action == "identifiants":
                connexion_tiktok.enregistrer_identifiants(request.get_json(silent=True))
            elif action == "connexion":
                url = connexion_tiktok.demarrer()
            elif action == "annuler":
                connexion_tiktok.annuler()
            elif action == "verifier":
                connexion_tiktok.verifier()
            elif action == "deconnexion":
                if not connexion_tiktok.deconnecter():
                    avertissement = (
                        "Déconnecté ici, mais TikTok n'a pas confirmé. Tu peux aussi "
                        "retirer l'accès dans les réglages de ton compte TikTok."
                    )
            else:
                abort(404)
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except tiktok.TikTokErreur as exc:
            if action != "verifier":
                return jsonify({"erreur": str(exc)}), 409
            # L'erreur et l'état à jour sont dans la réponse.
        except OSError:
            return jsonify({"erreur": "Enregistrement impossible."}), 500
        return jsonify(
            {**connexion_tiktok.etat(), "url": url, "avertissement": avertissement}
        )

    def _reponse_parametres(reglages: dict[str, Any]):
        logo = None
        if parametres.logo.is_file():
            # La version change avec le fichier : l'apercu n'est jamais perime.
            version = parametres.logo.stat().st_mtime_ns
            logo = url_for("api_parametres_logo", v=version)
        return jsonify({**reglages, "logo": logo})

    @app.get("/api/parametres")
    def api_parametres():
        return _reponse_parametres(parametres.lire())

    @app.post("/api/parametres")
    def api_parametres_enregistrer():
        try:
            reglages = parametres.enregistrer(request.get_json(silent=True))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError as exc:
            return jsonify({"erreur": f"Enregistrement impossible : {exc}"}), 500
        return _reponse_parametres(reglages)

    @app.get("/api/parametres/logo")
    def api_parametres_logo():
        if not parametres.logo.is_file():
            abort(404)
        return send_file(parametres.logo.resolve(), mimetype="image/png")

    @app.post("/api/parametres/logo")
    def api_parametres_logo_enregistrer():
        if (request.content_length or 0) > TAILLE_LOGO_MAX:
            return jsonify({"erreur": "image trop lourde (10 Mo au plus)"}), 413
        try:
            parametres.enregistrer_logo(request.get_data())
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Logo non enregistré : {exc}"}), 500
        return _reponse_parametres(parametres.lire())

    @app.post("/api/parametres/logo/retirer")
    def api_parametres_logo_retirer():
        try:
            reglages = parametres.retirer_logo()
        except OSError as exc:
            return jsonify({"erreur": f"Logo non retiré : {exc}"}), 500
        return _reponse_parametres(reglages)

    @app.get("/api/musiques")
    def api_musiques():
        return jsonify({"musiques": parametres.liste_musiques()})

    @app.post("/api/musiques/<nom>")
    def api_musiques_ajouter(nom: str):
        if (request.content_length or 0) > TAILLE_MUSIQUE_MAX:
            return jsonify({"erreur": "musique trop lourde (50 Mo au plus)"}), 413
        try:
            ajoutee = parametres.ajouter_musique(nom, request.get_data())
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Musique non enregistrée : {exc}"}), 500
        return jsonify({"musiques": parametres.liste_musiques(), "ajoutee": ajoutee})

    def _libre(action: Callable[[], Any]):
        """Exécute une demande à Openverse et traduit ses erreurs."""
        try:
            return action()
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except musiques_libres.MusiqueErreur as exc:
            return jsonify({"erreur": str(exc)}), 502
        except OSError:
            return jsonify({"erreur": "enregistrement impossible sur ce PC"}), 500

    @app.get("/api/musiques-libres")
    def api_musiques_libres():
        page = request.args.get("page", 1, type=int)
        return _libre(lambda: jsonify(libres.chercher(request.args.get("q"), page)))

    @app.get("/api/musiques-libres/credits")
    def api_musiques_libres_credits():
        return jsonify({"credits": libres.credits()})

    @app.get("/api/musiques-libres/<ident>/ecoute")
    def api_musiques_libres_ecoute(ident: str):
        def envoyer():
            contenu = libres.ecouter(ident)[1]
            extension = musiques_libres._extension(contenu)
            reponse = send_file(
                io.BytesIO(contenu), download_name=f"ecoute{extension}", conditional=True
            )
            reponse.headers["X-Content-Type-Options"] = "nosniff"
            return reponse

        return _libre(envoyer)

    @app.post("/api/musiques-libres/<ident>")
    def api_musiques_libres_ajouter(ident: str):
        """Télécharge le morceau sur ce PC ; son adresse ne vient jamais de la page."""

        def ajouter():
            ajoutee = libres.ajouter(ident)
            return jsonify(
                {
                    "ajoutee": ajoutee,
                    "musiques": parametres.liste_musiques(),
                    "credits": libres.credits(),
                }
            )

        return _libre(ajouter)

    @app.get("/api/openverse")
    def api_openverse():
        return jsonify(libres.etat())

    @app.put("/api/openverse")
    def api_openverse_cle():
        def enregistrer():
            libres.enregistrer_cle(request.get_json(silent=True))
            return jsonify(libres.etat())

        return _libre(enregistrer)

    @app.delete("/api/openverse")
    def api_openverse_retirer():
        def retirer():
            libres.retirer_cle()
            return jsonify(libres.etat())

        return _libre(retirer)

    @app.get("/media-musique/<nom>")
    def media_musique(nom: str):
        if nom not in parametres.liste_musiques():
            abort(404)
        return send_file((parametres.musiques / nom).resolve(), conditional=True)

    installation_voix = voix_naturelles.Installation()

    @app.get("/api/voix")
    def api_voix():
        naturelles = installation_voix.etat()
        try:
            return jsonify({"voix": voix.lister(), "naturelles": naturelles})
        except voix.VoixErreur as exc:
            return jsonify({"voix": [], "erreur": str(exc), "naturelles": naturelles})

    @app.get("/api/voix/naturelles")
    def api_voix_naturelles():
        return jsonify(installation_voix.etat())

    @app.post("/api/voix/naturelles")
    def api_voix_naturelles_installer():
        """Télécharge les voix naturelles, après un clic seulement."""
        installation_voix.lancer()
        return jsonify(installation_voix.etat())

    @app.post("/api/voix/essai")
    def api_voix_essai():
        """Lecture d'un texte, pour l'écouter avant de créer la vidéo."""
        try:
            demandee = voix.depuis_dict(
                request.get_json(silent=True), montage_fichier.DUREE_INCONNUE
            )
            if not demandee.texte:
                raise ValueError("écris d'abord un texte")
            with tempfile.TemporaryDirectory(prefix="clips_essai_") as dossier:
                son = voix.dire(demandee, Path(dossier) / "essai.wav").read_bytes()
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (voix.VoixErreur, OSError) as exc:
            return jsonify({"erreur": str(exc)}), 503
        return send_file(io.BytesIO(son), mimetype="audio/wav")

    @app.post("/api/voix/intro")
    def api_voix_intro():
        """Lignes du texte d'une intro, pour la montrer sans créer la vidéo."""
        donnees = request.get_json(silent=True)
        texte = donnees.get("texte") if isinstance(donnees, dict) else None
        if not isinstance(texte, str) or len(texte) > voix.TEXTE_MAX:
            return jsonify({"erreur": "texte invalide"}), 400
        return jsonify(vertical.phrases_intro(texte))

    def _corps_json_stockage() -> dict[str, Any]:
        donnees = request.get_json(silent=True)
        if not isinstance(donnees, dict):
            raise StockageErreur("corps JSON attendu", 400)
        return donnees

    @app.get("/api/stockage")
    def api_stockage():
        try:
            inventaire = _inventaire_stockage(racine_clips, store)
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        inventaire["analyse_en_cours"] = manager.est_en_cours()
        return jsonify(inventaire)

    @app.post("/api/stockage/apercu")
    def api_stockage_apercu():
        try:
            donnees = _corps_json_stockage()
            action = donnees.get("action")
            jeton = donnees.get("jeton")
            if not isinstance(action, str) or not isinstance(jeton, str):
                raise StockageErreur("action et jeton requis", 400)
            plan = manager.executer_si_inactive(
                lambda: file_export.executer_si_inactive(
                    lambda: envois.executer_si_inactif(
                        lambda: _construire_plan_suppression(
                            action,
                            jeton,
                            racine_clips,
                            store,
                            file_youtube.cles_a_garder(),
                        )
                    )
                )
            )
        except (
            GenerationOccupee,
            export.ExportOccupe,
            envoi_youtube.EnvoiRefuse,
        ) as exc:
            return jsonify({"erreur": str(exc)}), 409
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        return jsonify(_apercu_public(plan))

    @app.post("/api/stockage/supprimer")
    def api_stockage_supprimer():
        try:
            donnees = _corps_json_stockage()
            action = donnees.get("action")
            jeton = donnees.get("jeton")
            jeton_apercu = donnees.get("jeton_apercu")
            if (
                not isinstance(action, str)
                or not isinstance(jeton, str)
                or not isinstance(jeton_apercu, str)
                or not jeton_apercu
            ):
                raise StockageErreur(
                    "action, jeton et jeton_apercu requis", 400
                )

            def executer() -> dict[str, Any]:
                plan = _construire_plan_suppression(
                    action, jeton, racine_clips, store, file_youtube.cles_a_garder()
                )
                if plan["jeton_apercu"] != jeton_apercu:
                    raise StockageErreur(
                        "Le contenu a change depuis la confirmation. "
                        "Relance la suppression.",
                        409,
                    )
                with analyses_musique.lecture:
                    return _executer_suppression(plan)

            resultat = manager.executer_si_inactive(
                lambda: file_export.executer_si_inactive(
                    lambda: envois.executer_si_inactif(
                        lambda: envois_tiktok.executer_si_inactif(executer)
                    )
                )
            )
        except (
            GenerationOccupee,
            export.ExportOccupe,
            envoi_youtube.EnvoiRefuse,
        ) as exc:
            return jsonify({"erreur": str(exc)}), 409
        except StockageErreur as exc:
            return jsonify({"erreur": str(exc)}), exc.status
        return jsonify(resultat)

    @app.post("/api/nouvelle-vod/parcourir")
    def api_nouvelle_vod_parcourir():
        try:
            chemin = ouvrir_dialogue_vod()
        except Exception as exc:
            return jsonify({"erreur": f"Dialogue indisponible : {exc}"}), 503
        return jsonify({"chemin": chemin})

    @app.post("/api/nouvelle-vod/generer")
    def api_nouvelle_vod_generer():
        donnees = request.get_json(silent=True)
        try:
            etat = manager.lancer(*_valider_generation(donnees))
        except GenerationOccupee as exc:
            return jsonify({"erreur": str(exc)}), 409
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        return jsonify(etat)

    @app.post("/api/nouvelle-vod/importer")
    def api_nouvelle_vod_importer():
        """Télécharge des clips Twitch déjà faits et les prépare."""
        try:
            etat = manager.importer(*valider_import(request.get_json(silent=True)))
        except GenerationOccupee as exc:
            return jsonify({"erreur": str(exc)}), 409
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError as exc:
            return jsonify({"erreur": f"Import impossible : {exc}"}), 500
        return jsonify(etat)

    @app.get("/api/nouvelle-vod/etat")
    def api_nouvelle_vod_etat():
        return jsonify(manager.etat())

    @app.get("/api/clips")
    def api_clips():
        clips = discover_clips(racine_clips)
        dates = dates_imports(clips)
        clips = ranger(clips, dates)
        noms = noms_series(racine_clips)
        elements: list[dict[str, Any]] = []
        tries = 0
        for clip in clips:
            choix = store.choix_pour(clip.vod, clip.debut, clip.fin)
            if choix is not None:
                tries += 1
            elements.append(
                {
                    "cle": clip.cle,
                    "vod": clip.vod,
                    "serie": clip.serie,
                    "clip": clip.clip,
                    **description_clip(clip, noms),
                    **groupe_clip(clip, noms, dates),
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

    @app.get("/api/musique")
    def api_musique():
        """Passages avec musique des clips à monétiser ; lance les écoutes manquantes."""
        defaut = parametres.lire()["decoupe"]["youtube"]
        voulues: dict[str, bool] = {}
        clips = []
        for clip in discover_clips(racine_clips):
            if clip.serie not in voulues:
                source = _lire_source_donnees(racine_clips / clip.serie) or {}
                # Les clips d'avant cette option suivent le réglage de Paramètres.
                voulues[clip.serie] = (
                    source.get(CLE_YOUTUBE, defaut) is True
                    or source.get(CLE_TIKTOK) is True
                )
            if voulues[clip.serie]:
                clips.append(clip)
        return jsonify(analyses_musique.etat(clips))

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
        return jsonify({"cues": lire_sous_titres(clip.srt)})

    def clip_demande(vod: str, debut: str, fin: str) -> ClipEntry:
        debut_val, fin_val = _parse_nombre(debut), _parse_nombre(fin)
        if debut_val is None or fin_val is None:
            abort(404)
        clip = trouver_clip(vod, debut_val, fin_val)
        if clip is None:
            abort(404)
        return clip

    def etat_export(
        clip: ClipEntry,
        noms: dict[str, str] | None = None,
        en_file: dict[str, dict[str, Any]] | None = None,
        dates: dict[str, int | None] | None = None,
    ) -> dict[str, Any]:
        en_file = file_youtube.par_clip() if en_file is None else en_file
        noms = noms_series(racine_clips) if noms is None else noms
        dates = dates_imports([clip]) if dates is None else dates

        def url(route: str, **valeurs: Any) -> str:
            return url_for(
                route,
                vod=clip.vod,
                debut=f"{clip.debut:.3f}",
                fin=f"{clip.fin:.3f}",
                **valeurs,
            )

        etat = file_export.etat(clip.cle, clip.video)
        version = etat.pop("version")
        return {
            "cle": clip.cle,
            "vod": clip.vod,
            "serie": clip.serie,
            "clip": clip.clip,
            **description_clip(clip, noms),
            **groupe_clip(clip, noms, dates),
            "debut": clip.debut,
            "fin": clip.fin,
            **etat,
            "source_url": url_video(clip),
            "montage_url": url("api_export_montage"),
            "creer_url": url("api_export_creer"),
            "intro_url": url("api_export_intro"),
            "youtube_url": url("api_export_youtube"),
            "youtube": envois.etat(clip.cle, clip.video, version),
            "tiktok_url": url("api_export_tiktok"),
            "tiktok": envois_tiktok.etat(clip.cle, clip.video, version),
            "file_url": url("api_export_file"),
            "file": en_file.get(clip.cle),
            "vertical_url": (
                url("media_vertical", v=version) if version is not None else None
            ),
        }

    @app.get("/api/export")
    def api_export():
        noms = noms_series(racine_clips)
        en_file = file_youtube.par_clip()
        clips = clips_gardes()
        dates = dates_imports(clips)
        return jsonify(
            {
                "clips": [
                    etat_export(clip, noms, en_file, dates)
                    for clip in ranger(clips, dates)
                ],
                "youtube_connecte": connexion_youtube.etat()["connecte"],
                "tiktok_connecte": connexion_tiktok.etat()["connecte"],
            }
        )

    @app.post("/api/export/manquantes")
    def api_export_manquantes():
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        toutes = request.args.get("toutes") == "1"
        nombre = 0
        for clip in clips_gardes():
            etat = file_export.etat(clip.cle, clip.video)["etat"]
            if etat in export.A_CREER or (toutes and etat == "prete"):
                nombre += file_export.ajouter(clip.cle, clip.video)
        return jsonify({"ajoutees": nombre})

    @app.get("/api/export/<vod>/<debut>/<fin>")
    def api_export_montage(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        try:
            donnees = export.montage_pour(
                clip.video, parametres, automatique=request.args.get("automatique") == "1"
            )
        except (MediaError, OSError, ValueError) as exc:
            return jsonify({"erreur": f"Montage impossible : {exc}"}), 500
        return reponse_montage(clip, donnees)

    def reponse_montage(clip: ClipEntry, donnees: dict[str, Any]):
        """Montage d'un clip, avec l'adresse de la vidéo que lit la page."""
        bande_lue = donnees.pop("bande")
        donnees["source_url"] = (
            url_for(
                "media_bande",
                vod=clip.vod,
                debut=f"{clip.debut:.3f}",
                fin=f"{clip.fin:.3f}",
                nom=bande_lue,
            )
            if bande_lue
            else url_video(clip)
        )
        return jsonify(donnees)

    def ajouter_au_montage(clip: ClipEntry, video: Path, nom: str, contenu: Any):
        try:
            montage = bande.ajouter(clip.video, parametres, video, nom, contenu)
            donnees = export.decrire(clip.video, parametres, montage)
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": str(exc)}), 500
        return reponse_montage(clip, donnees)

    @app.post("/api/export/<vod>/<debut>/<fin>/clips")
    def api_export_ajouter_clip(vod: str, debut: str, fin: str):
        """Ajoute au montage un autre clip gardé."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        cle = donnees.get("cle") if isinstance(donnees, dict) else None
        autre = next((c for c in clips_gardes() if c.cle == cle), None)
        if autre is None:
            return jsonify({"erreur": "ce clip n'est plus dans tes clips gardés"}), 400
        description = description_clip(autre, noms_series(racine_clips))
        nom = description["titre"] or description["phrase"]
        return ajouter_au_montage(
            clip,
            autre.video,
            nom or autre.clip.replace("clip_", "Clip "),
            bande.contenu_du_clip,
        )

    @app.post("/api/export/<vod>/<debut>/<fin>/fichiers/<nom>")
    def api_export_ajouter_fichier(vod: str, debut: str, fin: str, nom: str):
        """Ajoute au montage une vidéo du PC ; l'original n'est pas touché."""
        clip = clip_demande(vod, debut, fin)
        suffixe = Path(nom).suffix.lower()
        if suffixe not in bande.EXTENSIONS:
            return jsonify({"erreur": "choisis une vidéo (MP4, MOV, MKV, WebM ou AVI)"}), 400
        if not 0 < (request.content_length or 0) <= bande.TAILLE_MAX:
            return jsonify({"erreur": "vidéo trop lourde (500 Mo au plus)"}), 413
        with tempfile.TemporaryDirectory(prefix="clippah_ajout_") as dossier:
            recue = Path(dossier, f"video{suffixe}")
            with recue.open("wb") as sortie:
                shutil.copyfileobj(request.stream, sortie, 1024 * 1024)
            return ajouter_au_montage(
                clip, recue, Path(nom).stem[:100], bande.contenu_du_fichier
            )

    @app.get("/media-bande/<vod>/<debut>/<fin>/<nom>")
    def media_bande(vod: str, debut: str, fin: str, nom: str):
        clip = clip_demande(vod, debut, fin)
        montage = montage_fichier.lire(clip.video, parametres)
        if montage is None or montage.bande != nom:
            abort(404)
        video = montage_fichier.chemin_source(clip.video, montage)
        if not video.is_file():
            abort(404)
        return send_file(video.resolve(), mimetype="video/mp4", conditional=True)

    @app.get("/media-effet/<sorte>")
    def media_effet(sorte: str):
        if sorte not in effets.SONS:
            abort(404)
        return send_file(io.BytesIO(effets.son_wav(sorte)), mimetype="audio/wav")

    @app.put("/api/export/<vod>/<debut>/<fin>")
    def api_export_enregistrer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        try:
            export.enregistrer(clip.video, parametres, request.get_json(silent=True))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Enregistrement impossible : {exc}"}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/creer")
    def api_export_creer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        file_export.ajouter(clip.cle, clip.video)
        return jsonify(etat_export(clip))

    @app.get("/api/export/<vod>/<debut>/<fin>/intro")
    def api_export_intro(vod: str, debut: str, fin: str):
        image = vertical.chemin_image(clip_demande(vod, debut, fin).video)
        try:
            contenu = image.read_bytes()
        except OSError:
            abort(404)
        reponse = send_file(io.BytesIO(contenu), mimetype="image/png")
        reponse.headers["Cache-Control"] = "no-store"
        return reponse

    @app.post("/api/export/<vod>/<debut>/<fin>/intro")
    def api_export_intro_image(vod: str, debut: str, fin: str):
        """Copie une image à côté du clip, sous un nom fixe."""
        clip = clip_demande(vod, debut, fin)
        if (request.content_length or 0) > TAILLE_LOGO_MAX:
            return jsonify({"erreur": "image trop lourde (10 Mo au plus)"}), 413
        try:
            enregistrer_image(request.get_data(), vertical.chemin_image(clip.video))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError):
            return jsonify({"erreur": "Image non enregistrée."}), 500
        return jsonify({"image": True})

    @app.put("/api/export/<vod>/<debut>/<fin>/youtube")
    def api_export_youtube(vod: str, debut: str, fin: str):
        """Garde le titre et la description, sans rien envoyer."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            envois.enregistrer_textes(
                clip.video, donnees.get("titre"), donnees.get("description")
            )
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "Textes non enregistrés."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube")
    def api_export_youtube_envoyer(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        if file_export.etat(clip.cle, clip.video)["etat"] != "prete":
            return jsonify({"erreur": "Crée ou refais d'abord la vidéo."}), 409
        if file_youtube.retient(clip.cle):
            return jsonify({"erreur": "Retire d'abord ce clip de la file d'attente."}), 409
        try:
            envois.envoyer(
                clip.cle,
                clip.video,
                export.chemin_vertical(clip.video),
                donnees.get("titre"),
                donnees.get("description"),
                renvoyer=donnees.get("renvoyer") is True,
            )
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except envoi_youtube.EnvoiRefuse as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "La vidéo ne peut pas être lue."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube/proposer")
    def api_export_youtube_proposer(vod: str, debut: str, fin: str):
        """Titres et description écrits par l'IA locale ; rien n'est envoyé."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            jeu, contexte = titres_ia.verifier_indications(
                donnees.get("jeu"), donnees.get("contexte")
            )
            envois.enregistrer_indications(clip.video, jeu, contexte)
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "Indications non enregistrées."}), 500
        if manager.est_en_cours():
            return jsonify({"erreur": MESSAGE_ANALYSE_EN_COURS}), 409
        if not verrou_titres.acquire(blocking=False):
            return jsonify({"erreur": "L'IA écrit déjà pour un autre clip."}), 409
        try:
            montage = montage_fichier.lire(clip.video, parametres)
            texte = "" if montage is None else titres_ia.paroles(
                montage.captions, montage.montage.coupes
            )
            propositions = titres_ia.proposer(
                clip.video,
                clip.pic - clip.debut,
                clip.fin - clip.debut,
                texte,
                jeu,
                contexte,
                stats.consignes(),
            )
        except titres_ia.TitresErreur as exc:
            return jsonify({"erreur": str(exc)}), 502
        finally:
            verrou_titres.release()
        return jsonify({**propositions, "clip": etat_export(clip)})

    @app.post("/api/export/<vod>/<debut>/<fin>/file")
    def api_export_file(vod: str, debut: str, fin: str):
        """Garde les textes et ajoute le clip à la file ; rien n'est envoyé."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            envois.enregistrer_textes(
                clip.video, donnees.get("titre"), donnees.get("description")
            )
            file_youtube.ajouter(
                clip,
                renvoyer=donnees.get("renvoyer") is True,
                tiktok=donnees.get("tiktok") is True,
            )
        except file_attente.FileRefus as exc:
            return jsonify({"erreur": str(exc)}), 409
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "File d'attente non enregistrée."}), 500
        return jsonify(etat_export(clip))

    @app.put("/api/export/<vod>/<debut>/<fin>/tiktok")
    def api_export_tiktok(vod: str, debut: str, fin: str):
        """Garde la légende, sans rien envoyer."""
        return noter_tiktok(
            clip_demande(vod, debut, fin), "legende", envois_tiktok.enregistrer_legende
        )

    @app.post("/api/export/<vod>/<debut>/<fin>/tiktok/publiee")
    def api_export_tiktok_publiee(vod: str, debut: str, fin: str):
        return noter_tiktok(
            clip_demande(vod, debut, fin), "publiee", envois_tiktok.marquer_publiee
        )

    @app.post("/api/export/<vod>/<debut>/<fin>/tiktok")
    def api_export_tiktok_envoyer(vod: str, debut: str, fin: str):
        """Envoie la vidéo dans les brouillons TikTok ; rien n'est publié."""
        clip = clip_demande(vod, debut, fin)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        if file_export.etat(clip.cle, clip.video)["etat"] != "prete":
            return jsonify({"erreur": "Crée ou refais d'abord la vidéo."}), 409
        try:
            envois_tiktok.envoyer(
                clip.cle,
                clip.video,
                export.chemin_vertical(clip.video),
                renvoyer=donnees.get("renvoyer") is True,
            )
        except envoi_youtube.EnvoiRefuse as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "La vidéo ne peut pas être lue."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/tiktok/pc")
    def api_export_tiktok_pc(vod: str, debut: str, fin: str):
        """Prépare la publication à la main depuis le PC ; rien n'est envoyé."""
        clip = clip_demande(vod, debut, fin)
        etat = file_export.etat(clip.cle, clip.video)["etat"]
        deja = file_youtube.par_clip().get(clip.cle, {}).get("etat")
        # Une vidéo déjà sur YouTube peut partir telle quelle, même retouchée depuis.
        if etat != "prete" and not (
            etat == "a-refaire" and deja in (file_attente.PROGRAMME, file_attente.PUBLIE)
        ):
            return jsonify({"erreur": "Crée ou refais d'abord la vidéo."}), 409
        try:
            # Sinon, le brouillon automatique ferait un doublon.
            file_youtube.reprendre_a_la_main(clip.cle)
            envoi_tiktok.ouvrir_sur_pc(export.chemin_vertical(clip.video))
        except file_attente.FileRefus as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "Impossible d'ouvrir l'Explorateur."}), 500
        return jsonify(etat_export(clip))

    @app.post("/api/export/<vod>/<debut>/<fin>/tiktok/annuler")
    def api_export_tiktok_annuler(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        envois_tiktok.annuler(clip.cle)
        return jsonify(etat_export(clip))

    def noter_tiktok(clip: ClipEntry, champ: str, action: Callable[[Path, Any], None]):
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            action(clip.video, donnees.get(champ))
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except OSError:
            return jsonify({"erreur": "Enregistrement impossible."}), 500
        return jsonify(etat_export(clip))

    def etat_file() -> dict[str, Any]:
        noms = noms_series(racine_clips)

        def decrire(clip: ClipEntry) -> dict[str, Any]:
            position = {
                "vod": clip.vod, "debut": f"{clip.debut:.3f}", "fin": f"{clip.fin:.3f}"
            }
            version = file_export.etat(clip.cle, clip.video)["version"]
            return {
                "vod_nom": noms.get(clip.serie, clip.serie),
                "clip": clip.clip,
                "clip_titre": clip.titre,
                "progression": envois.etat(clip.cle, clip.video, version)["progression"],
                "apercu_url": None
                if version is None
                else url_for("media_vertical", **position, v=version),
                "export_url": url_for("page_export", _anchor=clip.cle),
                "tiktok_url": url_for("api_export_tiktok", **position),
                "tiktok_publiee": envoi_tiktok.lire(clip.video)["publiee"] is not None,
            }

        return file_youtube.etat(decrire)

    @app.get("/api/file")
    def api_file():
        return jsonify(etat_file())

    @app.post("/api/file/<action>")
    def api_file_action(action: str):
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        actions = {
            "placer": lambda: file_youtube.placer(
                donnees.get("id"), donnees.get("jour"), donnees.get("avant")
            ),
            "repartir": file_youtube.repartir,
            "rythme": lambda: file_youtube.regler(donnees),
            "retirer": lambda: file_youtube.retirer(donnees.get("id")),
            "programmer": lambda: file_youtube.programmer(donnees.get("jeton")),
            "tiktok": lambda: file_youtube.regler_tiktok(
                donnees.get("id"), donnees.get("voulu")
            ),
            "arreter": file_youtube.arreter,
            "reprendre": file_youtube.reprendre,
            "suivre": file_youtube.suivre,
            "relire": file_youtube.relire,
        }
        if action not in actions:
            abort(404)
        try:
            actions[action]()
        except file_attente.FileRefus as exc:
            return jsonify({"erreur": str(exc)}), 409
        except youtube.YouTubeErreur as exc:
            return jsonify({"erreur": str(exc)}), 502
        except OSError:
            return jsonify({"erreur": "File d'attente non enregistrée."}), 500
        return jsonify(etat_file())

    @app.get("/api/accueil")
    def api_accueil():
        """Ce qui attend une action, les prochaines sorties et la chaîne."""
        noms = noms_series(racine_clips)
        en_file = file_youtube.par_clip()
        a_faire = dict.fromkeys(("a_trier", "a_creer", "a_publier"), 0)
        lives: dict[str, dict[str, Any]] = {}
        series: dict[str, set[str]] = {}
        clips = discover_clips(racine_clips)
        dates = dates_imports(clips)
        for clip in clips:
            groupe = groupe_clip(clip, noms, dates)
            series.setdefault(groupe["groupe"], set()).add(clip.serie)
            live = lives.setdefault(
                groupe["groupe"],
                {
                    "nom": groupe["groupe_nom"],
                    "total": 0, "tries": 0, "gardes": 0, "publies": 0,
                },
            )  # fmt: skip
            live["total"] += 1
            choix = store.choix_pour(clip.vod, clip.debut, clip.fin)
            if choix is None:
                a_faire["a_trier"] += 1
                continue
            live["tries"] += 1
            if choix != "garder":
                continue
            live["gardes"] += 1
            envoye = (
                envoi_youtube.lire(clip.video)["video"] is not None
                or envoi_tiktok.lire(clip.video)["publiee"] is not None
            )
            live["publies"] += envoye
            etat = file_export.etat(clip.cle, clip.video)["etat"]
            if etat in export.A_CREER:
                a_faire["a_creer"] += not envoye
            elif etat == "prete" and not envoye and clip.cle not in en_file:
                a_faire["a_publier"] += 1

        def age_live(groupe: str) -> float:
            """Les lives découpés en dernier d'abord."""
            ages = [0.0]
            for serie in series[groupe]:
                with contextlib.suppress(OSError):
                    ages.append(-(racine_clips / serie / "clips.csv").stat().st_mtime)
            return min(ages)

        file = etat_file()
        analyse = manager.etat()
        return jsonify(
            {
                **a_faire,
                "a_programmer": len(file["attente"]),
                "alerte_file": file["avertissement"]
                or (file["pause"] or {}).get("message"),
                "prochaines": [
                    {nom: e.get(nom) for nom in ("titre", "date", "etat", "studio_url")}
                    for e in file["partis"]
                ][:4],
                "analyse": {
                    "en_cours": analyse["etat"] == "en_cours",
                    "erreur": analyse["etat"] == "erreur",
                },
                "connecte": connexion_youtube.etat()["connecte"],
                "lives": [lives[groupe] for groupe in sorted(lives, key=age_live)[:5]],
                "stats": stats.resume(),
            }
        )

    @app.get("/api/stats/detail")
    def api_stats_detail():
        """Rapports de YouTube Analytics, lus au moment où la page les demande."""
        try:
            return jsonify(
                stats.detail(request.args.get("periode", "28"), request.args.get("video"))
            )
        except statistiques.StatsRefus as exc:
            return jsonify({"erreur": str(exc)}), 409
        except youtube.YouTubeErreur as exc:
            return jsonify({"erreur": str(exc)}), 502

    @app.get("/api/stats")
    def api_stats():
        return jsonify(stats.etat())

    @app.post("/api/stats/<action>")
    def api_stats_action(action: str):
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        actions = {
            "actualiser": lambda: stats.actualiser(donnees.get("forcer") is True),
            "reaction": lambda: stats.choisir_reaction(
                donnees.get("id"), donnees.get("reaction")
            ),
        }
        if action not in actions:
            abort(404)
        try:
            actions[action]()
        except statistiques.StatsRefus as exc:
            return jsonify({"erreur": str(exc)}), 409
        except youtube.YouTubeErreur as exc:
            return jsonify({"erreur": str(exc)}), 502
        except OSError:
            return jsonify({"erreur": "Stats non enregistrées."}), 500
        return jsonify(stats.etat())

    def vods_best_of(clips: list[ClipEntry]) -> dict[str, dict[str, Any]]:
        """VOD découpées ou déjà préparées, avec leur dernier emplacement connu."""
        noms = noms_series(racine_clips)
        vods: dict[str, dict[str, Any]] = {}
        for clip in clips:
            source = _lire_source_donnees(racine_clips / clip.serie)
            if source and CLE_TWITCH in source:
                continue  # Des clips importés n'ont pas de VOD à remonter.
            vods.setdefault(
                best_of.identifiant(clip.vod),
                {
                    "vod": clip.vod,
                    # Sans source.json, la VOD est le premier dossier sous clips/.
                    "nom": noms.get(clip.serie, clip.serie) if source else clip.vod,
                    "chemin": source["chemin"] if source else None,
                    "taille": source["taille"] if source else None,
                },
            )
        for ident, fiche in best_ofs.tous().items():
            connue = vods.setdefault(
                ident, {"vod": fiche["vod"], "nom": fiche["nom"], "taille": None}
            )
            connue["chemin"] = fiche["chemin"]
        return vods

    def vod_best_of(ident: str) -> dict[str, Any]:
        connue = vods_best_of(discover_clips(racine_clips)).get(ident)
        if connue is None:
            abort(404)
        return connue

    def nom_fichier(fiche: dict[str, Any]) -> str:
        return re.sub(r"[^\w .-]", "_", fiche["nom"]).strip(" .")

    def reglages_best_of(fiche: dict[str, Any]) -> dict[str, Any]:
        return montage_best_of.lire_reglages(
            fiche, parametres.lire(), best_ofs.lire_modeles()
        )

    def video_best_of(fiche: dict[str, Any]) -> Path | None:
        video = fiche.get("video")
        if not isinstance(video, dict) or not isinstance(video.get("fichier"), str):
            return None
        fichier = creations.dossier / Path(video["fichier"]).name
        return fichier if fichier.is_file() else None

    def etat_montage(ident: str, fiche: dict[str, Any]) -> dict[str, Any]:
        """Réglages, vidéo créée et envoi YouTube d'un best of."""
        reglages = reglages_best_of(fiche)
        fichier = video_best_of(fiche)
        actuelle = fichier is not None and fiche["video"].get(
            "signature"
        ) == montage_best_of.signature(fiche, reglages, parametres.logo)
        version = fichier.stat().st_mtime_ns if fichier else None
        return {
            "montage": reglages,
            "signature_miniature": montage_best_of.signature_miniature(
                reglages, parametres.logo
            ),
            "duree_intro": montage_best_of.duree_ecran(reglages["intro"]),
            "duree_outro": montage_best_of.duree_ecran(reglages["outro"]),
            "chapitres": montage_best_of.chapitres(fiche["passages"], reglages),
            "chapitres_proposes": montage_best_of.proposer_chapitres(fiche["passages"]),
            "logo": parametres.logo.is_file(),
            "creation": creations.etat(ident),
            "video": None
            if fichier is None
            else {
                "url": url_for("media_best_of", ident=ident, v=version),
                "taille": fichier.stat().st_size,
                "actuelle": actuelle,
            },
            "youtube": envois.etat(
                f"best-of:{ident}", creations.fiche_youtube(ident), version
            ),
            "youtube_connecte": connexion_youtube.etat()["connecte"],
        }

    def fiche_best_of(ident: str) -> dict[str, Any]:
        fiche = best_ofs.lire(ident)
        if fiche is None:
            abort(404)
        return fiche

    def etat_best_of(ident: str) -> dict[str, Any]:
        clips = discover_clips(racine_clips)
        connue = vods_best_of(clips).get(ident)
        if connue is None:
            abort(404)
        fiche = best_ofs.lire(ident)
        reponse: dict[str, Any] = {
            "id": ident,
            "nom": connue["nom"],
            "gardes": len(store.bornes(connue["vod"], "garder")),
            "vod_presente": bool(connue["chemin"]) and Path(connue["chemin"]).is_file(),
            "preparation": best_ofs.preparation(ident),
            "passages": None,
        }
        if fiche is None:
            return reponse
        phrases = [
            (clip.debut, clip.fin, description_clip(clip, {})["phrase"])
            for clip in clips
            if clip.vod == connue["vod"]
        ]
        return {
            **reponse,
            **etat_montage(ident, fiche),
            "minutes": fiche["minutes"],
            "duree_vod": fiche["duree_vod"],
            "video_url": url_for("media_vod", ident=ident),
            "passages": [
                {
                    **passage,
                    "phrase": next(
                        (
                            phrase
                            for debut, fin, phrase in phrases
                            if phrase and debut < passage["fin"] and passage["debut"] < fin
                        ),
                        "",
                    ),
                }
                for passage in fiche["passages"]
            ],
        }

    @app.get("/api/best-of")
    def api_best_of():
        fiches = best_ofs.tous()
        return jsonify(
            {
                "vods": [
                    {
                        "id": ident,
                        "nom": vod["nom"],
                        "url": url_for("api_best_of_vod", ident=ident),
                        "duree": best_of.duree_totale(fiches[ident]["passages"])
                        if ident in fiches
                        else None,
                    }
                    for ident, vod in vods_best_of(discover_clips(racine_clips)).items()
                ]
            }
        )

    @app.get("/api/best-of/<ident>")
    def api_best_of_vod(ident: str):
        return jsonify(etat_best_of(ident))

    @app.put("/api/best-of/<ident>")
    def api_best_of_modifier(ident: str):
        vod_best_of(ident)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        try:
            best_ofs.modifier(ident, donnees.get("passages"))
        except best_of.BestOfErreur as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "Best of non enregistré."}), 500
        return jsonify(etat_best_of(ident))

    @app.post("/api/best-of/<ident>/ajouter")
    def api_best_of_ajouter(ident: str):
        vod_best_of(ident)
        try:
            ajoute = best_ofs.ajouter(ident)
        except best_of.BestOfErreur as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "Best of non enregistré."}), 500
        return jsonify({**etat_best_of(ident), "ajoute": ajoute})

    @app.post("/api/best-of/<ident>/preparer")
    def api_best_of_preparer(ident: str):
        """Choisit les passages ; ``chemin`` sert si la VOD a été déplacée."""
        connue = vod_best_of(ident)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        choisi = donnees.get("chemin")
        chemin = Path(choisi if isinstance(choisi, str) and choisi else connue["chemin"] or "")
        try:
            if not chemin.is_file():
                raise best_of.VodIntrouvable("Cette VOD n'est plus à sa place.")
            # Une VOD déplacée garde sa taille : une autre VOD serait mal découpée.
            if connue["taille"] is not None and chemin.stat().st_size != connue["taille"]:
                raise best_of.BestOfErreur(
                    "Ce fichier n'est pas la même VOD : sa taille est différente."
                )
            if manager.est_en_cours():
                raise best_of.BestOfOccupe(MESSAGE_ANALYSE_EN_COURS)
            if creations.est_en_cours():
                raise best_of.BestOfOccupe(
                    "La vidéo d'un best of est en création. Attends qu'elle soit finie."
                )
            best_ofs.preparer(
                connue["vod"],
                connue["nom"],
                chemin.resolve(),
                donnees.get("minutes"),
                store.bornes(connue["vod"], "garder"),
                store.bornes(connue["vod"], "jeter"),
                parametres.lire()["decoupe"],
            )
        except best_of.VodIntrouvable as exc:
            return jsonify({"erreur": str(exc), "vod_introuvable": True}), 409
        except best_of.BestOfErreur as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError as exc:
            return jsonify({"erreur": f"VOD illisible : {exc}"}), 500
        return jsonify(etat_best_of(ident))

    @app.put("/api/best-of/<ident>/montage")
    def api_best_of_montage(ident: str):
        """Garde l'intro, l'outro et les textes YouTube."""
        anciens = reglages_best_of(fiche_best_of(ident))
        try:
            best_ofs.noter(
                ident,
                "montage",
                montage_best_of.valider_reglages(request.get_json(silent=True), anciens),
            )
        except (best_of.BestOfErreur, montage_best_of.MontageErreur) as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Réglages non enregistrés : {exc}"}), 500
        return jsonify(etat_best_of(ident))

    @app.get("/api/best-of/<ident>/ecran/<nom>/<fond>")
    def api_best_of_ecran(ident: str, nom: str, fond: str):
        """Fond de l'intro ou de l'outro : image de la VOD ou vidéo choisie."""
        if nom not in ecran_best_of.NOMS or fond not in ("image", "video"):
            abort(404)
        fiche = fiche_best_of(ident)
        if fond == "video":
            chemin = Path(reglages_best_of(fiche)[nom]["fond"]["chemin"])
            if not chemin.is_file():
                abort(404)
            return send_file(chemin.resolve(), conditional=True)
        try:
            image = montage_best_of.image_fond(fiche, nom)
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Aperçu impossible : {exc}"}), 409
        return send_file(io.BytesIO(image), mimetype="image/jpeg", max_age=3600)

    @app.post("/api/best-of/<ident>/ecran/<nom>/modele")
    def api_best_of_modele(ident: str, nom: str):
        """Garde cet écran pour les prochains best of."""
        if nom not in (*ecran_best_of.NOMS, "miniature"):
            abort(404)
        ecran = reglages_best_of(fiche_best_of(ident))[nom]
        if nom == "miniature":
            # L'image choisie n'existe que dans cette VOD.
            ecran["fond"]["instant"] = None
        try:
            best_ofs.garder_modele(nom, ecran)
        except OSError:
            return jsonify({"erreur": "Modèle non enregistré."}), 500
        return jsonify({"ok": True})

    @app.get("/api/best-of/<ident>/image")
    def api_best_of_image(ident: str):
        """Image d'un passage, proposée pour la miniature."""
        fiche = fiche_best_of(ident)
        instant = _parse_nombre(request.args.get("instant"))
        if instant is None or not 0 <= instant <= fiche["duree_vod"]:
            abort(404)
        try:
            image = montage_best_of.image_passage(fiche, instant)
        except (MediaError, OSError):
            abort(404)
        return send_file(io.BytesIO(image), mimetype="image/jpeg", max_age=3600)

    def miniature_best_of(fiche: dict[str, Any]) -> envoi_youtube.Miniature | None:
        reglages = reglages_best_of(fiche)
        if not reglages["miniature"]["actif"]:
            return None
        return envoi_youtube.Miniature(
            montage_best_of.creer_miniature(
                fiche, reglages["miniature"], ressources_best_of
            ),
            montage_best_of.signature_miniature(reglages, parametres.logo),
        )

    @app.get("/api/best-of/<ident>/miniature")
    def api_best_of_miniature(ident: str):
        fiche = fiche_best_of(ident)
        try:
            miniature = miniature_best_of(fiche)
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Miniature impossible : {exc}"}), 409
        if miniature is None:
            abort(404)
        return send_file(
            io.BytesIO(miniature.contenu),
            mimetype="image/jpeg",
            max_age=0,
            as_attachment=request.args.get("telecharger") == "1",
            download_name=f"Miniature {nom_fichier(fiche)}.jpg",
        )

    @app.post("/api/best-of/<ident>/youtube/miniature")
    def api_best_of_youtube_miniature(ident: str):
        """Change la miniature de la vidéo déjà envoyée."""
        fiche = fiche_best_of(ident)
        try:
            miniature = miniature_best_of(fiche)
            if miniature is None:
                return jsonify({"erreur": "Crée d'abord une miniature."}), 409
            envois.envoyer_miniature(
                f"best-of:{ident}", creations.fiche_youtube(ident), miniature
            )
        except envoi_youtube.EnvoiRefuse as exc:
            return jsonify({"erreur": str(exc)}), 409
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Miniature impossible : {exc}"}), 409
        return jsonify(etat_best_of(ident))

    @app.post("/api/best-of-images")
    def api_best_of_images():
        if (request.content_length or 0) > TAILLE_LOGO_MAX:
            return jsonify({"erreur": "image trop lourde (10 Mo au plus)"}), 400
        try:
            nom = ecran_best_of.ajouter_image(request.get_data(), ressources_best_of.images)
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Image non enregistrée : {exc}"}), 500
        return jsonify({"image": nom})

    @app.get("/media-best-of-image/<nom>")
    def media_best_of_image(nom: str):
        return send_from_directory(ressources_best_of.images, nom, max_age=3600)

    @app.post("/api/best-of/<ident>/creer")
    def api_best_of_creer(ident: str):
        fiche = fiche_best_of(ident)
        reglages = reglages_best_of(fiche)
        signature = montage_best_of.signature(fiche, reglages, parametres.logo)
        try:
            if not Path(fiche["chemin"]).is_file():
                raise montage_best_of.MontageErreur("Cette VOD n'est plus à sa place.")
            if manager.est_en_cours() or best_ofs.est_en_cours():
                raise montage_best_of.MontageErreur(MESSAGE_ANALYSE_EN_COURS)
            creations.lancer(
                ident,
                Path(fiche["chemin"]),
                montage_best_of.morceaux(fiche, reglages, ressources_best_of),
                ressources_best_of,
                lambda fichier: best_ofs.noter(
                    ident, "video", {"fichier": fichier, "signature": signature}
                ),
            )
        except montage_best_of.MontageErreur as exc:
            return jsonify({"erreur": str(exc)}), 409
        return jsonify(etat_best_of(ident))

    @app.post("/api/best-of/<ident>/creer/annuler")
    def api_best_of_creer_annuler(ident: str):
        creations.annuler(ident)
        return jsonify(etat_best_of(ident))

    @app.get("/media-best-of/<ident>")
    def media_best_of(ident: str):
        fiche = fiche_best_of(ident)
        fichier = video_best_of(fiche)
        if fichier is None:
            abort(404)
        return send_file(
            fichier,
            mimetype="video/mp4",
            conditional=True,
            as_attachment=request.args.get("telecharger") == "1",
            download_name=f"Best of {nom_fichier(fiche)}.mp4",
        )

    @app.post("/api/best-of/<ident>/youtube")
    def api_best_of_youtube(ident: str):
        """Envoie la vidéo en privé, avec les textes enregistrés."""
        fiche = fiche_best_of(ident)
        etat = etat_montage(ident, fiche)
        donnees = request.get_json(silent=True)
        donnees = donnees if isinstance(donnees, dict) else {}
        fichier = video_best_of(fiche)
        if fichier is None or not etat["video"]["actuelle"] or etat["creation"]["en_cours"]:
            return jsonify({"erreur": "Crée ou refais d'abord la vidéo."}), 409
        try:
            miniature = miniature_best_of(fiche)
        except (MediaError, OSError) as exc:
            return jsonify({"erreur": f"Miniature impossible : {exc}"}), 409
        try:
            envois.envoyer(
                f"best-of:{ident}",
                creations.fiche_youtube(ident),
                fichier,
                etat["montage"]["youtube"]["titre"],
                montage_best_of.description_complete(fiche["passages"], etat["montage"]),
                renvoyer=donnees.get("renvoyer") is True,
                miniature=miniature,
            )
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        except envoi_youtube.EnvoiRefuse as exc:
            return jsonify({"erreur": str(exc)}), 409
        except OSError:
            return jsonify({"erreur": "La vidéo ne peut pas être lue."}), 500
        return jsonify(etat_best_of(ident))

    @app.post("/api/best-of/<ident>/youtube/annuler")
    def api_best_of_youtube_annuler(ident: str):
        envois.annuler(f"best-of:{ident}")
        return jsonify(etat_best_of(ident))

    @app.get("/media-vod/<ident>")
    def media_vod(ident: str):
        """La VOD d'un best of préparé, lue par morceaux pour l'aperçu."""
        fiche = best_ofs.lire(ident)
        if fiche is None or not Path(fiche["chemin"]).is_file():
            abort(404)
        return send_file(fiche["chemin"], conditional=True)

    @app.post("/api/export/<vod>/<debut>/<fin>/youtube/annuler")
    def api_export_youtube_annuler(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        envois.annuler(clip.cle)
        return jsonify(etat_export(clip))

    @app.get("/media-vertical/<vod>/<debut>/<fin>")
    def media_vertical(vod: str, debut: str, fin: str):
        clip = clip_demande(vod, debut, fin)
        video = export.chemin_vertical(clip.video)
        try:
            # Lue d'un coup : un fichier resté ouvert empêcherait Windows de le
            # remplacer quand la vidéo est refaite.
            contenu = video.read_bytes()
            date = video.stat().st_mtime
        except OSError:
            abort(404)
        return send_file(
            io.BytesIO(contenu),
            mimetype="video/mp4",
            conditional=True,
            last_modified=date,
            etag=hashlib.sha256(f"{date}-{len(contenu)}".encode()).hexdigest()[:16],
            as_attachment=request.args.get("telecharger") == "1",
            download_name=f"{clip.serie.replace('/', '_')}_{clip.clip}.mp4",
        )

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
        # null remet le clip à trier (bouton Annuler).
        if "choix" not in donnees or (
            choix is not None and choix not in CHOIX_AUTORISES
        ):
            return jsonify({"erreur": "choix invalide"}), 400
        if debut is None or fin is None or fin <= debut or debut < 0:
            return jsonify({"erreur": "bornes invalides"}), 400
        vod = vod.strip()
        clips = discover_clips(racine_clips)
        cle = clip_key(vod, debut, fin)
        if not any(clip.cle == cle for clip in clips):
            return jsonify({"erreur": "clip inconnu"}), 404
        try:
            if choix is None:
                store.retirer(vod, debut, fin)
                entree = {
                    "vod": vod,
                    "debut": round(debut, 3),
                    "fin": round(fin, 3),
                    "choix": None,
                    "horodatage": None,
                }
            else:
                entree = store.set(vod, debut, fin, choix)
        except OSError as exc:
            return jsonify({"erreur": f"Enregistrement impossible : {exc}"}), 500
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
