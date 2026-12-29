"""Compile un whisper-cli portable, à joindre au zip, dans ``build\\whisper``.

    .\\.venv\\Scripts\\python.exe clippah\\outils\\construire_whisper.py

Il part des sources de whisper.cpp déjà sur ce PC, sans les modifier. Il faut
CMake, Ninja et MSVC (Visual Studio Build Tools), et le Vulkan SDK.

- Une DLL de calcul par famille de processeurs x64 : la bonne est choisie au
  lancement, donc rien ne plante sur un processeur plus ancien.
- Vulkan est chargé à part : sans carte ni pilote, le processeur prend le relais.
- Les DLL de Visual C++ sont jointes : rien à installer sur l'autre PC.
- Un manifeste met le programme en UTF-8 : sans lui, il plante quand le chemin du
  modèle contient un accent, comme ``C:\\Users\\Rémi``.
- Les chemins de ce PC sont retirés des fichiers compilés.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

PROJET = Path(__file__).resolve().parent.parent.parent
SOURCES = Path.home() / "tools" / "whisper.cpp"
SDK = Path.home() / "tools" / "VulkanSDK"
SORTIE = PROJET / "build" / "whisper"
DLL_VC = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")

MANIFESTE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly manifestVersion="1.0" xmlns="urn:schemas-microsoft-com:asm.v1">
  <application>
    <windowsSettings>
      <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage>
    </windowsSettings>
  </application>
</assembly>
"""

OPTIONS = {
    "CMAKE_BUILD_TYPE": "Release",
    "BUILD_SHARED_LIBS": "ON",
    "GGML_NATIVE": "OFF",
    "GGML_BACKEND_DL": "ON",
    "GGML_CPU_ALL_VARIANTS": "ON",
    "GGML_VULKAN": "ON",
    # OpenMP demanderait une DLL de plus ; ggml a ses propres fils d'exécution.
    "GGML_OPENMP": "OFF",
    "WHISPER_BUILD_TESTS": "OFF",
    "WHISPER_BUILD_SERVER": "OFF",
}


def _visual_studio() -> Path:
    programmes = Path(os.environ["ProgramFiles(x86)"])
    vswhere = programmes / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        raise SystemExit("Visual Studio Build Tools introuvable")
    chemin = subprocess.run(
        [str(vswhere), "-latest", "-products", "*", "-property", "installationPath",
         "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if not chemin:
        raise SystemExit("Visual Studio Build Tools introuvable")
    return Path(chemin)


def _environnement(studio: Path) -> dict[str, str]:
    """Variables posées par ``vcvars64.bat``, plus CMake, Ninja et Vulkan."""
    vcvars = studio / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    lignes = subprocess.run(
        f'"{vcvars}" >nul && set', shell=True, capture_output=True, text=True,
        errors="replace", check=True,
    ).stdout.splitlines()
    env = dict(ligne.split("=", 1) for ligne in lignes if "=" in ligne[1:])
    cmake = studio / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake"
    chemin = next(cle for cle in env if cle.upper() == "PATH")
    env[chemin] = os.pathsep.join(
        [str(cmake / "CMake" / "bin"), str(cmake / "Ninja"), env[chemin]]
    )
    if not env.get("VULKAN_SDK"):
        versions = sorted(SDK.glob("*/Bin/glslc.exe"))
        if not versions:
            raise SystemExit("Vulkan SDK introuvable (ou variable VULKAN_SDK)")
        env["VULKAN_SDK"] = str(versions[-1].parent.parent)
    return env


def _refuser_chemins_locaux(dossier: Path) -> None:
    utilisateur = str(Path.home()).lower().encode()
    for fichier in dossier.iterdir():
        contenu = fichier.read_bytes().lower()
        if utilisateur in contenu or utilisateur.replace(b"\\", b"/") in contenu:
            raise SystemExit(f"chemin de ce PC trouvé dans {fichier.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile un whisper-cli portable.")
    parser.add_argument("--sources", type=Path, default=SOURCES)
    sources = parser.parse_args(argv).sources
    if not (sources / "CMakeLists.txt").is_file():
        raise SystemExit(f"sources de whisper.cpp introuvables : {sources}")
    studio = _visual_studio()
    env = _environnement(studio)
    chemin = next(valeur for cle, valeur in env.items() if cle.upper() == "PATH")
    cmake = shutil.which("cmake", path=chemin)
    if not cmake:
        raise SystemExit("CMake introuvable")
    travail = PROJET / "build" / "whisper-travail"
    # Toujours tout recompiler : Ninja ne voit pas un changement de cette variable.
    shutil.rmtree(travail, ignore_errors=True)
    # Barre finale doublée : seule, elle annulerait le guillemet.
    env["CL"] = f'/d1trimfile:"{sources.resolve()}\\\\"'
    options = [f"-D{cle}={valeur}" for cle, valeur in OPTIONS.items()]
    subprocess.run(
        [cmake, "-S", str(sources), "-B", str(travail), "-G", "Ninja", *options],
        env=env, check=True,
    )
    subprocess.run([cmake, "--build", str(travail)], env=env, check=True)

    if SORTIE.exists():
        shutil.rmtree(SORTIE)
    SORTIE.mkdir(parents=True)
    binaires = travail / "bin"
    for fichier in [binaires / "whisper-cli.exe", *sorted(binaires.glob("*.dll"))]:
        if fichier.name.startswith("parakeet"):
            continue
        shutil.copy2(fichier, SORTIE)
    manifeste = travail / "utf8.manifest"
    manifeste.write_text(MANIFESTE, encoding="utf-8")
    subprocess.run(
        [shutil.which("mt", path=chemin) or "mt", "-nologo", "-manifest", str(manifeste),
         f"-updateresource:{SORTIE / 'whisper-cli.exe'};#1"],
        env=env, check=True,
    )
    _refuser_chemins_locaux(SORTIE)
    crt = sorted((studio / "VC" / "Redist" / "MSVC").glob("*/x64/*.CRT"))
    if not crt:
        raise SystemExit("DLL de Visual C++ introuvables")
    for nom in DLL_VC:
        shutil.copy2(crt[-1] / nom, SORTIE)
    shutil.copy2(sources / "LICENSE", SORTIE / "LICENCE-whisper.cpp.txt")
    print(f"Prêt : {SORTIE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
