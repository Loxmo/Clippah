"""Clips ajoutés à un montage.

Chaque clip est converti une fois dans un même format, puis mis bout à bout avec les
autres, sans nouvel encodage, dans ``clip_XX.bandeN.mp4``. C'est cette bande que lit la
page Export et dont part la vidéo verticale. Les fichiers d'origine ne
sont jamais modifiés.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading

from media import (
    FFmpegTools,
    MediaError,
    encodeur_verifie,
    find_ffmpeg_tools,
    oublier_encodeur,
    probe_media,
)
import montage_fichier
from montage_fichier import Ajout, MontageClip
from ordre import passages_actuels
from parametres import Parametres
from sous_titres import Caption
from vertical import (
    CADRAGE_VERTICAL,
    CADRE_SOURCE,
    DUREE_MIN,
    Plan,
    infos_image,
)

DUREE_MAX = 180.0  # par clip ajouté : au-delà, ce n'est plus une vidéo courte
AJOUTS_MAX = 20
TAILLE_MAX = 500 * 1024 * 1024
EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")

# Un seul ajout à la fois : chacun part de la bande du précédent.
_verrou = threading.Lock()

Contenu = tuple[tuple[Plan, ...], tuple[Caption, ...]]


def _executer(commande: list[str], tools: FFmpegTools, cwd: str | None = None) -> None:
    try:
        resultat = subprocess.run(
            commande,
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise MediaError(f"Impossible de lancer FFmpeg : {exc}") from exc
    if resultat.returncode != 0:
        oublier_encodeur(tools)
        lignes = resultat.stderr.strip().splitlines() or ["erreur inconnue"]
        raise MediaError(f"Clip non ajouté : {lignes[-1]}")


def _convertir(source: Path, sortie: Path, cadence: float, tools: FFmpegTools) -> None:
    """Écrit ``source`` en 1920 x 1080, avec un son, à une cadence fixe."""
    media = probe_media(source, tools)
    images = max(1, round(media.duration * cadence))
    duree = images / cadence
    encodeur = encodeur_verifie(tools).name
    commande = [
        tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(source),
    ]  # fmt: skip
    if not media.audio_streams:
        commande += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    son = "0:a:0" if media.audio_streams else "1:a:0"
    filtre = (
        f"[0:v:0]{CADRE_SOURCE},fps={cadence:.6f},"
        f"tpad=stop_mode=clone:stop_duration=1,trim=end_frame={images},format=yuv420p[v];"
        f"[{son}]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"aresample=async=1:first_pts=0,apad,atrim=end={duree:.6f}[a]"
    )
    commande += ["-filter_complex", filtre, "-map", "[v]", "-map", "[a]"]
    commande += ["-c:v", encodeur]
    # Des images clés rapprochées : la page peut sauter vite d'un clip à l'autre.
    commande += ["-g", str(round(cadence / 2))]
    if encodeur == "h264_amf":
        commande += ["-b:v", "12M", "-maxrate", "18M", "-bufsize", "24M"]
        commande += ["-quality", "quality"]
    else:
        commande += ["-preset", "veryfast", "-crf", "17"]
    commande += ["-video_track_timescale", "90000"]
    commande += ["-c:a", "aac", "-b:a", "192k", str(sortie)]
    _executer(commande, tools)


def _assembler(morceaux: Sequence[Path], sortie: Path, tools: FFmpegTools) -> None:
    with tempfile.TemporaryDirectory(prefix="clips_bande_") as dossier:
        liste = Path(dossier, "liste.txt")
        liste.write_text(
            "".join(
                "file '" + morceau.as_posix().replace("'", "'\\''") + "'\n"
                for morceau in morceaux
            ),
            encoding="utf-8",
        )
        _executer(
            [
                tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-f", "concat", "-safe", "0", "-i", str(liste), "-c", "copy",
                "-movflags", "+faststart", str(sortie),
            ],
            tools,
        )  # fmt: skip


def contenu_du_clip(video: Path, parametres: Parametres) -> Contenu:
    """Cadrages et sous-titres d'un clip déjà dans Clippah."""
    import montage_auto

    enregistre = montage_fichier.lire(video, parametres)
    if enregistre is None:
        enregistre = montage_auto.proposer(video, parametres)
    captions = enregistre.captions if enregistre.afficher_sous_titres else ()
    return enregistre.montage.plans, captions


def contenu_du_fichier(video: Path, parametres: Parametres) -> Contenu:
    """Cadrages d'une vidéo venue du PC ; elle n'a pas de sous-titres."""
    import montage_auto

    tools = find_ffmpeg_tools()
    _, largeur, hauteur = infos_image(video, tools)
    if hauteur >= largeur:
        return (Plan(0.0, CADRAGE_VERTICAL),), ()
    montage = montage_auto.choisir_montage(
        video, reglages=parametres.reglages(), tools=tools
    )
    return montage.plans, ()


