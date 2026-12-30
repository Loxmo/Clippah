(() => {
  "use strict";

  const application = document.getElementById("application");
  const liste = document.getElementById("liste-clips");
  const zoneVideo = document.getElementById("zone-video");
  const lecteur = document.getElementById("lecteur");
  const sousTitres = document.getElementById("sous-titres");
  const titreClip = document.getElementById("titre-clip");
  const sousTitreClip = document.getElementById("sous-titre-clip");
  const tuileClip = document.getElementById("tuile-clip");
  const compteur = document.getElementById("compteur");
  const progressionTri = document.getElementById("progression-tri");
  const barreProgression = document.getElementById("barre-progression-remplie");
  const message = document.getElementById("message");
  const boutonGarder = document.getElementById("btn-garder");
  const boutonJeter = document.getElementById("btn-jeter");
  const boutonAnnuler = document.getElementById("btn-annuler-choix");
  const boutonAgrandir = document.getElementById("btn-agrandir");
  const selectVitesse = document.getElementById("vitesse");
  const casePresPic = document.getElementById("pres-pic");

  const boutonRelire = document.getElementById("btn-relire");
  const caseRaccourcis = document.getElementById("raccourcis");
  const alerteMusique = document.getElementById("alerte-musique");

  const CLE_VITESSE = "tri-clips.vitesse";
  const CLE_PRES_PIC = "tri-clips.pres-pic";
  const CLE_RACCOURCIS = "tri-clips.raccourcis";
  const VITESSES = [1, 1.5, 2];
  const AVANT_PIC = 5;
  const RATIO_PIC = 2 / 3;
  const NOMBRE_TEINTES = 5;

  const etat = {
    clips: [],
    index: -1,
    cues: [],
    envoiEnCours: false,
    // Choix faits depuis l'ouverture de la page, pour pouvoir les annuler.
    historique: [],
    vitesse: 1,
    presPic: true,
    // Une seule lettre suffit à trier : il faut pouvoir couper ces raccourcis.
    raccourcis: true,
  };

  function lireMemoire(cle) {
    try {
      return window.localStorage.getItem(cle);
    } catch (erreur) {
      return null;
    }
  }

  function ecrireMemoire(cle, valeur) {
    try {
      window.localStorage.setItem(cle, valeur);
    } catch (erreur) {
      // Le stockage local indisponible ne bloque pas la lecture.
    }
  }

  function chargerPreferences() {
    const vitesse = Number(lireMemoire(CLE_VITESSE));
    if (VITESSES.includes(vitesse)) {
      etat.vitesse = vitesse;
    }
    const presPic = lireMemoire(CLE_PRES_PIC);
    if (presPic === "0" || presPic === "false") {
      etat.presPic = false;
    }
    selectVitesse.value = String(etat.vitesse);
    casePresPic.checked = etat.presPic;
    etat.raccourcis = lireMemoire(CLE_RACCOURCIS) !== "0";
    majRaccourcis();
    lecteur.playbackRate = etat.vitesse;
  }

  function majRaccourcis() {
    caseRaccourcis.checked = etat.raccourcis;
    application.classList.toggle("sans-raccourcis", !etat.raccourcis);
    boutonRelire.textContent = etat.raccourcis
      ? "R : relire depuis le début"
      : "Relire depuis le début";
  }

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

  function nomLisible(clip) {
    return clip.clip.replace(/^clip_/, "Clip ");
  }

  function initiale(clip) {
    // Le jour distingue mieux deux « VOD du … » que la même lettre V.
    const jour = clip.vod_nom.match(/^VOD du (\d+)/);
    return jour ? jour[1] : clip.vod_nom.charAt(0).toUpperCase();
  }

  // Une couleur par VOD, dans l'ordre d'apparition (purement visuel).
  function teinte(clip) {
    const vods = [...new Set(etat.clips.map((element) => element.vod))];
    return String((vods.indexOf(clip.vod) % NOMBRE_TEINTES) + 1);
  }

  function positionDepart(clip) {
    const duree = Math.max(0, clip.fin - clip.debut);
    if (!etat.presPic) {
      return 0;
    }
    const pic = Number.isFinite(clip.pic)
      ? clip.pic
      : clip.debut + duree * RATIO_PIC;
    const cible = pic - clip.debut - AVANT_PIC;
    return Math.min(Math.max(0, cible), Math.max(0, duree - 0.05));
  }

  function nombreTries() {
    return etat.clips.filter((clip) => clip.choix !== null).length;
  }

  function majCompteur(tries, total) {
    compteur.textContent = `${tries}/${total}`;
    const pourcentage =
      total > 0 ? Math.round((tries / total) * 100) : 0;
    if (barreProgression) {
      barreProgression.style.width = `${pourcentage}%`;
    }
    if (progressionTri) {
      progressionTri.setAttribute("aria-valuemax", String(total));
      progressionTri.setAttribute("aria-valuenow", String(tries));
      progressionTri.setAttribute(
        "aria-valuetext",
        `${tries} clip(s) trié(s) sur ${total}`
      );
    }
  }

  function majBoutons() {
    const desactive = etat.envoiEnCours || etat.index < 0;
    boutonGarder.disabled = desactive;
    boutonJeter.disabled = desactive;
    boutonAnnuler.disabled = etat.envoiEnCours || etat.historique.length === 0;
  }

  function afficherListe() {
    liste.textContent = "";
    let serieCourante = null;
    let clipsSerie = null;
    etat.clips.forEach((clip, index) => {
      if (clip.serie !== serieCourante) {
        const tuile = document.createElement("span");
        tuile.className = "tuile";
        tuile.dataset.teinte = teinte(clip);
        tuile.textContent = initiale(clip);
        tuile.setAttribute("aria-hidden", "true");
        clipsSerie = window.ListeVod.ajouter(liste, clip, tuile);
        serieCourante = clip.serie;
      }

      const element = document.createElement("li");
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.className = "clip-item";
      bouton.dataset.index = String(index);

      const nom = document.createElement("span");
      nom.className = "clip-nom";
      const numero = document.createElement("span");
      numero.className = "clip-numero";
      numero.textContent = clip.clip.replace(/^clip_/, "");
      nom.append(numero, clip.phrase || "Sans paroles");
      bouton.title = `${nomLisible(clip)}, ${window.ListeVod.lieu(clip)} : ${clip.phrase || "sans paroles"}`;

      const badge = document.createElement("span");
      badge.className = "badge a-trier";
      badge.textContent = "• à trier";

      bouton.append(nom, badge);
      bouton.addEventListener("click", () => selectionner(index, false));
      element.appendChild(bouton);
      clipsSerie.appendChild(element);
    });
  }

  function montrerDansListe(bouton) {
    if (bouton.offsetParent === null) {
      return; // Sa VOD est repliée.
    }
    const haut = bouton.offsetTop - liste.offsetTop;
    const bas = haut + bouton.offsetHeight - liste.clientHeight;
    if (liste.scrollTop > haut || liste.scrollTop < bas) {
      liste.scrollTop = haut - liste.clientHeight / 2;
    }
  }

  function majSelectionEtBadges() {
    window.ListeVod.montrer(liste, etat.clips[etat.index].serie);
    window.ListeVod.compter(liste, etat.clips, (clips) => {
      const restants = clips.filter((clip) => clip.choix === null).length;
      return restants > 0 ? `${restants} à trier` : "✓";
    });
    liste.querySelectorAll(".clip-item").forEach((bouton) => {
      const index = Number(bouton.dataset.index);
      const clip = etat.clips[index];
      const selectionne = index === etat.index;
      bouton.classList.toggle("selectionne", selectionne);
      if (selectionne) {
        bouton.setAttribute("aria-current", "true");
        montrerDansListe(bouton);
      } else {
        bouton.removeAttribute("aria-current");
      }
      const badge = bouton.querySelector(".badge");
      badge.className = "badge";
      if (clip.choix === "garder") {
        badge.classList.add("garder");
        badge.textContent = "✓ gardé";
      } else if (clip.choix === "jeter") {
        badge.classList.add("jeter");
        badge.textContent = "✕ jeté";
      } else {
        badge.classList.add("a-trier");
        badge.textContent = "• à trier";
      }
    });
  }

  function majMusique() {
    liste.querySelectorAll(".clip-item").forEach((bouton) => {
      window.Musique.marquer(bouton, etat.clips[Number(bouton.dataset.index)].cle);
    });
    const clip = etat.clips[etat.index];
    if (clip) {
      window.Musique.detailler(alerteMusique, clip.cle, (debut) => {
        lecteur.currentTime = debut;
        lireClip();
      });
    }
  }

  function majSousTitres() {
    const temps = lecteur.currentTime;
    const cue = etat.cues.find(
      (element) => temps >= element.debut && temps < element.fin
    );
    sousTitres.textContent = cue ? cue.texte : "";
    sousTitres.classList.toggle("visible", Boolean(cue));
  }

  function appliquerPositionInitiale() {
    const clip = etat.clips[etat.index];
    if (!clip) {
      return;
    }
    lecteur.playbackRate = etat.vitesse;
    const dureeMedia =
      Number.isFinite(lecteur.duration) && lecteur.duration > 0
        ? lecteur.duration
        : Math.max(0, clip.fin - clip.debut);
    const cible = Math.min(
      positionDepart(clip),
      Math.max(0, dureeMedia - 0.05)
    );
    if (cible > 0) {
      lecteur.currentTime = cible;
    }
    majSousTitres();
  }

  function lireClip() {
    const lecture = lecteur.play();
    if (lecture && typeof lecture.catch === "function") {
      lecture.catch((erreur) => {
        // Changer de clip interrompt la lecture : ce n'est pas un blocage.
        if (erreur.name === "NotAllowedError") {
          afficherMessage(
            "Lecture automatique bloquée : appuie sur Play pour lancer le clip."
          );
        } else if (erreur.name !== "AbortError") {
          afficherMessage("Ce clip ne peut pas être lu.", true);
        }
      });
    }
  }

  function estPleinEcran() {
    return document.fullscreenElement === zoneVideo;
  }

  function majBoutonAgrandir() {
    const actif = estPleinEcran();
    boutonAgrandir.setAttribute("aria-pressed", actif ? "true" : "false");
    boutonAgrandir.classList.toggle("actif", actif);
  }

  function entrerPleinEcran() {
    const demande =
      zoneVideo.requestFullscreen || zoneVideo.webkitRequestFullscreen;
    if (!demande) {
      afficherMessage("Plein écran indisponible dans ce navigateur.", true);
      return;
    }
    try {
      const resultat = demande.call(zoneVideo);
      if (resultat && typeof resultat.catch === "function") {
        resultat.catch(() => {
          afficherMessage("Plein écran refusé par le navigateur.", true);
        });
      }
    } catch (erreur) {
      afficherMessage("Plein écran refusé par le navigateur.", true);
    }
  }

  function quitterPleinEcran() {
    if (!estPleinEcran() && !document.fullscreenElement) {
      return;
    }
    const sortie = document.exitFullscreen || document.webkitExitFullscreen;
    if (!sortie) {
      return;
    }
    try {
      const resultat = sortie.call(document);
      if (resultat && typeof resultat.catch === "function") {
        resultat.catch(() => {});
      }
    } catch (erreur) {
      // Le navigateur peut déjà avoir quitté le plein écran.
    }
  }

  function basculerPleinEcran() {
    if (estPleinEcran()) {
      quitterPleinEcran();
    } else {
      entrerPleinEcran();
    }
  }

  function relireDepuisDebut() {
    if (etat.index < 0) {
      return;
    }
    if (lecteur.readyState >= 1) {
      lecteur.currentTime = 0;
    }
    majSousTitres();
    lireClip();
  }

  async function selectionner(index, lireAutomatiquement) {
    if (index < 0 || index >= etat.clips.length) {
      return;
    }
    etat.index = index;
    const clip = etat.clips[index];
    titreClip.textContent = nomLisible(clip);
    sousTitreClip.textContent = `${clip.vod_nom}, ${window.ListeVod.lieu(clip)}, durée ${formaterDuree(
      clip.fin - clip.debut
    )}`;
    tuileClip.dataset.teinte = teinte(clip);
    tuileClip.textContent = initiale(clip);
    etat.cues = [];
    sousTitres.textContent = "";
    sousTitres.classList.remove("visible");
    lecteur.src = clip.video_url;
    lecteur.playbackRate = etat.vitesse;
    lecteur.load();
    majSelectionEtBadges();
    majMusique();
    majBoutons();

    if (lireAutomatiquement) {
      lireClip();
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

  // Un choix vide (null) remet le clip à trier.
  async function envoyerChoix(clip, choix) {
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
    return donnees;
  }

  async function choisir(choix) {
    if (etat.envoiEnCours || etat.index < 0) {
      return;
    }
    const index = etat.index;
    const clip = etat.clips[index];
    const avant = clip.choix;
    etat.envoiEnCours = true;
    majBoutons();
    try {
      const donnees = await envoyerChoix(clip, choix);
      etat.historique.push({ index, avant });
      const suivant = prochainNonTrie();
      if (suivant >= 0) {
        afficherMessage(
          `${nomLisible(clip)} ${choix === "garder" ? "gardé" : "jeté"}.`
        );
        await selectionner(suivant, true);
      } else {
        majSelectionEtBadges();
        afficherMessage(
          `Tous les clips sont triés (${donnees.tries}/${donnees.total}). `
        );
        const suite = document.createElement("a");
        suite.href = application.dataset.exportUrl;
        suite.textContent = "Passer à Export";
        message.append(suite);
      }
    } catch (erreur) {
      afficherMessage("Erreur : choix non enregistré.", true);
    } finally {
      etat.envoiEnCours = false;
      majBoutons();
    }
  }

  async function annulerChoix() {
    if (etat.envoiEnCours || etat.historique.length === 0) {
      return;
    }
    const { index, avant } = etat.historique[etat.historique.length - 1];
    const clip = etat.clips[index];
    etat.envoiEnCours = true;
    majBoutons();
    try {
      await envoyerChoix(clip, avant);
      etat.historique.pop();
      afficherMessage(`Choix annulé pour ${nomLisible(clip)}.`);
      await selectionner(index, true);
    } catch (erreur) {
      afficherMessage("Erreur : choix non annulé.", true);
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
      window.Musique.suivre(application.dataset.musiqueUrl, majMusique);
      await selectionner(premierNonTrie >= 0 ? premierNonTrie : 0, false);
    } else {
      afficherMessage("Aucun clip trouvé dans le dossier clips.");
    }
  }

  chargerPreferences();

  lecteur.addEventListener("loadedmetadata", appliquerPositionInitiale);
  lecteur.addEventListener("timeupdate", majSousTitres);
  lecteur.addEventListener("seeked", majSousTitres);
  lecteur.addEventListener("dblclick", (evenement) => {
    evenement.preventDefault();
    basculerPleinEcran();
  });
  boutonGarder.addEventListener("click", () => choisir("garder"));
  boutonJeter.addEventListener("click", () => choisir("jeter"));
  boutonAnnuler.addEventListener("click", annulerChoix);
  boutonAgrandir.addEventListener("click", basculerPleinEcran);
  boutonRelire.addEventListener("click", relireDepuisDebut);
  document.addEventListener("fullscreenchange", majBoutonAgrandir);
  document.addEventListener("webkitfullscreenchange", majBoutonAgrandir);

  // Après un clic, G et J remarchent tout de suite ; au clavier, on garde sa place.
  function rendreClavier(champ) {
    if (!champ.matches(":focus-visible")) {
      champ.blur();
    }
  }

  selectVitesse.addEventListener("change", () => {
    const valeur = Number(selectVitesse.value);
    if (!VITESSES.includes(valeur)) {
      return;
    }
    etat.vitesse = valeur;
    lecteur.playbackRate = valeur;
    ecrireMemoire(CLE_VITESSE, String(valeur));
    rendreClavier(selectVitesse);
  });

  casePresPic.addEventListener("change", () => {
    etat.presPic = casePresPic.checked;
    ecrireMemoire(CLE_PRES_PIC, etat.presPic ? "1" : "0");
    rendreClavier(casePresPic);
  });

  caseRaccourcis.addEventListener("change", () => {
    etat.raccourcis = caseRaccourcis.checked;
    ecrireMemoire(CLE_RACCOURCIS, etat.raccourcis ? "1" : "0");
    majRaccourcis();
  });

  document.addEventListener("keydown", (evenement) => {
    if (
      evenement.repeat ||
      evenement.ctrlKey ||
      evenement.metaKey ||
      evenement.altKey
    ) {
      return;
    }
    const touche = evenement.key.toLowerCase();
    if (touche === "escape") {
      if (estPleinEcran()) {
        evenement.preventDefault();
        quitterPleinEcran();
      }
      return;
    }
    const cible = evenement.target;
    if (
      cible &&
      ((cible.tagName === "INPUT" && cible.type !== "checkbox") ||
        cible.tagName === "TEXTAREA" ||
        cible.tagName === "SELECT" ||
        cible.isContentEditable)
    ) {
      return;
    }
    if (!etat.raccourcis) {
      return;
    }
    if (touche === "f") {
      evenement.preventDefault();
      basculerPleinEcran();
    } else if (touche === "g") {
      evenement.preventDefault();
      choisir("garder");
    } else if (touche === "j") {
      evenement.preventDefault();
      choisir("jeter");
    } else if (touche === "a") {
      evenement.preventDefault();
      annulerChoix();
    } else if (touche === "r") {
      evenement.preventDefault();
      relireDepuisDebut();
    }
  });

  chargerClips().catch(() => {
    afficherMessage("Impossible de charger les clips.", true);
  });
})();
