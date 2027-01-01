(() => {
  "use strict";

  const page = document.getElementById("export");
  const element = (id) => document.getElementById(id);
  const liste = element("liste-export");
  const editeur = element("editeur");
  const titre = element("export-titre");
  const sousTitre = element("export-sous-titre");
  const chargement = element("export-chargement");
  const vide = element("export-vide");
  const boutonManquantes = element("btn-manquantes");
  const boutonToutes = element("btn-toutes");
  const boutonApercu = element("btn-apercu");
  const boutonFinal = element("btn-final");
  const toile = element("apercu");
  const dessin = toile.getContext("2d");
  const source = element("video-source");
  const finale = element("video-finale");
  const commandes = element("commandes");
  const boutonLecture = element("btn-lecture");
  const position = element("position");
  const temps = element("temps");
  const boutonCreer = element("btn-creer");
  const lienTelecharger = element("lien-telecharger");
  const boutonAutomatique = element("btn-automatique");
  const message = element("export-message");
  const frise = element("frise");
  const listePlans = element("liste-plans");
  const boutonCouper = element("btn-couper");
  const centreJeu = element("centre-jeu");
  const centreCamera = element("centre-camera");
  const hauteurTexte = element("hauteur-texte");
  const listeTextes = element("liste-textes");
  const boutonAjouterTexte = element("btn-ajouter-texte");
  const listeCoupes = element("liste-coupes");
  const choixPolices = { police: element("police-texte"), police_titre: element("police-titre") };
  const alerteMusique = element("alerte-musique");
  const dureeFinale = element("duree-finale");
  const pistes = element("pistes");
  const pisteTextes = element("piste-textes");
  const pisteTitres = element("piste-titres");
  const menuPlus = element("menu-plus");
  const onglets = [...document.querySelectorAll(".onglets [role=tab]")];
  const listeTitres = element("liste-titres");
  const choixMusique = element("musique");
  const volumeMusique = element("volume-musique");
  const fichierMusique = element("fichier-musique");
  const boutonAjouterMusique = element("btn-ajouter-musique");
  const lecteurMusique = element("lecteur-musique");
  const titreYoutube = element("youtube-titre");
  const descriptionYoutube = element("youtube-description");
  const boutonEnvoyer = element("btn-youtube-envoyer");
  const boutonFile = element("btn-file");
  const etatFile = element("file-etat");
  const fileTiktok = element("file-tiktok");
  const boutonAnnulerEnvoi = element("btn-youtube-annuler");
  const lienStudio = element("youtube-studio");
  const barreYoutube = element("youtube-barre");
  const etatYoutube = element("youtube-etat");
  const jeuYoutube = element("youtube-jeu");
  const contexteYoutube = element("youtube-contexte");
  const boutonProposer = element("btn-youtube-proposer");
  const etatIA = element("youtube-ia-etat");
  const listeTitresIA = element("youtube-titres");
  const boutonDescription = element("btn-youtube-description");

  const CADRAGES = {
    "camera-jeu": "Caméra et jeu",
    "jeu-large": "Jeu large",
    "jeu-plein": "Jeu plein écran",
    "camera-seule": "Caméra seule",
    "camera-pleine": "Caméra plein écran",
  };
  const BADGES = {
    absente: ["a-trier", "à créer"],
    prete: ["garder", "✓ prête"],
    "a-refaire": ["a-trier", "à refaire"],
    "en-attente": ["a-trier", "en attente"],
    "en-cours": ["a-trier", "en cours…"],
    erreur: ["jeter", "erreur"],
  };
  const A_CREER = ["absente", "a-refaire", "erreur"];
  const DUREE_MIN_PLAN = 0.2;
  const DELAI_ENREGISTREMENT = 700;
  const DELAI_SUIVI = 1500;
  // Hauteur totale d'une ligne par rapport à la taille CSS, la même pour toutes
  // les polices : libass mesure la taille du texte ainsi.
  const HAUTEUR_LIGNE = 1.21;

  const etat = {
    clips: [],
    index: -1,
    montage: null,
    duree: 0,
    geometrie: null,
    modifie: false,
    musiques: [],
    credits: {},
    youtubeConnecte: false,
    tiktokConnecte: false,
    minuteur: null,
    envoi: Promise.resolve(true),
    final: false,
  };
  let suivi = null;
  const flou = document.createElement("canvas");
  flou.width = 135;
  flou.height = 240;
  const dessinFlou = flou.getContext("2d");

  const borner = (valeur, mini, maxi) => Math.min(maxi, Math.max(mini, valeur));
  const arrondir = (valeur) => Math.round(valeur * 1000) / 1000;
  const pourcent = (instant) => `${(instant / etat.duree) * 100}%`;
  const clipActuel = () => etat.clips[etat.index];
  const nomLisible = (clip) => clip.clip.replace(/^clip_/, "Clip ");

  function formaterTemps(secondes) {
    const dixiemes = Math.max(0, Math.round(secondes * 10));
    const minutes = Math.floor(dixiemes / 600);
    const reste = String(Math.floor((dixiemes % 600) / 10)).padStart(2, "0");
    return `${minutes}:${reste},${dixiemes % 10}`;
  }

  function afficherMessage(texte, estErreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", estErreur);
  }

  async function demander(url, options = {}) {
    if (options.corps !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(options.corps);
      delete options.corps;
    }
    let reponse;
    try {
      reponse = await fetch(url, options);
    } catch (erreur) {
      throw new Error("l'application ne répond pas");
    }
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
    }
    return donnees;
  }

  /* Onglets des réglages et menu des actions rares */

  function ouvrirOnglet(nom) {
    onglets.forEach((onglet) => {
      const choisi = onglet.id === `onglet-${nom}`;
      onglet.setAttribute("aria-selected", String(choisi));
      onglet.tabIndex = choisi ? 0 : -1;
      element(onglet.getAttribute("aria-controls")).hidden = !choisi;
    });
  }

  onglets.forEach((onglet, index) => {
    onglet.addEventListener("click", () => ouvrirOnglet(onglet.id.slice(7)));
    onglet.addEventListener("keydown", (evenement) => {
      const pas = { ArrowRight: 1, ArrowLeft: -1 }[evenement.key];
      if (pas) {
        evenement.preventDefault();
        const voisin = onglets[(index + pas + onglets.length) % onglets.length];
        ouvrirOnglet(voisin.id.slice(7));
        voisin.focus();
      }
    });
  });

  document.addEventListener("click", (evenement) => {
    if (!evenement.target.closest("#menu-plus summary")) {
      menuPlus.open = false;
    }
  });
  menuPlus.addEventListener("focusout", (evenement) => {
    if (evenement.relatedTarget && !menuPlus.contains(evenement.relatedTarget)) {
      menuPlus.open = false;
    }
  });
  menuPlus.addEventListener("keydown", (evenement) => {
    if (evenement.key === "Escape") {
      menuPlus.open = false;
      menuPlus.querySelector("summary").focus();
    }
  });

  /* Liste des clips gardés */

  function afficherListe() {
    liste.textContent = "";
    let serie = null;
    let clipsSerie = null;
    etat.clips.forEach((clip, index) => {
      if (clip.serie !== serie) {
        serie = clip.serie;
        clipsSerie = window.ListeVod.ajouter(liste, clip);
      }
      const ligne = document.createElement("li");
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.className = "clip-item";
      const nom = document.createElement("span");
      nom.className = "clip-nom";
      const numero = document.createElement("span");
      numero.className = "clip-numero";
      numero.textContent = clip.clip.replace(/^clip_/, "");
      nom.append(numero, clip.phrase || "Sans paroles");
      bouton.title = `${nomLisible(clip)}, ${window.ListeVod.lieu(clip)} : ${clip.phrase || "sans paroles"}`;
      const badge = document.createElement("span");
      bouton.append(nom, badge);
      bouton.addEventListener("click", () => ouvrir(index));
      ligne.append(bouton);
      clipsSerie.append(ligne);
    });
    window.ListeVod.compter(liste, etat.clips, (clips) => String(clips.length));
    majListe();
  }

  function badgePour(clip) {
    if (clip.youtube.en_cours) {
      return ["a-trier", "envoi…"];
    }
    if (clip.file?.actif) {
      return clip.file.etat === "programme" ? ["garder", "✓ programmée"] : ["a-trier", "en file"];
    }
    if (clip.file?.etat === "publie" && clip.etat === "prete" && clip.youtube.video?.actuelle) {
      return ["garder", "✓ publiée"];
    }
    const envoyee = clip.etat === "prete" && clip.youtube.video?.actuelle;
    if (envoyee) {
      return ["garder", "✓ envoyée"];
    }
    return clip.etat === "prete" && clip.tiktok.publiee
      ? ["garder", "✓ TikTok"]
      : BADGES[clip.etat];
  }

  function majListe() {
    liste.querySelectorAll(".clip-item").forEach((bouton, index) => {
      const [classe, texte] = badgePour(etat.clips[index]);
      const badge = bouton.querySelector(".clip-nom + span");
      badge.className = `badge ${classe}`;
      badge.textContent = texte;
      const choisi = index === etat.index;
      bouton.classList.toggle("selectionne", choisi);
      if (choisi) {
        bouton.setAttribute("aria-current", "true");
      } else {
        bouton.removeAttribute("aria-current");
      }
    });
    const nombre = etat.clips.filter((clip) => A_CREER.includes(clip.etat)).length;
    boutonManquantes.hidden = nombre === 0;
    boutonToutes.hidden = !etat.clips.some((clip) => clip.etat === "prete");
    boutonManquantes.textContent =
      nombre === 1 ? "Créer la vidéo restante" : `Créer les ${nombre} restantes`;
  }

  function majMusique() {
    liste.querySelectorAll(".clip-item").forEach((bouton, index) => {
      window.Musique.marquer(bouton, etat.clips[index].cle);
    });
    if (!etat.montage) {
      return;
    }
    // Zones de la frise : la musique entendue dans le clip d'origine.
    const zones = window.Musique.passages(clipActuel().cle);
    element("nom-piste-alerte").hidden = zones.length === 0;
    element("piste-alerte").hidden = zones.length === 0;
    element("piste-alerte").replaceChildren(
      ...zones.map(([debut, fin]) => {
        const zone = document.createElement("button");
        zone.type = "button";
        zone.style.left = pourcent(debut);
        zone.style.width = pourcent(Math.min(fin, etat.duree) - debut);
        zone.title = `Musique possible, de ${formaterTemps(debut)} à ${formaterTemps(fin)}`;
        zone.setAttribute("aria-label", zone.title);
        zone.addEventListener("click", () => allerA(debut));
        return zone;
      })
    );
    // Un passage entièrement coupé n'est plus dans la vidéo.
    const coupes = coupesFusionnees();
    window.Musique.detailler(
      alerteMusique,
      clipActuel().cle,
      (debut) => {
        allerA(debut);
        source.play().catch(() => {});
      },
      ([debut, fin]) =>
        !coupes.some((coupe) => coupe.debut <= debut && Math.min(fin, etat.duree) <= coupe.fin)
    );
  }

  function remplacerClip(donnees) {
    const index = etat.clips.findIndex(
      (clip) => clip.montage_url === donnees.montage_url
    );
    if (index < 0) {
      return;
    }
    const avant = etat.clips[index];
    etat.clips[index] = donnees;
    majListe();
    if (index === etat.index) {
      majActions();
      if (avant.vertical_url !== donnees.vertical_url && etat.final) {
        chargerFinale();
      }
      if (avant.etat !== donnees.etat) {
        annoncer(donnees);
      }
    }
  }

  function annoncer(clip) {
    if (clip.etat === "erreur") {
      afficherMessage(`La vidéo n'a pas pu être créée : ${clip.erreur}`, true);
    } else if (clip.etat === "prete") {
      afficherMessage("✓ Vidéo prête");
    } else if (clip.etat === "a-refaire") {
      afficherMessage("Enregistré. Refais la vidéo pour l'appliquer.");
    } else if (clip.etat === "absente") {
      afficherMessage("Vidéo pas encore créée.");
    } else if (clip.etat === "en-cours") {
      afficherMessage("Création de la vidéo en cours…");
    } else if (clip.etat === "en-attente") {
      afficherMessage("La vidéo sera créée après celles qui sont déjà en attente.");
    }
  }

  function programmerSuivi() {
    if (
      suivi === null &&
      etat.clips.some(
        (clip) =>
          clip.youtube.en_cours ||
          clip.tiktok.en_cours ||
          ["confirme", "incertain"].includes(clip.file?.etat) ||
          ["en-attente", "en-cours"].includes(clip.etat)
      )
    ) {
      suivi = window.setTimeout(suivre, DELAI_SUIVI);
    }
  }

  async function suivre() {
    try {
      const donnees = await demander(page.dataset.exportUrl);
      etat.youtubeConnecte = donnees.youtube_connecte;
      etat.tiktokConnecte = donnees.tiktok_connecte;
      donnees.clips.forEach(remplacerClip);
    } catch (erreur) {
      afficherMessage(`Suivi interrompu : ${erreur.message}.`, true);
    }
    suivi = null;
    programmerSuivi();
  }

  /* Enregistrement automatique des corrections */

  function modifier() {
    majDuree();
    etat.modifie = true;
    window.clearTimeout(etat.minuteur);
    etat.minuteur = window.setTimeout(enregistrer, DELAI_ENREGISTREMENT);
    dessiner();
  }

  // Renvoie vrai si toutes les corrections sont sur le disque.
  function enregistrer() {
    window.clearTimeout(etat.minuteur);
    const clip = clipActuel();
    const corps = JSON.parse(JSON.stringify(etat.montage));
    const aEnvoyer = etat.modifie;
    etat.modifie = false;
    // Les envois se suivent : un ancien ne peut pas écraser un plus récent.
    etat.envoi = etat.envoi.then(async (precedent) => {
      if (!aEnvoyer) {
        return precedent;
      }
      try {
        const donnees = await demander(clip.montage_url, { method: "PUT", corps });
        remplacerClip(donnees);
        if (clipActuel() === donnees && !etat.modifie) {
          if (donnees.etat === "a-refaire") {
            annoncer(donnees);
          } else {
            afficherMessage("Corrections enregistrées.");
          }
        }
        return true;
      } catch (erreur) {
        if (clipActuel().montage_url === clip.montage_url) {
          etat.modifie = true;
        }
        afficherMessage(`Corrections non enregistrées : ${erreur.message}.`, true);
        return false;
      }
    });
    return etat.envoi;
  }

  /* Dessin de l'aperçu : mêmes calculs que vertical.py */

  function rogner([x, y, largeur, hauteur], ratio, centre) {
    const l = Math.min(largeur, hauteur * ratio);
    const h = Math.min(hauteur, l / ratio);
    return [x + (largeur - l) * centre, y + (hauteur - h) / 2, l, h];
  }

  function planA(instant) {
    const plans = etat.montage.plans;
    let index = 0;
    while (index + 1 < plans.length && plans[index + 1].debut <= instant) {
      index += 1;
    }
    return index;
  }

  // Les zones sont écrites pour une image 1920 x 1080 : comme dans la vidéo créée,
  // une image d'une autre taille y tient entière, avec des bords noirs.
  function peindre(cible, [x, y, l, h], ...place) {
    const echelle = Math.min(1920 / source.videoWidth, 1080 / source.videoHeight);
    const gauche = (1920 - source.videoWidth * echelle) / 2;
    const haut = (1080 - source.videoHeight * echelle) / 2;
    cible.fillStyle = "#000";
    cible.fillRect(...place);
    cible.drawImage(
      source, (x - gauche) / echelle, (y - haut) / echelle, l / echelle, h / echelle,
      ...place
    );
  }

  function dessinerSurFond(zone, centre, ratio, haut) {
    const { largeur, hauteur } = etat.geometrie;
    dessinFlou.filter = "blur(7px) brightness(0.55)";
    peindre(
      dessinFlou, rogner(zone, largeur / hauteur, centre), 0, 0, flou.width, flou.height
    );
    dessin.drawImage(flou, 0, 0, largeur, hauteur);
    peindre(dessin, rogner(zone, ratio, centre), 0, haut, largeur, largeur / ratio);
  }

  function policeDessin(nom, taille) {
    const cle = etat.montage[nom] || etat.geometrie[nom];
    return `800 ${taille / HAUTEUR_LIGNE}px "police-${cle}"`;
  }

  // Une police n'est téléchargée qu'au premier usage : on redessine à son arrivée.
  function chargerPolices() {
    Object.keys(choixPolices).forEach((nom) => {
      document.fonts.load(policeDessin(nom, 40)).then(dessiner, () => {});
    });
  }

  function afficherPolices() {
    Object.entries(choixPolices).forEach(([nom, choix]) => {
      const generale = choix.querySelector(`option[value="${etat.geometrie[nom]}"]`);
      choix.options[0].textContent = `Celle de Paramètres (${generale.textContent})`;
      choix.value = etat.montage[nom] || "";
    });
    chargerPolices();
  }

  function decouperLignes(texte, maximum) {
    const lignes = [];
    texte.split(/\s+/).filter(Boolean).forEach((mot) => {
      const derniere = lignes.length - 1;
      if (derniere >= 0 && lignes[derniere].length + 1 + mot.length <= maximum) {
        lignes[derniere] += ` ${mot}`;
      } else {
        lignes.push(mot);
      }
    });
    return lignes;
  }

  function ecrans(texte) {
    const lignes = decouperLignes(texte, etat.geometrie.caracteres_par_ligne);
    const resultat = [];
    for (let index = 0; index < lignes.length; index += 2) {
      resultat.push(lignes.slice(index, index + 2));
    }
    return resultat;
  }

  function lignesA(instant) {
    if (!etat.montage.afficher_sous_titres) {
      return [];
    }
    const texte = etat.montage.sous_titres.find(
      (element) => instant >= element.debut && instant < element.fin
    );
    if (!texte) {
      return [];
    }
    const suite = ecrans(texte.texte);
    const total = suite.reduce((somme, ecran) => somme + ecran.join("").length, 0);
    const avance = ((instant - texte.debut) / (texte.fin - texte.debut)) * total;
    let lues = 0;
    return (
      suite.find((ecran) => {
        lues += ecran.join("").length;
        return avance < lues;
      }) || []
    );
  }

  function dessiner() {
    if (!etat.montage) {
      return;
    }
    const instant = source.currentTime;
    if (document.activeElement !== position || !source.paused) {
      position.value = String(instant);
    }
    suivreVoix();
    temps.textContent = formaterTemps(instant);
    pistes.style.setProperty("--tete", pourcent(borner(instant, 0, etat.duree)));
    const actif = planA(instant);
    frise.querySelectorAll("button").forEach((bouton, index) => {
      bouton.classList.toggle("actif", index === actif);
    });
    marquerTexte(etat.montage.sous_titres, listeTextes, pisteTextes, instant);
    marquerTexte(etat.montage.titres, listeTitres, pisteTitres, instant);
    if (source.readyState < 2) {
      return;
    }
    const mesures = etat.geometrie;
    const { largeur, hauteur } = mesures;
    const image = [0, 0, 1920, 1080];
    const { centre_jeu: jeu, centre_camera: camera } = etat.montage;
    const cadrage = etat.montage.plans[actif].cadrage;
    dessin.setTransform(toile.width / largeur, 0, 0, toile.height / hauteur, 0, 0);
    if (cadrage === "jeu-large") {
      dessinerSurFond(image, jeu, 4 / 3, mesures.haut_jeu_large);
    } else if (cadrage === "camera-seule") {
      dessinerSurFond(mesures.grande_camera, camera, 1, mesures.haut_camera_seule);
    } else if (cadrage === "camera-pleine") {
      dessinerSurFond(image, camera, 1, mesures.haut_camera_seule);
    } else if (cadrage === "jeu-plein") {
      peindre(dessin, rogner(image, largeur / hauteur, jeu), 0, 0, largeur, hauteur);
    } else {
      const haut = mesures.hauteur_camera;
      const bas = hauteur - haut;
      peindre(dessin, rogner(mesures.camera, largeur / haut, 0.5), 0, 0, largeur, haut);
      peindre(dessin, rogner(image, largeur / bas, jeu), 0, haut, largeur, bas);
    }
    if (attenteVoix) {
      return; // Les textes commencent avec le clip, après l'image figée.
    }
    const lignes = lignesA(instant);
    const milieu = mesures.hauteur_texte[cadrage] + etat.montage.decalage_texte;
    dessin.font = policeDessin("police", mesures.taille_texte);
    dessin.textAlign = "center";
    dessin.textBaseline = "middle";
    dessin.lineJoin = "round";
    dessin.lineWidth = 14;
    dessin.strokeStyle = "#000";
    dessin.fillStyle = "#fff";
    lignes.forEach((ligne, index) => {
      const y = milieu + (index - (lignes.length - 1) / 2) * mesures.taille_texte;
      dessin.strokeText(ligne, largeur / 2, y);
      dessin.fillText(ligne, largeur / 2, y);
    });
    etat.montage.titres
      .filter((titre) => instant >= titre.debut && instant < titre.fin)
      .forEach((titre) => dessinerTitre(titre.texte, mesures.hauteur_titre[cadrage]));
  }

  // Le texte affiché est mis en avant dans son onglet et sur la frise.
  function marquerTexte(textes, conteneur, piste, instant) {
    const courant = textes.findIndex(
      (texte) => instant >= texte.debut && instant < texte.fin
    );
    [...piste.children].forEach((bloc, index) => {
      bloc.classList.toggle("actif", index === courant);
    });
    [...conteneur.children].forEach((ligne, index) => {
      const change = ligne.classList.toggle("courant", index === courant);
      if (change && index === courant && !conteneur.contains(document.activeElement)) {
        const haut = ligne.offsetTop - conteneur.offsetTop;
        const bas = haut + ligne.offsetHeight - conteneur.clientHeight;
        conteneur.scrollTop = borner(conteneur.scrollTop, bas, haut);
      }
    });
  }

  function dessinerTitre(texte, milieu) {
    const { largeur, taille_titre: taille, caracteres_par_ligne_titre: maximum } =
      etat.geometrie;
    const lignes = decouperLignes(texte, maximum);
    const marge = 16;
    dessin.font = policeDessin("police_titre", taille);
    const hautLigne = (index) => milieu + (index - lignes.length / 2) * taille;
    dessin.fillStyle = "#fff";
    lignes.forEach((ligne, index) => {
      const l = dessin.measureText(ligne).width + marge * 2;
      dessin.fillRect((largeur - l) / 2, hautLigne(index) - marge, l, taille + marge * 2);
    });
    dessin.fillStyle = "#000";
    lignes.forEach((ligne, index) => {
      dessin.fillText(ligne, largeur / 2, hautLigne(index) + taille / 2);
    });
  }

  /* Coupes : tous les temps restent ceux du clip d'origine */

  // Passages retirés, dans l'ordre et sans chevauchement.
  function coupesFusionnees() {
    const resultat = [];
    [...etat.montage.coupes]
      .sort((a, b) => a.debut - b.debut)
      .forEach(({ debut, fin }) => {
        const derniere = resultat[resultat.length - 1];
        if (derniere && debut <= derniere.fin) {
          derniere.fin = Math.max(derniere.fin, fin);
        } else {
          resultat.push({ debut, fin });
        }
      });
    return resultat;
  }

  function dureeRestante() {
    return coupesFusionnees().reduce(
      (reste, { debut, fin }) => reste - (fin - debut),
      etat.duree
    );
  }

  // Avec l'image figée, si la voix est lue avant le clip.
  const dureeVideo = () => dureeRestante() + dureeFigee();

  function majDuree() {
    const restante = dureeVideo();
    dureeFinale.textContent =
      Math.abs(etat.duree - restante) < 0.05
        ? `/ ${formaterTemps(etat.duree)}`
        : `/ ${formaterTemps(etat.duree)}, vidéo de ${formaterTemps(restante)}`;
    ongletTikTok.majDuree();
    element("nombre-coupes").textContent = etat.montage.coupes.length || "";
    element("coupes-vide").hidden = etat.montage.coupes.length > 0;
    const morceaux = coupesFusionnees().map(({ debut, fin }) => {
      const a = (debut / etat.duree) * 100;
      const b = (fin / etat.duree) * 100;
      return `transparent ${a}%, var(--voile-coupe) ${a}%, var(--voile-coupe) ${b}%, transparent ${b}%`;
    });
    pistes.style.setProperty(
      "--coupes",
      morceaux.length
        ? `linear-gradient(to right, ${morceaux.join(", ")})`
        : "none"
    );
    majMusique();
  }

  function essayerCoupe(coupe) {
    const avant = etat.montage.coupes;
    etat.montage.coupes = [...avant, coupe].sort((a, b) => a.debut - b.debut);
    if (dureeRestante() < 1) {
      etat.montage.coupes = avant;
      afficherMessage("Il doit rester au moins une seconde de vidéo.", true);
      return false;
    }
    afficherCoupes();
    modifier();
    return true;
  }

  function afficherCoupes() {
    listeCoupes.textContent = "";
    etat.montage.coupes.forEach((coupe, index) => {
      const ligne = document.createElement("li");
      const changer = (nom) => (valeur) => {
        const essai = { ...coupe, [nom]: arrondir(borner(valeur, 0, etat.duree)) };
        const autres = etat.montage.coupes.filter((autre) => autre !== coupe);
        if (essai.fin - essai.debut < 0.05) {
          afficherMessage("Un passage doit finir après son début.", true);
          return;
        }
        etat.montage.coupes = autres;
        if (!essayerCoupe(essai)) {
          etat.montage.coupes = [...autres, coupe].sort((a, b) => a.debut - b.debut);
        }
      };
      ligne.append(
        "Retiré de",
        champTemps(coupe.debut, `Début du passage retiré ${index + 1}, en secondes`, changer("debut")),
        "à",
        champTemps(coupe.fin, `Fin du passage retiré ${index + 1}, en secondes`, changer("fin")),
        boutonRetirer(`Remettre le passage ${index + 1}`, () => {
          etat.montage.coupes.splice(index, 1);
          afficherCoupes();
          modifier();
        })
      );
      listeCoupes.append(ligne);
    });
    majDuree();
  }

  listeCoupes.addEventListener("relire", afficherCoupes);

  element("btn-commencer").addEventListener("click", () => {
    const instant = arrondir(source.currentTime);
    if (instant >= 0.05) {
      etat.montage.coupes = etat.montage.coupes.filter((coupe) => coupe.debut > 0);
      essayerCoupe({ debut: 0, fin: instant });
    }
  });
  element("btn-finir").addEventListener("click", () => {
    const instant = arrondir(source.currentTime);
    if (etat.duree - instant >= 0.05) {
      etat.montage.coupes = etat.montage.coupes.filter(
        (coupe) => coupe.fin < etat.duree
      );
      essayerCoupe({ debut: instant, fin: arrondir(etat.duree - 0.0005) });
    }
  });
  element("btn-retirer").addEventListener("click", () => {
    const debut = arrondir(source.currentTime);
    const fin = arrondir(Math.min(debut + 1, etat.duree - 0.0005));
    if (fin - debut < 0.05) {
      afficherMessage("La lecture est à la fin du clip.", true);
    } else if (essayerCoupe({ debut, fin })) {
      ouvrirOnglet("coupes");
      const rang = etat.montage.coupes.findIndex((coupe) => coupe.debut === debut);
      listeCoupes.children[rang].querySelectorAll("input")[1].select();
    }
  });

  function animer() {
    // La lecture saute les passages retirés, comme dans la vidéo créée.
    const coupe = coupesFusionnees().find(
      ({ debut, fin }) => source.currentTime >= debut && source.currentTime < fin
    );
    if (coupe && !source.seeking) {
      if (etat.duree - coupe.fin < 0.05) {
        source.pause();
      } else {
        source.currentTime = coupe.fin;
      }
    }
    dessiner();
    if (!source.paused && !source.ended) {
      window.requestAnimationFrame(animer);
    }
  }

  function allerA(instant) {
    montrerFinale(false);
    arreterAttente();
    source.currentTime = borner(instant, 0, Math.max(0, etat.duree - 0.05));
  }

  /* Cadrages */

  function finPlan(index) {
    const suivant = etat.montage.plans[index + 1];
    return suivant ? suivant.debut : etat.duree;
  }

  function champTemps(valeur, libelle, auChangement) {
    const champ = document.createElement("input");
    champ.type = "number";
    champ.step = "0.1";
    champ.min = "0";
    champ.className = "champ-temps";
    champ.value = String(Math.round(valeur * 100) / 100);
    champ.setAttribute("aria-label", libelle);
    champ.addEventListener("change", () => {
      const nombre = champ.valueAsNumber;
      if (Number.isFinite(nombre)) {
        auChangement(nombre);
      }
      champ.dispatchEvent(new CustomEvent("relire", { bubbles: true }));
    });
    return champ;
  }

  function boutonRetirer(libelle, action) {
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "bouton-retirer";
    bouton.textContent = "✕";
    bouton.title = libelle;
    bouton.setAttribute("aria-label", libelle);
    bouton.addEventListener("click", () => {
      // La ligne disparaît : le clavier passe à la suivante, ou à l'onglet.
      const lignes = bouton.closest("ol");
      const rang = [...lignes.children].indexOf(bouton.closest("li"));
      action();
      const restantes = [...lignes.children];
      const voisine = restantes[Math.min(rang, restantes.length - 1)];
      const onglet = element(lignes.closest("[role=tabpanel]").getAttribute("aria-labelledby"));
      (voisine?.querySelector(".bouton-retirer") || onglet).focus();
    });
    return bouton;
  }

  function afficherPlans() {
    const plans = etat.montage.plans;
    frise.textContent = "";
    listePlans.textContent = "";
    plans.forEach((plan, index) => {
      const duree = finPlan(index) - plan.debut;
      const partie = document.createElement("button");
      partie.type = "button";
      partie.dataset.cadrage = plan.cadrage;
      partie.style.flexGrow = String(duree);
      partie.textContent = CADRAGES[plan.cadrage];
      partie.title = `${CADRAGES[plan.cadrage]}, ${formaterTemps(plan.debut)} à ${formaterTemps(finPlan(index))}`;
      partie.addEventListener("click", () => {
        allerA(plan.debut);
        ouvrirOnglet("cadrage");
      });
      frise.append(partie);

      const ligne = document.createElement("li");
      if (index === 0) {
        const debut = document.createElement("span");
        debut.className = "debut-fixe";
        debut.textContent = "Au début";
        ligne.append(debut);
      } else {
        ligne.append(
          champTemps(plan.debut, `Début de la partie ${index + 1}, en secondes`, (valeur) => {
            plan.debut = arrondir(
              borner(
                valeur,
                plans[index - 1].debut + DUREE_MIN_PLAN,
                finPlan(index) - DUREE_MIN_PLAN
              )
            );
            modifier();
          })
        );
      }
      const choix = document.createElement("select");
      choix.setAttribute("aria-label", `Cadrage de la partie ${index + 1}`);
      Object.entries(CADRAGES).forEach(([valeur, nom]) => {
        choix.add(new Option(nom, valeur, false, valeur === plan.cadrage));
      });
      choix.addEventListener("change", () => {
        plan.cadrage = choix.value;
        if (planA(source.currentTime) !== index) {
          allerA(plan.debut);
        }
        afficherPlans();
        listePlans.querySelectorAll("select")[index].focus();
        modifier();
      });
      ligne.append(choix);
      if (index > 0) {
        ligne.append(
          boutonRetirer(`Retirer la partie ${index + 1}`, () => {
            plans.splice(index, 1);
            afficherPlans();
            modifier();
          })
        );
      }
      listePlans.append(ligne);
    });
    const utilise = (...noms) => plans.some((plan) => noms.includes(plan.cadrage));
    element("champ-centre-jeu").hidden = !utilise("camera-jeu", "jeu-large", "jeu-plein");
    element("champ-centre-camera").hidden = !utilise("camera-seule", "camera-pleine");
  }

  boutonCouper.addEventListener("click", () => {
    const instant = arrondir(source.currentTime);
    const index = planA(instant);
    const plan = etat.montage.plans[index];
    if (
      instant - plan.debut < DUREE_MIN_PLAN ||
      finPlan(index) - instant < DUREE_MIN_PLAN
    ) {
      afficherMessage(
        "Place d'abord la lecture à l'endroit où le cadrage doit changer.",
        true
      );
      return;
    }
    etat.montage.plans.splice(index + 1, 0, {
      debut: instant,
      cadrage: plan.cadrage === "jeu-large" ? "camera-jeu" : "jeu-large",
    });
    afficherPlans();
    listePlans.querySelectorAll("select")[index + 1].focus();
    modifier();
  });

  listePlans.addEventListener("relire", afficherPlans);

  /* Sous-titres */

  function afficherTextes() {
    remplirTextes(listeTextes, etat.montage.sous_titres, "sous-titre");
    remplirTextes(listeTitres, etat.montage.titres, "titre");
    afficherBlocs();
    afficherTextesVideo();
  }

  function afficherTextesVideo() {
    const affiches = etat.montage.afficher_sous_titres;
    element("afficher-textes").checked = affiches;
    element("textes-masques").hidden = affiches || etat.montage.sous_titres.length === 0;
  }
  element("afficher-textes").addEventListener("change", (evenement) => {
    etat.montage.afficher_sous_titres = evenement.target.checked;
    afficherTextesVideo();
    modifier();
  });

  function afficherBlocs() {
    [
      [pisteTextes, etat.montage.sous_titres, listeTextes, "textes", "sous-titre"],
      [pisteTitres, etat.montage.titres, listeTitres, "titres", "titre"],
    ].forEach(([piste, textes, conteneur, onglet, nom]) => {
      piste.textContent = "";
      element(`nombre-${onglet}`).textContent = textes.length || "";
      textes.forEach((texte, index) => {
        const bloc = document.createElement("button");
        bloc.type = "button";
        bloc.style.left = pourcent(texte.debut);
        bloc.style.width = pourcent(texte.fin - texte.debut);
        bloc.textContent = texte.texte;
        bloc.title = `${formaterTemps(texte.debut)} : ${texte.texte}`;
        bloc.setAttribute("aria-label", `Modifier le ${nom} ${index + 1} : ${texte.texte}`);
        bloc.addEventListener("click", () => {
          ouvrirOnglet(onglet);
          conteneur.querySelectorAll("textarea")[index].focus();
        });
        piste.append(bloc);
      });
    });
  }

  function remplirTextes(conteneur, textes, nom) {
    conteneur.textContent = "";
    textes.forEach((texte, index) => {
      const ligne = document.createElement("li");
      const numero = index + 1;
      const debut = document.createElement("span");
      debut.className = "debut-fixe";
      debut.textContent = formaterTemps(texte.debut);
      const champ = document.createElement("textarea");
      champ.rows = 1;
      champ.maxLength = 500;
      champ.value = texte.texte;
      champ.setAttribute("aria-label", `Texte du ${nom} ${numero}`);
      champ.addEventListener("focus", () => {
        if (source.currentTime < texte.debut || source.currentTime >= texte.fin) {
          source.pause();
          allerA(texte.debut + 0.01);
        }
      });
      champ.addEventListener("input", () => {
        texte.texte = champ.value;
        afficherBlocs();
        modifier();
      });
      const temps = document.createElement("div");
      temps.className = "temps-texte";
      temps.append(
        champTemps(texte.debut, `Début du ${nom} ${numero}, en secondes`, (valeur) => {
          texte.debut = arrondir(borner(valeur, 0, texte.fin - 0.1));
          modifier();
        }),
        "à",
        champTemps(texte.fin, `Fin du ${nom} ${numero}, en secondes`, (valeur) => {
          texte.fin = arrondir(borner(valeur, texte.debut + 0.1, etat.duree));
          modifier();
        })
      );
      ligne.append(
        debut,
        champ,
        temps,
        boutonRetirer(`Retirer le ${nom} ${numero}`, () => {
          textes.splice(index, 1);
          afficherTextes();
          modifier();
        })
      );
      conteneur.append(ligne);
    });
  }

  [listeTextes, listeTitres].forEach((conteneur) => {
    conteneur.addEventListener("relire", () => {
      etat.montage.sous_titres.sort((a, b) => a.debut - b.debut);
      etat.montage.titres.sort((a, b) => a.debut - b.debut);
      afficherTextes();
    });
  });

  function ajouterTexte(conteneur, textes, duree, nom) {
    source.pause();
    const debut = arrondir(source.currentTime);
    const suivant = textes.find((texte) => texte.debut > debut);
    const fin = arrondir(Math.min(debut + duree, suivant ? suivant.debut : etat.duree));
    if (
      fin - debut < 0.3 ||
      textes.some(
        (texte) => debut >= texte.debut && debut < texte.fin
      )
    ) {
      afficherMessage(`Il y a déjà un ${nom} à cet endroit.`, true);
      return;
    }
    const nouveau = { debut, fin, texte: "Nouveau texte" };
    textes.push(nouveau);
    textes.sort((a, b) => a.debut - b.debut);
    afficherTextes();
    const champ = conteneur.querySelectorAll("textarea")[textes.indexOf(nouveau)];
    champ.focus();
    champ.select();
    modifier();
  }

  boutonAjouterTexte.addEventListener("click", () => {
    ajouterTexte(listeTextes, etat.montage.sous_titres, 2, "sous-titre");
  });
  element("btn-ajouter-titre").addEventListener("click", () => {
    ajouterTexte(listeTitres, etat.montage.titres, 4, "titre");
  });

  /* Voix de synthèse */

  const texteVoix = element("texte-voix");
  const choixVoix = element("nom-voix");
  const modeVoix = element("mode-voix");
  const vitesseVoix = element("vitesse-voix");
  const volumeVoix = element("volume-voix");
  const effetVoix = element("effet-voix");
  const ambianceIntro = element("ambiance-intro");
  const dureeIntro = element("duree-min-intro");
  const fichierImageIntro = element("fichier-image-intro");
  const boutonImageIntro = element("btn-image-intro");
  const boutonVoixNaturelles = element("btn-voix-naturelles");
  const etatVoix = element("voix-etat");
  const boutonEcouterVoix = element("btn-voix-ecouter");
  const lecteurVoix = element("lecteur-voix");
  const pisteVoix = element("piste-voix");
  let voixInstallees = null;
  let lectureVoix = ""; // réglages de la lecture chargée, pour savoir si elle est à jour
  let minuteurVoix = 0;
  let minuteurNaturelles = 0;
  let minuteurIntro = 0; // silence avant ou après la voix, pendant l'aperçu d'une intro
  let attenteVoix = false; // la voix est lue sur l'image figée, avant le clip

  function direVoix(texte, erreur = false) {
    etatVoix.textContent = texte;
    etatVoix.classList.toggle("erreur", erreur);
  }

  const signatureVoix = ({ texte, nom, vitesse, effet }) =>
    JSON.stringify([texte.trim(), nom, vitesse, effet]);
  const voixPrete = () =>
    etat.montage.voix.texte.trim() !== "" && lectureVoix === signatureVoix(etat.montage.voix);
  // Avant que Windows l'ait lue, la durée est estimée d'après la longueur du texte.
  const dureeVoix = () =>
    voixPrete() && Number.isFinite(lecteurVoix.duration)
      ? lecteurVoix.duration
      : 0.5 + etat.montage.voix.texte.length / 15 / etat.montage.voix.vitesse;
  const voixAvant = () =>
    etat.montage.voix.mode !== "dessus" && etat.montage.voix.texte.trim() !== "";
  const introVoulue = () => voixAvant() && etat.montage.voix.mode === "intro";
  // Temps laissé à l'image avant le premier mot, comme dans la vidéo créée.
  function avanceVoix() {
    if (!introVoulue()) {
      return 0;
    }
    const [mini, maxi, part] = etat.geometrie.avance_intro;
    const reste = etat.montage.voix.duree_intro - dureeVoix() - etat.geometrie.pause_intro;
    return borner(part * reste, mini, maxi);
  }
  function dureeFigee() {
    if (!introVoulue()) {
      return voixAvant() ? dureeVoix() : 0;
    }
    const lecture = avanceVoix() + dureeVoix() + etat.geometrie.pause_intro;
    return Math.max(etat.montage.voix.duree_intro, lecture);
  }

  function afficherReglagesVoix() {
    const { texte, debut, volume, vitesse, mode } = etat.montage.voix;
    const avant = mode !== "dessus";
    const intro = mode === "intro";
    element("sortie-vitesse-voix").textContent = `× ${vitesse.toFixed(2).replace(".", ",")}`;
    element("sortie-volume-voix").textContent = `${Math.round(volume * 100)} %`;
    element("sortie-duree-intro").textContent = `${formaterNombre(etat.montage.voix.duree_intro)} s`;
    element("debut-voix").textContent = formaterTemps(debut);
    element("btn-voix-debut").hidden = avant || debut === 0;
    element("btn-voix-ici").hidden = avant;
    element("aide-voix-dessus").hidden = avant;
    element("aide-voix-avant").hidden = mode !== "avant";
    element("aide-voix-intro").hidden = !intro;
    element("reglages-intro").hidden = !intro;
    afficherDureeIntro();
    lecteurVoix.volume = volume;
    const presente = texte.trim() !== "";
    boutonEcouterVoix.disabled = !presente;
    // Lue avant le clip, elle n'a pas de place sur la frise.
    element("nom-piste-voix").hidden = !presente || avant;
    pisteVoix.hidden = !presente || avant;
    pisteVoix.textContent = "";
    if (presente && !avant) {
      const bloc = document.createElement("button");
      bloc.type = "button";
      bloc.style.left = pourcent(debut);
      bloc.style.width = pourcent(Math.min(dureeVoix(), etat.duree - debut));
      bloc.textContent = texte;
      bloc.title = `${formaterTemps(debut)} : ${texte}`;
      bloc.setAttribute("aria-label", `Modifier la voix : ${texte}`);
      bloc.addEventListener("click", () => {
        ouvrirOnglet("voix");
        chargerVoix();
        texteVoix.focus();
      });
      pisteVoix.append(bloc);
    }
  }

  const formaterNombre = (valeur) => valeur.toFixed(1).replace(".", ",").replace(",0", "");

  // Au-delà de quelques secondes, les gens passent à la vidéo suivante.
  function afficherDureeIntro() {
    const message = element("duree-intro");
    message.hidden = !introVoulue();
    if (message.hidden) {
      return;
    }
    const duree = dureeFigee();
    const longue = duree > 5;
    message.classList.toggle("erreur", longue);
    let conseil = "";
    if (longue) {
      conseil = "C'est long : les gens risquent de passer la vidéo.";
    } else if (duree > etat.montage.voix.duree_intro + 0.05) {
      conseil = "La voix a besoin de plus de temps que la durée choisie.";
    }
    message.textContent =
      `L'intro dure ${voixPrete() ? "" : "environ "}${formaterNombre(duree)} s. ${conseil}`.trim();
  }

  function afficherImageIntro() {
    const { image } = etat.montage.voix;
    const apercu = element("apercu-image-intro");
    apercu.hidden = !image;
    if (image) {
      apercu.src = `${clipActuel().intro_url}?v=${Date.now()}`;
    } else {
      apercu.removeAttribute("src");
    }
    element("nom-image-intro").textContent = image ? "Image" : "Image : celle du clip";
    element("btn-retirer-image-intro").hidden = !image;
  }

  function afficherVoix() {
    const { texte, nom, volume, vitesse, mode, effet, ambiance } = etat.montage.voix;
    if (texteVoix.value !== texte) {
      texteVoix.value = texte;
    }
    choixVoix.replaceChildren(
      ...(voixInstallees || []).map((voix) => new Option(`${voix.nom} (${voix.langue})`, voix.nom))
    );
    if (nom && !(voixInstallees || []).some((voix) => voix.nom === nom)) {
      choixVoix.add(new Option(nom, nom));
    }
    if (nom) {
      choixVoix.value = nom;
    }
    choixVoix.disabled = choixVoix.options.length === 0;
    vitesseVoix.value = String(vitesse);
    volumeVoix.value = String(volume);
    modeVoix.value = mode;
    effetVoix.value = effet;
    ambianceIntro.value = ambiance;
    dureeIntro.value = String(etat.montage.voix.duree_intro);
    afficherImageIntro();
    arreterAttente();
    lecteurVoix.pause();
    direVoix("");
    afficherReglagesVoix();
    if (texte.trim()) {
      preparerVoix();
    }
  }

  // La liste demande une seconde à Windows : elle est lue à la première ouverture.
  async function chargerVoix() {
    if (voixInstallees !== null) {
      return;
    }
    voixInstallees = [];
    direVoix("Recherche des voix…");
    try {
      const donnees = await demander(page.dataset.voixUrl);
      afficherNaturelles(donnees.naturelles);
      voixInstallees = donnees.voix;
      if (etat.montage) {
        afficherVoix();
      }
      if (donnees.erreur || voixInstallees.length === 0) {
        direVoix(donnees.erreur || "Aucune voix n'est installée dans Windows.", true);
      }
    } catch (erreur) {
      voixInstallees = null;
      direVoix(`Voix indisponibles : ${erreur.message}.`, true);
    }
  }
  element("onglet-voix").addEventListener("click", chargerVoix);
  element("onglet-voix").addEventListener("focus", chargerVoix);

  // Voix naturelles : rien n'est téléchargé sans un clic.
  function afficherNaturelles(naturelles) {
    const { installees, en_cours: enCours, recu, total, erreur } = naturelles;
    const taille = (octets) => Math.round(octets / 1e6);
    const barre = element("voix-naturelles-barre");
    element("voix-naturelles").hidden = installees;
    barre.hidden = !enCours;
    barre.value = Math.min(1, recu / total);
    boutonVoixNaturelles.hidden = enCours;
    const message = element("voix-naturelles-etat");
    message.classList.toggle("erreur", Boolean(erreur));
    if (enCours) {
      message.textContent = `Téléchargement des voix : ${taille(recu)} Mo sur ${taille(total)}.`;
      window.clearTimeout(minuteurNaturelles);
      minuteurNaturelles = window.setTimeout(suivreNaturelles, 1000);
    } else if (erreur) {
      message.textContent = `Voix naturelles : ${erreur}.`;
    } else {
      message.textContent =
        `Des voix moins robotiques, gratuites, peuvent être ajoutées (${taille(total)} Mo). ` +
        "Une fois téléchargées, elles marchent sans Internet.";
    }
  }

  async function suivreNaturelles() {
    try {
      const naturelles = await demander(page.dataset.voixNaturellesUrl);
      afficherNaturelles(naturelles);
      if (naturelles.installees) {
        voixInstallees = null;
        await chargerVoix();
      }
    } catch (erreur) {
      boutonVoixNaturelles.hidden = false;
      element("voix-naturelles-etat").textContent = `Voix naturelles : ${erreur.message}.`;
    }
  }

  boutonVoixNaturelles.addEventListener("click", async () => {
    boutonVoixNaturelles.hidden = true;
    try {
      afficherNaturelles(await demander(page.dataset.voixNaturellesUrl, { method: "POST" }));
    } catch (erreur) {
      boutonVoixNaturelles.hidden = false;
      element("voix-naturelles-etat").textContent = `Voix naturelles : ${erreur.message}.`;
    }
  });

  // Charge la lecture du texte ; vrai si elle correspond aux réglages actuels.
  async function preparerVoix() {
    window.clearTimeout(minuteurVoix);
    const voulue = etat.montage.voix;
    const signature = signatureVoix(voulue);
    if (!voulue.texte.trim() || lectureVoix === signature) {
      return voixPrete();
    }
    direVoix("Préparation de la voix…");
    try {
      const reponse = await fetch(page.dataset.essaiVoixUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(voulue),
      });
      if (!reponse.ok) {
        const donnees = await reponse.json().catch(() => ({}));
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      const son = await reponse.blob();
      // Le texte ou le clip a pu changer pendant ce temps.
      if (!etat.montage || signatureVoix(etat.montage.voix) !== signature) {
        return false;
      }
      URL.revokeObjectURL(lecteurVoix.src);
      lecteurVoix.src = URL.createObjectURL(son);
      lectureVoix = signature;
      direVoix("");
      return true;
    } catch (erreur) {
      if (etat.montage && signatureVoix(etat.montage.voix) === signature) {
        direVoix(`Voix impossible : ${erreur.message}.`, true);
      }
      return false;
    }
  }
  lecteurVoix.addEventListener("loadedmetadata", () => {
    if (etat.montage) {
      afficherReglagesVoix();
      majDuree();
    }
  });

  function changerVoix() {
    arreterAttente();
    Object.assign(etat.montage.voix, {
      texte: texteVoix.value,
      nom: choixVoix.value,
      volume: volumeVoix.valueAsNumber,
      vitesse: vitesseVoix.valueAsNumber,
      mode: modeVoix.value,
      effet: effetVoix.value,
      ambiance: ambianceIntro.value,
      duree_intro: dureeIntro.valueAsNumber,
    });
    afficherReglagesVoix();
    modifier();
    window.clearTimeout(minuteurVoix);
    minuteurVoix = window.setTimeout(preparerVoix, 900);
  }
  [texteVoix, vitesseVoix, volumeVoix, dureeIntro].forEach((champ) => {
    champ.addEventListener("input", changerVoix);
  });
  choixVoix.addEventListener("change", changerVoix);
  [modeVoix, effetVoix, ambianceIntro].forEach((champ) => {
    champ.addEventListener("change", changerVoix);
  });

  function changerImageIntro(image) {
    etat.montage.voix.image = image;
    afficherImageIntro();
    modifier();
  }
  element("btn-retirer-image-intro").addEventListener("click", () => changerImageIntro(false));
  boutonImageIntro.addEventListener("click", () => fichierImageIntro.click());
  fichierImageIntro.addEventListener("change", async () => {
    const [fichier] = fichierImageIntro.files;
    fichierImageIntro.value = "";
    if (!fichier) {
      return;
    }
    const clip = clipActuel();
    const montage = etat.montage;
    boutonImageIntro.disabled = true;
    try {
      await demander(clip.intro_url, { method: "POST", body: fichier });
      if (etat.montage === montage) {
        direVoix("");
        changerImageIntro(true);
      }
    } catch (erreur) {
      direVoix(`Image non ajoutée : ${erreur.message}.`, true);
    } finally {
      boutonImageIntro.disabled = false;
    }
  });

  function placerVoix(debut) {
    etat.montage.voix.debut = arrondir(borner(debut, 0, etat.duree));
    afficherReglagesVoix();
    modifier();
  }
  element("btn-voix-ici").addEventListener("click", () => placerVoix(source.currentTime));
  element("btn-voix-debut").addEventListener("click", () => placerVoix(0));

  element("btn-voix-titre").addEventListener("click", () => {
    const texte = etat.montage.titres[0]?.texte || titreYoutube.value.trim();
    if (!texte) {
      direVoix("Ce clip n'a pas encore de titre.", true);
      return;
    }
    texteVoix.value = texte.slice(0, texteVoix.maxLength);
    changerVoix();
  });

  // Joue la voix avec l'aperçu, et baisse le clip comme dans la vidéo créée.
  function suivreVoix(replacer = false) {
    if (!etat.montage) {
      return;
    }
    if (attenteVoix) {
      return;
    }
    if (voixAvant()) {
      source.volume = 1;
      lecteurMusique.volume = etat.montage.volume_musique;
      lecteurVoix.pause();
      return;
    }
    const ecoule = tempsMonte(source.currentTime) - tempsMonte(etat.montage.voix.debut);
    const dedans = voixPrete() && ecoule >= 0 && ecoule < dureeVoix();
    const reste = dedans ? etat.geometrie.volume_sous_voix : 1;
    source.volume = reste;
    lecteurMusique.volume = etat.montage.volume_musique * reste;
    if (!dedans || source.paused) {
      lecteurVoix.pause();
    } else if (lecteurVoix.paused || replacer) {
      lecteurVoix.currentTime = ecoule;
      lecteurVoix.play().catch(() => {});
    }
  }

  // Première image gardée : la vidéo commence là.
  function premierInstant() {
    const [coupe] = coupesFusionnees();
    return coupe && coupe.debut < 0.05 ? coupe.fin : 0;
  }

  // Lit la voix sur l'image figée ; le clip démarre quand elle a fini.
  function lancerAttente() {
    allerA(premierInstant());
    attenteVoix = true;
    element("lecture-libelle").textContent = "Pause";
    lecteurVoix.currentTime = 0;
    minuteurIntro = window.setTimeout(
      () => lecteurVoix.play().catch(arreterAttente), avanceVoix() * 1000
    );
    if (lecteurMusique.hasAttribute("src")) {
      lecteurMusique.volume = etat.montage.volume_musique * etat.geometrie.volume_sous_voix;
      lecteurMusique.currentTime = 0;
      lecteurMusique.play().catch(() => {});
    }
    dessiner();
  }

  function arreterAttente() {
    if (!attenteVoix) {
      return;
    }
    attenteVoix = false;
    window.clearTimeout(minuteurIntro);
    lecteurVoix.pause();
    lecteurMusique.pause();
    element("lecture-libelle").textContent = "Lire";
    dessiner();
  }
  lecteurVoix.addEventListener("ended", () => {
    if (attenteVoix) {
      minuteurIntro = window.setTimeout(() => {
        arreterAttente();
        source.play().catch(() => {});
      }, Math.max(0, dureeFigee() - avanceVoix() - dureeVoix()) * 1000);
    }
  });

  boutonEcouterVoix.addEventListener("click", async () => {
    boutonEcouterVoix.disabled = true;
    if (await preparerVoix()) {
      source.pause();
      if (voixAvant()) {
        lancerAttente();
      } else {
        allerA(etat.montage.voix.debut);
        source.play().catch(() => {});
      }
    }
    boutonEcouterVoix.disabled = false;
  });

  /* Musique de fond */

  function afficherMusique() {
    const { musique, volume_musique: volume } = etat.montage;
    afficherCredit();
    choixMusique.textContent = "";
    choixMusique.add(new Option("Aucune", ""));
    const noms = etat.musiques.includes(musique) || !musique
      ? etat.musiques
      : [...etat.musiques, musique];
    noms.forEach((nom) => choixMusique.add(new Option(nom, nom)));
    choixMusique.value = musique || "";
    volumeMusique.value = String(volume);
    volumeMusique.disabled = !musique;
    element("sortie-volume").textContent = `${Math.round(volume * 100)} %`;
    volumeMusique.setAttribute("aria-valuetext", `${Math.round(volume * 100)} %`);
    lecteurMusique.volume = volume;
    const url = musique
      ? page.dataset.mediaMusiqueUrl + encodeURIComponent(musique)
      : null;
    if (lecteurMusique.getAttribute("src") !== url) {
      lecteurMusique.pause();
      if (url) {
        lecteurMusique.src = url;
      } else {
        lecteurMusique.removeAttribute("src");
      }
      synchroniserMusique();
    }
  }

  // Instant dans la vidéo montée : la musique commence avec elle.
  function tempsMonte(instant) {
    return coupesFusionnees().reduce(
      (total, { debut, fin }) => total - Math.max(0, Math.min(fin, instant) - debut),
      instant
    );
  }

  function synchroniserMusique() {
    if (attenteVoix) {
      return; // Elle a commencé avec la voix.
    }
    if (!lecteurMusique.hasAttribute("src") || source.paused) {
      lecteurMusique.pause();
      return;
    }
    const instant = dureeFigee() + tempsMonte(source.currentTime);
    const duree = lecteurMusique.duration;
    lecteurMusique.currentTime = Number.isFinite(duree) ? instant % duree : instant;
    lecteurMusique.play().catch(() => {});
  }

  function choisirMusique(nom) {
    const ancienne = etat.montage.musique;
    etat.montage.musique = nom;
    afficherMusique();
    modifier();
    changerCredit(ancienne, nom);
  }
  choixMusique.addEventListener("change", () => choisirMusique(choixMusique.value || null));

  /* Crédit des musiques libres, ajouté aux textes de YouTube et de TikTok */

  const creditDe = (nom) => etat.credits[nom] || null;

  // Retire l'ancienne ligne si elle est restée telle quelle, puis ajoute la nouvelle.
  function texteAvecCredit(texte, ancien, nouveau, maximum) {
    let resultat = texte;
    if (ancien && resultat.includes(ancien.ligne)) {
      const lignes = resultat.split("\n");
      const rang = lignes.indexOf(ancien.ligne);
      if (rang >= 0) {
        // La ligne vide ajoutée avec le crédit part avec lui.
        const vide = rang > 0 && lignes[rang - 1] === "";
        lignes.splice(vide ? rang - 1 : rang, vide ? 2 : 1);
        resultat = lignes.join("\n");
      }
    }
    if (nouveau?.obligatoire && !resultat.includes(nouveau.ligne)) {
      const suite = resultat.trim() ? `${resultat.trimEnd()}\n\n${nouveau.ligne}` : nouveau.ligne;
      if (suite.length > maximum) {
        afficherMessage("Le texte est trop long pour ajouter le crédit de la musique : copie-le à la main.", true);
        return resultat;
      }
      return suite;
    }
    return resultat;
  }

  function changerCredit(ancienne, nouvelle) {
    const ancien = creditDe(ancienne);
    const nouveau = creditDe(nouvelle);
    const description = texteAvecCredit(
      descriptionYoutube.value, ancien, nouveau, descriptionYoutube.maxLength
    );
    if (description !== descriptionYoutube.value) {
      descriptionYoutube.value = description;
      garderTextes();
    }
    ongletTikTok.changerLegende((legende, maximum) =>
      texteAvecCredit(legende, ancien, nouveau, maximum)
    );
  }

  // Une description remplacée par celle de l'IA garde le crédit.
  const avecCredit = (texte) =>
    texteAvecCredit(texte, null, creditDe(etat.montage?.musique), descriptionYoutube.maxLength);

  function afficherCredit() {
    const credit = creditDe(etat.montage.musique);
    element("credit-musique").hidden = !credit;
    element("credit-musique-titre").textContent = credit?.obligatoire
      ? "Crédit à garder dans la description :"
      : "Crédit facultatif :";
    element("credit-musique-ligne").textContent = credit?.ligne || "";
  }

  element("btn-credit-musique").addEventListener("click", async (evenement) => {
    const bouton = evenement.currentTarget;
    bouton.textContent = await navigator.clipboard
      .writeText(creditDe(etat.montage.musique)?.ligne || "")
      .then(() => "✓ Copié", () => "Copie impossible");
    window.setTimeout(() => {
      bouton.textContent = "Copier le crédit";
    }, 2000);
  });

  /* Recherche de musiques libres */

  const champRecherche = element("texte-recherche-musique");
  const boutonRecherche = element("btn-recherche-musique");
  const boutonSuite = element("btn-suite-musique");
  const listeMusiques = element("resultats-musique");
  const lecteurLibre = element("lecteur-musique-libre");
  let recherche = { texte: "", page: 0, nombre: 0 };
  let ecoute = null; // bouton du morceau en cours d'écoute

  function direRecherche(texte, erreur = false) {
    const message = element("recherche-musique-etat");
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  function arreterEcoute() {
    lecteurLibre.pause();
    lecteurLibre.removeAttribute("src");
    if (ecoute) {
      ecoute.textContent = "Écouter";
      ecoute = null;
    }
  }
  lecteurLibre.addEventListener("ended", arreterEcoute);

  // Le fichier passe par le serveur, qui le contrôle avant de le faire écouter.
  async function ecouter(morceau, bouton) {
    const arret = ecoute === bouton;
    arreterEcoute();
    if (arret) {
      return;
    }
    source.pause();
    ecoute = bouton;
    bouton.textContent = "Chargement…";
    const url = `${page.dataset.musiquesLibresUrl}/${morceau.id}/ecoute`;
    try {
      const reponse = await fetch(url);
      if (!reponse.ok) {
        throw new Error((await reponse.json().catch(() => ({}))).erreur || `HTTP ${reponse.status}`);
      }
      const son = await reponse.blob();
      if (ecoute !== bouton) {
        return;
      }
      URL.revokeObjectURL(lecteurLibre.dataset.adresse || "");
      lecteurLibre.dataset.adresse = URL.createObjectURL(son);
      lecteurLibre.src = lecteurLibre.dataset.adresse;
      lecteurLibre.volume = 0.5;
      bouton.textContent = "Arrêter";
      await lecteurLibre.play();
    } catch (erreur) {
      if (ecoute === bouton) {
        arreterEcoute();
        direRecherche(`Écoute impossible : ${erreur.message}.`, true);
      }
    }
  }

  async function ajouterLibre(morceau, bouton) {
    const clip = clipActuel();
    bouton.disabled = true;
    bouton.textContent = "Téléchargement…";
    try {
      const donnees = await demander(`${page.dataset.musiquesLibresUrl}/${morceau.id}`, {
        method: "POST",
      });
      arreterEcoute();
      etat.musiques = donnees.musiques;
      etat.credits = donnees.credits;
      bouton.textContent = "✓ Ajoutée";
      if (etat.montage && clipActuel().montage_url === clip.montage_url) {
        choisirMusique(donnees.ajoutee);
        direRecherche(`« ${morceau.titre} » est ajoutée à ce clip.`);
      }
    } catch (erreur) {
      bouton.textContent = "Ajouter";
      direRecherche(`Musique non ajoutée : ${erreur.message}.`, true);
    }
    bouton.disabled = false;
  }

  function ligneMusique(morceau) {
    const ligne = document.createElement("li");
    const texte = document.createElement("p");
    const details = document.createElement("small");
    const minutes = `${Math.floor(morceau.duree / 60)}:${String(morceau.duree % 60).padStart(2, "0")}`;
    texte.textContent = morceau.titre;
    details.textContent = `${morceau.artiste} · ${minutes} · ${morceau.licence} · ${morceau.source}`;
    texte.append(details);
    const bouton = (libelle, action) => {
      const cree = document.createElement("button");
      cree.type = "button";
      cree.className = "bouton secondaire";
      cree.textContent = libelle;
      cree.setAttribute("aria-description", morceau.titre);
      cree.addEventListener("click", () => action(morceau, cree));
      return cree;
    };
    const lien = document.createElement("a");
    lien.href = morceau.page;
    lien.target = "_blank";
    lien.rel = "noopener noreferrer";
    lien.textContent = "Page du morceau";
    ligne.append(
      texte,
      bouton("Écouter", ecouter),
      bouton(morceau.ajoute ? "✓ Ajoutée" : "Ajouter", ajouterLibre),
      lien
    );
    return ligne;
  }

  async function chercherMusiques(texte, numero) {
    boutonRecherche.disabled = true;
    boutonSuite.disabled = true;
    direRecherche("Recherche…");
    try {
      const donnees = await demander(
        `${page.dataset.musiquesLibresUrl}?q=${encodeURIComponent(texte)}&page=${numero}`
      );
      if (numero === 1) {
        arreterEcoute();
        listeMusiques.textContent = "";
        recherche.nombre = 0;
      }
      recherche = { texte, page: numero, nombre: recherche.nombre + donnees.morceaux.length };
      listeMusiques.append(...donnees.morceaux.map(ligneMusique));
      boutonSuite.hidden = !donnees.suite;
      const reste = donnees.restantes === null
        ? ""
        : ` Il reste ${donnees.restantes} recherche${donnees.restantes > 1 ? "s" : ""} pour aujourd'hui.`;
      direRecherche(((recherche.nombre ? "" : "Aucune musique trouvée, essaie un autre mot.") + reste).trim());
    } catch (erreur) {
      direRecherche(`Recherche impossible : ${erreur.message}.`, true);
    }
    boutonRecherche.disabled = false;
    boutonSuite.disabled = false;
  }

  element("recherche-musique").addEventListener("submit", (evenement) => {
    evenement.preventDefault();
    const texte = champRecherche.value.trim();
    if (texte.length < 2) {
      direRecherche("Écris quelques mots à chercher.", true);
      return;
    }
    chercherMusiques(texte, 1);
  });
  boutonSuite.addEventListener("click", () => chercherMusiques(recherche.texte, recherche.page + 1));
  volumeMusique.addEventListener("input", () => {
    etat.montage.volume_musique = volumeMusique.valueAsNumber;
    afficherMusique();
    modifier();
  });
  boutonAjouterMusique.addEventListener("click", () => fichierMusique.click());
  fichierMusique.addEventListener("change", async () => {
    const fichier = fichierMusique.files[0];
    fichierMusique.value = "";
    if (!fichier) {
      return;
    }
    const clip = clipActuel();
    boutonAjouterMusique.disabled = true;
    try {
      const donnees = await demander(
        `${page.dataset.musiquesUrl}/${encodeURIComponent(fichier.name)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: fichier,
        }
      );
      etat.musiques = donnees.musiques;
      if (etat.montage && clipActuel().montage_url === clip.montage_url) {
        choisirMusique(donnees.ajoutee);
      }
    } catch (erreur) {
      afficherMessage(`Musique non ajoutée : ${erreur.message}.`, true);
    }
    boutonAjouterMusique.disabled = false;
  });

  /* Vidéo créée et actions */

  function chargerFinale() {
    const url = clipActuel().vertical_url;
    if (url) {
      finale.src = url;
    } else {
      finale.removeAttribute("src");
      finale.load();
    }
  }

  function montrerFinale(final) {
    if (etat.final === final) {
      return;
    }
    etat.final = final;
    toile.hidden = final;
    commandes.classList.toggle("inactif", final);
    finale.hidden = !final;
    boutonApercu.setAttribute("aria-pressed", String(!final));
    boutonFinal.setAttribute("aria-pressed", String(final));
    if (final) {
      arreterAttente();
      source.pause();
      chargerFinale();
    } else {
      finale.pause();
    }
  }

  function majActions() {
    const clip = clipActuel();
    const occupe = ["en-attente", "en-cours"].includes(clip.etat);
    boutonCreer.disabled = occupe;
    boutonCreer.textContent = occupe
      ? "Création en cours…"
      : clip.vertical_url
        ? "Refaire la vidéo"
        : "Créer la vidéo";
    boutonFinal.disabled = !clip.vertical_url;
    lienTelecharger.hidden = !clip.vertical_url;
    if (clip.vertical_url) {
      lienTelecharger.href = `${clip.vertical_url}&telecharger=1`;
    }
    if (!clip.vertical_url) {
      montrerFinale(false);
    }
    majYoutube();
    ongletTikTok.maj();
  }

  const ongletTikTok = window.OngletTikTok({
    clipActuel,
    estConnecte: () => etat.tiktokConnecte,
    demander,
    remplacerClip,
    enregistrer,
    suivre: programmerSuivi,
    textesYoutube: () => textesYoutube(),
    dureeVideo,
  });

  /* Envoi sur YouTube */

  function texteYoutube(clip) {
    const { en_cours: enCours, progression, erreur, a_verifier: aVerifier, video } =
      clip.youtube;
    if (enCours) {
      return progression < 100
        ? `Envoi en cours : ${progression} %. Tu peux changer de page, mais laisse l'application ouverte.`
        : "Vidéo reçue, YouTube termine…";
    }
    if (erreur) {
      return erreur;
    }
    if (aVerifier) {
      return "Un envoi a été interrompu. Regarde dans YouTube Studio si la vidéo est arrivée avant de la renvoyer.";
    }
    if (video && clip.file?.actif) {
      return "";
    }
    if (video) {
      const date = new Date(video.date).toLocaleString("fr-FR", {
        dateStyle: "long",
        timeStyle: "short",
      });
      return `Envoyée le ${date}.${
        video.actuelle ? "" : " Tu as changé la vidéo depuis : YouTube garde l'ancienne."
      }`;
    }
    if (clip.etat === "absente" || clip.etat === "erreur") {
      return "Crée d'abord la vidéo avec le bouton en haut.";
    }
    if (clip.etat === "a-refaire") {
      return "Refais d'abord la vidéo : tes corrections n'y sont pas encore.";
    }
    if (clip.etat !== "prete") {
      return "Attends la fin de la création de la vidéo.";
    }
    return etat.clips.some((autre) => autre.youtube.en_cours)
      ? "Un autre clip est en cours d'envoi : attends qu'il soit parti."
      : "";
  }

  function texteFile({ file, tiktok: envoi }) {
    if (!file) {
      if (envoi.en_cours) {
        return "Envoi du brouillon sur TikTok…";
      }
      if (envoi.erreur) {
        return `TikTok : ${envoi.erreur}`;
      }
      return envoi.brouillon?.arrive ? "Brouillon envoyé sur TikTok." : "";
    }
    const date = file.date
      ? new Date(file.date).toLocaleString("fr-FR", {
          weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
        })
      : "";
    const texte = {
      attente: date && !file.date_sure
        ? "Dans la file. Date à voir et à confirmer dans File d'attente."
        : date
        ? `Dans la file, sortie prévue ${date}. À confirmer dans File d'attente.`
        : file.a_placer
        ? "Dans la file. Choisis son jour sur le calendrier de File d'attente."
        : "Dans la file, mais pas prêt à partir : refais la vidéo ou écris un titre.",
      confirme: `Confirmé, va partir tout seul. Sortie ${date}.`,
      incertain: `Envoi à vérifier. Sortie prévue ${date}.`,
      programme: `Programmé sur YouTube. Sortie ${date}.`,
      publie: `Publié ${date}.`,
      annule: "Sortie annulée dans YouTube Studio.",
      supprime: "La vidéo n'est plus sur YouTube.",
      refuse: "YouTube a refusé la vidéo.",
    }[file.etat];
    const tiktok = {
      prevu: "Le brouillon TikTok partira à la même heure, si l'application est ouverte.",
      parti: file.tiktok?.message || "Le brouillon est parti sur TikTok.",
      arret: file.tiktok?.message,
    }[file.tiktok?.etat];
    return [texte, file.actif && file.message, tiktok].filter(Boolean).join(" ");
  }

  function texteSortie({ file, tiktok }) {
    if (!file?.date || !["attente", "confirme", "incertain", "programme", "publie"].includes(file.etat)) {
      return "";
    }
    const date = new Date(file.date).toLocaleString("fr-FR", {
      weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
    });
    const debut = {
      attente: "Sortie prévue, à confirmer :",
      publie: "Sorti sur YouTube :",
    }[file.etat] || "Sortie YouTube :";
    const suite = tiktok.publiee
      ? "✓ fait"
      : tiktok.brouillon
      ? "brouillon à publier"
      : file.tiktok?.etat === "prevu"
      ? "brouillon prévu à la même heure"
      : "à faire";
    return `${debut} ${date}. TikTok : ${suite}.`;
  }

  function majFile(clip) {
    const sortie = texteSortie(clip);
    element("export-sortie").textContent = sortie;
    element("export-sortie").hidden = !sortie;
    const dedans = Boolean(clip.file?.actif);
    boutonFile.hidden = dedans;
    boutonFile.disabled =
      clip.etat !== "prete" || clip.youtube.en_cours || !titreYoutube.value.trim();
    boutonFile.title = boutonFile.disabled
      ? "Il faut une vidéo à jour et un titre."
      : "";
    element("lien-file").hidden = !dedans;
    // Une fois dans la file, la case se trouve dans la page File d'attente.
    const dejaTiktok = Boolean(clip.tiktok.brouillon || clip.tiktok.publiee);
    fileTiktok.closest("label").hidden = dedans || dejaTiktok;
    const texte = texteFile(clip);
    if (etatFile.textContent !== texte) {
      etatFile.textContent = texte;
    }
  }

  function majYoutube() {
    const clip = clipActuel();
    majFile(clip);
    const { en_cours: enCours, progression, erreur, a_verifier: aVerifier, video } =
      clip.youtube;
    const occupe = etat.clips.some((autre) => autre.youtube.en_cours);
    const enFile = clip.file?.actif && clip.file.etat !== "programme";
    boutonEnvoyer.disabled =
      occupe || enFile || !etat.youtubeConnecte || clip.etat !== "prete";
    boutonEnvoyer.title = enFile ? "Retire d'abord ce clip de la file d'attente." : "";
    boutonEnvoyer.textContent = video || aVerifier ? "Renvoyer en privé" : "Envoyer en privé";
    boutonAnnulerEnvoi.hidden = !enCours;
    element("youtube-connexion").hidden = etat.youtubeConnecte;
    lienStudio.hidden = !video;
    if (video) {
      lienStudio.href = video.url;
    }
    barreYoutube.hidden = !enCours;
    barreYoutube.setAttribute("aria-valuenow", String(progression || 0));
    element("youtube-remplie").style.width = `${progression || 0}%`;
    const texte = texteYoutube(clip);
    if (etatYoutube.textContent !== texte) {
      etatYoutube.textContent = texte;
    }
    // Un pourcentage par seconde couvrirait le reste : seule la fin est annoncée.
    etatYoutube.setAttribute("aria-live", enCours ? "off" : "polite");
    etatYoutube.classList.toggle("erreur", !enCours && Boolean(erreur || aVerifier));
  }

  function erreurYoutube(clip, erreur) {
    if (clipActuel().youtube_url === clip.youtube_url) {
      etatYoutube.textContent = erreur.message;
      etatYoutube.classList.add("erreur");
    }
  }

  const textesYoutube = () => ({
    titre: titreYoutube.value,
    description: descriptionYoutube.value,
  });

  async function garderTextes() {
    const clip = clipActuel();
    marquerTitre();
    try {
      remplacerClip(
        await demander(clip.youtube_url, { method: "PUT", corps: textesYoutube() })
      );
    } catch (erreur) {
      erreurYoutube(clip, erreur);
    }
  }

  [titreYoutube, descriptionYoutube].forEach((champ) => {
    champ.addEventListener("change", garderTextes);
  });
  titreYoutube.addEventListener("input", () => {
    titreYoutube.removeAttribute("aria-invalid");
    majFile(clipActuel());
  });

  // Le dernier choix est gardé pour les clips suivants.
  try {
    fileTiktok.checked = localStorage.getItem("file-tiktok") === "1";
  } catch {
    // Sans stockage, la case est simplement décochée au départ.
  }
  fileTiktok.addEventListener("change", () => {
    try {
      localStorage.setItem("file-tiktok", fileTiktok.checked ? "1" : "0");
    } catch {
      // Le choix vaut alors pour cette page seulement.
    }
  });

  const aussiTiktok = () => fileTiktok.checked && !fileTiktok.closest("label").hidden;

  element("btn-copier-textes").addEventListener("click", async (evenement) => {
    const bouton = evenement.currentTarget;
    const { titre, description } = textesYoutube();
    const texte = [titre.trim(), description.trim()].filter(Boolean).join("\n\n");
    let resultat = "Écris d'abord un titre";
    if (texte) {
      resultat = await navigator.clipboard.writeText(texte).then(() => "✓ Copié", () => "Copie impossible");
    }
    bouton.textContent = resultat;
    window.setTimeout(() => {
      bouton.textContent = "Copier titre et description";
    }, 2000);
  });

  boutonFile.addEventListener("click", async () => {
    const clip = clipActuel();
    const deja = Boolean(clip.youtube.video || clip.youtube.a_verifier);
    if (
      deja &&
      !window.confirm("Ce clip a déjà été envoyé. Le programmer créera une deuxième vidéo sur ta chaîne. Continuer ?")
    ) {
      return;
    }
    const corps = {
      ...textesYoutube(),
      renvoyer: deja,
      tiktok: aussiTiktok(),
    };
    boutonFile.disabled = true;
    try {
      if (await enregistrer()) {
        remplacerClip(await demander(clip.file_url, { method: "POST", corps }));
      }
      majYoutube();
    } catch (erreur) {
      majYoutube();
      erreurYoutube(clip, erreur);
    }
  });

  /* Propositions de l'IA locale */

  // Derniers textes mis par l'IA : s'ils n'ont pas été retouchés, une nouvelle
  // demande peut les remplacer.
  let textesIA = { titre: "", description: "" };

  function marquerTitre() {
    listeTitresIA.querySelectorAll("button").forEach((bouton) => {
      bouton.setAttribute(
        "aria-pressed",
        String(bouton.textContent === titreYoutube.value)
      );
    });
  }

  function choisirTitre(titreChoisi) {
    titreYoutube.value = titreChoisi;
    majFile(clipActuel());
    textesIA.titre = titreChoisi;
  }

  function afficherPropositions({ titres, description }) {
    listeTitresIA.textContent = "";
    titres.forEach((texte) => {
      const ligne = document.createElement("li");
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.textContent = texte;
      bouton.addEventListener("click", () => {
        choisirTitre(texte);
        garderTextes();
      });
      ligne.append(bouton);
      listeTitresIA.append(ligne);
    });
    element("youtube-propositions").hidden = titres.length === 0;
    if (titres.length === 0) {
      return;
    }
    if (!titreYoutube.value.trim() || titreYoutube.value === textesIA.titre) {
      choisirTitre(titres[0]);
    }
    const libre =
      !descriptionYoutube.value.trim() ||
      descriptionYoutube.value === creditDe(etat.montage?.musique)?.ligne ||
      descriptionYoutube.value === avecCredit(textesIA.description);
    textesIA.description = description;
    boutonDescription.hidden = libre;
    if (libre) {
      descriptionYoutube.value = avecCredit(description);
    }
    garderTextes();
  }

  boutonDescription.addEventListener("click", () => {
    descriptionYoutube.value = avecCredit(textesIA.description);
    boutonDescription.hidden = true;
    garderTextes();
  });

  function preparerIA(clip) {
    const { jeu, contexte } = clip.youtube;
    // Le jeu est souvent le même dans toute la VOD.
    const voisin = etat.clips.find(
      (autre) => autre.serie === clip.serie && autre.youtube.jeu
    );
    jeuYoutube.value = jeu || voisin?.youtube.jeu || "";
    contexteYoutube.value = contexte;
    textesIA = { titre: "", description: "" };
    etatIA.textContent = "";
    etatIA.classList.remove("erreur");
    afficherPropositions({ titres: [] });
  }

  boutonProposer.addEventListener("click", async () => {
    const clip = clipActuel();
    const memeClip = () => clipActuel().youtube_url === clip.youtube_url;
    const corps = { jeu: jeuYoutube.value, contexte: contexteYoutube.value };
    boutonProposer.disabled = true;
    etatIA.classList.remove("erreur");
    etatIA.textContent = "L'IA regarde le clip et écrit… Compte 10 à 30 secondes.";
    try {
      if (!(await enregistrer())) {
        throw new Error("Tes corrections ne sont pas enregistrées. Réessaie.");
      }
      const donnees = await demander(`${clip.youtube_url}/proposer`, {
        method: "POST",
        corps,
      });
      remplacerClip(donnees.clip);
      if (memeClip()) {
        etatIA.textContent = "Relis avant d'envoyer : l'IA peut se tromper.";
        afficherPropositions(donnees);
      }
    } catch (erreur) {
      if (memeClip()) {
        etatIA.textContent = erreur.message;
        etatIA.classList.add("erreur");
      }
    }
    boutonProposer.disabled = false;
  });

  boutonEnvoyer.addEventListener("click", async () => {
    const clip = clipActuel();
    const deja = Boolean(clip.youtube.video || clip.youtube.a_verifier);
    if (!titreYoutube.value.trim()) {
      erreurYoutube(clip, new Error("Écris d'abord un titre."));
      titreYoutube.setAttribute("aria-invalid", "true");
      titreYoutube.focus();
      return;
    }
    if (
      deja &&
      !window.confirm("Ce clip a déjà été envoyé. Le renvoyer peut créer une deuxième vidéo sur ta chaîne. Continuer ?")
    ) {
      return;
    }
    const tiktok = aussiTiktok();
    if (tiktok && !etat.tiktokConnecte) {
      erreurYoutube(clip, new Error("Connecte ton compte TikTok dans Paramètres, ou décoche « Envoyer aussi sur TikTok »."));
      return;
    }
    const corps = { ...textesYoutube(), renvoyer: deja };
    boutonEnvoyer.disabled = true;
    try {
      if (await enregistrer()) {
        remplacerClip(await demander(clip.youtube_url, { method: "POST", corps }));
        if (tiktok) {
          remplacerClip(await demander(clip.tiktok_url, { method: "POST", corps: {} }));
        }
        programmerSuivi();
      }
      majYoutube();
    } catch (erreur) {
      majYoutube();
      erreurYoutube(clip, erreur);
    }
  });

  boutonAnnulerEnvoi.addEventListener("click", async () => {
    const clip = clipActuel();
    boutonAnnulerEnvoi.disabled = true;
    try {
      remplacerClip(await demander(`${clip.youtube_url}/annuler`, { method: "POST" }));
    } catch (erreur) {
      erreurYoutube(clip, erreur);
    }
    boutonAnnulerEnvoi.disabled = false;
  });

  function afficherMontage(donnees) {
    etat.duree = donnees.duree;
    etat.geometrie = donnees.geometrie;
    etat.montage = {
      plans: donnees.plans,
      centre_jeu: donnees.centre_jeu,
      centre_camera: donnees.centre_camera,
      decalage_texte: donnees.decalage_texte,
      sous_titres: donnees.sous_titres,
      afficher_sous_titres: donnees.afficher_sous_titres,
      coupes: donnees.coupes,
      titres: donnees.titres,
      musique: donnees.musique,
      volume_musique: donnees.volume_musique,
      police: donnees.police,
      police_titre: donnees.police_titre,
      voix: donnees.voix,
    };
    position.max = String(etat.duree);
    centreJeu.value = String(donnees.centre_jeu);
    centreCamera.value = String(donnees.centre_camera);
    hauteurTexte.min = String(donnees.geometrie.decalage_min);
    hauteurTexte.max = String(donnees.geometrie.decalage_max);
    hauteurTexte.value = String(donnees.decalage_texte);
    decrireCurseurs();
    afficherPlans();
    afficherTextes();
    afficherCoupes();
    afficherMusique();
    afficherVoix();
    afficherPolices();
    dessiner();
  }

  async function ouvrir(index) {
    if (etat.modifie && !(await enregistrer())) {
      return;
    }
    arreterAttente();
    etat.index = index;
    etat.montage = null;
    const clip = clipActuel();
    montrerFinale(false);
    source.pause();
    editeur.hidden = true;
    chargement.hidden = false;
    chargement.textContent = "Préparation du montage…";
    chargement.classList.remove("erreur");
    titre.textContent = nomLisible(clip);
    sousTitre.textContent = `${clip.vod_nom}, ${window.ListeVod.lieu(clip)}`;
    majListe();
    afficherMessage("");
    annoncer(clip);
    window.ListeVod.montrer(liste, clip.serie);
    try {
      const donnees = await demander(clip.montage_url);
      if (etat.index !== index) {
        return;
      }
      chargement.hidden = true;
      editeur.hidden = false;
      source.src = clip.source_url;
      afficherMontage(donnees);
      const { titre: titreGarde, description } = clipActuel().youtube;
      titreYoutube.value = titreGarde || (donnees.titres[0]?.texte ?? "").slice(0, 100);
      descriptionYoutube.value = description;
      preparerIA(clipActuel());
      ongletTikTok.ouvrir();
      majActions();
    } catch (erreur) {
      if (etat.index === index) {
        chargement.textContent = `${erreur.message}.`;
        chargement.classList.add("erreur");
      }
    }
  }

  boutonCreer.addEventListener("click", async () => {
    boutonCreer.disabled = true;
    const clip = clipActuel();
    try {
      if (await enregistrer()) {
        montrerFinale(false);
        remplacerClip(await demander(clip.creer_url, { method: "POST" }));
        programmerSuivi();
      }
    } catch (erreur) {
      afficherMessage(`${erreur.message}`, true);
    }
    majActions();
  });

  async function creerPlusieurs(bouton, suffixe) {
    bouton.disabled = true;
    try {
      if (!etat.modifie || (await enregistrer())) {
        await demander(page.dataset.manquantesUrl + suffixe, { method: "POST" });
        const donnees = await demander(page.dataset.exportUrl);
        donnees.clips.forEach(remplacerClip);
        programmerSuivi();
      }
    } catch (erreur) {
      afficherMessage(`${erreur.message}`, true);
    }
    bouton.disabled = false;
  }

  boutonManquantes.addEventListener("click", () => {
    creerPlusieurs(boutonManquantes, "");
  });
  boutonToutes.addEventListener("click", () => {
    const texte =
      "Refaire les vidéos de tous les clips gardés, par exemple après un changement dans Paramètres ? Tes corrections sont conservées.";
    if (window.confirm(texte)) {
      creerPlusieurs(boutonToutes, "?toutes=1");
    }
  });

  boutonAutomatique.addEventListener("click", async () => {
    const clip = clipActuel();
    if (!window.confirm("Remplacer tes corrections de ce clip par le montage automatique ?")) {
      return;
    }
    boutonAutomatique.disabled = true;
    afficherMessage("Recherche du meilleur cadrage…");
    try {
      const donnees = await demander(`${clip.montage_url}?automatique=1`);
      if (clipActuel().montage_url === clip.montage_url) {
        afficherMontage(donnees);
        modifier();
      }
    } catch (erreur) {
      afficherMessage(`${erreur.message}`, true);
    }
    boutonAutomatique.disabled = false;
  });

  boutonApercu.addEventListener("click", () => montrerFinale(false));
  boutonFinal.addEventListener("click", () => montrerFinale(true));

  function basculerLecture() {
    if (attenteVoix) {
      arreterAttente();
    } else if (
      source.paused && voixAvant() && voixPrete() &&
      source.currentTime <= premierInstant() + 0.05
    ) {
      lancerAttente();
    } else if (source.paused) {
      source.play().catch(() => afficherMessage("Lecture impossible.", true));
    } else {
      source.pause();
    }
  }

  boutonLecture.addEventListener("click", basculerLecture);
  document.addEventListener("keydown", (evenement) => {
    const cible = evenement.target;
    const saisie = cible.closest?.(
      "textarea, select, summary, a, .bouton, .menu-lien, .bouton-retirer, .liste-clips button, .menu-plus button, .liste-titres-ia button, input:not([type=range])"
    );
    if (
      evenement.key !== " " || evenement.repeat || evenement.ctrlKey ||
      evenement.altKey || evenement.metaKey || saisie || !etat.montage || etat.final
    ) {
      return;
    }
    // Sans cela, Espace appuierait aussi sur l'onglet ou le bloc choisi.
    evenement.preventDefault();
    basculerLecture();
  });
  source.addEventListener("play", () => {
    element("lecture-libelle").textContent = "Pause";
    synchroniserMusique();
    animer();
  });
  source.addEventListener("pause", () => {
    if (attenteVoix) {
      return;
    }
    element("lecture-libelle").textContent = "Lire";
    lecteurMusique.pause();
    suivreVoix();
  });
  source.addEventListener("seeked", synchroniserMusique);
  source.addEventListener("seeked", () => suivreVoix(true));
  ["loadeddata", "seeked", "timeupdate"].forEach((nom) => {
    source.addEventListener(nom, dessiner);
  });
  position.addEventListener("input", () => allerA(position.valueAsNumber));
  source.addEventListener("seeked", () => {
    position.setAttribute("aria-valuetext", formaterTemps(source.currentTime));
  });
  // Un clic dans le vide d'une piste y place la lecture.
  pistes.querySelectorAll(".piste").forEach((piste) => {
    piste.addEventListener("click", (evenement) => {
      if (evenement.target === piste) {
        const { left, width } = piste.getBoundingClientRect();
        allerA(((evenement.clientX - left) / width) * etat.duree);
      }
    });
  });

  // Un lecteur d'écran dit « 50 % » ou « 40 px plus bas », pas « 0.5 ».
  function decrireCurseurs() {
    [centreJeu, centreCamera].forEach((champ) => {
      champ.setAttribute("aria-valuetext", `${Math.round(champ.valueAsNumber * 100)} %`);
    });
    const ecart = hauteurTexte.valueAsNumber;
    hauteurTexte.setAttribute(
      "aria-valuetext",
      ecart ? `${Math.abs(ecart)} px plus ${ecart < 0 ? "haut" : "bas"}` : "normale"
    );
  }

  [
    [centreJeu, "centre_jeu"],
    [centreCamera, "centre_camera"],
    [hauteurTexte, "decalage_texte"],
  ].forEach(([champ, nom]) => {
    champ.addEventListener("input", () => {
      etat.montage[nom] = champ.valueAsNumber;
      decrireCurseurs();
      modifier();
    });
  });

  Object.entries(choixPolices).forEach(([nom, choix]) => {
    choix.addEventListener("change", () => {
      etat.montage[nom] = choix.value || null;
      chargerPolices();
      modifier();
    });
  });

  window.addEventListener("beforeunload", (evenement) => {
    if (etat.modifie) {
      enregistrer();
      evenement.preventDefault();
    }
  });

  (async () => {
    try {
      const [donnees, { musiques }, { credits }] = await Promise.all([
        demander(page.dataset.exportUrl),
        demander(page.dataset.musiquesUrl),
        demander(`${page.dataset.musiquesLibresUrl}/credits`),
      ]);
      etat.clips = donnees.clips;
      etat.youtubeConnecte = donnees.youtube_connecte;
      etat.tiktokConnecte = donnees.tiktok_connecte;
      etat.musiques = musiques;
      etat.credits = credits;
      afficherListe();
      programmerSuivi();
      if (etat.clips.length > 0) {
        window.Musique.suivre(page.dataset.musiqueUrl, majMusique);
        // Lien « Corriger » de la file d'attente : ouvre directement ce clip.
        const cle = decodeURIComponent(window.location.hash.slice(1));
        const demande = etat.clips.findIndex((clip) => clip.cle === cle);
        await ouvrir(Math.max(0, demande));
        if (demande >= 0) {
          ouvrirOnglet("youtube");
        }
      } else {
        chargement.hidden = true;
        vide.hidden = false;
      }
    } catch (erreur) {
      chargement.textContent = `Chargement impossible : ${erreur.message}.`;
      chargement.classList.add("erreur");
    }
  })();
})();
