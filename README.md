# clips.py

## Option `--passe-haut`

Désactivée par défaut : sans `--passe-haut`, l'analyse du volume et les clips
utilisent le son sans filtre. L'option applique un filtre passe-haut (fréquence
en Hz) uniquement à l'analyse du volume ; le son des clips n'est pas filtré.

Sur `VODtest.mp4`, à 150 Hz, `--passe-haut` a perdu 2 bons clips sur 5 : les
anciens bons clips 1 et 9 ne sont plus recouverts (les bons clips 4, 8 et 10 le
restent).
