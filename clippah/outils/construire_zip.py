"""Crée le zip complet à donner : Clippah, whisper-cli et le script d'installation.

    .\\.venv\\Scripts\\python.exe clippah\\outils\\construire_whisper.py
    .\\.venv\\Scripts\\python.exe clippah\\outils\\construire_zip.py 3.1

Le zip va dans ``archives\\release-v3.1``, avec une copie d'``Installer.bat`` : publie les
deux dans la release, c'est à ça qu'un Installer.bat téléchargé seul reconnaît un zip
qu'il sait installer. ``Clippah.exe`` à la racine du projet n'est pas touché. FFmpeg et
les modèles de sous-titres ne sont pas dans le zip : Installer.bat les télécharge.
"""

from __future__ import annotations

import argparse
import hashlib
import marshal
from pathlib import Path
import re
import shutil
import sys
import zipfile

import construire_exe
from construire_exe import EXE, FICHIERS, NOM, PROJET
from construire_whisper import SORTIE as WHISPER
from construire_whisper import SOURCES as SOURCES_WHISPER

INSTALLATION = PROJET / "installation"
# Rien d'autre ne doit se trouver à la racine du dossier livré.
ATTENDUS = {
    EXE, FICHIERS, "Installer.bat", "LISEZMOI.txt", "version.txt",
    "installation", "models", "whisper",
}
INTERDITS = ("choix.csv", "jeton.json", "identifiants.json", "client_secret", "journal.txt")


def assembler(dossier: Path, version: str) -> None:
    """Remplit ``dossier`` avec tout ce que contient le zip."""
    if not (WHISPER / "whisper-cli.exe").is_file():
        raise SystemExit("lance d'abord construire_whisper.py")
    sortie = construire_exe.construire()
    if dossier.exists():
        shutil.rmtree(dossier)
    shutil.move(sortie, dossier)
    shutil.copytree(WHISPER, dossier / "whisper")
    (dossier / "models").mkdir()
    for nom in ("silero_vad.onnx", "LICENSE.silero-vad.txt"):
        shutil.copy2(PROJET / "models" / nom, dossier / "models")
    (dossier / "installation").mkdir()
    # Fins de ligne de Windows, quel que soit le réglage de Git.
    # Installer.bat reste sans marque d'encodage : cmd la prendrait pour une commande.
    for nom, encodage in (("Installer.bat", "utf-8"), ("LISEZMOI.txt", "utf-8-sig")):
        texte = (INSTALLATION / nom).read_text(encoding="utf-8-sig")
        (dossier / nom).write_text(texte, encoding=encodage, newline="\r\n")
    # Lu par Installer.bat pour savoir s'il existe une version plus récente.
    (dossier / "version.txt").write_text(f"{version}\n", encoding="ascii")
    # Discours de Kennedy, dans le domaine public, fourni avec whisper.cpp.
    shutil.copy2(SOURCES_WHISPER / "samples" / "jfk.wav", dossier / "installation" / "essai.wav")


def _contenus(fichier: Path):
    """Contenu d'un fichier, et ce qu'il cache de compressé."""
    yield fichier.name, fichier.read_bytes()
    if fichier.name == "base_library.zip":
        with zipfile.ZipFile(fichier) as archive:
            for nom in archive.namelist():
                yield f"{fichier.name}/{nom}", archive.read(nom)
    elif fichier.name == EXE:
        from PyInstaller.archive.readers import CArchiveReader

        archive = CArchiveReader(str(fichier))
        for nom, entree in archive.toc.items():
            if entree[-1] == "z":
                code = archive.open_embedded_archive(nom)
                for module in code.toc:
                    objet = code.extract(module)
                    if objet is not None:
                        yield f"{EXE}/{module}", marshal.dumps(objet)
            else:
                yield f"{EXE}/{nom}", archive.extract(nom)


def controler(dossier: Path) -> list[str]:
    """Données personnelles ou chemins de ce PC trouvés dans le dossier."""
    problemes = [
        f"inattendu : {element.name}"
        for element in dossier.iterdir()
        if element.name not in ATTENDUS
    ]
    # Le nom de la personne suffit, avec ou sans le chemin de son dossier. Un nom plus
    # long ne compte pas : « Sebastien » figure dans une licence de numpy.
    nom_utilisateur = Path.home().name.lower()
    trace = re.compile(
        rb"(?<![a-z])" + re.escape(nom_utilisateur.encode())
        + rb"|(?<![a-z]\0)" + re.escape(nom_utilisateur.encode("utf-16-le"))
    )
    for fichier in (f for f in dossier.rglob("*") if f.is_file()):
        nom = fichier.name.lower()
        if nom.startswith(("ggml-large", "ggml-small")) or any(i in nom for i in INTERDITS):
            problemes.append(f"interdit : {fichier.relative_to(dossier)}")
        for endroit, contenu in _contenus(fichier):
            if trace.search(contenu.lower()):
                problemes.append(f"trace de ce PC : {fichier.relative_to(dossier)} ({endroit})")
    return problemes


def compresser(dossier: Path, cible: Path) -> None:
    cible.parent.mkdir(parents=True, exist_ok=True)
    provisoire = cible.with_suffix(".partiel")
    with zipfile.ZipFile(provisoire, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for fichier in sorted(f for f in dossier.rglob("*") if f.is_file()):
            archive.write(fichier, Path(NOM) / fichier.relative_to(dossier))
    provisoire.replace(cible)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crée le zip complet de Clippah.")
    parser.add_argument("version", help="numéro de version, ex. 3.1")
    parser.add_argument(
        "--sortie", type=Path, help="autre dossier que archives\\release-v<version>"
    )
    options = parser.parse_args(argv)
    version = options.version
    if not re.fullmatch(r"\d+(\.\d+)?", version):
        parser.error("version attendue : 4 ou 3.1, par exemple")
    dossier = PROJET / "build" / "zip" / NOM
    assembler(dossier, version)
    problemes = controler(dossier)
    if problemes:
        print("Zip refusé :\n  " + "\n  ".join(problemes[:40]), file=sys.stderr)
        return 1
    sortie = options.sortie or PROJET / "archives" / f"release-v{version}"
    cible = sortie / f"{NOM}-v{version}-windows.zip"
    compresser(dossier, cible)
    shutil.copy2(dossier / "Installer.bat", sortie)
    empreinte = hashlib.sha256(cible.read_bytes()).hexdigest()
    print(f"Prêt : {cible}\n{cible.stat().st_size} octets\nSHA-256 {empreinte}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
