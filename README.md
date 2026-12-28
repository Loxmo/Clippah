# clips.py

Détecte les pics sonores d'une VOD et découpe des clips vidéo + son synchronisés
(30 s par défaut) avec un tableau `clips.csv`. La VOD d'origine n'est jamais
modifiée.

Objectif final : générer des clips à partir d'une VOD pour en faire des
**formats courts** (9:16, sous-titrés) à publier sur YouTube Shorts et TikTok.
Le pipeline avance par étapes : détection et découpe des clips, transcription,
sélection des meilleurs moments, format vertical et sous-titres, interface de
tri (regarder / garder / jeter), puis diffusion. Le montage pourra être
automatique : les sous-titres seront incrustés directement sur la vidéo, et il
faudra aussi pouvoir produire le format « caméra jeu ».

## Prérequis (Windows)

- Windows 10/11 x64.
- Python 3.14 (testé avec 3.14.0).
- FFmpeg et ffprobe dans le `PATH` (testé avec FFmpeg 9.1 full build de
  gyan.dev). Installation possible avec `winget install Gyan.FFmpeg`, ou en
  téléchargeant l'archive sur https://www.gyan.dev/ffmpeg/builds/ puis en
  ajoutant le dossier `bin` au `PATH`. Rouvrir le terminal ensuite.
- Pour l'encodage matériel `h264_amf` : un GPU AMD avec ses pilotes. Sinon
  `clips.py` se replie automatiquement sur `libx264` après un test réel des
  deux encodeurs. Aucune dépendance CUDA n'est utilisée.

Vérification rapide dans PowerShell :

```powershell
ffmpeg -version
ffprobe -version
```

## Installation

Depuis le dossier du projet, dans PowerShell :

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Si PowerShell refuse d'exécuter `Activate.ps1` :

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

ou utiliser directement `.\.venv\Scripts\python.exe` sans activer
l'environnement. Pour les tests, installer aussi `requirements-dev.txt` :

```powershell
python -m pip install -r requirements-dev.txt
```

## Utilisation

```powershell
.\.venv\Scripts\python.exe clips.py chemin\vers\vod.mp4 --sortie clips\vod1
.\.venv\Scripts\python.exe clips.py vod.mp4 --duree 30 --nombre 10 --sortie clips\vod1
```

Options :

| Option | Défaut | Effet |
|---|---|---|
| `--duree S` | `30` | Durée de chaque clip en secondes. |
| `--nombre N` | `10` | Nombre maximal de clips produits. |
| `--piste-audio N` | `0` | Numéro de la piste audio analysée et copiée. |
| `--sortie DOSSIER` | `clips` | Dossier des clips et de `clips.csv`. |
| `--filtrer-souffle` / `--no-filtrer-souffle` | actif | Écarte les pics dont la fenêtre de 0,5 s est un souffle micro (centroïde spectral < 80 Hz et énergie ≥ 250 Hz < 6 %). |
| `--repartir` | désactivé | Découpe la VOD en 5 tranches égales et retient au plus `nombre/5` pics par tranche, sans chevauchement. |
| `--passe-haut HZ` | désactivé | Applique un filtre passe-haut uniquement à l'analyse du volume, jamais au son des clips. |
| `--debut MM:SS` | `00:00` | Début de la partie de la VOD à analyser (format `mm:ss`). |
| `--fin MM:SS` | fin de la VOD | Fin de la partie de la VOD à analyser (format `mm:ss`). Les clips restent dans cette zone ; `clips.csv` garde les temps depuis le début de la VOD. |

Exemples :

```powershell
# Filtre souffle actif et sélection globale des 10 meilleurs pics
.\.venv\Scripts\python.exe clips.py VODtest2.mp4 --sortie clips\vod2\standard

# Répartition en 5 tranches, filtre souffle actif
.\.venv\Scripts\python.exe clips.py VODtest2.mp4 --repartir --sortie clips\vod2\reparti

# Sans filtre souffle
.\.venv\Scripts\python.exe clips.py VODtest2.mp4 --no-filtrer-souffle --sortie clips\vod2\sans_filtre

# N'analyser que le passage de 10:00 à 25:30
.\.venv\Scripts\python.exe clips.py VODtest2.mp4 --debut 10:00 --fin 25:30 --sortie clips\vod2\extrait
```

## Sorties

Dans le dossier de sortie :

- `clip_01.mp4`, `clip_02.mp4`, ... : clips H.264 + AAC 192 kbit/s, image et
  son réencodés ensemble pour des bornes précises et un démarrage commun.
- `clips.csv` : colonnes `nom,debut,fin,pic,score` (`debut`, `fin` et `pic`
  en secondes depuis le début de la VOD ; `pic` est l'instant réel du pic,
  y compris près du début ou de la fin de la VOD).

L'encodeur vidéo est choisi à chaque exécution par un test réel :
`h264_amf` (AMD, 6 Mbit/s) s'il fonctionne, sinon `libx264` (`-preset medium
-crf 18`).

## Organisation des clips

Les clips sont rangés dans `clips/`, un dossier par VOD et par mode, puis un
dossier par clip contenant la vidéo et ses transcriptions :

```
clips/
  vod1/                    (VODtest)
    clips.csv
    clip_01/
      clip_01.mp4  clip_01.srt  clip_01.txt  clip_01.json
    ...
  vod2/
    standard/              (VODtest2)
      clips.csv
      clip_01/ ...
    reparti/               (VODtest2 --repartir)
      clips.csv
      clip_01/ ...
  index.csv                (les 30 clips avec score et verdict)
  README.md
