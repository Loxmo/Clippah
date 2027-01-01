# Clippah : détails techniques

Pour utiliser Clippah, lis plutôt le [README](../README.md). Cette page garde les
options des scripts, le fonctionnement interne, les mesures et les limites connues.

## Rangement du projet

```
interface.py        lance Clippah
clippah/            tout le code
  application.py    point d'entrée de Clippah.exe
  fenetre.py        fenêtre de Clippah.exe (pywebview et WebView2)
  interface.py      pages et adresses de l'interface
  generation.py     analyse d'une nouvelle VOD
  bibliotheque.py   liste des clips et choix garder / jeter
  twitch.py         clips déjà faits sur Twitch : liens et téléchargement
  voix.py           voix de synthèse, effets et voix de Windows
  voix_naturelles.py voix naturelles téléchargées à la demande
  commun.py         petites fonctions partagées
  stockage.py       tailles et suppression des clips
  file_attente.py   file d'attente et dates de sortie des shorts
  file_tiktok.py    brouillons TikTok envoyés à l'heure des shorts
  statistiques.py   stats des vidéos, comparaisons et résumé de la semaine
  analytics.py      rapports détaillés de YouTube Analytics
  musiques_libres.py recherche et ajout de musiques libres (Openverse)
  musique.py        alertes « musique possible » à côté des clips
  polices.py        polices au choix pour les textes des vidéos
  best_of.py        passages du best of de chaque VOD
  modeles/          modèle YAMNet, livré avec Clippah
  ordre.py          ordre des morceaux d'un montage et passage du temps source au temps final
  bande.py          ajout de clips ou de vidéos du PC à un montage
  effets.py         zooms et petits sons, fabriqués par FFmpeg
  ecran_best_of.py  intro, outro et miniature du best of
  montage_best_of.py  vidéo 16:9 du best of : intro, passages, outro
  static/ templates/
  outils/           construire_exe.py, construire_whisper.py, construire_zip.py,
                    preparer_polices.py, diagnostic.py et notation.py
installation/       Installer.bat et le LISEZMOI du zip
tests/              tests automatiques
docs/               installation et détails techniques
models/             modèles Whisper et Silero
clips/ choix.csv parametres/   tes clips, tes choix et tes réglages (hors de Git)
archives/           anciens essais (hors de Git)
```

Les scripts cités plus bas par leur seul nom, comme `clips.py`, sont dans
`clippah/`. Lance-les depuis le dossier du projet.

## Lancer clips.py à la main

```powershell
.\.venv\Scripts\python.exe clippah\clips.py chemin\vers\vod.mp4 --sortie clips\vod1
.\.venv\Scripts\python.exe clippah\clips.py vod.mp4 --duree 30 --nombre 10 --sortie clips\vod1
```

Options :

| Option | Défaut | Effet |
|---|---|---|
| `--duree S` | `30` | Durée de chaque clip en secondes. |
| `--nombre N` | `10` | Nombre maximal de clips produits. |
| `--piste-audio N` | `0` | Numéro de la piste audio analysée et copiée. |
| `--sortie DOSSIER` | `clips` | Dossier des clips et de `clips.csv`. |
| `--filtrer-souffle` / `--no-filtrer-souffle` | actif | Écarte les pics dont la fenêtre de 0,5 s est un souffle micro (centroïde spectral < 80 Hz et énergie ≥ 250 Hz < 6 %). |
| `--repartir` | désactivé | Découpe la VOD en 5 tranches égales et retient au plus `nombre/5` pics par tranche, sans chevauchement. Avec moins de 5 clips : une tranche par clip. |
| `--accroche` / `--no-accroche` | désactivé | Choisit les clips parmi deux fois plus de candidats, selon leur volume et l'accroche de leur texte (voir « Choix selon le texte »). Ignoré avec `--repartir`. |
| `--passe-haut HZ` | désactivé | Applique un filtre passe-haut uniquement à l'analyse du volume, jamais au son des clips. |
| `--debut MM:SS` | `00:00` | Début de la partie de la VOD à analyser (format `mm:ss`). |
| `--fin MM:SS` | fin de la VOD | Fin de la partie de la VOD à analyser (format `mm:ss`). Les clips restent dans cette zone ; `clips.csv` garde les temps depuis le début de la VOD. |

Exemples :

```powershell
# Filtre souffle actif et sélection globale des 10 meilleurs pics
.\.venv\Scripts\python.exe clippah\clips.py VODtest2.mp4 --sortie clips\vod2\standard

# Répartition en 5 tranches, filtre souffle actif
.\.venv\Scripts\python.exe clippah\clips.py VODtest2.mp4 --repartir --sortie clips\vod2\reparti

# Sans filtre souffle
.\.venv\Scripts\python.exe clippah\clips.py VODtest2.mp4 --no-filtrer-souffle --sortie clips\vod2\sans_filtre

# N'analyser que le passage de 10:00 à 25:30
.\.venv\Scripts\python.exe clippah\clips.py VODtest2.mp4 --debut 10:00 --fin 25:30 --sortie clips\vod2\extrait
```

Attention : ces exemples peuvent **écraser des clips existants**. FFmpeg est
appelé avec `-y` et `clips.csv` est réécrit : relancer une commande dans un
dossier `--sortie` qui contient déjà des `clip_01.mp4`, `clip_02.mp4`, ...
remplace les fichiers de même nom. Utiliser un nouveau dossier de sortie ou
sauvegarder l'ancien avant de relancer.

Précisions sur `--debut` et `--fin` : le format est `mm:ss` (secondes
`00` à `59`). La zone analysée doit vérifier `fin > debut`, `debut` strictement
avant la fin de la VOD et `fin` au plus égale à la durée de la VOD ; sinon
`clips.py` s'arrête avec une erreur. Avec `--repartir`, les 5 tranches égales
sont calculées sur la zone analysée. Les clips produits restent dans cette zone
et `clips.csv` garde les temps absolus depuis le début de la VOD. `--debut` et
`--fin` ne modifient jamais la VOD source.

## Sorties

Dans le dossier de sortie :

- `clip_01.mp4`, `clip_02.mp4`, ... : clips H.264 + AAC 192 kbit/s, aux bornes
  précises, image et son commençant ensemble.
- `clips.csv` : colonnes `nom,debut,fin,pic,score` (`debut`, `fin` et `pic`
  en secondes depuis le début de la VOD ; `pic` est l'instant réel du pic,
  y compris près du début ou de la fin de la VOD).