def ajouter(
    clip: Path,
    parametres: Parametres,
    source: Path,
    nom: str,
    contenu: Callable[[Path, Parametres], Contenu],
) -> MontageClip:
    """Met ``source`` à la fin de la bande de ``clip``, sans la placer dans la vidéo."""
    tools = find_ffmpeg_tools()
    duree = probe_media(source, tools).duration
    if duree > DUREE_MAX:
        raise ValueError("vidéo trop longue (3 minutes au plus)")
    if duree < 0.3:
        raise ValueError("vidéo trop courte")
    cadence, _, _ = infos_image(clip, tools)
    infos_image(source, tools)
    with _verrou:
        montage = montage_fichier.lire(clip, parametres)
        if montage is None:
            raise ValueError("ouvre d'abord ce clip dans Export")
        if len(montage.ajouts) >= AJOUTS_MAX:
            raise ValueError(f"{AJOUTS_MAX} clips ajoutés au plus")
        rang = len(montage.ajouts) + 1
        sortie = clip.with_name(f"{clip.stem}.bande{rang}.mp4")
        with tempfile.TemporaryDirectory(
            prefix=f"{clip.stem}.ajout-", dir=clip.parent, ignore_cleanup_errors=True
        ) as dossier:
            base = montage_fichier.chemin_source(clip, montage)
            morceau = Path(dossier, "suite.mp4")
            # En même temps : l'analyse prend surtout le processeur, la conversion la
            # carte graphique.
            with ThreadPoolExecutor(3) as taches:
                analyse = taches.submit(contenu, source, parametres)
                conversions = [
                    taches.submit(_convertir, source, morceau, cadence, tools)
                ]
                if base == clip:
                    base = Path(dossier, "debut.mp4")
                    conversions.append(
                        taches.submit(_convertir, clip, base, cadence, tools)
                    )
            for conversion in conversions:
                conversion.result()
            plans, captions = analyse.result()
            ancienne = probe_media(base, tools).duration
            provisoire = Path(dossier, "bande.mp4")
            _assembler((base, morceau), provisoire, tools)
            os.replace(provisoire, sortie)
        duree_bande = probe_media(sortie, tools).duration
        debut = round(ancienne, 3)
        fin = round(min(debut + duree, duree_bande - 0.001), 3)
        duree_clip = probe_media(clip, tools).duration
        with montage_fichier.verrou:
            # Relu : des corrections ont pu être enregistrées pendant la conversion.
            montage = montage_fichier.lire(clip, parametres) or montage
            nouveau = _completer(
                montage, Ajout(nom, debut, fin), plans, captions, sortie.name, duree_clip
            )
            montage_fichier.ecrire(clip, nouveau)
        _ranger(clip, sortie)
        return nouveau


def _completer(
    montage: MontageClip,
    ajout: Ajout,
    plans: Sequence[Plan],
    captions: Sequence[Caption],
    bande: str,
    duree_clip: float,
) -> MontageClip:
    actuel = montage.montage
    fin = ajout.debut if montage.ajouts else min(duree_clip, ajout.debut)
    passages = passages_actuels(actuel.passages, actuel.coupes, fin)
    longueur = ajout.fin - ajout.debut
    nouveaux = [
        replace(plan, debut=round(ajout.debut + plan.debut, 3))
        for plan in plans
        if plan.debut < longueur - 4 * DUREE_MIN
    ]
    textes = [
        Caption(
            round(ajout.debut + caption.start, 3),
            round(ajout.debut + min(caption.end, longueur), 3),
            caption.text,
        )
        for caption in captions
        if caption.start < longueur - DUREE_MIN
    ]
    return replace(
        montage,
        montage=replace(
            actuel,
            # Une retouche trop près de la fin du clip précédent gênerait le nouveau.
            plans=(
                actuel.plans[0],
                *(p for p in actuel.plans[1:] if p.debut < ajout.debut - 0.2),
                *nouveaux,
            ),
            coupes=(),
            passages=passages,
        ),
        captions=(*montage.captions, *textes),
        ajouts=(*montage.ajouts, ajout),
        bande=bande,
        corrige=True,
    )


def _ranger(clip: Path, actuelle: Path) -> None:
    """Supprime les anciennes bandes ; une bande encore lue partira la fois suivante."""
    modele = re.compile(re.escape(clip.stem) + r"\.bande\d+\.mp4")
    for fichier in clip.parent.iterdir():
        if modele.fullmatch(fichier.name) and fichier != actuelle:
            try:
                fichier.unlink()
            except OSError:
                pass
