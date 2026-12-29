/* Éditeur de l'intro, de l'outro et de la miniature. Dessine comme ecran_best_of.py : les deux
   doivent changer ensemble. */
(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("best-of");
  const scene = element("scene");
  const fondImage = element("fond-image");
  const fondVideo = element("fond-video");
  const son = element("ecran-son");
  const position = element("ecran-position");
  const LARGEUR = 1920;
  const HAUTEUR = 1080;
  const HAUTEUR_LIGNE = 1.21; // de toutes les polices, comme dans l'export des clips
  const ARRIVEE = 0.4;
  const DEPART = 0.3;
  const DISTANCE = 160;
  const ZOOM = 0.6;
  const FLOU = 40;
  const FONDU_NOIR = 0.5;
  const LOGO_FORME = 1.875;
  const DUREE_ELEMENT = 0.2;
  const AIMANT = 0.012;
  const ELEMENTS_MAX = 12;
  const ARTICLES = { intro: "l'intro", outro: "l'outro", miniature: "la miniature" };
  const LIBELLES = { texte: "Texte", logo: "Logo", image: "Image" };

  let nom = ""; // « intro », « outro », « miniature » ou rien
  const fixe = () => nom === "miniature"; // ni durée, ni animation, ni son
  let ecrans = {};
  let ecran = null;
  let choisi = null;
  let instant = 0;
  let lecture = null; // heure de départ, pendant la lecture
  let historiques = {};
  let attente = null; // envoi programmé
  let musiques = [];

  const copie = (objet) => JSON.parse(JSON.stringify(objet));
  const elementChoisi = () => ecran?.elements.find((autre) => autre.id === choisi);
  const borner = (valeur, mini, maxi) => Math.min(Math.max(valeur, mini), maxi);
  const arrondir = (valeur, pas = 0.001) => Math.round(valeur / pas) * pas;
  const nouvelId = () => `e${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

  function dire(texte, erreur = false) {
    element("ecran-message").textContent = texte;
    element("ecran-message").classList.toggle("erreur", erreur);
  }

  /* Enregistrement : juste après le dernier changement */

  function envoyer() {
    if (!attente) {
      return;
    }
    window.clearTimeout(attente.minuteur);
    const { nom: partie } = attente;
    attente = null;
    window.bestOf.regler(partie, copie(ecrans[partie]));
  }

  function programmer() {
    window.clearTimeout(attente?.minuteur);
    attente = { nom, minuteur: window.setTimeout(envoyer, 500) };
  }

  // La fenêtre se ferme : le changement en attente part tout de suite, et quitter un
  // champ de texte enregistre ce qui y est écrit.
  window.addEventListener("beforeunload", () => {
    document.activeElement?.blur();
    envoyer();
  });

  let derniereCle = "";
  let derniereDate = 0;

  // Une suite de petits changements du même réglage s'annule d'un coup.
  function retenir(cle = "") {
    const maintenant = Date.now();
    if (!cle || cle !== derniereCle || maintenant - derniereDate > 1500) {
      historiques[nom].push(copie(ecran));
    }
    derniereCle = cle;
    derniereDate = maintenant;
  }

  function changer(action, cle = "") {
    retenir(cle);
    action();
    afficher();
    programmer();
  }

  /* Dessin */

  function progression(objet, t) {
    const moitie = (objet.fin - objet.debut) / 2;
    const arrivee = borner((t - objet.debut) / Math.min(ARRIVEE, moitie), 0, 1);
    const depart = borner((objet.fin - t) / Math.min(DEPART, moitie), 0, 1);
    return { arrivee, opacite: objet.animation === "aucune" ? 1 : Math.min(arrivee, depart) };
  }

  function placer(boite, objet, echelle) {
    const visible = instant >= objet.debut && instant < objet.fin;
    let { arrivee, opacite } = progression(objet, instant);
    if (lecture === null && objet.id === choisi && (!visible || opacite < 0.35)) {
      // L'élément choisi reste visible pour pouvoir le placer.
      arrivee = 1;
      opacite = visible ? 1 : 0.35;
    } else if (!visible || (lecture !== null && boite.classList.contains("vide"))) {
      opacite = 0;
    }
    const reste = 1 - arrivee;
    const dx = objet.animation === "glisse" ? -DISTANCE * reste : 0;
    const dy = objet.animation === "monte" ? DISTANCE * reste : 0;
    const zoom = objet.animation === "zoom" ? ZOOM + (1 - ZOOM) * arrivee : 1;
    boite.style.left = `${(objet.x * LARGEUR + dx) * echelle}px`;
    boite.style.top = `${(objet.y * HAUTEUR + dy) * echelle}px`;
    boite.style.opacity = opacite;
    boite.style.transform = `translate(-50%, -50%) scale(${zoom})`;
    boite.style.pointerEvents = opacite ? "auto" : "none";
  }

  function dessiner() {
    if (!ecran) {
      return;
    }
    const echelle = scene.clientWidth / LARGEUR;
    ecran.elements.forEach((objet) => {
      const boite = element("scene-elements").querySelector(`[data-id="${objet.id}"]`);
      if (boite) {
        placer(boite, objet, echelle);
      }
    });
    const noir = nom === "intro" ? 1 - instant / FONDU_NOIR : 1 - (ecran.duree - instant) / FONDU_NOIR;
    element("scene-noir").style.opacity = ecran.fondu_noir && lecture !== null ? borner(noir, 0, 1) : 0;
    if (fixe()) {
      return;
    }
    position.value = instant;
    if (lecture === null) {
      position.setAttribute("aria-valuetext", `${instant.toFixed(1).replace(".", ",")} s`);
    }
    element("ecran-temps").textContent =
      `${instant.toFixed(1).replace(".", ",")} / ${ecran.duree.toFixed(1).replace(".", ",")} s`;
  }

  function habiller(boite, objet, echelle) {
    boite.classList.toggle("choisi", objet.id === choisi);
    boite.classList.toggle("vide", false);
    const contenu = boite.firstChild;
    if (objet.type === "texte") {
      const bord = { contour: 0.07, bande: 0.2, simple: 0 }[objet.style] * objet.taille * echelle;
      contenu.textContent = objet.texte.trim() || "Ton texte";
      boite.classList.toggle("vide", !objet.texte.trim());
      contenu.className = `scene-texte ${objet.style}`;
      contenu.style.fontSize = `${(objet.taille / HAUTEUR_LIGNE) * echelle}px`;
      contenu.style.fontFamily = `"police-${objet.police}"`;
      contenu.style.color = objet.couleur;
      contenu.style.webkitTextStroke = objet.style === "contour" ? `${bord * 2}px ${objet.couleur2}` : "";
      contenu.style.background = objet.style === "bande" ? objet.couleur2 : "";
      contenu.style.padding = objet.style === "bande" ? `${bord}px` : "";
      return;
    }
    const url =
      objet.type === "logo"
        ? window.bestOf.etat().logo && page.dataset.logoUrl
        : `${page.dataset.mediaImageUrl}${objet.image}`;
    if (!url) {
      contenu.removeAttribute("src");
      boite.classList.add("vide");
      return;
    }
    if (contenu.getAttribute("src") !== url) {
      contenu.src = url;
    }
    contenu.alt = LIBELLES[objet.type];
    const forme = contenu.naturalWidth / contenu.naturalHeight || 1;
    const hauteur = Math.min(objet.taille, (objet.taille * LOGO_FORME) / forme) * echelle;
    contenu.style.height = `${hauteur}px`;
    contenu.style.width = `${hauteur * forme}px`;
  }

  function afficherElements() {
    const conteneur = element("scene-elements");
    const echelle = scene.clientWidth / LARGEUR;
    const boites = new Map([...conteneur.children].map((boite) => [boite.dataset.id, boite]));
    const voulues = ecran.elements.map((objet) => {
      let boite = boites.get(objet.id);
      if (!boite || boite.dataset.type !== objet.type) {
        boite = document.createElement("div");
        boite.className = "scene-element";
        boite.dataset.id = objet.id;
        boite.dataset.type = objet.type;
        const contenu = document.createElement(objet.type === "texte" ? "span" : "img");
        contenu.draggable = false;
        contenu.addEventListener("load", afficherSiOuvert);
        const poignee = document.createElement("span");
        poignee.className = "poignee";
        poignee.title = "Changer la taille";
        boite.append(contenu, poignee);
        boite.addEventListener("pointerdown", (evenement) => saisir(evenement, boite.dataset.id));
      }
      habiller(boite, objet, echelle);
      return boite;
    });
    // Ne rien déplacer pendant un glissement : la souris serait lâchée.
    if (voulues.length !== conteneur.children.length || voulues.some((b, rang) => conteneur.children[rang] !== b)) {
      conteneur.replaceChildren(...voulues);
    }
  }

  // La miniature montre la VOD elle-même, arrêtée sur l'image choisie.
  function afficherImageVod(fond) {
    fondImage.hidden = fond.type !== "image";
    fondImage.style.objectFit = "cover";
    const image = `${page.dataset.mediaImageUrl}${fond.image}`;
    if (fond.type === "image" && fondImage.getAttribute("src") !== image) {
      fondImage.src = image;
    }
    const url = window.bestOf.etat().video_url;
    fondVideo.hidden = fond.type !== "vod";
    fondVideo.muted = true;
    if (fondVideo.getAttribute("src") !== url) {
      fondVideo.src = url;
    }
    // Avant le chargement, le navigateur garde ce moment comme départ.
    if (Math.abs(fondVideo.currentTime - fond.instant) > 0.001) {
      fondVideo.currentTime = fond.instant;
    }
  }

  const milieu = (passage) => arrondir((passage.debut + passage.fin) / 2, 0.01);

  // Passage où se trouve l'image choisie, même s'il a été retiré depuis.
  function passageImage() {
    const { instant: choisie } = ecran.fond;
    const etat = window.bestOf.etat();
    return (
      etat.passages.find(({ debut, fin }) => choisie >= debut && choisie <= fin) || {
        debut: Math.max(0, choisie - 15),
        fin: Math.min(etat.duree_vod, choisie + 15),
      }
    );
  }

  function afficherImagesPassages() {
    const conteneur = element("images-passages");
    const { passages } = window.bestOf.etat();
    const cle = `${window.bestOf.url()} ${passages.map(milieu)}`;
    if (conteneur.dataset.cle !== cle) {
      conteneur.dataset.cle = cle;
      conteneur.replaceChildren(
        ...passages.map((passage, rang) => {
          const bouton = document.createElement("button");
          bouton.type = "button";
          bouton.dataset.id = passage.id;
          bouton.setAttribute("aria-label", `Image du passage ${rang + 1}`);
          const image = document.createElement("img");
          image.loading = "lazy";
          image.alt = "";
          image.src = `${window.bestOf.url()}/image?instant=${milieu(passage)}`;
          bouton.append(image);
          bouton.addEventListener("click", () => changer(() => {
            Object.assign(ecran.fond, { type: "vod", instant: milieu(passage) });
          }));
          return bouton;
        })
      );
    }
    const actuel = ecran.fond.type === "vod" && passageImage().id;
    [...conteneur.children].forEach((bouton) => {
      bouton.setAttribute("aria-pressed", String(bouton.dataset.id === actuel));
    });
  }

  function afficherFond() {
    const { fond } = ecran;
    const echelle = scene.clientWidth / LARGEUR;
    const etat = window.bestOf.etat();
    const couche = element("scene-fond");
    couche.style.background = fond.type === "couleur" ? fond.couleur : "#000000";
    couche.style.filter =
      fond.type === "couleur"
        ? ""
        : `${fond.flou ? `blur(${FLOU * echelle}px) ` : ""}brightness(${1 - fond.sombre})`;
    // Sans cela, le flou laisserait un bord noir.
    couche.style.transform = fond.type !== "couleur" && fond.flou ? "scale(1.06)" : "";
    if (fixe()) {
      afficherImageVod(fond);
      return;
    }
    fondVideo.muted = false;
    const premier = etat.passages[0];
    const dernier = etat.passages[etat.passages.length - 1];
    const base = `${window.bestOf.url()}/ecran/${nom}`;
    const image = {
      vod: `${base}/image?v=${nom === "intro" ? premier.debut : dernier.fin}`,
      image: fond.image && `${page.dataset.mediaImageUrl}${fond.image}`,
    }[fond.type];
    fondImage.hidden = !image;
    fondImage.style.objectFit = fond.type === "image" ? "cover" : "contain";
    if (image && fondImage.getAttribute("src") !== image) {
      fondImage.src = image;
    }
    const enregistre = etat.montage[nom].fond.chemin;
    const videoUrl =
      fond.type === "video" && fond.chemin && enregistre === fond.chemin
        ? `${base}/video?v=${encodeURIComponent(fond.chemin)}`
        : "";
    fondVideo.hidden = !videoUrl;
    fondVideo.volume = fond.volume;
    if (!videoUrl) {
      fondVideo.removeAttribute("src");
    } else if (fondVideo.getAttribute("src") !== videoUrl) {
      fondVideo.src = videoUrl;
    }
    const musique = ecran.musique ? `${page.dataset.mediaMusiqueUrl}${encodeURIComponent(ecran.musique)}` : "";
    son.volume = ecran.volume;
    if (!musique) {
      son.removeAttribute("src");
    } else if (son.getAttribute("src") !== musique) {
      son.src = musique;
    }
  }

  function afficherPistes() {
    const conteneur = element("pistes-elements");
    conteneur.replaceChildren(
      ...ecran.elements.map((objet) => {
        const ligne = document.createElement("div");
        ligne.className = "piste-element";
        const libelle = document.createElement("button");
        libelle.type = "button";
        libelle.textContent = objet.type === "texte" ? objet.texte.trim() || "Texte" : LIBELLES[objet.type];
        libelle.setAttribute("aria-pressed", String(objet.id === choisi));
        libelle.addEventListener("click", () => {
          const rang = ecran.elements.indexOf(objet);
          choisir(objet.id);
          // La liste vient d'être redessinée.
          conteneur.children[rang].querySelector("button").focus();
        });
        const rail = document.createElement("div");
        rail.className = "piste-rail";
        rail.hidden = fixe();
        const barre = document.createElement("div");
        barre.className = "piste-barre";
        barre.classList.toggle("choisi", objet.id === choisi);
        barre.style.left = `${(objet.debut / ecran.duree) * 100}%`;
        barre.style.width = `${((objet.fin - objet.debut) / ecran.duree) * 100}%`;
        barre.title = `De ${objet.debut.toFixed(1)} s à ${objet.fin.toFixed(1)} s`;
        ["debut", "fin"].forEach((bord) => {
          const prise = document.createElement("span");
          prise.className = `prise ${bord}`;
          prise.dataset.bord = bord;
          barre.append(prise);
        });
        barre.addEventListener("pointerdown", (evenement) => etirer(evenement, objet.id, rail, barre));
        rail.append(barre);
        ligne.append(libelle, rail);
        return ligne;
      })
    );
  }

  function remplir(id, valeur) {
    const champ = element(id);
    if (champ.type === "checkbox") {
      champ.checked = valeur;
    } else if (document.activeElement !== champ || champ.type === "range") {
      champ.value = valeur;
    }
  }

  function afficherReglages() {
    const { fond } = ecran;
    const objet = elementChoisi();
    element("reglages-element").hidden = !objet;
    if (objet) {
      const texte = objet.type === "texte";
      element("element-nom").textContent = LIBELLES[objet.type];
      document.querySelectorAll("[data-pour=texte]").forEach((bloc) => { bloc.hidden = !texte; });
      ["texte", "couleur", "couleur2", "style", "police", "animation"].forEach((cle) => remplir(`element-${cle}`, objet[cle]));
      element("element-taille").max = texte ? 400 : HAUTEUR;
      remplir("element-x", Math.round(objet.x * 100));
      remplir("element-y", Math.round(objet.y * 100));
      remplir("element-debut", Math.round(objet.debut * 100) / 100);
      remplir("element-fin", Math.round(objet.fin * 100) / 100);
      remplir("element-taille", objet.taille);
      element("element-couleur2-champ").hidden = objet.style === "simple";
      element("element-couleur2-nom").textContent = objet.style === "bande" ? "Bande" : "Contour";
      element("element-logo-aide").hidden = objet.type !== "logo" || window.bestOf.etat().logo;
    }
    ["type", "couleur", "flou", "sombre", "volume"].forEach((cle) => remplir(`fond-${cle}`, fond[cle]));
    element("fond-couleur-champ").hidden = fond.type !== "couleur";
    element("fond-effets").hidden = fond.type === "couleur";
    element("fond-volume-champ").hidden = fond.type !== "video";
    element("fond-fichier-champ").hidden = !["image", "video"].includes(fond.type);
    element("fond-fichier-nom").textContent = fond.type === "video" ? fond.chemin.split(/[\\/]/).pop() : "";
    element("ecran-noir-nom").textContent =
      nom === "intro" ? "Commencer par un fondu au noir" : "Finir par un fondu au noir";
    remplir("ecran-noir", ecran.fondu_noir);
    element("ecran-duree").max = fond.type === "video" ? 60 : 15;
    remplir("ecran-duree", ecran.duree);
    const choixMusique = element("ecran-musique");
    const noms = ecran.musique && !musiques.includes(ecran.musique) ? [...musiques, ecran.musique] : musiques;
    choixMusique.replaceChildren(
      ...["", ...noms].map((titre) => new Option(titre || "Aucune", titre, false, titre === ecran.musique))
    );
    element("ecran-volume-champ").hidden = !ecran.musique;
    remplir("ecran-volume", ecran.volume);
    ["fond-sombre", "fond-volume", "ecran-volume"].forEach((id) => {
      element(id).setAttribute("aria-valuetext", `${Math.round(element(id).valueAsNumber * 100)} %`);
    });
    element("btn-ecran-annuler").disabled = historiques[nom].length === 0;
    element("btn-ecran-retirer").textContent = `Retirer ${ARTICLES[nom]}`;
    document.querySelectorAll("#editeur-ecran [data-anime]").forEach((bloc) => { bloc.hidden = fixe(); });
    ["btn-ecran-lire", "ecran-temps"].forEach((id) => { element(id).hidden = fixe(); });
    element("btn-miniature-telecharger").hidden = !fixe();
    element("images-passages").hidden = !fixe();
    element("ecran-position-nom").textContent = fixe() ? "Image" : "";
    position.hidden = fixe() && fond.type !== "vod";
    element("ecran-position-nom").hidden = position.hidden;
    const choixModele = element("ecran-modele");
    if (choixModele.dataset.fixe !== String(fixe())) {
      choixModele.dataset.fixe = String(fixe());
      const permis = Object.entries(MODELES).filter(([, modele]) => Boolean(modele.fixe) === fixe());
      choixModele.replaceChildren(
        new Option("Choisir…", ""),
        ...permis.map(([cle, modele]) => new Option(modele.libelle, cle))
      );
    }
  }

  function afficher() {
    element("ecran-vide").hidden = ecran.actif;
    element("ecran-atelier").hidden = !ecran.actif;
    if (!ecran.actif) {
      element("ecran-vide-titre").textContent = fixe() ? "Pas encore de miniature" : `Pas encore d'${nom}`;
      element("ecran-vide-aide").textContent = fixe()
        ? "L'image que les gens voient avant de cliquer : une image de ta VOD et un gros titre."
        : "Un petit écran animé que tu composes toi-même : textes, logo, images, vidéo et musique.";
      element("btn-ecran-ajouter").textContent = `Créer une ${nom}`;
      return;
    }
    if (fixe()) {
      const { debut, fin } = passageImage();
      Object.assign(position, { min: debut, max: fin, step: 0.04, value: ecran.fond.instant });
      afficherImagesPassages();
    } else {
      Object.assign(position, { min: 0, max: ecran.duree, step: 0.01 });
    }
    instant = Math.min(instant, ecran.duree);
    afficherFond();
    afficherElements();
    afficherPistes();
    afficherReglages();
    dessiner();
  }

  function afficherSiOuvert() {
    if (nom && ecran?.actif) {
      afficherElements();
      dessiner();
    }
  }

  /* Lecture */

  // À l'arrêt, on montre un moment où tout est arrivé, pas le premier instant vide.
  const repos = () => Math.min(1, ecran.duree / 2);

  function arreter() {
    lecture = null;
    fondVideo.pause();
    son.pause();
    element("btn-ecran-lire").textContent = "Lire";
    dessiner();
  }

  function boucle() {
    if (lecture === null) {
      return;
    }
    instant = (performance.now() - lecture) / 1000;
    if (instant >= ecran.duree) {
      instant = repos();
      arreter();
      return;
    }
    dessiner();
    window.requestAnimationFrame(boucle);
  }

  function lire() {
    if (fixe()) {
      return;
    }
    if (lecture !== null) {
      arreter();
      return;
    }
    if (instant === repos()) {
      instant = 0;
    }
    lecture = performance.now() - instant * 1000;
    element("btn-ecran-lire").textContent = "Pause";
    if (!fondVideo.hidden) {
      fondVideo.currentTime = instant;
      fondVideo.play().catch(() => {});
    }
    if (son.hasAttribute("src")) {
      son.currentTime = instant;
      son.play().catch(() => {});
    }
    boucle();
  }

  function aller(t) {
    if (lecture !== null) {
      arreter();
    }
    instant = borner(t, 0, ecran.duree);
    if (!fondVideo.hidden) {
      fondVideo.currentTime = instant;
    }
    dessiner();
  }

  element("btn-ecran-lire").addEventListener("click", lire);
  position.addEventListener("input", () => {
    const valeur = Number(position.value);
    if (fixe()) {
      changer(() => { ecran.fond.instant = arrondir(valeur, 0.01); }, "instant");
    } else {
      aller(valeur);
    }
  });

  /* Souris et clavier */

  function choisir(id) {
    choisi = id;
    afficher();
  }

  // Suit la souris jusqu'au relâchement ; un simple clic ne change rien.
  function suivre(evenement, bouger, finir) {
    const { clientX: x0, clientY: y0, pointerId } = evenement;
    let commence = false;
    const mouvement = (suite) => {
      if (suite.pointerId !== pointerId) {
        return;
      }
      if (!commence && Math.hypot(suite.clientX - x0, suite.clientY - y0) < 3) {
        return;
      }
      if (!commence) {
        retenir();
        commence = true;
      }
      bouger(suite.clientX - x0, suite.clientY - y0, suite);
    };
    const fin = (suite) => {
      if (suite.pointerId !== pointerId) {
        return;
      }
      window.removeEventListener("pointermove", mouvement);
      window.removeEventListener("pointerup", fin);
      window.removeEventListener("pointercancel", fin);
      finir();
      if (commence) {
        afficher();
        programmer();
      }
    };
    window.addEventListener("pointermove", mouvement);
    window.addEventListener("pointerup", fin);
    window.addEventListener("pointercancel", fin);
  }

  function saisir(evenement, id) {
    if (evenement.button !== 0) {
      return;
    }
    evenement.preventDefault();
    evenement.stopPropagation();
    scene.focus({ preventScroll: true });
    if (lecture !== null) {
      arreter();
    }
    choisir(id);
    const objet = elementChoisi();
    const { x, y, taille } = objet;
    const cadre = scene.getBoundingClientRect();
    if (evenement.target.classList.contains("poignee")) {
      const centreX = cadre.left + x * cadre.width;
      const centreY = cadre.top + y * cadre.height;
      const depart = Math.hypot(evenement.clientX - centreX, evenement.clientY - centreY) || 1;
      const maxi = objet.type === "texte" ? 400 : HAUTEUR;
      suivre(evenement, (_dx, _dy, suite) => {
        const loin = Math.hypot(suite.clientX - centreX, suite.clientY - centreY);
        objet.taille = Math.round(borner((taille * loin) / depart, 20, maxi));
        remplir("element-taille", objet.taille);
        afficherElements();
        dessiner();
      }, () => {});
      return;
    }
    suivre(evenement, (dx, dy) => {
      const aimanter = (valeur) => (Math.abs(valeur - 0.5) < AIMANT ? 0.5 : arrondir(borner(valeur, 0, 1)));
      objet.x = aimanter(x + dx / cadre.width);
      objet.y = aimanter(y + dy / cadre.height);
      element("guide-x").hidden = objet.x !== 0.5;
      element("guide-y").hidden = objet.y !== 0.5;
      dessiner();
    }, () => {
      element("guide-x").hidden = true;
      element("guide-y").hidden = true;
    });
  }

  function etirer(evenement, id, rail, barre) {
    if (evenement.button !== 0) {
      return;
    }
    evenement.preventDefault();
    const { bord } = evenement.target.dataset;
    const objet = ecran.elements.find((autre) => autre.id === id);
    const { debut, fin } = objet;
    const largeur = rail.clientWidth;
    suivre(evenement, (dx) => {
      const ecart = arrondir((dx / largeur) * ecran.duree, 0.05);
      if (bord === "debut") {
        objet.debut = borner(debut + ecart, 0, fin - DUREE_ELEMENT);
      } else if (bord === "fin") {
        objet.fin = borner(fin + ecart, debut + DUREE_ELEMENT, ecran.duree);
      } else {
        objet.debut = borner(debut + ecart, 0, ecran.duree - (fin - debut));
        objet.fin = objet.debut + fin - debut;
      }
      barre.style.left = `${(objet.debut / ecran.duree) * 100}%`;
      barre.style.width = `${((objet.fin - objet.debut) / ecran.duree) * 100}%`;
      dessiner();
    }, () => choisir(id));
  }

  scene.addEventListener("pointerdown", () => {
    if (choisi) {
      choisir(null);
    }
  });

  scene.addEventListener("keydown", (evenement) => {
    const objet = elementChoisi();
    const pas = evenement.shiftKey ? 0.02 : 0.004;
    const sens = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[evenement.key];
    if (evenement.code === "Space") {
      evenement.preventDefault();
      lire();
    } else if (objet && sens) {
      evenement.preventDefault();
      changer(() => {
        objet.x = arrondir(borner(objet.x + sens[0] * pas, 0, 1));
        objet.y = arrondir(borner(objet.y + sens[1] * pas, 0, 1));
      }, `fleches-${objet.id}`);
    } else if (objet && ["Delete", "Backspace"].includes(evenement.key)) {
      evenement.preventDefault();
      supprimer();
    }
  });

  /* Éléments */

  function neuf(type, autres = {}) {
    return {
      id: nouvelId(), type, texte: "", image: "", x: 0.5, y: 0.5, taille: type === "texte" ? 110 : 400,
      couleur: "#ffffff", couleur2: "#000000", style: "contour", debut: 0, fin: ecran.duree,
      // Un nouveau texte prend la police de ceux qui sont déjà là.
      police: ecran.elements.find((objet) => objet.type === "texte")?.police ?? "inter",
      animation: fixe() ? "aucune" : "fondu", ...autres,
    };
  }

  function ajouter(objet) {
    if (ecran.elements.length >= ELEMENTS_MAX) {
      dire(`${ELEMENTS_MAX} textes et images au plus.`, true);
      return;
    }
    dire("");
    choisi = objet.id;
    changer(() => ecran.elements.push(objet));
  }

  function supprimer() {
    const id = choisi;
    choisi = null;
    changer(() => {
      ecran.elements = ecran.elements.filter((objet) => objet.id !== id);
    });
  }

  document.querySelectorAll("[data-ajouter]").forEach((bouton) => {
    bouton.addEventListener("click", () => {
      const type = bouton.dataset.ajouter;
      if (type === "image") {
        element("fichier-element").click();
        return;
      }
      ajouter(neuf(type, type === "texte" ? { texte: "Ton texte" } : {}));
      if (type === "texte") {
        element("element-texte").focus();
        element("element-texte").select();
      }
    });
  });
  element("btn-element-retirer").addEventListener("click", supprimer);
  element("btn-element-copier").addEventListener("click", () => {
    const objet = elementChoisi();
    ajouter({ ...copie(objet), id: nouvelId(), y: arrondir(borner(objet.y + 0.08, 0, 1)) });
  });
  element("btn-element-devant").addEventListener("click", () => {
    const objet = elementChoisi();
    changer(() => {
      ecran.elements = [...ecran.elements.filter((autre) => autre !== objet), objet];
    });
  });

  [["texte", String], ["couleur", String], ["couleur2", String], ["style", String], ["police", String], ["animation", String], ["taille", Number]].forEach(
    ([cle, lireValeur]) => {
      element(`element-${cle}`).addEventListener("input", (evenement) => {
        const objet = elementChoisi();
        if (objet) {
          const valeur = lireValeur(evenement.currentTarget.value);
          changer(() => { objet[cle] = valeur; }, `${cle}-${objet.id}`);
          if (cle === "animation" && lecture === null) {
            // Montre tout de suite l'animation choisie.
            instant = objet.debut;
            lire();
          }
        }
      });
    }
  );

  // Les mêmes réglages qu'à la souris, sans rien glisser.
  function reglerNombre(cle, regler) {
    element(`element-${cle}`).addEventListener("change", (evenement) => {
      const objet = elementChoisi();
      const valeur = evenement.currentTarget.valueAsNumber;
      if (objet && Number.isFinite(valeur)) {
        changer(() => regler(objet, valeur), `${cle}-${objet.id}`);
        evenement.currentTarget.value = ["x", "y"].includes(cle)
          ? Math.round(objet[cle] * 100)
          : Math.round(objet[cle] * 100) / 100;
      }
    });
  }
  reglerNombre("x", (objet, valeur) => { objet.x = borner(valeur / 100, 0, 1); });
  reglerNombre("y", (objet, valeur) => { objet.y = borner(valeur / 100, 0, 1); });
  reglerNombre("debut", (objet, valeur) => { objet.debut = borner(valeur, 0, objet.fin - DUREE_ELEMENT); });
  reglerNombre("fin", (objet, valeur) => { objet.fin = borner(valeur, objet.debut + DUREE_ELEMENT, ecran.duree); });

  /* Fond, durée et musique */

  async function televerser(champ, action) {
    const fichier = champ.files[0];
    champ.value = "";
    if (!fichier) {
      return;
    }
    const partie = nom;
    dire("Ajout de l'image…");
    try {
      const reponse = await fetch(page.dataset.imagesUrl, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: fichier,
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `Erreur HTTP ${reponse.status}`);
      }
      dire("");
      if (nom === partie) {
        action(donnees.image);
      }
    } catch (erreur) {
      dire(erreur.message, true);
    }
  }

  element("fichier-element").addEventListener("change", (evenement) => {
    televerser(evenement.currentTarget, (image) => ajouter(neuf("image", { image })));
  });
  element("fichier-fond").addEventListener("change", (evenement) => {
    televerser(evenement.currentTarget, (image) => {
      changer(() => Object.assign(ecran.fond, { type: "image", image, flou: false, sombre: 0 }));
    });
  });

  async function choisirVideo() {
    const partie = nom;
    try {
      const { chemin } = await window.bestOf.demander(page.dataset.parcourirUrl, "POST");
      if (!chemin || nom !== partie) {
        afficher();
        return;
      }
      envoyer();
      const voulu = copie(ecran);
      Object.assign(voulu.fond, { type: "video", chemin, flou: false, sombre: 0 });
      voulu.duree = 60; // ramenée à la durée de la vidéo
      if (await window.bestOf.regler(partie, voulu)) {
        historiques[partie].push(copie(ecrans[partie]));
        const recu = copie(window.bestOf.etat().montage[partie]);
        // Ce qui durait tout l'écran dure toute la vidéo.
        recu.elements.forEach((objet) => {
          if (Math.abs(objet.fin - ecrans[partie].duree) < 0.01) {
            objet.fin = recu.duree;
          }
        });
        ecrans[partie] = recu;
        if (nom === partie) {
          ecran = recu;
          afficher();
          programmer();
        }
      }
    } catch (erreur) {
      dire(erreur.message, true);
    }
  }

  function choisirFichierFond(type) {
    if (type === "video") {
      choisirVideo();
    } else {
      element("fichier-fond").click();
    }
  }

  element("fond-type").addEventListener("change", (evenement) => {
    const type = evenement.currentTarget.value;
    evenement.currentTarget.blur();
    if ((type === "image" && !ecran.fond.image) || (type === "video" && !ecran.fond.chemin)) {
      afficher(); // le fond ne change qu'une fois le fichier choisi
      choisirFichierFond(type);
      return;
    }
    changer(() => {
      ecran.fond.type = type;
      borneDuree(ecran.duree);
    });
  });
  element("btn-fond-fichier").addEventListener("click", () => choisirFichierFond(ecran.fond.type));
  [["couleur", String], ["sombre", Number], ["volume", Number]].forEach(([cle, lireValeur]) => {
    element(`fond-${cle}`).addEventListener("input", (evenement) => {
      const valeur = lireValeur(evenement.currentTarget.value);
      changer(() => { ecran.fond[cle] = valeur; }, `fond-${cle}`);
    });
  });
  element("fond-flou").addEventListener("change", (evenement) => {
    const { checked } = evenement.currentTarget;
    changer(() => { ecran.fond.flou = checked; });
  });
  element("ecran-noir").addEventListener("change", (evenement) => {
    const { checked } = evenement.currentTarget;
    changer(() => { ecran.fondu_noir = checked; });
  });

  function borneDuree(voulue) {
    const maxi = ecran.fond.type === "video" ? Math.min(60, ecran.fond.duree_video) : 15;
    const duree = borner(voulue, 1, maxi);
    ecran.elements.forEach((objet) => {
      // Un élément présent jusqu'au bout le reste.
      objet.fin = Math.abs(objet.fin - ecran.duree) < 0.01 ? duree : Math.min(objet.fin, duree);
      objet.debut = Math.min(objet.debut, objet.fin - DUREE_ELEMENT);
    });
    ecran.duree = duree;
  }

  element("ecran-duree").addEventListener("change", (evenement) => {
    const voulue = Number(evenement.currentTarget.value);
    evenement.currentTarget.blur();
    if (voulue > 0) {
      changer(() => borneDuree(voulue));
    } else {
      afficher();
    }
  });
  element("ecran-musique").addEventListener("change", (evenement) => {
    const { value } = evenement.currentTarget;
    changer(() => { ecran.musique = value; });
  });
  element("ecran-volume").addEventListener("input", (evenement) => {
    const valeur = Number(evenement.currentTarget.value);
    changer(() => { ecran.volume = valeur; }, "volume");
  });
  element("btn-musique").addEventListener("click", () => element("fichier-musique").click());
  element("fichier-musique").addEventListener("change", async (evenement) => {
    const champ = evenement.currentTarget;
    const fichier = champ.files[0];
    const partie = nom;
    champ.value = "";
    if (!fichier) {
      return;
    }
    dire("Ajout de la musique…");
    try {
      const reponse = await fetch(`${page.dataset.musiquesUrl}/${encodeURIComponent(fichier.name)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: fichier,
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `Erreur HTTP ${reponse.status}`);
      }
      musiques = donnees.musiques;
      dire("");
      if (nom === partie) {
        changer(() => { ecran.musique = donnees.ajoutee; });
      }
    } catch (erreur) {
      dire(erreur.message, true);
    }
  });

  /* Modèles */

  const MODELES = {
    classique: {
      libelle: "Logo et texte",
      faire: (titre) => ({
        fond: { type: "vod", flou: true, sombre: 0.4 },
        elements: [neuf("logo", { y: 0.37, taille: 480 }), neuf("texte", { texte: titre, y: 0.7, taille: 96 })],
      }),
    },
    titre: {
      libelle: "Gros titre",
      faire: (titre, suite) => ({
        fond: { type: "vod", flou: true, sombre: 0.5 },
        elements: [
          neuf("texte", { texte: titre, y: 0.45, taille: 190, animation: "monte" }),
          neuf("texte", { texte: suite, y: 0.63, taille: 80, style: "simple", animation: "fondu", debut: 0.5 }),
        ],
      }),
    },
    bande: {
      libelle: "Bande de couleur",
      faire: (titre, suite) => ({
        fond: { type: "vod", flou: false, sombre: 0.25 },
        elements: [
          neuf("texte", {
            texte: titre, y: 0.72, taille: 130, style: "bande", couleur: "#232424", couleur2: "#b0ec9c", animation: "glisse",
          }),
          neuf("texte", { texte: suite, y: 0.87, taille: 70, animation: "glisse", debut: 0.3 }),
        ],
      }),
    },
    couleur: {
      libelle: "Fond de couleur",
      faire: (titre) => ({
        fond: { type: "couleur", couleur: "#1b1f27" },
        elements: [
          neuf("logo", { y: 0.38, taille: 440, animation: "zoom" }),
          neuf("texte", { texte: titre, y: 0.72, taille: 120, style: "simple", animation: "monte", debut: 0.3 }),
        ],
      }),
    },
    miniatureBas: {
      libelle: "Gros titre en bas",
      fixe: true,
      faire: () => ({ fond: {}, elements: [neuf("texte", { texte: "BEST OF", y: 0.82, taille: 240 })] }),
    },
    miniatureBande: {
      libelle: "Titre sur une bande",
      fixe: true,
      faire: () => ({
        fond: {},
        elements: [
          neuf("texte", { texte: "BEST OF", y: 0.8, taille: 210, style: "bande", couleur: "#232424", couleur2: "#b0ec9c" }),
        ],
      }),
    },
    miniatureCentre: {
      libelle: "Titre au centre, image assombrie",
      fixe: true,
      faire: () => ({
        fond: { sombre: 0.45 },
        elements: [
          neuf("texte", { texte: "BEST OF", y: 0.42, taille: 320 }),
          neuf("texte", { texte: "DU LIVE", y: 0.7, taille: 170, couleur: "#b0ec9c" }),
        ],
      }),
    },
    miniatureLogo: {
      libelle: "Titre et logo",
      fixe: true,
      faire: () => ({
        fond: {},
        elements: [
          neuf("logo", { x: 0.86, y: 0.2, taille: 300 }),
          neuf("texte", { texte: "BEST OF", x: 0.33, y: 0.82, taille: 240 }),
        ],
      }),
    },
  };

  element("ecran-modele").addEventListener("change", (evenement) => {
    const modele = MODELES[evenement.currentTarget.value]?.faire;
    evenement.currentTarget.value = "";
    if (!modele) {
      return;
    }
    const textes = nom !== "outro" ? ["Best of du live", "Les meilleurs moments"] : ["Merci d'avoir regardé", "Abonne-toi pour la suite"];
    choisi = null;
    changer(() => {
      const { fond, elements } = modele(...textes);
      Object.assign(ecran.fond, { flou: false, sombre: 0 }, fond);
      ecran.elements = elements;
      borneDuree(ecran.duree);
    });
    if (!fixe()) {
      instant = 0;
      if (lecture !== null) {
        arreter();
      }
      lire();
    }
  });

  // Le serveur dessine la miniature : une erreur s'affiche au lieu d'un fichier vide.
  element("btn-miniature-telecharger").addEventListener("click", async (evenement) => {
    const bouton = evenement.currentTarget;
    const url = `${window.bestOf.url()}/miniature`;
    bouton.disabled = true;
    dire("Création de la miniature…");
    try {
      envoyer();
      if (await window.bestOf.regler("miniature", copie(ecrans.miniature))) {
        const reponse = await fetch(url);
        if (!reponse.ok) {
          const { erreur } = await reponse.json().catch(() => ({}));
          throw new Error(erreur || `Erreur HTTP ${reponse.status}`);
        }
        const lien = document.createElement("a");
        lien.href = `${url}?telecharger=1`;
        lien.download = "";
        lien.click();
        dire("Miniature téléchargée.");
      }
    } catch (erreur) {
      dire(erreur.message, true);
    }
    bouton.disabled = false;
  });

  element("btn-ecran-modele").addEventListener("click", async () => {
    const partie = nom;
    try {
      envoyer();
      await window.bestOf.regler(partie, copie(ecran));
      await window.bestOf.demander(`${window.bestOf.url()}/ecran/${partie}/modele`, "POST");
      dire(`Tes prochains best of commenceront avec cette ${partie}.`);
    } catch (erreur) {
      dire(erreur.message, true);
    }
  });

  element("btn-ecran-ajouter").addEventListener("click", () => {
    changer(() => { ecran.actif = true; });
    if (!ecran.elements.some((objet) => objet.type === "texte" || window.bestOf.etat().logo)) {
      ecran.elements.push(neuf("texte", { texte: nom === "intro" ? "Best of du live" : "Merci d'avoir regardé", taille: 130 }));
      afficher();
    }
  });
  element("btn-ecran-retirer").addEventListener("click", () => {
    if (lecture !== null) {
      arreter();
    }
    choisi = null;
    changer(() => { ecran.actif = false; });
  });
  element("btn-ecran-annuler").addEventListener("click", () => {
    ecran = historiques[nom].pop();
    ecrans[nom] = ecran;
    derniereCle = "";
    afficher();
    programmer();
  });

  /* Ouverture */

  page.addEventListener("best-of:quitter", () => {
    envoyer();
    if (lecture !== null) {
      arreter();
    }
  });
  page.addEventListener("best-of:recu", () => {
    const { intro, outro, miniature } = window.bestOf.etat().montage;
    ecrans = copie({ intro, outro, miniature });
    historiques = { intro: [], outro: [], miniature: [] };
    choisi = null;
    if (nom) {
      ecran = ecrans[nom];
      afficher();
    }
  });
  page.addEventListener("best-of:vue", ({ detail }) => {
    if (detail === nom) {
      return;
    }
    envoyer();
    if (lecture !== null) {
      arreter();
    }
    nom = detail;
    element("editeur-ecran").hidden = !nom;
    if (nom) {
      element("editeur-ecran").setAttribute("aria-labelledby", `vue-${nom}`);
    }
    if (!nom) {
      fondVideo.removeAttribute("src");
      return;
    }
    choisi = null;
    ecran = ecrans[nom];
    instant = repos();
    dire("");
    afficher();
  });
  new ResizeObserver(() => {
    if (nom && ecran?.actif) {
      afficherFond();
      afficherSiOuvert();
    }
  }).observe(scene);

  fetch(page.dataset.musiquesUrl)
    .then((reponse) => reponse.json())
    .then((donnees) => { musiques = donnees.musiques || []; })
    .catch(() => {});
})();
