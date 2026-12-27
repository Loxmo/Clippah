# clips.py

## Option `--passe-haut`

Désactivée par défaut : sans `--passe-haut`, l'analyse du volume et les clips
utilisent le son sans filtre. L'option applique un filtre passe-haut (fréquence
en Hz) uniquement à l'analyse du volume ; le son des clips n'est pas filtré.

Sur `VODtest.mp4`, à 150 Hz, `--passe-haut` a perdu 2 bons clips sur 5 : les
anciens bons clips 1 et 9 ne sont plus recouverts (les bons clips 4, 8 et 10 le
restent).

## Limite connue de la détection

Dans un passage calme entouré de son normal, les fenêtres situées juste à la
frontière entre les deux ambiances produisent des faux pics : leur médiane
locale mélange les deux niveaux et devient artificiellement basse. Le test
`test_reaction_dans_un_passage_calme_detectee` est donc marqué `xfail` strict
(3 pics au lieu de 1). Le pic au meilleur score reste bien la réaction à 301 s,
ce que vérifie `test_meilleur_score_est_la_reaction_dans_le_passage_calme`.