L'image de la VOD est **copiée sans être réencodée** si elle est en H.264 `yuv420p`, à
10 Mbit/s au plus (cas des VOD Twitch). C'est environ dix fois plus rapide, et sans perte.
Le fichier part de l'image clé précédente et note où commencer : lecteurs et FFmpeg montrent
exactement les images de la VOD, avec parfois une à trois images de plus à la fin. Le
résultat est vérifié ; s'il n'est pas exact, ou pour une autre VOD, le clip est réencodé.

L'encodeur vidéo sert alors, et il est choisi par un test réel :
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
`clips` si l'option n'est pas donnée. L'interface ignore un `clips.csv` placé
directement à la racine de `clips/` : chaque série doit être dans un
sous-dossier.

## Parcours complet pour une nouvelle VOD

Voici le trajet réel depuis une nouvelle VOD jusqu'au tri. Pour une VOD lancée
depuis l'écran **Nouvelle VOD** de l'interface (voir plus bas), les étapes 1 à
3 (découpe, rangement, transcription et sous-titres SRT) sont automatiques.
Les étapes marquées « manuel » concernent les commandes lancées à la main.

1. **Découper les clips** avec `clips.py` dans un nouveau dossier de série,
   ou depuis l'écran **Nouvelle VOD**, qui crée le dossier, lance `clips.py` en
   arrière-plan, range les clips pour le tri et les transcrit :

   ```powershell
   .\.venv\Scripts\python.exe clippah\clips.py VODtest3.mp4 --sortie clips\vod3\standard
   ```

   Cela analyse le volume, applique le filtre souffle par défaut, sélectionne
   les pics et écrit `clip_01.mp4`, `clip_02.mp4`, ... ainsi que `clips.csv`
   (`nom,debut,fin,pic,score`) directement dans `clips\vod3\standard`
   (fichiers à plat, sans sous-dossier par clip). La VOD d'origine n'est jamais
   modifiée. Avec l'écran **Nouvelle VOD**, le dossier créé contient aussi un
   `source.json` et les clips sont rangés en `clip_XX\clip_XX.mp4`.

2. **Transcrire chaque clip** (automatique depuis l'écran **Nouvelle VOD** ;
   manuel, un clip à la fois, pour un découpage lancé à la main) : extraire
   l'audio en WAV mono 16 kHz avec FFmpeg, lancer `whisper-cli` en français
   avec le modèle `large-v3-turbo` et `-ojf` (JSON complet) et `-otxt`
   (texte), puis convertir le JSON en SRT ajusté avec `sous_titres.py`.
   Exemple pour `clip_01` :

   ```powershell
   ffmpeg -y -i clips\vod3\standard\clip_01.mp4 -vn -ac 1 -ar 16000 "$env:TEMP\clip_01.wav"
   & "$env:USERPROFILE\tools\whisper.cpp\build-vulkan\bin\whisper-cli.exe" `
     -m models\ggml-large-v3-turbo.bin -f "$env:TEMP\clip_01.wav" `
     -l fr -ojf -otxt -of clips\vod3\standard\clip_01
   .\.venv\Scripts\python.exe clippah\sous_titres.py `
     clips\vod3\standard\clip_01.json clips\vod3\standard\clip_01.srt
   ```

   Cela produit `clip_01.json`, `clip_01.txt` et `clip_01.srt` (2 lignes de
   42 caractères maximum, durée 0,8 à 6 s). L'écran **Nouvelle VOD** boucle
   sur tous les clips avec exactement ces réglages ; pour un lancement manuel
   de `clips.py`, il faut répéter l'opération pour chaque clip.

3. **Ranger chaque clip dans son dossier** (manuel uniquement pour un
   découpage fait avec `clips.py` à la main ; l'écran **Nouvelle VOD** le fait
   automatiquement) : l'interface attend
   `clips\vod3\standard\clip_01\clip_01.mp4` et
   `clips\vod3\standard\clip_01\clip_01.srt` (avec éventuellement `.txt` et
   `.json`), puis de même pour `clip_02`, etc. **Aucun script du dépôt ne
   range les clips produits à plat par `clips.py` lancé manuellement** ; sans
   ce dossier `clip_XX/`, l'interface ne voit pas le clip.

4. **Trier avec l'interface locale** : lancer `interface.py`, regarder chaque
   clip avec ses sous-titres et choisir **Garder** (`G`) ou **Jeter** (`J`).
   Les choix sont écrits dans `choix.csv` à la racine du projet et relus au
   redémarrage ; « Jeter » ne supprime ni ne déplace aucun fichier de clip.
   Un clic dans la liste permet de revenir sur un clip déjà trié.

Pour un `clips.py` lancé à la main, la transcription et le rangement restent
manuels. Depuis l'écran **Nouvelle VOD**, tout est fait automatiquement, jusqu'aux
vidéos verticales.

### Calage des sous-titres sur la voix

Whisper étire souvent un texte sur le silence qui le précède. Pour les VOD
lancées depuis **Nouvelle VOD**, `calage.py` replace chaque texte sur les zones
de parole trouvées par Silero VAD (`models/silero_vad.onnx`, sur processeur),
sans changer les mots. Si le calage échoue, le SRT précédent est conservé.

Pour recaler des clips déjà transcrits (le premier SRT est gardé dans
`clip_XX.origine.srt`, les vidéos ne sont pas modifiées) :

```powershell
.\.venv\Scripts\python.exe clippah\calage.py clips\vod1
```

### Vidéos verticales 9:16

Après la transcription, **Nouvelle VOD** crée pour chaque clip
`clip_XX_vertical.mp4` (1080 × 1920, sous-titres incrustés) à côté de
`clip_XX.mp4`, qui n'est pas modifié. `montage_auto.py` choisit le cadrage :

- **caméra seule**, en carré sur fond flou, quand la grande caméra est affichée ;
- **caméra plein écran**, dans le même style, quand la webcam remplit tout
  l'écran, sans cadre ni fond rouge ;
- **caméra + jeu** quand la petite caméra est à l'écran ;
- **jeu large** sur fond flou quand il n'y a pas de caméra ;
- **jeu large** aussi pour les jeux de foot (pelouse détectée).

Le cadrage est automatique et peut changer plusieurs fois dans le même clip.
Le programme regarde dix images par seconde et reconnaît chaque caméra à ses
bords nets et, pour la grande, au fond rouge. Un passage de moins d'une seconde
est ignoré, pour éviter les clignotements.

La caméra plein écran n'a ni bord ni couleur à elle : le programme compare les
contours de l'image entière à ceux de la webcam, vue en petit ou en grand dans le
clip et à 48 moments de la VOD (lue seulement). Il faut donc que la petite ou la
grande caméra apparaisse au moins quelques fois dans la VOD, et que la VOD soit
encore sur le disque si le clip ne montre que la caméra plein écran. Dans le
doute, le cadrage reste celui du jeu. Cette scène n'existait dans aucune VOD :
les essais sont simulés, en agrandissant la webcam de vraies VOD.

Les deux autres caméras sont cherchées à un emplacement fixe : il n'a pas bougé dans les
VOD contrôlées. Si tu les déplaces dans OBS, change leur emplacement dans
**Paramètres**, « Réglage avancé ». Celui du fond rouge est en haut de
`montage_auto.py`. Contrôle fait sur 20 extraits de 40 secondes : 797 secondes
justes sur 800. Limites : une à trois images de la transition d'OBS restent
visibles à un changement, et une webcam en panne dans la scène « grande caméra »
compte encore comme une caméra.

```powershell
# Tous les clips d'un dossier
.\.venv\Scripts\python.exe clippah\montage_auto.py clips\vod1

