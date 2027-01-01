# Clippah

<p align="center">
  <img src="docs/logo.png" alt="Logo de Clippah" width="128">
</p>

Clippah trouve les moments forts d'une VOD et en fait des vidéos verticales
sous-titrées pour YouTube Shorts ou TikTok. Tout tourne sur ton PC, et tes VOD ne
sont jamais modifiées.

## Installer

**À partir de la version 3.1**, tout est automatique :

1. Extrais tout le zip de Clippah.
2. Double-clique sur `Installer.bat`, dans le dossier extrait.

Il ne pose aucune question. Il télécharge ce qui manque (FFmpeg et un modèle de
sous-titres adapté à ton PC), met un raccourci sur le bureau et ouvre Clippah. Garde
environ 3 Go de libre. S'il est coupé, relance-le : il reprend où il en était.

Relance-le aussi pour **mettre à jour** Clippah : tes clips, tes choix et tes réglages
restent là. Les options sont dans [l'installation](docs/installation.md).

Windows peut afficher un avertissement, car Clippah n'est pas signé.

### Jusqu'à la version 3

Télécharge le zip de Clippah pour Windows depuis [la page Releases](../../releases),
puis extrais tout le zip avant de lancer `Clippah.exe`. Garde toujours `Clippah.exe` à
côté du dossier `Clippah-fichiers\` : il ne marche pas sans lui.

FFmpeg et les outils de sous-titres ne sont pas dans le zip. Ils s'installent à part :
suis [l'installation](docs/installation.md).

Pour mettre à jour à la main :

1. Ferme Clippah.
2. Dans ton dossier Clippah, supprime `Clippah.exe` et le dossier `Clippah-fichiers\`,
   et rien d'autre.
3. Mets à leur place ceux du nouveau zip.

Tes clips, tes choix et tes réglages sont dans d'autres dossiers : ils restent là
([voir la liste](#où-sont-tes-fichiers)).

## Lancer Clippah

Double-clique sur `Clippah.exe`, dans le dossier extrait. Clippah s'ouvre dans sa
propre fenêtre. Ferme-la pour l'arrêter : si un travail est en cours, Clippah te
demande d'abord confirmation.

Tu peux créer un raccourci vers `Clippah.exe`, mais laisse le fichier à sa place : il a
besoin du dossier `Clippah-fichiers\` et retrouve tes clips à côté de lui.

Pour créer `Clippah.exe` toi-même à partir du code, suis
[l'installation](docs/installation.md#créer-clippahexe).

## Faire une vidéo

Le menu à gauche mène à toutes les pages. **Aide** explique pas à pas les manipulations
un peu compliquées, comme connecter YouTube ou TikTok. Le bouton **Mode sombre**, en bas, change
les couleurs.

### 1. Nouvelle VOD : découper les clips

Choisis ta VOD avec **Parcourir…**, puis clique sur **Générer**. Clippah repère les
moments où le son monte, découpe un clip autour de chacun, écrit les sous-titres et
crée les vidéos verticales. La page montre l'étape en cours, le pourcentage et le
temps restant.

Avant de lancer, tu peux aussi :

- donner un **début** et une **fin** pour n'analyser qu'une partie de la VOD ;
- changer le **nombre de clips** ;
- **répartir les clips** sur toute la VOD, au lieu de prendre seulement les moments
  les plus forts ;
- décocher **Monétisable sur YouTube Shorts**. Coché, Clippah garde les clips sous une
  minute et te prévient quand il entend peut-être de la musique ;
- **choisir aussi selon le texte**, pour garder les moments accrocheurs. C'est un peu
  plus long et il faut Ollama.

**Tu as déjà un clip sur Twitch ?** Colle son lien dans **Importer des clips Twitch** (un lien
par ligne, 20 au plus). Clippah le télécharge, écrit ses sous-titres et crée sa vidéo
verticale. Il arrive directement dans **Export**, avec son titre Twitch, sans passer par
**Tri**. Aucun compte Twitch n'est demandé. Coche **Sans sous-titres** si le clip en a déjà
dans l'image : tu peux les remettre dans **Export**. Tu peux aussi coller le chemin d'une vidéo de
ton PC, de 3 minutes au plus.

### 2. Tri : garder ou jeter

Regarde chaque clip et choisis **Garder** ou **Jeter**. La lecture démarre 5 secondes
avant le moment fort, et tu peux l'accélérer jusqu'à 2×. Si tu te trompes, **Annuler**
revient au clip précédent. **Jeter** ne supprime aucun fichier.

À gauche, les clips sont rangés par VOD, ici comme dans **Export**. Clique sur le nom
d'une VOD pour dérouler ou replier ses clips.

| Touche | Action |
|---|---|
| `G` | Garder |
| `J` | Jeter |
| `A` | Annuler le dernier choix |
| `R` | Relire depuis le début |
| `F` | Plein écran |
| `Échap` | Quitter le plein écran |

Décoche **Raccourcis clavier**, sous la vidéo, si ces lettres te gênent.

**⚠ musique** à côté d'un clip veut dire que Clippah y entend peut-être de la musique.
Clique sur le passage indiqué pour l'écouter, puis garde le clip, jette-le ou coupe le
passage dans **Export**. Clippah se trompe parfois et ne sait pas si la musique sera
réclamée : même quelques secondes peuvent l'être. Avant la sortie, regarde la colonne
**Restrictions** dans YouTube Studio.

### 3. Export : monter la vidéo

Les clips gardés arrivent ici, avec une vidéo verticale déjà montée. Si elle te plaît,
tu n'as rien à changer. La page a deux parties, à choisir en haut : **Montage** et
**Publier**.

Dans **Montage**, tu prends un élément et tu le fais glisser sur la frise, en bas. Un
simple clic marche aussi. Les clips se rangent les uns à la suite des autres : glisse-les
pour changer leur ordre.

| Onglet | Ce que tu peux faire |
|---|---|
| **Clips** | Ajouter un autre clip gardé ou une vidéo du PC, puis le glisser sur la frise |
| **Textes** | Afficher un texte en haut de la vidéo, avec la police de ton choix |
| **Sous-titres** | Corriger le texte, en ajouter, changer leur hauteur et leur police |
| **Zooms et cadrage** | Glisser un zoom ou une secousse, et choisir ce qu'on voit à chaque moment : ta caméra, le jeu ou les deux |
| **Voix** | Faire lire un texte par une voix de synthèse, avec un effet : par-dessus le clip, avant lui sur une image figée, ou dans une petite intro |
| **Sons** | Glisser un petit son (boum, ding, bip…) et mettre une musique de fond : en chercher une libre, ou prendre un fichier du PC |

**Couper** partage le clip à l'endroit de la lecture, **Supprimer** retire ce que tu as
choisi et **Annuler** revient en arrière. Tire sur le bord d'un clip, d'un texte, d'un zoom,
d'un sous-titre, d'un son ou de la musique pour le raccourcir ou l'allonger. Une intro apparaît au début de la frise
et se voit tout de suite dans l'aperçu. `Espace` lance ou arrête la lecture.

Tes corrections s'enregistrent toutes seules, mais la vidéo ne change qu'après un clic
sur **Refaire la vidéo**. Le menu **⋯** permet de revenir au montage automatique.

### 4. Publier

Dans **Export**, clique sur **Publier** en haut.

- **Télécharger** te donne le fichier. Pour TikTok, l'onglet **TikTok** t'aide à copier
  la légende et ouvre la page d'envoi.
- **Envoyer en brouillon**, dans l'onglet **TikTok**, dépose la vidéo dans ton application
  TikTok, où tu la publies toi-même. C'est facultatif et en test : voir
  [la partie TikTok](docs/installation.md#tiktok-facultatif-en-test).
- **Envoyer dans la file d'attente**, dans l'onglet **YouTube**, la range pour une
  sortie automatique (voir plus bas).
- **Envoyer en privé** l'envoie tout de suite sur ta chaîne sans la rendre publique. Tu
  la publies ensuite toi-même dans YouTube Studio.

**Proposer titres et description** demande des idées à l'IA de ton PC (Ollama). Elle se
trompe parfois : relis toujours avant d'envoyer.

### 5. File d'attente : un calendrier

1. Glisse chaque short sur le jour voulu du calendrier, ou clique dessus puis sur le jour.
   Tu peux en mettre plusieurs le même jour. **Placer tout seul** en met un par jour.
2. L'heure se choisit toute seule : ton heure préférée d'abord (18:00 au départ), puis les
   autres s'espacent, surtout entre 12:00 et 21:00. Dans un même jour, celui du haut sort
   en premier. Les vidéos de ta chaîne programmées ailleurs sont aussi sur le calendrier,
   et leurs heures sont évitées.
3. Clique sur **Tout programmer**, relis les titres et les dates, puis confirme.

Clippah envoie alors les vidéos une par une, en privé, et **YouTube les rend publiques
tout seul aux dates prévues**. Laisse Clippah ouvert jusqu'à la fin des envois ; après,
ton PC peut être éteint. Si tu fermes trop tôt, les envois reprennent au prochain
lancement.

Rien ne part sans ta confirmation, et un clip sans jour ou ajouté ensuite attend un nouveau clic. Pour
annuler une sortie ou changer sa date, passe par YouTube Studio : Clippah suit le
changement.

**Exporter sur TikTok** copie le texte, ouvre TikTok Studio dans ton navigateur et montre
la vidéo dans l'Explorateur : glisse-la, colle, puis programme-la à l'heure du Short. TikTok
la publie ensuite tout seul, même PC éteint. La limite est de 10 ou 30 jours à l'avance
selon les comptes. La file montre ce qui reste à faire ; clique sur **C'est fait** après.

**Envoyer aussi sur TikTok** dépose la même vidéo dans tes brouillons TikTok à l'heure où le Short
sort ; tu la publies ensuite depuis ton téléphone. TikTok ne reçoit pas de texte : un
bouton copie le même titre et la même description, à coller. Clippah doit être ouvert à cette
heure-là, sinon le brouillon part au prochain lancement. TikTok accepte 5 brouillons en
attente par 24 heures : au-delà, Clippah réessaie toutes les heures.

### 6. Best of : une longue vidéo par VOD

Clippah choisit les meilleurs moments d'une VOD pour en faire une longue vidéo, au
format du live. Rien n'est automatique : tu choisis les VOD qui le méritent.

1. Choisis une VOD et la durée voulue (12 minutes au départ), puis clique sur
   **Préparer le best of**. Tes clips gardés y sont d'office, les clips jetés jamais.
2. Clique sur un passage pour le lire : les suivants s'enchaînent.
3. Retire, déplace, rallonge ou raccourcis les passages. **Ajouter un moment** propose
   le meilleur moment suivant, et **Annuler** revient en arrière.
4. Dans les onglets **Intro** et **Outro**, compose ton écran : ajoute des textes, ton
   logo ou des images, place-les, choisis le fond, les animations et la
   musique. Sous l'image, les barres règlent le moment où chaque élément apparaît.
   **Reprendre pour mes prochains best of** évite de tout refaire à chaque VOD.
5. Dans **Miniature**, choisis une image de la VOD et écris un gros titre. Tu peux la
   télécharger, et elle part toute seule avec la vidéo.
6. Clique sur **Créer la vidéo**. Tu peux ensuite la regarder dans **Vidéo créée** et la
   télécharger.
7. Dans **YouTube**, écris le titre et la description, puis **Envoyer en privé**. Tu
   publies la vidéo toi-même dans YouTube Studio. Les chapitres sont facultatifs :
   coche la case, et Clippah regroupe les clips proches en quelques chapitres à nommer.

Tout s'enregistre tout seul. Une vidéo de 12 minutes pèse environ 1 Go, et il faut le
double de place libre pendant sa création.

### 7. Stats : voir ce qui marche

La page **Stats** lit les chiffres de tes vidéos publiques, comme YouTube Analytics :

- **Vue d'ensemble** : les vues du moment, puis neuf chiffres avec leur courbe.
- **Contenu** : d'où viennent les vues, les recherches tapées et toutes tes vidéos.
- **Public** : âge, genre, pays et appareils.
- **Ce qui marche** : compare les types de moment, les titres et les descriptions, et
  résume chaque semaine, du lundi au dimanche.

Clique sur une vidéo pour sa fiche, avec le moment où les gens partent. YouTube donne ces
détails avec 2 ou 3 jours de retard ; seule la partie **En direct** est à jour.

L'IA de ton PC propose le type de moment de chaque short : corrige-le si elle se trompe.
Une différence n'est retenue qu'avec au moins 5 shorts par groupe et un écart net. Elle
sert alors aux prochains titres proposés.

## Les autres pages

- **Accueil** : ce qu'il te reste à faire, tes prochaines sorties, ta chaîne et tes lives.
- **Paramètres** : tout s'enregistre tout seul et sert aux prochaines vidéos. Tu y
  règles la durée des clips, la sensibilité, la taille, la position et la police des
  textes, l'écran de fin (logo et texte) et la connexion à YouTube. Pour appliquer un
  changement aux vidéos déjà faites, utilise **Refaire toutes les vidéos** dans le menu
  **⋯** d'**Export**.
- **Stockage** : montre la place prise par chaque dossier de clips. Tu peux supprimer
  les clips jetés ou un dossier entier. La suppression est définitive, mais elle ne
  touche jamais une VOD.

## Clavier, lecteur d'écran et zoom

- Tout se fait au clavier : `Tab` pour avancer, `Entrée` pour valider. Sur chaque page,
  le premier `Tab` propose **Aller au contenu** pour passer le menu.
- Rien n'oblige à glisser : dans la file d'attente, choisis un short puis un jour avec
  `Entrée` ; le best of a des flèches, et l'intro,
  l'outro et la miniature ont des cases pour écrire la position et les moments.
- Les pages restent utilisables avec un zoom de 200 % et en contraste élevé de Windows.

Clippah vise les règles WCAG 2.2, niveau AA. Elles ont été vérifiées avec un outil
automatique et au clavier, mais pas avec un vrai lecteur d'écran ni par un auditeur.

## Où sont tes fichiers

| Emplacement | Contenu |
|---|---|
| `clips\` | Tes clips, leurs sous-titres et leurs vidéos verticales |
| `choix.csv` | Tes choix garder ou jeter |
| `parametres\` | Tes réglages, ton logo, tes musiques, ta file d'attente et tes best of |
| `best_of\` | Les vidéos des best of, une par VOD |
| `%LOCALAPPDATA%\Clippah\youtube` | Ta connexion YouTube : ne partage pas ce dossier |
| `%LOCALAPPDATA%\Clippah\journal.txt` | Les messages d'erreur de `Clippah.exe` |

Aucun de ces fichiers n'est envoyé sur GitHub. Ne déplace pas et ne renomme pas
`clips\` ni les dossiers qu'il contient : Clippah s'en sert pour retrouver tes choix.

## En cas de problème

- **Clippah ne s'ouvre pas** : lis le message affiché, puis
  `%LOCALAPPDATA%\Clippah\journal.txt`. S'il parle de WebView2, suis
  [l'installation](docs/installation.md#créer-clippahexe).
- **« Failed to resolve Python.Runtime.Loader »** (version 3 et avant) : Windows bloque
  les fichiers venus d'Internet. Ouvre PowerShell dans le dossier de Clippah, lance
  `Get-ChildItem -Recurse | Unblock-File`, puis rouvre Clippah.
- **FFmpeg est introuvable** : relance `Installer.bat`. Sans lui, installe FFmpeg avec
  `winget install Gyan.FFmpeg`, puis relance Clippah.
- **« Aucun encodeur H.264 utilisable »** : mets à jour les pilotes de ta carte
  graphique et vérifie l'installation de FFmpeg.
- **Les sous-titres ne se font pas** : les vidéos sont quand même créées, sans texte.
  Relance `Installer.bat`, ou vérifie whisper.cpp et son modèle dans
  [l'installation](docs/installation.md), puis génère à nouveau la VOD.
- **L'IA ne propose pas de titres** : ouvre Ollama, puis réessaie.
- **YouTube refuse la connexion** : refais les étapes de
  [la partie YouTube](docs/installation.md#youtube-facultatif).

- **Un clip Twitch ne s'importe pas** : télécharge-le depuis Twitch, puis colle le chemin
  du fichier à la place du lien.
- **L'onglet Voix est vide** : ajoute une voix française dans les paramètres de Windows,
  **Heure et langue**, puis **Voix**.
- **La recherche de musiques s'arrête** : sans clé, Openverse accepte environ 10 recherches par
  jour. Une clé gratuite se colle dans **Paramètres**, **Musiques libres**.
- **Les voix font robot** : dans l'onglet **Voix**, clique sur **Télécharger les voix naturelles**
  (248 Mo). Elles marchent ensuite sans Internet. Pour les retirer, supprime `models/voix/`.

## Prévu pour la V5

Un petit outil de montage intégré à Clippah, simple, pour faire ses clips soi-même. Ce n'est
pas encore fait.

## Pour aller plus loin

Les voix naturelles utilisent [Pocket TTS](https://github.com/kyutai-labs/pocket-tts), de Kyutai
(code MIT, modèle [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Estelle et
Javert sont des voix CC0. Éponine vient du corpus
[VCTK](https://datashare.ed.ac.uk/handle/10283/3443) (CC BY 4.0).

[Détails techniques](docs/technique.md) : options des scripts, organisation du code,
tests, mesures et limites connues.