```

Chaque `clips.csv` donne `nom,debut,fin,pic,score` pour sa série. Les `.srt` sont
ajustés par `sous_titres.py` à partir de la sortie JSON complète de
whisper.cpp (`-ojf`), transcrite avec le modèle `large-v3-turbo` en Vulkan
(2 lignes de 42 caractères maximum, durée 0,8 à 6 s). Le dossier `clips/` est
ignoré par Git, comme les vidéos.

Attention : avec `clips.py`, passer `--sortie clips\vodX\<mode>` (par exemple
`--sortie clips\vod2\standard`) ; le dossier de sortie par défaut reste
`clips` si l'option n'est pas donnée.

## Interface web locale (tri des clips)

```powershell
.\.venv\Scripts\python.exe interface.py
```

Ouvre `http://127.0.0.1:5000` (écoute uniquement en local, pas d'option pour
exposer sur le réseau). Options : `--port` (5000 par défaut), `--clips`
(`clips` par défaut), `--choix` (`choix.csv` par défaut).

- Détecte automatiquement tout dossier sous `clips/` qui contient un
  `clips.csv` (y compris les futurs dossiers), regroupe les clips par VOD
  (premier dossier sous `clips/`) et n'affiche qu'une fois les extraits
  identiques (même VOD, même début, même fin) : 25 extraits uniques ici.
- Un écran : liste des clips, lecteur vidéo, sous-titres SRT synchronisés
  affichés sur la vidéo, boutons **Garder** (`G`) et **Jeter** (`J`).
- Vitesse de lecture réglable (1×, 1,5×, 2×), conservée d'un clip à l'autre.
- Option **Démarrer près du pic**, activée par défaut et mémorisée : la lecture
  commence 5 s avant l'instant réel du pic (`pic` de `clips.csv`), en tenant
  compte des bornes réelles du clip (y compris au début et à la fin de la VOD).
  Pour un ancien `clips.csv` sans colonne `pic`, l'interface retombe sur
  2/3 de la durée du clip.
- La touche `R` relit le clip depuis le début. Vitesse et option près du pic
  sont mémorisées dans le navigateur (`localStorage`) et ne modifient aucun
  fichier.
- Après un choix, passage et lecture automatiques au clip suivant non trié ;
  compteur `x/25`. Un clic dans la liste permet de revenir sur un clip pour
  changer son choix.
- Les choix sont enregistrés dans `choix.csv` à la racine du projet, avec une
  clé `(vod, debut, fin)` en secondes : régénérer les clips ne peut pas
  attribuer un ancien verdict à un autre moment. Le fichier est ignoré par Git.
- « Jeter » n'écrit que `choix.csv` : aucun fichier de clip n'est supprimé,
  déplacé ou modifié. Aucune analyse, aucun appel à Ollama, aucune ressource
  externe (pas de CDN) : tout est servi localement.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Résultat attendu : `113 passed, 2 xfailed`. Les deux `xfailed` sont des limites
connues documentées ci-dessous.

## Notes et limites

### Option `--passe-haut`

Désactivée par défaut : sans `--passe-haut`, l'analyse du volume et les clips
utilisent le son sans filtre. L'option applique un filtre passe-haut (fréquence
en Hz) uniquement à l'analyse du volume ; le son des clips n'est pas filtré.

Sur `VODtest.mp4`, à 150 Hz, `--passe-haut` a perdu 2 bons clips sur 5 : les
anciens bons clips 1 et 9 ne sont plus recouverts (les bons clips 4, 8 et 10 le
restent). L'option n'est pas retenue pour la détection.

### Limite connue de la détection

Dans un passage calme entouré de son normal, les fenêtres situées juste à la
frontière entre les deux ambiances produisent des faux pics : leur médiane
locale mélange les deux niveaux et devient artificiellement basse. Le test
`test_reaction_dans_un_passage_calme_detectee` est donc marqué `xfail` strict
(3 pics au lieu de 1). Le pic au meilleur score reste bien la réaction à 301 s,
ce que vérifie `test_meilleur_score_est_la_reaction_dans_le_passage_calme`.

### Filtre souffle

Le filtre `--filtrer-souffle` écarte le pic dont la fenêtre de 0,5 s qui suit
l'instant du pic a un centroïde spectral inférieur à 80 Hz et moins de 6 %
d'énergie au-dessus de 250 Hz (après retrait de la moyenne). Il est actif par
défaut ; `--no-filtrer-souffle` le désactive. Les seuils ont été validés sur
`VODtest` et `VODtest2`. Il ne modifie pas la règle de détection des pics : il
retire seulement des pics candidats avant la sélection des clips.

### Diagnostic Silero

`vad_diagnostic.py` et le modèle `models/silero_vad.onnx` restent disponibles
pour des mesures exploratoires, mais Silero VAD n'est pas utilisé pour choisir
les clips. Voir `models/README.md` pour l'origine et la licence du modèle.

## Dépannage

- `Outil(s) introuvable(s) dans le PATH : ffmpeg et ffprobe` : installer FFmpeg,
  puis rouvrir le terminal.
- `Aucun encodeur H.264 utilisable` : vérifier l'installation FFmpeg (build
  complet avec `libx264`) et les pilotes du GPU.
- `Piste audio N inexistante` : le message liste les pistes audio disponibles.
- Les dossiers de clips, `*.mp4` et `.venv` sont ignorés par Git : ne jamais
  ajouter de VOD au dépôt.
