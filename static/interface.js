(() => {
  "use strict";

  const application = document.getElementById("application");
  const liste = document.getElementById("liste-clips");
  const lecteur = document.getElementById("lecteur");
  const sousTitres = document.getElementById("sous-titres");
  const titreClip = document.getElementById("titre-clip");
  const compteur = document.getElementById("compteur");
  const message = document.getElementById("message");
  const boutonGarder = document.getElementById("btn-garder");
  const boutonJeter = document.getElementById("btn-jeter");

  const etat = {
    clips: [],
    index: -1,
    cues: [],
    envoiEnCours: false,
  };

  function afficherMessage(texte, estErreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", estErreur);
  }

  function formaterDuree(secondes) {
    const total = Math.max(0, Math.round(secondes));
    const minutes = Math.floor(total / 60);
    const reste = String(total % 60).padStart(2, "0");
    return `${minutes}:${reste}`;
  }

  function nombreTries() {
    return etat.clips.filter((clip) => clip.choix !== null).length;
  }

  function majCompteur(tries, total) {
    compteur.textContent = `${tries}/${total}`;
  }

  function majBoutons() {
    const desactive = etat.envoiEnCours || etat.index < 0;
    boutonGarder.disabled = desactive;
    boutonJeter.disabled = desactive;
  }

  function afficherListe() {
    liste.textContent = "";
    let serieCourante = null;
    etat.clips.forEach((clip, index) => {
      if (clip.serie !== serieCourante) {
        const titre = document.createElement("li");
        titre.className = "serie-titre";
        titre.textContent = clip.serie;
        liste.appendChild(titre);
        serieCourante = clip.serie;
      }

      const element = document.createElement("li");
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.className = "clip-item";
      bouton.dataset.index = String(index);

      const nom = document.createElement("span");
      nom.className = "clip-nom";
      nom.textContent = clip.clip;

      const duree = document.createElement("span");
      duree.className = "clip-duree";
      duree.textContent = formaterDuree(clip.fin - clip.debut);

      const badge = document.createElement("span");
      badge.className = "badge";

      bouton.append(nom, duree, badge);
      bouton.addEventListener("click", () => selectionner(index, false));
      element.appendChild(bouton);
      liste.appendChild(element);
    });
  }

  function majSelectionEtBadges() {
    liste.querySelectorAll(".clip-item").forEach((bouton) => {
      const index = Number(bouton.dataset.index);
      const clip = etat.clips[index];
      const selectionne = index === etat.index;
      bouton.classList.toggle("selectionne", selectionne);
      if (selectionne) {
        bouton.setAttribute("aria-current", "true");
      } else {
        bouton.removeAttribute("aria-current");
      }
      const badge = bouton.querySelector(".badge");
      badge.className = "badge";
      badge.textContent = "";
      if (clip.choix === "garder") {
        badge.classList.add("garder");
        badge.textContent = "gardé";
      } else if (clip.choix === "jeter") {
        badge.classList.add("jeter");
        badge.textContent = "jeté";
      }
    });
  }

  function majSousTitres() {
    const temps = lecteur.currentTime;
    const cue = etat.cues.find(
      (element) => temps >= element.debut && temps < element.fin
    );
    sousTitres.textContent = cue ? cue.texte : "";
    sousTitres.classList.toggle("visible", Boolean(cue));
  }

  async function selectionner(index, lireAutomatiquement) {
    if (index < 0 || index >= etat.clips.length) {
      return;
    }
    etat.index = index;
    const clip = etat.clips[index];
    titreClip.textContent = `${clip.serie} · ${clip.clip} (${formaterDuree(
      clip.fin - clip.debut
    )})`;
    etat.cues = [];
    sousTitres.textContent = "";
    sousTitres.classList.remove("visible");
    lecteur.src = clip.video_url;
    lecteur.load();
    majSelectionEtBadges();
    majBoutons();

    if (lireAutomatiquement) {
      const lecture = lecteur.play();
      if (lecture && typeof lecture.catch === "function") {
        lecture.catch(() => {
          afficherMessage(
            "Lecture automatique bloquée : appuie sur Play pour lancer le clip."
          );
        });
      }
    }

    try {
      const reponse = await fetch(clip.sous_titres_url);
      if (!reponse.ok || etat.index !== index) {
        return;
      }
      const donnees = await reponse.json();
      if (etat.index !== index) {
        return;
      }
      etat.cues = Array.isArray(donnees.cues) ? donnees.cues : [];
      majSousTitres();
    } catch (erreur) {
      if (etat.index === index) {
        etat.cues = [];
      }
    }
  }

  function prochainNonTrie() {
    const total = etat.clips.length;
    for (let pas = 1; pas < total; pas += 1) {
      const index = (etat.index + pas) % total;
      if (etat.clips[index].choix === null) {
        return index;
      }
    }
    return -1;
  }

  async function choisir(choix) {
    if (etat.envoiEnCours || etat.index < 0) {
      return;
    }
    const clip = etat.clips[etat.index];
    etat.envoiEnCours = true;
    majBoutons();
    try {
      const reponse = await fetch(application.dataset.choixUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          vod: clip.vod,
          debut: clip.debut,
          fin: clip.fin,
          choix,
        }),
      });
      if (!reponse.ok) {
        throw new Error(`HTTP ${reponse.status}`);
      }
      const donnees = await reponse.json();
      clip.choix = donnees.choix;
      majCompteur(donnees.tries, donnees.total);
      const suivant = prochainNonTrie();
      if (suivant >= 0) {
        afficherMessage(choix === "garder" ? "Gardé." : "Jeté.");
        await selectionner(suivant, true);
      } else {
        majSelectionEtBadges();
        afficherMessage(
          `Tous les clips sont triés (${donnees.tries}/${donnees.total}).`
        );
      }
    } catch (erreur) {
      afficherMessage("Erreur : choix non enregistré.", true);
    } finally {
      etat.envoiEnCours = false;
      majBoutons();
    }
  }

  async function chargerClips() {
    const reponse = await fetch(application.dataset.clipsUrl);
    if (!reponse.ok) {
      throw new Error(`HTTP ${reponse.status}`);
    }
    const donnees = await reponse.json();
    etat.clips = Array.isArray(donnees.clips) ? donnees.clips : [];
    afficherListe();
    majCompteur(nombreTries(), etat.clips.length);
    if (etat.clips.length > 0) {
      const premierNonTrie = etat.clips.findIndex(
        (clip) => clip.choix === null
      );
      await selectionner(premierNonTrie >= 0 ? premierNonTrie : 0, false);
    } else {
      afficherMessage("Aucun clip trouvé dans le dossier clips.");
    }
  }

  lecteur.addEventListener("timeupdate", majSousTitres);
  lecteur.addEventListener("seeked", majSousTitres);
  lecteur.addEventListener("loadedmetadata", majSousTitres);
  boutonGarder.addEventListener("click", () => choisir("garder"));
  boutonJeter.addEventListener("click", () => choisir("jeter"));

  document.addEventListener("keydown", (evenement) => {
    if (
      evenement.repeat ||
      evenement.ctrlKey ||
      evenement.metaKey ||
      evenement.altKey
    ) {
      return;
    }
    const cible = evenement.target;
    if (
      cible &&
      (cible.tagName === "INPUT" ||
        cible.tagName === "TEXTAREA" ||
        cible.tagName === "SELECT" ||
        cible.isContentEditable)
    ) {
      return;
    }
    const touche = evenement.key.toLowerCase();
    if (touche === "g") {
      evenement.preventDefault();
      choisir("garder");
    } else if (touche === "j") {
      evenement.preventDefault();
      choisir("jeter");
    }
  });

  chargerClips().catch(() => {
    afficherMessage("Impossible de charger les clips.", true);
  });
})();
