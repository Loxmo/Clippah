"""Page Stockage : inventaire et suppression des clips, jamais des VOD."""

from __future__ import annotations

from collections.abc import Collection
import csv
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any

from bibliotheque import (
    ECHEC_FILENAME,
    SOURCE_FILENAME,
    _est_lien,
    _lire_source_json,
    _parse_nombre,
    ChoiceStore,
    clip_key,
    date_import,
    groupe_serie,
    noms_series,
    regrouper_imports,
)
from commun import lire_clips_csv


class StockageErreur(RuntimeError):
    """Erreur lisible de la page Stockage (statut HTTP inclus)."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _nom_et_identifiant_clip(nom_brut: str) -> tuple[str, str] | None:
    """Nom de fichier simple et identifiant de dossier de clip, sans chemin."""
    nom_brut = (nom_brut or "").strip()
    if not nom_brut or "\x00" in nom_brut:
        return None
    nom = Path(nom_brut.replace("\\", "/")).name
    if not nom or nom.startswith(".") or ":" in nom:
        return None
    if nom in (".", ".."):
        return None
    identifiant = Path(nom).stem
    if not identifiant or identifiant.startswith(".") or ":" in identifiant:
        return None
    if Path(identifiant).name != identifiant:
        return None
    return nom, identifiant


def _chemin_dans_racine(chemin: Path, racine: Path) -> Path | None:
    """Chemin absolu sous racine sans lien sur le trajet, ou None."""
    abs_racine = Path(os.path.abspath(racine))
    abs_chemin = Path(os.path.abspath(chemin))
    try:
        relatif = os.path.relpath(abs_chemin, abs_racine)
    except ValueError:
        return None
    if relatif == "." or relatif.startswith("..") or os.path.isabs(relatif):
        return None
    courant = abs_racine
    for partie in Path(relatif).parts:
        courant = courant / partie
        if _est_lien(courant):
            return None
    return abs_chemin


def _signature_arborescence(chemin: Path) -> tuple[int, int, list[list[Any]]]:
    """Nombre de fichiers, taille et signature sans suivre les liens."""
    fichiers = 0
    taille = 0
    signature: list[list[Any]] = []

    def visiter(courant: Path, relatif: str) -> None:
        nonlocal fichiers, taille
        try:
            st = os.lstat(courant)
        except OSError as exc:
            raise StockageErreur(
                f"Impossible de lire {courant} : {exc}", 500
            ) from exc
        if _est_lien(courant) or stat.S_ISLNK(st.st_mode):
            signature.append([relatif, "lien", st.st_size, st.st_mtime_ns])
            return
        if stat.S_ISDIR(st.st_mode):
            signature.append([relatif, "dossier", 0, st.st_mtime_ns])
            try:
                with os.scandir(courant) as entrees:
                    liste = sorted(entrees, key=lambda e: e.name)
            except OSError as exc:
                raise StockageErreur(
                    f"Impossible de lire {courant} : {exc}", 500
                ) from exc
            for entree in liste:
                chemin_enfant = Path(entree.path)
                nom_relatif = f"{relatif}/{entree.name}" if relatif else entree.name
                visiter(chemin_enfant, nom_relatif)
            return
        fichiers += 1
        taille += st.st_size
        signature.append([relatif, "fichier", st.st_size, st.st_mtime_ns])

    visiter(chemin, "")
    return fichiers, taille, signature


def _dossiers_series_stockage(racine: Path) -> list[Path]:
    """Dossiers de series sous clips/, sans suivre aucun lien."""
    if not racine.is_dir() or _est_lien(racine):
        return []
    trouves: list[Path] = []

    def parcourir(dossier: Path) -> None:
        try:
            with os.scandir(dossier) as entrees:
                liste = sorted(entrees, key=lambda e: e.name)
        except OSError:
            return
        for entree in liste:
            chemin = Path(entree.path)
            if _est_lien(chemin) or entree.is_symlink():
                continue
            if not entree.is_dir(follow_symlinks=False):
                continue
            marqueurs = (
                chemin / "clips.csv",
                chemin / ECHEC_FILENAME,
            )
            if any(m.is_file() and not _est_lien(m) for m in marqueurs):
                trouves.append(chemin)
                continue
            parcourir(chemin)

    parcourir(racine)
    return trouves


def _lire_lignes_clips(
    csv_path: Path,
) -> tuple[list[str], list[dict[str, str]]] | None:
    if not csv_path.is_file() or _est_lien(csv_path):
        return None
    try:
        fieldnames, lignes = lire_clips_csv(csv_path)
    except (OSError, csv.Error):
        return None
    if not fieldnames:
        return None
    return fieldnames, lignes


def _clips_d_une_serie(
    serie_dir: Path,
    racine: Path,
    vod: str | None,
    store: ChoiceStore,
) -> list[dict[str, Any]]:
    donnees = _lire_lignes_clips(serie_dir / "clips.csv")
    if donnees is None:
        return []
    _, lignes = donnees
    clips: list[dict[str, Any]] = []
    for ligne in lignes:
        if not ligne:
            continue
        resultat_nom = _nom_et_identifiant_clip(ligne.get("nom") or "")
        if resultat_nom is None:
            continue
        _, clip_id = resultat_nom
        debut = _parse_nombre(ligne.get("debut"))
        fin = _parse_nombre(ligne.get("fin"))
        if debut is None or fin is None or fin <= debut or debut < 0:
            continue
        dossier_clip = serie_dir / clip_id
        dossier_verifie = _chemin_dans_racine(dossier_clip, racine)
        if (
            dossier_verifie is None
            or _est_lien(dossier_verifie)
            or not dossier_verifie.is_dir()
        ):
            continue
        cle = clip_key(vod, debut, fin) if vod is not None else None
        choix = store.choix_pour(vod, debut, fin) if vod is not None else None
        clips.append(
            {
                "clip_id": clip_id,
                "dossier": dossier_verifie,
                "cle": cle,
                "choix": choix,
                "titre": (ligne.get("titre") or "").strip(),
            }
        )
    return clips


def _vod_d_une_serie(serie: str, serie_dir: Path) -> str | None:
    source_path = serie_dir / SOURCE_FILENAME
    if source_path.exists() or _est_lien(source_path):
        return _lire_source_json(serie_dir)
    return serie.split("/", 1)[0]


def _jeton_stockage(type_: str, cle: str) -> str:
    return hashlib.sha256(f"{type_}\0{cle}".encode("utf-8")).hexdigest()[:32]


def _details_series_stockage(
    racine: Path, store: ChoiceStore
) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for serie_dir in _dossiers_series_stockage(racine):
        serie = serie_dir.relative_to(racine).as_posix()
        vod = _vod_d_une_serie(serie, serie_dir)
        clips = _clips_d_une_serie(serie_dir, racine, vod, store)
        details.append(
            {
                "serie": serie,
                "chemin": serie_dir,
                "vod": vod,
                "clips": clips,
                "jeton": _jeton_stockage("dossier", serie),
            }
        )
    return details


def _inventaire_stockage(
    racine_clips: str | Path, store: ChoiceStore
) -> dict[str, Any]:
    racine = Path(racine_clips)
    dossiers: list[dict[str, Any]] = []
    dates: dict[str, int | None] = {}
    noms = noms_series(racine)
    for info in _details_series_stockage(racine, store):
        fichiers, taille, _ = _signature_arborescence(info["chemin"])
        par_dossier: dict[str, dict[str, Any]] = {}
        for clip in info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier.setdefault(
                cle_chemin,
                {
                    "choix": clip["choix"],
                    "clip_id": clip["clip_id"],
                    "titre": clip["titre"],
                },
            )
        choix = [valeur["choix"] for valeur in par_dossier.values()]
        nom = noms.get(info["serie"], info["serie"])
        dates[info["serie"]] = date = date_import(info["chemin"])
        dossiers.append(
            {
                "jeton": info["jeton"],
                "serie": info["serie"],
                "nom": nom,
                **groupe_serie(info["serie"], nom, date is not None),
                "titres": [v["titre"] for v in par_dossier.values() if v["titre"]],
                "chemin": str(info["chemin"]),
                "taille": taille,
                "fichiers": fichiers,
                "clips": len(par_dossier),
                "clips_jeter": sum(1 for c in choix if c == "jeter"),
                "clips_garder": sum(1 for c in choix if c == "garder"),
                "clips_non_tries": sum(1 for c in choix if c is None),
            }
        )
    dossiers.sort(key=lambda element: element["serie"])
    dossiers = regrouper_imports(dossiers, [dates[d["serie"]] for d in dossiers])
    return {
        "dossiers": dossiers,
        "total_taille": sum(d["taille"] for d in dossiers),
        "total_fichiers": sum(d["fichiers"] for d in dossiers),
    }


def _verifier_cible_suppression(chemin: Path, racine: Path) -> Path:
    cible = _chemin_dans_racine(chemin, racine)
    if cible is None:
        raise StockageErreur(
            "Suppression refusee : element hors du dossier clips ou lien detecte.",
            403,
        )
    if not cible.is_dir() or _est_lien(cible):
        raise StockageErreur(
            "Suppression refusee : dossier introuvable ou lien detecte.", 409
        )
    return cible


def _verifier_csv_lisibles(infos: list[dict[str, Any]]) -> None:
    for info in infos:
        csv_path = info["chemin"] / "clips.csv"
        if not csv_path.exists() and not _est_lien(csv_path):
            continue
        if _lire_lignes_clips(csv_path) is None:
            raise StockageErreur(
                f"Suppression refusee : clips.csv illisible dans {info['serie']}.",
                409,
            )


def _construire_plan_suppression(
    action: Any,
    jeton: Any,
    racine_clips: Path,
    store: ChoiceStore,
    en_file: Collection[str] = (),
) -> dict[str, Any]:
    """``en_file`` : clés des clips qui attendent leur envoi sur YouTube ou TikTok."""
    if action not in ("dossier", "clips_jetes"):
        raise StockageErreur("Action inconnue.", 400)
    if not isinstance(jeton, str) or not jeton.strip():
        raise StockageErreur("Jeton manquant.", 400)
    racine = Path(racine_clips)
    infos = _details_series_stockage(racine, store)
    source_info = next((i for i in infos if i["jeton"] == jeton), None)
    if source_info is None:
        raise StockageErreur("Element inconnu du serveur.", 404)

    cibles: list[Path] = []
    signatures: list[list[list[Any]]] = []
    noms: list[str] = []
    clips_garder: list[str] = []
    clips_garder_conserves: list[str] = []
    clips_non_tries = 0
    clips_non_tries_conserves = 0
    csv_modifs: list[dict[str, Any]] = []
    empreinte: dict[str, Any] = {
        "action": action,
        "jeton": jeton,
        "cibles": [],
        "csv": [],
        "noms": [],
        "clips_garder": [],
        "clips_garder_conserves": [],
        "clips_non_tries": 0,
        "clips_non_tries_conserves": 0,
    }

    if action == "dossier":
        cible = _verifier_cible_suppression(source_info["chemin"], racine)
        total_fichiers, total_taille, signature = _signature_arborescence(
            cible
        )
        if any(entree[1] == "lien" for entree in signature):
            raise StockageErreur(
                "Suppression refusee : un lien symbolique ou une jonction est present dans ce dossier.",
                409,
            )
        par_dossier: dict[str, dict[str, Any]] = {}
        for clip in source_info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier.setdefault(cle_chemin, clip)
        for clip in par_dossier.values():
            nom_clip = f"{source_info['serie']}/{clip['clip_id']}"
            if clip["choix"] == "garder":
                clips_garder.append(nom_clip)
            elif clip["choix"] is None:
                clips_non_tries += 1
        clips_garder = sorted(set(clips_garder))
        cibles = [cible]
        signatures = [signature]
        noms = [source_info["serie"]]
        empreinte["cibles"].append(
            [str(cible), signature, len(par_dossier)]
        )
        titre = "Supprimer ce dossier"
        nombre_clips = len(par_dossier)
    else:
        _verifier_csv_lisibles(infos)
        par_dossier_source: dict[str, dict[str, Any]] = {}
        for clip in source_info["clips"]:
            cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
            par_dossier_source.setdefault(cle_chemin, clip)
        for clip in par_dossier_source.values():
            nom_clip = f"{source_info['serie']}/{clip['clip_id']}"
            if clip["choix"] == "garder":
                clips_garder_conserves.append(nom_clip)
            elif clip["choix"] is None:
                clips_non_tries_conserves += 1
        clips_garder_conserves = sorted(set(clips_garder_conserves))

        cles_jeter = {
            clip["cle"]
            for clip in source_info["clips"]
            if clip["cle"] is not None and clip["choix"] == "jeter"
        }
        if not cles_jeter:
            raise StockageErreur(
                "Aucun clip jete dans ce dossier : rien a supprimer.", 409
            )
        cibles_uniques: dict[str, tuple[str, str, Path]] = {}
        for info in infos:
            for clip in info["clips"]:
                if clip["cle"] not in cles_jeter:
                    continue
                cle_chemin = os.path.normcase(os.path.abspath(clip["dossier"]))
                cibles_uniques.setdefault(
                    cle_chemin,
                    (info["serie"], clip["clip_id"], clip["dossier"]),
                )
        if not cibles_uniques:
            raise StockageErreur("Aucun clip jete a supprimer.", 409)
        cibles_ordonnees = sorted(
            cibles_uniques.values(), key=lambda element: (element[0], element[1])
        )
        total_fichiers = 0
        total_taille = 0
        for serie, clip_id, dossier_clip in cibles_ordonnees:
            cible = _verifier_cible_suppression(dossier_clip, racine)
            fichiers_cible, taille_cible, signature = _signature_arborescence(
                cible
            )
            if any(entree[1] == "lien" for entree in signature):
                raise StockageErreur(
                    "Suppression refusee : un lien symbolique ou une jonction est present dans un clip.",
                    409,
                )
            cibles.append(cible)
            signatures.append(signature)
            noms.append(f"{serie}/{clip_id}")
            total_fichiers += fichiers_cible
            total_taille += taille_cible
            empreinte["cibles"].append([str(cible), signature])

        cibles_abs = {
            os.path.normcase(os.path.abspath(cible)) for cible in cibles
        }
        retires_globaux: set[str] = set()
        for info in infos:
            csv_path = info["chemin"] / "clips.csv"
            donnees_csv = _lire_lignes_clips(csv_path)
            if donnees_csv is None:
                if csv_path.exists() or _est_lien(csv_path):
                    raise StockageErreur(
                        f"Suppression refusee : clips.csv illisible dans {info['serie']}.",
                        409,
                    )
                continue
            fieldnames, lignes = donnees_csv
            lignes_restantes: list[dict[str, str]] = []
            retires_series: set[str] = set()
            for ligne in lignes:
                resultat_nom = _nom_et_identifiant_clip(
                    ligne.get("nom") or ""
                )
                if resultat_nom is not None:
                    _, clip_id = resultat_nom
                    dossier_clip = info["chemin"] / clip_id
                    cle_chemin = os.path.normcase(
                        os.path.abspath(dossier_clip)
                    )
                    if cle_chemin in cibles_abs:
                        retires_series.add(cle_chemin)
                        retires_globaux.add(cle_chemin)
                        continue
                lignes_restantes.append(ligne)
            if retires_series:
                try:
                    octets_origine = csv_path.read_bytes()
                except OSError as exc:
                    raise StockageErreur(
                        f"Lecture de {csv_path} impossible : {exc}", 500
                    ) from exc
                empreinte_csv = hashlib.sha256(octets_origine).hexdigest()
                csv_modifs.append(
                    {
                        "chemin": csv_path,
                        "fieldnames": fieldnames,
                        "lignes": lignes_restantes,
                        "sha256_origine": empreinte_csv,
                    }
                )
                empreinte["csv"].append([str(csv_path), empreinte_csv])
        if retires_globaux != cibles_abs:
            raise StockageErreur(
                "Suppression refusee : clips.csv ne correspond plus aux clips cibles.",
                409,
            )
        titre = "Supprimer les clips jetés"
        nombre_clips = len(cibles)

    concernes = {os.path.normcase(os.path.abspath(cible)) for cible in cibles}
    clips_file = sorted(
        {
            f"{info['serie']}/{clip['clip_id']}"
            for info in infos
            for clip in info["clips"]
            if clip["cle"] in en_file
            and any(
                os.path.normcase(os.path.abspath(dossier)) in concernes
                for dossier in (clip["dossier"], info["chemin"])
            )
        }
    )
    empreinte["clips_file"] = clips_file
    empreinte["noms"] = noms
    empreinte["clips_garder"] = clips_garder
    empreinte["clips_garder_conserves"] = clips_garder_conserves
    empreinte["clips_non_tries"] = clips_non_tries
    empreinte["clips_non_tries_conserves"] = clips_non_tries_conserves
    jeton_apercu = hashlib.sha256(
        json.dumps(empreinte, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "action": action,
        "jeton": jeton,
        "titre": titre,
        "noms": noms,
        "clips": nombre_clips,
        "clips_garder": clips_garder,
        "clips_file": clips_file,
        "clips_garder_conserves": clips_garder_conserves,
        "clips_non_tries": clips_non_tries,
        "clips_non_tries_conserves": clips_non_tries_conserves,
        "fichiers": total_fichiers,
        "taille": total_taille,
        "irreversible": True,
        "jeton_apercu": jeton_apercu,
        "racine": racine,
        "cibles": cibles,
        "signatures": signatures,
        "csv_modifs": csv_modifs,
    }


def _apercu_public(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": plan["action"],
        "titre": plan["titre"],
        "noms": plan["noms"],
        "clips": plan["clips"],
        "clips_garder": plan["clips_garder"],
        "clips_file": plan["clips_file"],
        "clips_garder_conserves": plan["clips_garder_conserves"],
        "clips_non_tries": plan["clips_non_tries"],
        "clips_non_tries_conserves": plan["clips_non_tries_conserves"],
        "fichiers": plan["fichiers"],
        "taille": plan["taille"],
        "irreversible": plan["irreversible"],
        "jeton_apercu": plan["jeton_apercu"],
    }


def _supprimer_dossier_sans_suivre(chemin: Path) -> None:
    with os.scandir(chemin) as entrees:
        liste = list(entrees)
    for entree in liste:
        enfant = Path(entree.path)
        if _est_lien(enfant) or entree.is_symlink():
            raise StockageErreur(
                "Suppression interrompue : lien detecte.", 409
            )
        if entree.is_dir(follow_symlinks=False):
            _supprimer_dossier_sans_suivre(enfant)
        else:
            os.unlink(enfant)
    os.rmdir(chemin)


def _nettoyer_temporaires(temporaires: list[tuple[Path, Path]]) -> None:
    for temporaire, _ in temporaires:
        try:
            if temporaire.exists():
                os.unlink(temporaire)
        except OSError:
            pass


def _preparer_reecriture_csv(modif: dict[str, Any]) -> Path:
    chemin = modif["chemin"]
    try:
        octets = chemin.read_bytes()
    except OSError as exc:
        raise StockageErreur(
            f"Lecture de {chemin} impossible : {exc}", 500
        ) from exc
    if hashlib.sha256(octets).hexdigest() != modif["sha256_origine"]:
        raise StockageErreur(
            "clips.csv a change depuis la confirmation. Relance la suppression.",
            409,
        )
    try:
        descripteur, nom = tempfile.mkstemp(
            prefix=chemin.name + ".", suffix=".tmp", dir=str(chemin.parent)
        )
    except OSError as exc:
        raise StockageErreur(
            f"Preparation de la mise a jour de clips.csv impossible : {exc}",
            500,
        ) from exc
    temporaire = Path(nom)
    try:
        with os.fdopen(
            descripteur, "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=modif["fieldnames"],
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            for ligne in modif["lignes"]:
                writer.writerow(
                    {cle: ligne.get(cle, "") for cle in modif["fieldnames"]}
                )
    except Exception as exc:
        try:
            os.unlink(temporaire)
        except OSError:
            pass
        raise StockageErreur(
            f"Preparation de la mise a jour de clips.csv impossible : {exc}",
            500,
        ) from exc
    return temporaire


def _executer_suppression(plan: dict[str, Any]) -> dict[str, Any]:
    for cible, attendue in zip(plan["cibles"], plan["signatures"]):
        verifiee = _verifier_cible_suppression(cible, plan["racine"])
        _, _, signature = _signature_arborescence(verifiee)
        if signature != attendue:
            raise StockageErreur(
                "Le contenu a change depuis la confirmation. Relance la suppression.",
                409,
            )
    temporaires: list[tuple[Path, Path]] = []
    try:
        for modif in plan["csv_modifs"]:
            temporaire = _preparer_reecriture_csv(modif)
            temporaires.append((temporaire, modif["chemin"]))
    except Exception:
        _nettoyer_temporaires(temporaires)
        raise
    try:
        for cible in plan["cibles"]:
            verifiee = _verifier_cible_suppression(cible, plan["racine"])
            _supprimer_dossier_sans_suivre(verifiee)
    except StockageErreur:
        _nettoyer_temporaires(temporaires)
        raise
    except OSError as exc:
        _nettoyer_temporaires(temporaires)
        raise StockageErreur(f"Suppression impossible : {exc}", 500) from exc
    try:
        for temporaire, destination in temporaires:
            os.replace(temporaire, destination)
    except OSError as exc:
        _nettoyer_temporaires(temporaires)
        raise StockageErreur(
            f"Mise a jour de clips.csv impossible : {exc}", 500
        ) from exc
    return {
        "ok": True,
        "action": plan["action"],
        "titre": plan["titre"],
        "clips": plan["clips"],
        "fichiers": plan["fichiers"],
        "taille": plan["taille"],
        "message": (
            f"{plan['clips']} clip(s) supprimé(s) définitivement "
            f"({plan['fichiers']} fichier(s), {plan['taille']} octets)."
        ),
    }