# Un seul clip, avec un cadrage choisi à la main
.\.venv\Scripts\python.exe clippah\vertical.py clips\vod1\clip_01\clip_01.mp4 --cadrage jeu-large
```

### Onglet Paramètres

- **Découpe des VOD** : durée des clips, place du moment fort dans le clip,
  sensibilité, nombre de clips proposé, répartition, choix selon le texte et
  filtre des souffles. Ces
  choix deviennent les options `--duree`, `--avant` et `--ecart-min` de
  `clips.py` quand une VOD est lancée depuis **Nouvelle VOD**.
- **Vidéos verticales** : taille, position et police des sous-titres, police
  des titres. Le choix de la
  caméra est automatique ; l'emplacement des caméras est un réglage avancé.
- **Écran de fin** : voir ci-dessous.

Les musiques ajoutées dans **Export** sont rangées dans `parametres/musiques/`.

### Musiques libres

`musiques_libres.py` cherche dans [Openverse](https://docs.openverse.org/api/), qui regroupe surtout
des morceaux de Jamendo. Une recherche part seulement sur Entrée ou un clic.

- Seules CC0, le domaine public et CC BY sont proposés : pas de NC (chaîne monétisée), de ND (un
  montage est une adaptation) ni de SA. La licence est vérifiée à nouveau avant l'ajout.
- Sans clé, Openverse accepte 10 recherches par jour (relevé le 01/01/2027). Une recherche déjà faite
  est gardée un jour en mémoire. La clé facultative est dans `%LOCALAPPDATA%\Clippah\openverse`.
- La page n'envoie que l'identifiant du morceau. L'adresse est relue chez Openverse, en HTTPS
  seulement, et les adresses locales ou privées sont refusées, même après une redirection.
- Un morceau fait 20 Mo et 15 minutes au plus. ffprobe vérifie que c'est bien du son.
- `<musique>.credit.json` garde le titre, l'artiste, la licence, le lien et la date. Pour CC BY, la
  ligne de crédit est ajoutée à la description YouTube et à la légende TikTok si elle n'est pas
  vide. Changer de musique la retire, sauf si elle a été modifiée.
- La licence n'empêche pas une réclamation automatique de YouTube. Une reprise ou un remix peut
  aussi avoir été mal étiqueté par la personne qui l'a publié.

### Voix de synthèse

L'onglet **Voix** d'Export règle le texte (300 caractères au plus), la voix, la vitesse, le
volume et le moment. Ces réglages sont dans `clip_XX.montage.json`, sous `voix`.

- `voix.py` utilise les voix installées dans Windows, par PowerShell et
  `Windows.Media.SpeechSynthesis`. Rien n'est envoyé sur Internet.
- Le texte passe par un fichier provisoire, jamais dans la commande.
- Le long silence que Windows laisse à la fin est coupé : il reste 0,15 s après le dernier mot.
- Pendant la lecture, le clip et sa musique descendent à 25 % de leur volume, puis
  remontent en 0,4 s. L'aperçu fait pareil.
- Le moment est celui du clip d'origine, comme pour les titres : il suit les coupes.
- `mode` vaut `dessus` (par défaut) ou `avant`. Avant le clip, la première image gardée reste
  figée pendant la voix, puis l'image, le son et les textes du clip démarrent ensemble. La
  vidéo dure plus longtemps d'autant, `debut` ne sert pas et seule la musique est baissée.
- Les emojis ne sont pas lus.
- `effet` change la hauteur et la rapidité avec FFmpeg : `energique`, `ecureuil` ou `grave`.

Avec `mode` à `intro`, une petite intro précède le clip. `duree_intro` est sa durée minimale
(2 à 8 s, 3 par défaut) : elle s'allonge si la voix a besoin de plus.

- Le fond est l'image floutée et un peu assombrie, avec un zoom lent ; la même image est nette au
  milieu. C'est la première image gardée, ou `clip_XX.intro.png` si `image` est vrai.
- Le texte est écrit par groupes de trois mots au plus. Le moment de chaque groupe est estimé
  d'après sa longueur : il peut être un peu décalé du mot entendu. L'image arrive 0,4 à 0,9 s avant
  la voix. Après elle, la phrase entière reste affichée si elle est lisible.
- `ambiance` vaut `drole` (l'image rebondit et tremble, avec un « boing » calculé par FFmpeg) ou
  `sobre`.
- L'aperçu dessine l'intro sans créer la vidéo, avec les mêmes calculs que `vertical.py`. Le
  texte est mis en lignes par `/api/voix/intro`. Sur la frise, l'intro est le premier bloc et
  son bord droit change `duree_intro`.

**Voix naturelles** : `voix_naturelles.py` télécharge Pocket TTS 4.0.1 et son modèle français dans
`models/voix/` (248 Mo, ignoré par Git), après un clic.

- Les versions et les empreintes SHA-256 sont fixes : un fichier différent est refusé.
- Le programme est lancé à chaque lecture, avec des fichiers locaux seulement. Aucun serveur n'est
  ouvert et le texte passe par l'entrée standard.
- Les nombres sont écrits en lettres avant la lecture, car le modèle lit mal les chiffres. Toutes les
  voix sont mises au même niveau. Marius est écarté : il déformait des mots aux essais.
- Les voix du catalogue sous licence non commerciale (Cosette, Jean) ne sont pas proposées, et rien
  ne permet de copier la voix de quelqu'un.

### Envoi sur YouTube

Dans **Export**, le panneau **YouTube** de chaque clip contient un titre, une
description et le bouton **Envoyer en privé**.

- La vidéo part toujours en privé. Avec **Envoyer en privé**, tu la relis et la publies
  toi-même dans YouTube Studio. Avec la file d'attente, YouTube la publie à sa date.
- Elle est classée dans « Jeux vidéo » et déclarée « non conçue pour les
  enfants », ce que tu peux changer dans YouTube Studio.
- Il faut une vidéo à jour : après une correction, refais-la d'abord.
- Un seul envoi à la fois. Après une coupure d'Internet, il reprend là où il en
  était, pendant environ 5 minutes.
- Un clip déjà envoyé demande une confirmation avant d'être renvoyé. Si la fin
  d'un envoi est incertaine, la page demande de regarder dans YouTube Studio.

**Proposer titres et description** demande des idées à `qwen3.5:4b`, avec Ollama,
sur ce PC : rien ne sort de l'ordinateur et rien n'est payant. Le modèle regarde
8 images du clip, puis écrit 5 titres et une description. Tu choisis, tu corriges,
et rien n'est envoyé sans ton clic.

- Les titres disent simplement ce qui arrive. Le modèle résume d'abord la scène,
  avec les images et les sous-titres, puis écrit les titres sans voir les paroles.
  Le code écarte ensuite ceux qui reprennent une phrase du clip, les mots
  vulgaires et les mots trop forts (sang, cauchemar, etc.).
- **Ce qui se passe** est facultatif, mais c'est ce qui aide le plus : une phrase
  suffit, et elle remplace le résumé. Un mot fort que tu y écris reste permis.
- **Jeu** est facultatif et repris pour les autres clips de la même VOD. Le modèle
  reconnaît mal les jeux : leur nom vient seulement de ce champ.
- Les hashtags sont choisis par le code (jeu, genre vu à l'image, `#gaming`,
  `#twitchfr`).
