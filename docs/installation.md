# Installer Clippah

Tout se tape dans PowerShell, depuis le dossier du projet.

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

## Python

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

## whisper.cpp (sous-titres)

La transcription est faite par `whisper-cli` de whisper.cpp compilé avec Vulkan
(aucune dépendance CUDA). Clippah cherche l'exécutable dans la
variable d'environnement `WHISPER_CLI`, puis dans le `PATH`, puis ici :

```text
%USERPROFILE%\tools\whisper.cpp\build-vulkan\bin\whisper-cli.exe
```

Version essayée : whisper.cpp `1.9.6-dev` (commit `96ec4d9`), build `Release`,
générateur Ninja, `GGML_VULKAN=ON`, avec MSVC et le Vulkan SDK `1.4.370.0`.

Pour refaire l'installation (PowerShell, avec CMake, Ninja, Visual Studio C++
et le Vulkan SDK dans le `PATH`) :

```powershell
git clone https://github.com/ggml-org/whisper.cpp.git $env:USERPROFILE\tools\whisper.cpp
Set-Location $env:USERPROFILE\tools\whisper.cpp
cmake -B build-vulkan -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON
cmake --build build-vulkan --config Release
```

Télécharger le modèle `large-v3-turbo` (environ 1,6 Go) dans
`models\ggml-large-v3-turbo.bin` depuis le dépôt Hugging Face de whisper.cpp :

```powershell
New-Item -ItemType Directory -Force models | Out-Null
Invoke-WebRequest `
  -Uri "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin" `
  -OutFile models\ggml-large-v3-turbo.bin
```

Taille observée : `1 624 555 275` octets, SHA-256
`1FC70F774D38EB169993AC391EEA357EF47C88757EF72EE5943879B7E8E2BC69`. Le modèle
n'est pas versionné (ignoré par `.gitignore` via `models/ggml-*.bin`). Le petit
modèle `small` a été abandonné au profit de `large-v3-turbo`.

## Créer Clippah.exe

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-exe.txt
.\.venv\Scripts\python.exe clippah\outils\construire_exe.py
```

`Clippah.exe` et `Clippah-fichiers\` apparaissent dans le dossier du projet. Refais la
deuxième commande après chaque changement du code, avec Clippah fermé : l'exécutable
contient une copie du code.

L'exécutable contient Python, mais pas FFmpeg, whisper.cpp, les modèles de `models\`
ni Ollama : il faut toujours les installer.

La fenêtre utilise WebView2, un composant de Microsoft déjà présent sur Windows 11. S'il
manque, Clippah te le dit : installe « Evergreen Bootstrapper » depuis
https://developer.microsoft.com/microsoft-edge/webview2/.

`Clippah.exe` n'a pas de console. Ses messages et ses erreurs vont dans
`%LOCALAPPDATA%\Clippah\journal.txt`, qui repart de zéro quand il devient trop gros.

Sans exécutable, Clippah se lance aussi avec `.\.venv\Scripts\python.exe interface.py`,
puis http://127.0.0.1:5000 dans le navigateur.

## Ollama (facultatif)

Ollama sert à proposer des titres dans **Export** et à **Choisir aussi selon le
texte**. Tout se passe sur ce PC. Installe-le depuis https://ollama.com, puis :

```powershell
ollama pull qwen3.5:4b
```

Sans Ollama, le reste de Clippah fonctionne normalement.

## YouTube (facultatif)

Le panneau **YouTube** de l'onglet **Paramètres** connecte ta chaîne. À faire
une seule fois :

1. Ouvre https://console.cloud.google.com/auth/overview/personal avec le compte
   Google de ta chaîne et crée un projet en mode **Personnel**, avec un client
   de type **Application de bureau**. Ce mode évite la vérification de Google
   et la reconnexion tous les 7 jours, mais il est définitif pour ce projet.
2. Télécharge le fichier JSON avant de fermer la fenêtre : Google ne montre le
   secret qu'une fois.
3. Dans le même projet (`personal-mode-app` par défaut), active **YouTube Data
   API v3**. Si elle manque, Paramètres donne un lien vers le bon projet.
4. Dans **Paramètres**, choisis ce fichier, clique sur **Connecter YouTube**,
   choisis ta chaîne et accepte les deux autorisations (envoyer des vidéos,
   voir ta chaîne). Son nom s'affiche ensuite.

Pour les stats détaillées, active aussi **YouTube Analytics API** dans ce projet : la page
**Stats** donne le lien. Il n'y a pas besoin de se reconnecter.

Les identifiants et le jeton sont enregistrés dans
`%LOCALAPPDATA%\Clippah\youtube`, hors du projet, et ne sont pas chiffrés : ne
partage pas ce dossier. **Déconnecter** efface le jeton et demande à Google de
retirer l'accès. Le code est dans `youtube.py`, sans dépendance ajoutée.
