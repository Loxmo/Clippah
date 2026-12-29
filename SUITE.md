# État
Version 1 : pics de volume (filtre souffle actif, seuil +6 dB sur médiane
locale ±2 min), clips de 30 s, h264_amf.
30 candidats filtrés validés bons dans evaluation.csv (vod1, vod2/standard,
vod2/reparti). Ratés initiaux : souffles micro, rien à l'écran. Silero,
passe-haut 150 Hz et le modèle whisper small ne sont pas retenus.
Un test échoue (3 pics au lieu de 1), documenté dans docs/technique.md.
Transcriptions faites avec whisper.cpp Vulkan et large-v3-turbo, sous-titres
ajustés (2 lignes de 42 caractères max) et rangés par clip dans clips/.
Choix selon le volume et l'accroche du texte (accroche.py), désactivé par défaut
(case à cocher dans Nouvelle VOD ou Paramètres) : 34 clips gardés sur 40
contre 31 au volume seul, sur 4 VOD, dont
une seule (Satisfactory, 9 contre 8) est un vrai test. La version de clips.py
donne 33 ou 34 sur 40, sans gain sur Satisfactory : à confirmer sur de
nouvelles VOD. Noter des images n'a rien apporté.
Grille complète de outils/notation.py mise en pause (le code est conservé) : elle n'a
pas fait mieux que le hasard contre les choix manuels de l'utilisateur, et
ces choix dépendent d'actions visibles à l'écran (le texte transcrit seul ne
suffit pas).

# Étapes, dans l'ordre
1. VODtest2 : version par défaut. Réussi si au moins 5 bons sur 10. (fait)
2. Comprendre le test qui échoue avant de toucher à la règle. (fait)
3. README Windows, puis étiqueter la version 1 (tag Git). (fait)
4. whisper.cpp (Vulkan), large-v3-turbo, sur 30 candidats seulement,
   pas sur toute la VOD. Réussi si le texte est compréhensible. (fait)
5. Ollama, petit modèle (~4B) : note les 30 candidats et garde 10.
   Réussi s'il fait mieux que la version 1 sur les deux VOD.
   (en pause : pas mieux que le hasard contre les choix manuels, qui
   dépendent d'actions visibles à l'écran ; code conservé)
6. Format vertical 9:16, puis sous-titres.
7. Petite interface : regarder, garder ou jeter. (fait)
8. Envoi YouTube (privé d'abord), puis TikTok (brouillon en sandbox).
   Connexion à la chaîne (youtube.py). (fait)
   Envoi en privé depuis Export (envoi_youtube.py). (fait)
   File d'attente avec sortie automatique (file_attente.py). (fait, à essayer
   sur la vraie chaîne)
   Titres et description proposés par Ollama (titres_ia.py) ; à juger à l'usage.

# Règles
Une étape à la fois, avec test et commit. Aucune dépendance CUDA.
Ne modifie jamais les VOD. Aucun secret ni vidéo dans Git.
Ne change pas un test pour le faire passer.
Si une mesure contredit une hypothèse, dis-le.
