# État
Version 1 : pics de volume (filtre actif > P90-20 dB, médiane locale
±2 min, seuil +6 dB), clips de 30 s, h264_amf.
VODtest : au moins 5 bons clips sur 10. Ratés : souffles micro, rien à
l'écran. Silero et passe-haut 150 Hz essayés : non retenus.
Un test échoue (3 pics au lieu de 1).

# Étapes, dans l'ordre
1. VODtest2 : version par défaut. Réussi si au moins 5 bons sur 10.
2. Comprendre le test qui échoue avant de toucher à la règle.
3. README Windows, puis étiqueter la version 1 (tag Git).
4. whisper.cpp (Vulkan), modèle small, sur 30 candidats seulement,
   pas sur toute la VOD. Réussi si le texte est compréhensible.
5. Ollama, petit modèle (~4B) : note les 30 candidats et garde 10.
   Réussi s'il fait mieux que la version 1 sur les deux VOD.
6. Format vertical 9:16, puis sous-titres.
7. Petite interface : regarder, garder ou jeter.
8. Envoi YouTube (privé d'abord), puis TikTok (brouillon en sandbox).

# Règles
Une étape à la fois, avec test et commit. Aucune dépendance CUDA.
Ne modifie jamais les VOD. Aucun secret ni vidéo dans Git.
Ne change pas un test pour le faire passer.
Si une mesure contredit une hypothèse, dis-le.
