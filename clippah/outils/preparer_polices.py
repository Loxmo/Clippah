"""Prépare les polices des vidéos à partir de leurs fichiers d'origine.

    python clippah\\outils\\preparer_polices.py dossier_des_originaux

Chaque police reçoit la même hauteur de ligne qu'Inter et une largeur proche : le
reste du code peut changer de police sans changer de taille ni de position. Elle
reçoit aussi un nom à elle, pour ne pas être confondue avec une police installée
dans Windows. Demande ``fonttools``, inutile pour utiliser Clippah.
"""

from __future__ import annotations

from pathlib import Path
import sys

from fontTools.ttLib import TTFont

POLICES = Path(__file__).resolve().parent.parent / "static" / "polices"
HAUTEUR_LIGNE = 1.21  # celle d'Inter
# Fichier d'origine, fichier créé, nom, grossissement.
SOURCES = (
    ("Montserrat-Black.ttf", "Montserrat.ttf", "Clippah Montserrat", 0.93),
    ("Poppins-ExtraBold.ttf", "Poppins.ttf", "Clippah Poppins", 0.97),
    ("Anton-Regular.ttf", "Anton.ttf", "Clippah Anton", 1.0),
    ("Bangers-Regular.ttf", "Bangers.ttf", "Clippah Bangers", 1.06),
    ("LuckiestGuy-Regular.ttf", "LuckiestGuy.ttf", "Clippah Luckiest Guy", 0.97),
)


def preparer(source: Path, sortie: Path, nom: str, facteur: float) -> None:
    police = TTFont(source)
    # Un carré plus petit donne des lettres plus grandes à la même taille.
    carre = round(police["head"].unitsPerEm / facteur)
    police["head"].unitsPerEm = carre
    glyphe = police.getBestCmap()[ord("H")]
    capitale = police["glyf"][glyphe].yMax
    ligne = round(HAUTEUR_LIGNE * carre)
    # Les majuscules sont au milieu de la ligne, comme avec Inter.
    haut = round((ligne + capitale) / 2)
    bas = ligne - haut
    os2, hhea = police["OS/2"], police["hhea"]
    os2.usWinAscent, os2.usWinDescent = haut, bas
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = haut, -bas, 0
    hhea.ascent, hhea.descent, hhea.lineGap = haut, -bas, 0
    # Les réglages fins de l'écran dépendent de l'ancien carré.
    for table in ("fpgm", "prep", "cvt ", "hdmx", "LTSH", "VDMX", "gasp", "DSIG"):
        if table in police:
            del police[table]
    for glyphe in police["glyf"].keys():
        police["glyf"][glyphe].removeHinting()
    noms = police["name"]
    for numero in (16, 17, 21, 22, 25):
        noms.removeNames(nameID=numero)
    textes = {1: nom, 2: "Regular", 3: f"{nom} (version de Clippah)", 4: nom}
    textes[6] = nom.replace(" ", "")
    for numero, texte in textes.items():
        noms.removeNames(nameID=numero)
        noms.setName(texte, numero, 3, 1, 0x409)
        noms.setName(texte, numero, 1, 0, 0)
    police.save(sortie)


def main() -> int:
    originaux = Path(sys.argv[1])
    for source, sortie, nom, facteur in SOURCES:
        preparer(originaux / source, POLICES / sortie, nom, facteur)
        print(f"Prêt : {POLICES / sortie}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
