# Clippah

Clippah trouve les moments forts d'une VOD et en fait des vidéos verticales
sous-titrées pour YouTube Shorts ou TikTok. Tout tourne sur ton PC, et tes VOD ne
sont jamais modifiées.

## Lancer Clippah

Ouvre PowerShell dans le dossier du projet, puis tape :

```powershell
.\.venv\Scripts\python.exe interface.py
```

Ouvre ensuite http://127.0.0.1:5000 dans ton navigateur. Laisse PowerShell ouvert
pendant que tu utilises Clippah. Pour arrêter, appuie sur `Ctrl+C`.

Première fois sur un PC ? Suis [l'installation](docs/installation.md).

## Faire une vidéo

1. **Nouvelle VOD** : choisis ta VOD avec **Parcourir…**, puis clique sur
   **Générer**. Clippah découpe les clips, écrit les sous-titres et crée les vidéos
   verticales. La page montre l'avancement.
2. **Tri** : regarde chaque clip et choisis **Garder** ou **Jeter**.
3. **Export** : corrige ce que tu veux (cadrage, sous-titres, titres, musique, début
   et fin), puis clique sur **Refaire la vidéo**.
4. Clique sur **Télécharger**, ou sur **Envoyer en privé** pour YouTube. Tu publies
   ensuite toi-même dans YouTube Studio.

### Raccourcis du tri

| Touche | Action |
|---|---|
| `G` | Garder |
| `J` | Jeter |
| `A` | Annuler le dernier choix |
| `R` | Relire depuis le début |
| `F` | Plein écran |
| `Échap` | Quitter le plein écran |

Dans **Export**, `Espace` lance ou arrête la lecture.

## Les autres pages

- **Paramètres** : durée des clips, sensibilité, sous-titres, écran de fin et
  connexion à YouTube. Tout s'enregistre tout seul.
- **Stockage** : voir la place prise et supprimer des clips. La suppression est
  définitive, mais elle ne touche jamais une VOD. **Jeter** dans le tri ne supprime
  rien.

## Où sont tes fichiers

| Emplacement | Contenu |
|---|---|
| `clips\` | Tes clips, leurs sous-titres et leurs vidéos verticales |
| `choix.csv` | Tes choix garder ou jeter |
| `parametres\` | Tes réglages, ton logo et tes musiques |
| `%LOCALAPPDATA%\Clippah\youtube` | Ta connexion YouTube : ne partage pas ce dossier |

Aucun de ces fichiers n'est envoyé sur GitHub. Ne déplace pas et ne renomme pas
`clips\` ni les dossiers qu'il contient : Clippah s'en sert pour retrouver tes choix.

## En cas de problème

- **FFmpeg est introuvable** : installe-le avec `winget install Gyan.FFmpeg`, puis
  rouvre PowerShell.
- **« Aucun encodeur H.264 utilisable »** : mets à jour les pilotes de ta carte
  graphique et vérifie l'installation de FFmpeg.
- **Les sous-titres ne se font pas** : vérifie whisper.cpp et son modèle dans
  [l'installation](docs/installation.md). Les clips déjà découpés sont conservés.
- **L'IA ne propose pas de titres** : ouvre Ollama, puis réessaie.
- **YouTube refuse la connexion** : refais les étapes de
  [la partie YouTube](docs/installation.md#youtube-facultatif).

## Pour aller plus loin

[Détails techniques](docs/technique.md) : options des scripts, organisation du code,
tests, mesures et limites connues.