- L'IA se trompe parfois : relis toujours. Son effet sur les vues n'a pas été
  mesuré. Le code est dans `titres_ia.py`.

Le titre, la description et le numéro de la vidéo sont gardés dans
`clip_XX.youtube.json`, à côté du clip. Le code est dans `envoi_youtube.py`.

### File d'attente

`file_attente.py` garde la file dans `parametres/file_attente.json` et envoie les clips
confirmés un par un, avec `privacyStatus: private` et `publishAt`. YouTube fait la
publication : le PC peut être éteint.

- **Jour** : choisi sur le calendrier et gardé dans `jour`. Un clip sans jour ne part pas.
  **Placer tout seul** (`repartir`) donne un jour coché et libre à chaque clip prêt.
- **Heure** : `heures_du_jour` prend l'heure préférée, puis l'heure la plus éloignée des
  autres vidéos du jour, de 30 en 30 minutes entre 12:00 et 21:00 (la plage s'élargit si
  l'heure préférée est en dehors). Il y a toujours au moins 30 minutes entre deux vidéos.
  L'heure est celle du PC, avec le bon décalage d'été ou d'hiver pour chaque date.
- **Vidéos d'ailleurs** : avec l'option cochée (au départ), les heures de toutes les
  vidéos de la chaîne sont évitées, pas seulement celles des Shorts. Toute la chaîne est
  relue à l'ouverture de la page, au clic sur **Tout programmer** et avant l'envoi si la
  lecture a plus d'une minute, pour environ 2 unités de quota par 50 vidéos. Sans lecture
  réussie, rien n'est confirmé ni envoyé. Un clip confirmé à moins de 30 minutes d'une
  autre vidéo attend un nouveau clic.
- **Heure trop proche** : YouTube publie tout de suite si la date est passée. À moins de
  30 minutes, le clip passe plus tard le même jour, sinon au prochain jour coché libre.
  Les autres clips gardent leur jour.
- **Confirmation** : elle vaut pour le titre, la description, la vidéo et la chaîne
  affichés. Si l'un d'eux change avant l'envoi, le clip attend un nouveau clic.
- **Envoi coupé à la toute fin** : Clippah cherche la vidéo parmi les 50 dernières de la
  chaîne. Il ne la renvoie qu'après deux recherches vides, à 10 minutes d'écart, et
  jamais si la chaîne ne peut pas être lue.
- **Pauses** : coupure d'Internet (10 minutes), limite du jour (jusqu'au lendemain,
  8 h 10 UTC), autorisation expirée (jusqu'à la reconnexion). Une erreur propre à un
  clip ne bloque pas les autres.
- **Suivi** : à l'ouverture de la page, puis toutes les 5 minutes, Clippah relit les
  vidéos programmées (publiée, date changée, sortie annulée, supprimée). Il ne modifie
  jamais une vidéo déjà en ligne.
- **Fichier abîmé** : il est copié en `file_attente.json.abime-…`, et rien ne repart sans
  une nouvelle confirmation.
- N'ouvre pas deux fois Clippah sur les mêmes données : chacun enverrait la file.

### Best of

`best_of.py` garde un best of par VOD dans `parametres/best_of/`, et
`montage_best_of.py` en fait une vidéo dans `best_of/`.

- **Choix** : clips gardés de `choix.csv` d'abord, puis moments forts du plus fort au
  moins fort, jusqu'à la durée voulue (3 à 14 minutes). La détection est celle de
  `clips.py`, avec les réglages de **Découpe des VOD**. Un moment qui touche un clip jeté
  est écarté.
- **Passages voisins** : à moins de 5 secondes d'écart, ils n'en font qu'un.
- **Corrections** : un passage dure au moins 3 secondes, et deux passages ne montrent
  jamais le même moment. Un moment retiré n'est pas reproposé par **Ajouter un moment**.
- **VOD** : elle est seulement lue. Si elle a été déplacée, la page demande où elle est
  et refuse un fichier d'une autre taille.
- **Vidéo** : 1920 x 1080, à la cadence de la VOD, 13 Mbit/s avec `h264_amf`. Chaque
  passage est encodé à part avec un son brut de la même durée exacte, puis tout est
  assemblé sans réencoder l'image. L'image et le son ne se décalent donc pas.
- **Intro et outro** : `ecran_best_of.py` pose des textes, le logo et des images (12 au
  plus) sur l'image voisine de la VOD, une couleur, une image ou une vidéo de 60 secondes
  au plus. `best_of_ecrans.js` dessine le même écran dans la page : les deux fichiers
  doivent changer ensemble. L'outro reprend au départ l'écran de fin des clips, sauf si un
  modèle est gardé dans `parametres/best_of_modeles.json`. Les images ajoutées sont dans
  `parametres/best_of/images/`.
- **Chapitres** : désactivés au départ. `proposer_chapitres` coupe aux plus grands sauts
  dans la VOD (5 minutes au moins), en 5 chapitres au plus d'au moins 90 secondes. Il
  regarde seulement l'heure des passages, pas leur contenu.
- **Miniature** : même éditeur, sur une image nette de la VOD. C'est un JPEG de
  1920 x 1080 et 2 Mo au plus, envoyé juste après la vidéo (`thumbnails.set`, déjà permis
  par l'autorisation d'envoi). S'il est refusé, la vidéo reste notée comme envoyée et la
  miniature peut repartir seule. YouTube demande une chaîne validée par téléphone.
- **Nom du fichier** : chaque création a un nouveau nom, puis l'ancienne vidéo est
  effacée. Windows refuse de remplacer un fichier en cours de lecture ou d'envoi.
- **Chapitres** : seulement si au moins 3 passages nommés font 10 secondes ou plus,
  comme YouTube le demande. Le premier commence toujours à 0:00.
- **Envoi** : toujours en privé, avec le même code que les shorts. Au-delà de 200 Mo, la
  vidéo est lue au fur et à mesure au lieu d'être chargée en mémoire.

### Écran de fin (logo et texte)

L'onglet **Paramètres** permet d'ajouter un écran de fin aux vidéos verticales :
un logo (PNG, JPG ou WebP), un texte de 60 caractères au plus, ou les deux,
pendant 1 à 3 secondes. Le fond est la dernière image du clip, floutée, et le
son s'éteint à la fin du clip. L'écran de fin est désactivé au départ.

Les réglages s'appliquent aux prochaines vidéos, aussi avec `montage_auto.py`.
Ils sont enregistrés dans `parametres/`, à côté de `choix.csv`, et ignorés par
Git. Pour les appliquer à des clips existants, relance `montage_auto.py` sur
leur dossier : il remplace leurs vidéos verticales.

## Interface web locale (tri des clips)

```powershell
.\.venv\Scripts\python.exe interface.py
```

Écoute uniquement sur `127.0.0.1` (pas d'option pour exposer sur le réseau),
sans rechargement automatique. Options : `--port` (5000 par défaut), `--clips`
(`clips` par défaut), `--choix` (`choix.csv` par défaut).

- Détecte automatiquement tout dossier sous `clips/` qui contient un
  `clips.csv` (y compris les futurs dossiers). Pour les séries générées par
  l'écran **Nouvelle VOD**, la VOD est identifiée par son `source.json`
  (chemin, taille, date) et non par le nom du dossier ; pour les dossiers
  historiques sans `source.json` (`clips/vod1`, `clips/vod2/...`), la VOD reste
  le premier dossier sous `clips/`, ce qui garde les choix existants de
  `vod1` et `vod2` valides. N'affiche qu'une fois les extraits identiques
  (même VOD, même début, même fin) : 25 extraits uniques ici. Chaque clip doit
  être rangé dans `clips/<vod>/<mode>/clip_XX/clip_XX.mp4` ou
  `clips/<dossier>/clip_XX/clip_XX.mp4`, avec son `clip_XX.srt` dans le même
  dossier. Un dossier qui contient un `echec.json` n'apparaît pas dans le tri.
- La page **Export** montre les vidéos verticales des clips gardés. On peut y
  ajouter d'autres clips, les ranger et les couper sur une frise, changer les
  cadrages, corriger les sous-titres, ajouter des textes, des zooms, des sons
  ou une musique de fond, puis refaire la vidéo. L'aperçu est dessiné
  dans le navigateur avec les mêmes mesures que FFmpeg. Les corrections sont
  enregistrées toutes seules dans `clip_XX.montage.json` ; le clip et son SRT
  ne sont pas modifiés. Une seule vidéo est créée à la fois.
- **Place de la musique** : `musique_place` garde `debut` et `fin`, comptés depuis le premier clip
  (négatifs pendant l'intro, vides aux deux bouts de la vidéo), et `depart`, le début du morceau
  retiré. `place_musique` dans `vertical.py` et `placeMusique` dans `export.js` font le même calcul.
- **Montage de plusieurs clips** : `bande.py` convertit les clips ajoutés et les met
  bout à bout, après le clip d'origine, dans `clip_XX.bandeN.mp4` (180 secondes et 20
  ajouts au plus, 500 Mo par fichier du PC). `passages`, dans
  `clip_XX.montage.json`, donne l'ordre des morceaux à garder. Sous-titres, textes,
  zooms et sons sont notés dans le temps de cette bande, et `ordre.py` les replace
  au moment du rendu : ils suivent donc leur clip quand on le déplace. Un montage
  enregistré avant, avec ses `coupes`, s'ouvre toujours.
- Une barre latérale commune aux pages (**Accueil**, **Nouvelle VOD**, **Tri**, **Export**, **Best of**, **File d'attente**, **Stats**,
  **Stockage**, **Paramètres**) met en évidence la page actuelle et signale une analyse en
  cours. Le nom affiché vient de `NOM_APPLICATION` dans `interface.py`.
- **Mode sombre / Mode clair** : suit le réglage de Windows au
  départ, puis le choix fait avec le bouton est mémorisé dans le navigateur.
  Les polices Inter et Sora (licence OFL) sont servies depuis
  `clippah/static/polices/`, sans téléchargement.
- **Polices des vidéos** : Inter, Montserrat, Poppins, Anton, Bangers (licence OFL)
  et Luckiest Guy (licence Apache 2.0), listées dans `polices.py`. Les sous-titres,
  les titres et l'écran de fin ont chacun leur police dans **Paramètres** ; un clip
  peut avoir les siennes dans **Export**, et chaque texte de l'intro, de l'outro et de
  la miniature aussi. `outils/preparer_polices.py` leur donne la hauteur de ligne
  d'Inter et un nom propre à Clippah. Pour en ajouter une : ce script, sa licence,
  `polices.py` et `interface.css`.
- Un écran : liste des clips, lecteur vidéo, sous-titres SRT synchronisés
  affichés sur la vidéo, boutons **Garder** (`G`), **Jeter** (`J`) et
  **Agrandir** (`F`).
- Raccourcis clavier : `G` garder, `J` jeter, `R` relire le clip depuis le
  début, `F` basculer en plein écran et `Échap` quitter le plein écran. Après
  `G` ou `J`, passage et lecture automatiques au clip suivant non trié
  (recherche circulaire) ; compteur `x/25`. Un clic dans la liste permet de
  revenir sur un clip pour changer son choix.
- **Agrandir** met en plein écran le conteneur vidéo avec ses sous-titres
  superposés (et non la vidéo seule), au format de l'écran ; `G`, `J` et `R`
  continuent de fonctionner en plein écran. Un double-clic sur la vidéo fait de
  même. Le bouton de plein écran natif du lecteur est désactivé
  (`controlsList="nofullscreen"`).
- Vitesse de lecture réglable (1×, 1,5×, 2×), conservée d'un clip à l'autre.
- Option **Démarrer près du pic**, activée par défaut et mémorisée : la lecture
  commence 5 s avant l'instant réel du pic (`pic` de `clips.csv`), en tenant
  compte des bornes réelles du clip (y compris au début et à la fin de la VOD).
  Pour un ancien `clips.csv` sans colonne `pic`, l'interface retombe sur
  2/3 de la durée du clip.
- La touche `R` relit le clip depuis le début, même si l'option près du pic est
  active. Vitesse et option près du pic sont mémorisées dans le navigateur
  (`localStorage`) et ne modifient aucun fichier.
- Les choix sont enregistrés dans `choix.csv` à la racine du projet, colonnes
  `vod,debut,fin,choix,horodatage` (`choix` vaut `garder` ou `jeter`), avec une
  clé `(vod, debut, fin)` en secondes : régénérer les clips ne peut pas
  attribuer un ancien verdict à un autre moment. Le CSV est relu au démarrage,
  un choix peut être remplacé, et le fichier est ignoré par Git.
- « Jeter » n'écrit que `choix.csv` : aucun fichier de clip n'est supprimé,
  déplacé ou modifié. L'écran de tri n'effectue aucune analyse et n'appelle
  pas Ollama ; aucune ressource externe (pas de CDN) : tout est servi
  localement.

## Écran « Nouvelle VOD »

Depuis le lien **Nouvelle VOD** en haut de l'écran de tri (ou
`http://127.0.0.1:5000/nouvelle-vod`), un formulaire lance la génération d'une
nouvelle VOD :

- **Parcourir** ouvre la boîte de dialogue Windows dans un processus Python
  séparé, au premier plan (`tkinter`, bibliothèque standard, sans nouvelle
  dépendance), et renvoie seulement le chemin choisi : **la VOD n'est ni
  copiée ni déplacée**. Le champ texte permet aussi de coller le chemin
  directement (ou de continuer si `tkinter` est indisponible).
- Champs **début** et **fin** au format `mm:ss` (`00:00` par défaut, fin vide =
  fin de la VOD), **nombre de clips** (10 par défaut), case **Répartir**
  (décochée par défaut) et case **Choisir aussi selon le texte** (décochée
  par défaut, voir « Choix selon le texte »).
- **Générer** lance `clips.py` en arrière-plan, avec une liste d'arguments et
  `shell=False` (aucun passage par un shell), et `PYTHONUTF8=1` dans son
  environnement. Une seule analyse peut tourner à la fois : une deuxième
  demande reçoit `409`.
- Pendant l'analyse, la page montre l'étape exacte (par exemple « Découpe des
  clips, clip 3 sur 10 »), les étapes faites et à venir, le pourcentage, le temps
  écoulé et, dès qu'il est crédible, le temps restant. Le menu des autres pages
  rappelle le pourcentage. `clips.py` donne ces nouvelles dans des lignes
  `@avancement`, écrites seulement quand l'interface le lance ; `avancement.py`
  les transforme en pourcentage avec des durées mesurées sur de vraies VOD.
- L'état est relu périodiquement (`GET /api/nouvelle-vod/etat`), y compris après
  rechargement de la page, mais il est perdu si Clippah redémarre. Une erreur
  s'affiche avec son étape et sa raison ; le journal de `clips.py` est dans
  « Détails techniques ». En cas d'échec de `clips.py`, un `echec.json`
  est écrit dans le dossier et ce dossier n'apparaît pas dans le tri. En cas
  d'échec de la transcription après une découpe réussie, l'état passe à
  `erreur` avec le message, aucun `echec.json` n'est écrit : les clips restent
  en place et visibles dans le tri.
- Chaque lancement crée un **nouveau dossier** sous `clips/`
  (`<nom_vod>_<horodatage>`, avec suffixe `-2`, `-3`, ... si nécessaire) via
  une création exclusive : aucun dossier existant n'est écrasé ni réutilisé.
  Ce dossier reçoit un `source.json` (`chemin`, `taille`, `date`, `date_ns`,
  `identifiant`) ; la clé de choix utilise cet identifiant : relancer la même
  VOD retrouve ses verdicts, deux VOD différentes portant le même nom de
  fichier restent séparées.
- Après un succès, les `clip_XX.mp4` sont rangés dans `clip_XX/clip_XX.mp4`
  dans ce nouveau dossier pour être visibles dans le tri. Chaque clip est
  ensuite transcrit automatiquement avec `whisper-cli` (Vulkan,
  modèle choisi à l'installation, `-l fr`, `-ojf`, `-otxt`) puis `sous_titres.py` produit
  `clip_XX.srt` (mêmes réglages que le parcours manuel, WAV mono 16 kHz
  temporaire). Les clips sont donnés dix par dix à `whisper-cli`, qui ne charge
  alors le modèle qu'une fois ; un groupe en échec est refait clip par clip. Si la
  transcription échoue, les vidéos verticales sont créées sans les sous-titres manquants
  et l'erreur s'affiche dans l'état.
- `whisper-cli` : `WHISPER_CLI`, puis `whisper\` à côté de Clippah, le `PATH` et
  `tools\whisper.cpp`. Modèle : `WHISPER_MODEL`, celui de `models\modele-choisi.txt`, puis
  le meilleur présent. FFmpeg : `ffmpeg\` à côté de `Clippah.exe`, puis le `PATH`.
- Modèle par défaut, mesuré sur 20 clips (832 mots) avec une RX 9070 XT : Équilibré donne
  26 % de mots différents de Qualité, avec des mots inventés et des phrases perdues, sans
  aller plus vite. Qualité reste donc le choix dès 4 Go de mémoire vidéo. Il n'y a pas de
  texte de référence : c'est un écart entre modèles, pas un taux d'erreur.
- L'Explorateur marque les fichiers d'un zip téléchargé (`Zone.Identifier`), et .NET refuse
  alors les DLL de la fenêtre. `application.py` retire cette marque de `pythonnet\` et
  `webview\` au démarrage ; `Installer.bat` aussi.

Sécurité : l'interface reste sur `127.0.0.1` uniquement (`debug=False`, pas
d'option `--host`). Toute requête dont l'en-tête `Host` n'est pas
`127.0.0.1`/`localhost` est refusée (`403`), de même que les requêtes portant
un `Origin` ou un `Referer` d'un autre site, ou `Sec-Fetch-Site: cross-site`.
Aucun en-tête CORS n'est ajouté. Le dossier de sortie est toujours créé par le
serveur sous `clips/`, jamais fourni par le client, et la VOD n'est ouverte
qu'en lecture par `clips.py`.

### Importer des clips Twitch

`twitch.py` lit le code du clip dans son lien, demande l'adresse de la vidéo à Twitch et
télécharge la meilleure qualité. Chaque import crée un dossier `clips\Clips_Twitch_<date>`,
avec les mêmes fichiers que pour une VOD et une colonne `titre` en plus dans `clips.csv`.
Les clips s'y suivent comme dans une VOD, pour que chacun ait son propre moment. Ils sont
gardés d'office et un clip encore présent n'est pas importé deux fois.

À l'écran, tous ces dossiers sont rangés sous **Clips Twitch**, le dernier import en premier
(`groupe` et `groupe_nom` dans les réponses, `regrouper_imports` pour l'ordre). Rien ne bouge
sur le disque : dans Stockage, chaque import garde sa carte et se supprime séparément.

La case **Sans sous-titres** est notée dans `source.json` (`sans_sous_titres`). Les clips sont
quand même transcrits, car les titres proposés et la liste des clips utilisent les paroles.
Seul l'affichage est coupé, par `afficher_sous_titres` dans `clip_XX.montage.json` : la case
**Afficher dans la vidéo** d'Export le change.

**Limite** : l'adresse vient de l'API du site de Twitch, qui n'est pas documentée et peut
changer sans prévenir. L'API officielle ne donne un clip qu'au streamer ou à ses éditeurs,
avec une application à déclarer. En cas de panne, le chemin d'un fichier téléchargé à la
main fonctionne toujours.

## Monétisation sur YouTube Shorts

La case **Monétisable sur YouTube Shorts** de **Nouvelle VOD** est cochée au départ
(réglage `decoupe.youtube`). Le choix est gardé dans `source.json`
(`monetisable_youtube`) ; les clips plus anciens suivent le réglage de **Paramètres**.

- **Durée** : 59 s au plus, écran de fin compris (`Parametres.duree_clip`). YouTube n'a
  pas de durée minimale, mais bloque un short de plus d'une minute dont la musique est
  réclamée. `clips.py` lancé à la main n'a pas cette limite.
- **Musique** : `musique.py` écoute les clips en arrière-plan quand **Tri** ou **Export**
  s'ouvre, avec YAMNet et onnxruntime, sur ce PC. Un passage est signalé si la note
  « Music » dépasse 0,3 pendant au moins 1,4 s. Les résultats sont dans
  `parametres/musique.json` et un clip n'est réécouté que si sa vidéo change. L'alerte
  de la liste porte sur le clip d'origine, même si le passage est coupé dans **Export**.
- **Limites** : YAMNet ne dit ni le titre, ni si la musique sera réclamée. La musique d'un
  jeu compte aussi. Le best of n'est pas concerné.

Mesure sur 18 clips de 6 dossiers : une musique de synthèse ajoutée 20 dB sous le son du
clip a été repérée dans les 18. Seul un passage réel a été vérifié à l'oreille.

Le modèle `clippah/modeles/yamnet.onnx` vient du `yamnet.tflite` de Google MediaPipe
(licence Apache 2.0, `LICENCE-yamnet.txt`), converti avec tf2onnx sans autre changement.

## Monétisation sur TikTok

La case **Monétisable sur TikTok** (réglage `decoupe.tiktok`, `monetisable_tiktok` dans
`source.json`) est décochée au départ et exclut celle de YouTube, car les durées sont
opposées. TikTok ne rémunère que les vidéos d'une minute ou plus : les clips durent au
moins 65 s, sans compter l'écran de fin. L'alerte musique est la même que pour YouTube.

L'onglet **TikTok** d'**Export** (`envoi_tiktok.py`, `export_tiktok.js`) garde la légende
(2 200 caractères au plus) et la date de publication dans `clip_XX.tiktok.json`. La case
**Publiée sur TikTok** est cochée à la main : Clippah ne lit rien sur TikTok.

**Envoyer en brouillon** dépose la vidéo dans la boîte de réception de l'application TikTok
(`inbox/video/init`, portée `video.upload`), par morceaux de 10 Mo, puis attend la
confirmation pendant 2 minutes. La connexion est dans `tiktok.py` : PKCE avec une empreinte
en hexadécimal, et retour sur `http://127.0.0.1:*/callback/`. La publication directe n'est
pas utilisée : sans validation elle reste privée, et TikTok ne valide pas les outils faits
pour ses propres comptes.

**Brouillon TikTok automatique** (`file_tiktok.py`) envoie le brouillon quand le Short sort,
après avoir relu sa date sur YouTube, dans un fil séparé des envois YouTube. L'état est dans
le champ `tiktok` de chaque élément de la file : `prevu`, `parti` ou `arret`. La fiche du clip
est notée avant le dernier morceau : un envoi douteux n'est jamais refait tout seul. Quand
TikTok refuse à cause des 5 brouillons en attente, un nouvel essai a lieu une heure après.

**Exporter sur TikTok** ouvre TikTok Studio dans le navigateur et montre la vidéo dans
l'Explorateur. Clippah n'agit pas sur la page de TikTok, et annule le brouillon prévu.

## Page « Stockage »

Depuis le lien **Stockage** en haut des écrans de tri et **Nouvelle VOD** (ou
`http://127.0.0.1:5000/stockage`), chaque dossier de clips sous `clips/`
(`clips.csv` ou `echec.json`) est listé avec sa taille, son nombre de fichiers
et ses clips classés `jeter`, `garder` ou non triés. Les liens symboliques et
jonctions ne sont pas suivis et ne sont donc pas inventoriés. Aucune VOD n'est
listée et aucun bouton ni code ne supprime de VOD : `source.json` n'est qu'une
métadonnée rangée avec les clips.

- **Supprimer les clips jetés** : supprime définitivement uniquement les clips
  dont le verdict dans `choix.csv` est `jeter`, toutes copies confondues dans
  tous les dossiers de clips (même clé `(vod, debut, fin)`). Les dossiers
  `clip_XX/` correspondants sont supprimés et chaque `clips.csv` concerné est
  réécrit pour retirer ces lignes ; le dossier de clips lui-même reste en
  place, ainsi que les clips `garder` et non triés. `choix.csv` n'est jamais
  modifié.
- **Supprimer ce dossier** : supprime définitivement tout le dossier de clips
  sous `clips/` (vidéos, sous-titres, `clips.csv`, `source.json`, `echec.json`).
  La VOD d'origine n'est jamais touchée.
- Avant chaque suppression, une confirmation affiche les éléments concernés,
  le nombre de clips, le nombre de fichiers, la taille totale et le fait que
  la suppression est **définitive et irréversible**, sans passage par la
  Corbeille. Elle signale les clips `garder` concernés : pour un dossier
  entier, ceux qui seront aussi supprimés ; pour les clips jetés, ceux qui
  restent conservés.
- La suppression utilise uniquement la bibliothèque standard (`os`), sans
  Corbeille ni nouvelle dépendance. Le navigateur n'envoie qu'une action, un
  jeton opaque de dossier et un jeton d'aperçu ; le serveur reconstruit
  l'inventaire et résout les chemins réels uniquement à l'intérieur de
  `clips/`, sans accepter de chemin fourni par le client. Un élément inconnu,
  un lien/jonction, un aperçu périmé (contenu ou `clips.csv` modifié, choix
  changé) ou une suppression pendant une analyse en cours sont refusés
  (`404`/`409`), sans rien supprimer. En cas d'échec, l'erreur s'affiche et
  aucune suppression de secours n'est tentée ; la mise à jour de `clips.csv`
  est préparée avant de supprimer les clips.
- « Jeter » dans l'écran de tri continue de n'écrire que `choix.csv`.

## Choix selon le texte

Avec `--accroche`, ou la case **Choisir aussi selon le texte** de **Nouvelle
VOD**, `clips.py` prend deux fois plus de candidats au volume (20 pour 10 clips).
`accroche.py` transcrit leur son avec whisper.cpp, sans découper de vidéo, puis
`qwen3.5:4b` note l'accroche de 0 à 5 avec Ollama, sur ce PC. Les meilleurs selon
`z(volume) + z(accroche)` sont gardés, puis découpés dans l'ordre
chronologique. La colonne `score` de `clips.csv` reste le volume.

- Avec `--repartir`, l'option est ignorée et un message le dit : cette
  combinaison n'a pas été testée.
- Si Ollama, le modèle ou whisper.cpp manque ou répond mal, les clips sont
  choisis au volume seul et un avertissement s'affiche. Rien n'est téléchargé.
- Le modèle est retiré de la carte graphique après la notation.
- `CLIPPAH_OLLAMA_URL` change l'adresse d'Ollama
  (`http://localhost:11434` par défaut).

Mesures du 28/12/2026, d'après les choix manuels, sur les 10 clips retenus par
VOD :

| VOD | Volume seul | Essai | Version de `clips.py` |
|---|---|---|---|
| vod1 | 7 | 8 | 9 |
| vod2 | 8 | 9 | 9 |
| vod3 | 8 | 8 | 8 |
| Satisfactory | 8 | 9 | 7 ou 8 (un clip pas encore trié) |
| **Total** | **31 sur 40** | **34 sur 40** | **33 ou 34 sur 40** |

L'essai transcrivait les clips déjà découpés ; `clips.py` transcrit le son de la
VOD. Whisper écrit alors un texte un peu différent, et 26 notes d'accroche sur 80
changent : un écart d'un clip par VOD n'est donc pas significatif.

Seule Satisfactory est un vrai test : la méthode a été retenue après avoir vu les
résultats des trois autres. Le gain de l'essai sur cette VOD (9 contre 8) n'est
pas retrouvé par `clips.py`. À confirmer sur de nouvelles VOD. Noter aussi des images du clip n'a rien apporté : 23 clips gardés
sur 30, comme le volume seul.

## Grille de notation Ollama (en pause)

La grille complète de `clippah/outils/notation.py` est **en pause**. Son code et
ses tests sont conservés ; son invite et son modèle sont dans `accroche.py`, qui
s'en sert aussi.
Testée avec le modèle
`qwen3.5:4b` (deux passes), elle n'a pas fait mieux que le hasard contre les
choix manuels de l'utilisateur, qui dépendent d'actions visibles à l'écran et
pas seulement du texte transcrit.

## Clippah.exe

- L'interface Flask tourne dans un fil, la fenêtre WebView2 dans le fil principal.
  `python interface.py` marche toujours sans pywebview.
- L'exécutable joue aussi le rôle de Python pour `clips.py`, `sous_titres.py` et le
  choix d'une VOD.
- Les programmes lancés (FFmpeg, whisper-cli) n'ouvrent pas de fenêtre noire et
  s'arrêtent avec Clippah, même s'il plante.
- Un deuxième double-clic ramène la fenêtre déjà ouverte. Si un Clippah lancé par
  PowerShell occupe le port 5000, une fenêtre s'ouvre dessus ; la fermer ne l'arrête pas.
- Le mode sombre et les autres choix d'affichage sont dans
  `%LOCALAPPDATA%\Clippah\fenetre`. Ils sont séparés de ceux du navigateur.
- Pour les essais : `Clippah.exe --dossier <dossier> --port 5055 --sans-fenetre`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Résultat attendu : tout passe, avec `2 xfailed`. Les deux `xfailed` sont des limites
connues documentées ci-dessous. Les tests de la page Stockage
(`tests/test_stockage.py`) travaillent uniquement sur des dossiers temporaires
et ne suppriment aucun clip réel.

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
défaut ; `--no-filtrer-souffle` le désactive. Les seuils ont été essayés sur
`VODtest` et `VODtest2` seulement. Il ne modifie pas la règle de détection des
pics : il retire seulement des pics candidats avant la sélection des clips.

### Diagnostic Silero

`vad_diagnostic.py` et le modèle `models/silero_vad.onnx` restent disponibles
pour des mesures exploratoires, mais Silero VAD n'est pas utilisé pour choisir
les clips ; il sert seulement au calage des sous-titres. Voir `models/README.md` pour l'origine et la licence du modèle.
