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
  const listePlans = element("liste-plans");
  const boutonCouper = element("btn-couper");
  const centreJeu = element("centre-jeu");
  const centreCamera = element("centre-camera");
  const hauteurTexte = element("hauteur-texte");
  const listeTextes = element("liste-textes");
  const boutonAjouterTexte = element("btn-ajouter-texte");
  const pisteVideo = element("piste-video");
  const pisteSons = element("piste-sons");
  const reserve = element("reserve");
  const boutonAjouterClip = element("btn-ajouter-clip");
  const dialogueClips = element("dialogue-clips");
  const fichierClip = element("fichier-clip");
  const fantome = element("fantome");
  const depot = element("depot");
  const boutonCouperClip = element("btn-couper-clip");
  const boutonSupprimer = element("btn-supprimer");
  const boutonAnnuler = element("btn-annuler");
  const choixPolices = { police: element("police-texte"), police_titre: element("police-titre") };
  const alerteMusique = element("alerte-musique");
  const dureeFinale = element("duree-finale");
  const pistes = element("pistes");
  const pisteTextes = element("piste-textes");
  const pisteTitres = element("piste-titres");
  const menuPlus = element("menu-plus");
  const onglets = [...document.querySelectorAll(".onglets [role=tab]")];
  const parties = { montage: element("btn-montage"), publier: element("btn-publier") };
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
    "plein-centre": "Milieu de l'image",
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
    rang: 0, // morceau en cours de lecture
    ajouts: [],
    dureeClip: 0,
    choisi: null, // élément choisi sur la frise : { sorte, objet }
    passe: [], // montages précédents, pour Annuler
    dernier: "",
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
  const passages = () => etat.montage.passages;
  // Un peu de vide après la fin, pour pouvoir y lâcher un clip.
  const dureeAxe = () =>
    axeFige || dureeFigee() + dureeRestante() + Math.max(2, dureeRestante() * 0.12);
  const partAxe = (duree) => `${(duree / dureeAxe()) * 100}%`;
  // Place sur la frise d'un instant du montage : l'intro passe avant les clips.
  const pourcent = (instant) => partAxe(dureeFigee() + instant + decalageBord(instant));
  const placeDe = ({ debut, fin, duree }) =>
    window.Ordre.placer(passages(), debut, fin ?? debut + duree);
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
    const voulu = element(`onglet-${nom}`);
    const partie = voulu.closest(".partie");
    ouvrirPartie(partie.id.slice(7));
    onglets.filter((onglet) => partie.contains(onglet)).forEach((onglet) => {
      const choisi = onglet === voulu;
      onglet.setAttribute("aria-selected", String(choisi));
      onglet.tabIndex = choisi ? 0 : -1;
      element(onglet.getAttribute("aria-controls")).hidden = !choisi;
    });
  }

  // Export a deux parties : le montage, puis l'envoi de la vidéo.
  function ouvrirPartie(nom) {
    Object.entries(parties).forEach(([partie, bouton]) => {
      bouton.setAttribute("aria-pressed", String(partie === nom));
    });
    element("partie-montage").hidden = nom !== "montage";
    element("partie-publier").hidden = nom !== "publier";
    if (nom === "montage" && etat.montage) {
      afficherFrise();
    }
  }
  Object.entries(parties).forEach(([nom, bouton]) => {
    bouton.addEventListener("click", () => ouvrirPartie(nom));
  });

  onglets.forEach((onglet) => {
    onglet.addEventListener("click", () => ouvrirOnglet(onglet.id.slice(7)));
    onglet.addEventListener("keydown", (evenement) => {
      const pas = { ArrowRight: 1, ArrowLeft: -1 }[evenement.key];
      if (pas) {
        evenement.preventDefault();
        const voisins = [...onglet.parentElement.querySelectorAll("[role=tab]")];
        const voisin = voisins[(voisins.indexOf(onglet) + pas + voisins.length) % voisins.length];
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
    let groupe = null;
    let clipsSerie = null;
    etat.clips.forEach((clip, index) => {
      if (clip.groupe !== groupe) {
        groupe = clip.groupe;
        clipsSerie = window.ListeVod.ajouter(liste, clip);
      }
      const ligne = document.createElement("li");
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.className = "clip-item";
      const nom = window.ListeVod.nommer(clip);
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
      ...zones.flatMap(([debut, fin]) =>
        window.Ordre.parties(passages(), debut, Math.min(fin, etat.dureeClip)).map(([a, b]) => {
          const zone = document.createElement("button");
          zone.type = "button";
          zone.style.left = pourcent(a);
          zone.style.width = partAxe(b - a);
          zone.title = `Musique possible, de ${formaterTemps(a)} à ${formaterTemps(b)}`;
          zone.setAttribute("aria-label", zone.title);
          zone.addEventListener("click", () => allerMonte(a));
          return zone;
        })
      )
    );
    // Un passage entièrement coupé n'est plus dans la vidéo.
    window.Musique.detailler(
      alerteMusique,
      clipActuel().cle,
      (debut) => {
        allerA(debut);
        source.play().catch(() => {});
      },
      ([debut, fin]) =>
        window.Ordre.parties(passages(), debut, Math.min(fin, etat.dureeClip)).length > 0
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
    noterAvant();
    majDuree();
    etat.modifie = true;
    window.clearTimeout(etat.minuteur);
    etat.minuteur = window.setTimeout(enregistrer, DELAI_ENREGISTREMENT);
    dessiner();
  }

  let champEnCours = null;

  // Garde le montage d'avant. Une suite de lettres tapées ne compte que pour un retour.
  function noterAvant() {
    const actuel = JSON.stringify(etat.montage);
    if (actuel === etat.dernier) {
      return;
    }
    const actif = document.activeElement;
    const champ = actif?.matches("textarea, input") ? actif : null;
    if (!champ || champ !== champEnCours) {
      etat.passe.push(etat.dernier);
      etat.passe.splice(0, etat.passe.length - 100);
    }
    champEnCours = champ;
    etat.dernier = actuel;
    boutonAnnuler.disabled = false;
  }
  document.addEventListener("focusout", () => {
    champEnCours = null;
  });

  function annuler() {
    if (!etat.passe.length) {
      return;
    }
    const instant = instantVideo();
    etat.dernier = etat.passe.pop();
    etat.montage = JSON.parse(etat.dernier);
    etat.choisi = null;
    champEnCours = null;
    boutonAnnuler.disabled = etat.passe.length === 0;
    afficherTout();
    allerVideo(instant);
    modifier();
  }
  boutonAnnuler.addEventListener("click", annuler);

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
  function peindre(cible, video, [x, y, l, h], ...place) {
    const echelle = Math.min(1920 / video.videoWidth, 1080 / video.videoHeight);
    const gauche = (1920 - video.videoWidth * echelle) / 2;
    const haut = (1080 - video.videoHeight * echelle) / 2;
    cible.fillStyle = "#000";
    cible.fillRect(...place);
    cible.drawImage(
      video, (x - gauche) / echelle, (y - haut) / echelle, l / echelle, h / echelle,
      ...place
    );
  }

  function dessinerSurFond(cible, video, zone, centre, ratio, haut) {
    const { largeur, hauteur } = etat.geometrie;
    dessinFlou.filter = "blur(7px) brightness(0.55)";
    peindre(
      dessinFlou, video, rogner(zone, largeur / hauteur, centre), 0, 0, flou.width, flou.height
    );
    cible.drawImage(flou, 0, 0, largeur, hauteur);
    peindre(cible, video, rogner(zone, ratio, centre), 0, haut, largeur, largeur / ratio);
  }

  // Image verticale d'un instant de la base, dans un repère de la taille de la vidéo créée.
  function dessinerImage(cible, video, cadrage) {
    const mesures = etat.geometrie;
    const { largeur, hauteur } = mesures;
    const image = [0, 0, 1920, 1080];
    const { centre_jeu: jeu, centre_camera: camera } = etat.montage;
    if (cadrage === "jeu-large") {
      dessinerSurFond(cible, video, image, jeu, 4 / 3, mesures.haut_jeu_large);
    } else if (cadrage === "camera-seule") {
      dessinerSurFond(cible, video, mesures.grande_camera, camera, 1, mesures.haut_camera_seule);
    } else if (cadrage === "camera-pleine") {
      dessinerSurFond(cible, video, image, camera, 1, mesures.haut_camera_seule);
    } else if (cadrage === "jeu-plein" || cadrage === "plein-centre") {
      const centre = cadrage === "jeu-plein" ? jeu : 0.5;
      peindre(cible, video, rogner(image, largeur / hauteur, centre), 0, 0, largeur, hauteur);
    } else {
      const haut = mesures.hauteur_camera;
      const bas = hauteur - haut;
      peindre(cible, video, rogner(mesures.camera, largeur / haut, 0.5), 0, 0, largeur, haut);
      peindre(cible, video, rogner(image, largeur / bas, jeu), 0, haut, largeur, bas);
    }
  }

  // Agrandissement et décalage du zoom en cours : mêmes calculs que effets.py.
  function zoomA(instant) {
    const zoom = etat.montage.zooms.find((candidat) => {
      const place = placeDe(candidat);
      return place !== null && instant >= place && instant < place + candidat.duree;
    });
    if (!zoom) {
      return [1, 0, 0];
    }
    const ecoule = instant - placeDe(zoom);
    if (zoom.sorte === "secousse") {
      return [1.1, 0.9 * Math.sin(61 * ecoule), 0.9 * Math.sin(47 * ecoule)];
    }
    return [zoom.sorte === "coup" ? 1.35 : 1 + 0.25 * Math.min(1, ecoule / zoom.duree), 0, 0];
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
    const monte = instantMonte();
    if (document.activeElement !== position || !source.paused) {
      position.value = String(instantVideo());
    }
    suivreVoix();
    const dansIntro = tempsIntro !== null;
    temps.textContent = formaterTemps(instantVideo());
    pistes.style.setProperty(
      "--tete", dansIntro ? partAxe(tempsIntro) : pourcent(borner(monte, 0, dureeRestante()))
    );
    const actif = planA(instant);
    marquerTexte(
      etat.montage.sous_titres.find(
        (texte) => !dansIntro && instant >= texte.debut && instant < texte.fin
      ),
      listeTextes,
      pisteTextes
    );
    const titresVus = etat.montage.titres.filter((texte) => {
      const place = placeDe(texte);
      return (
        !dansIntro && place !== null &&
        monte >= place && monte < place + texte.fin - texte.debut
      );
    });
    marquerTexte(titresVus[0], listeTitres, pisteTitres);
    if (source.readyState < 2) {
      return;
    }
    const mesures = etat.geometrie;
    const { largeur, hauteur } = mesures;
    const cadrage = etat.montage.plans[actif].cadrage;
    const [zoom, decalageX, decalageY] = dansIntro ? [1, 0, 0] : zoomA(monte);
    const echelle = (toile.width / largeur) * zoom;
    dessin.setTransform(
      echelle, 0, 0, echelle,
      (-toile.width * (zoom - 1) * (1 + decalageX)) / 2,
      (-toile.height * (zoom - 1) * (1 + decalageY)) / 2
    );
    dessinerImage(dessin, source, cadrage);
    dessin.setTransform(toile.width / largeur, 0, 0, toile.height / hauteur, 0, 0);
    if (dansIntro) {
      if (introVoulue()) {
        dessinerIntro(dessin, source, tempsIntro);
      }
      return; // Les autres textes commencent avec le clip.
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
    titresVus.forEach((titre) => dessinerTitre(titre.texte, mesures.hauteur_titre[cadrage]));
  }

  // Groupes de mots de l'intro, avec leurs moments : mêmes calculs que vertical.py.
  function textesIntro() {
    const { groupes, entiere } = phrasesIntro;
    const { blancs, relecture } = etat.geometrie.intro;
    const total = groupes.reduce((somme, [, , poids]) => somme + poids, 0);
    const parole = Math.max(0.05, dureeVoix() - blancs[0] - blancs[1]);
    const figee = dureeFigee();
    let debut = avanceVoix();
    const debutVoix = debut + blancs[0];
    let lus = 0;
    const textes = groupes.map(([lignes, taille, poids]) => {
      lus += poids;
      const texte = { debut, fin: debutVoix + (parole * lus) / total, lignes, taille };
      debut = texte.fin;
      return texte;
    });
    if (entiere && figee - debut >= relecture) {
      textes.push({ debut, fin: figee, lignes: entiere[0], taille: entiere[1] });
    } else if (textes.length) {
      textes.at(-1).fin = figee;
    }
    return textes;
  }

  // Milieu du premier groupe de mots : un bon moment pour montrer l'intro.
  function momentIntro() {
    const [premier] = introVoulue() ? textesIntro() : [];
    return premier ? (premier.debut + premier.fin) / 2 : 0;
  }

  function dessinerIntro(cible, video, t) {
    const { largeur, hauteur, intro } = etat.geometrie;
    const figee = dureeFigee();
    const { ambiance, image: avecImage } = etat.montage.voix;
    const drole = ambiance === "drole";
    const image = avecImage ? apercuImageIntro : video;
    const l = image.naturalWidth || image.videoWidth || image.width;
    const h = image.naturalHeight || image.videoHeight || image.height;
    cible.save();
    cible.globalAlpha = borner((figee - t) / intro.fondu, 0, 1);
    if (l && h) {
      // Fond : l'image floutée, un peu assombrie, avec un zoom lent.
      const remplir = Math.max(fondIntro.width / l, fondIntro.height / h);
      const place = [
        (fondIntro.width - l * remplir) / 2, (fondIntro.height - h * remplir) / 2,
        l * remplir, h * remplir,
      ];
      dessinFondIntro.filter = "brightness(0.7)";
      dessinFondIntro.drawImage(image, ...place); // les bords du flou sont transparents
      dessinFondIntro.filter = "blur(7px) brightness(0.7)";
      dessinFondIntro.drawImage(image, ...place);
      const zoom = 1 + (0.1 * t) / figee;
      cible.drawImage(
        fondIntro, (largeur * (1 - zoom)) / 2, (hauteur * (1 - zoom)) / 2,
        largeur * zoom, hauteur * zoom
      );
      const tenir = Math.min(intro.image[0] / l, intro.image[1] / h);
      const [x, y] = [(-l * tenir) / 2, (-h * tenir) / 2];
      cible.save();
      cible.translate(largeur / 2, intro.image_y);
      if (drole) {
        cible.translate(
          14 * Math.sin(41 * t) * Math.exp(-3.5 * t),
          1300 * Math.exp(-11 * t) * Math.cos(13 * t)
        );
        cible.rotate(
          0.07 * Math.sin(17 * t) * Math.exp(-2.2 * t) + 0.012 * Math.sin(1.8 * t)
        );
      }
      cible.strokeStyle = "#fff";
      cible.lineWidth = intro.bord;
      cible.strokeRect(
        x - intro.bord / 2, y - intro.bord / 2, l * tenir + intro.bord, h * tenir + intro.bord
      );
      cible.drawImage(image, x, y, l * tenir, h * tenir);
      cible.restore();
    }
    const texte = textesIntro().find(({ debut, fin }) => t >= debut && t < fin);
    if (texte) {
      const ecoule = (t - texte.debut) * 1000;
      const agrandi = ecoule < 70 ? 0.7 + (0.38 * ecoule) / 70 : 1.08 - (0.08 * (ecoule - 70)) / 60;
      cible.translate(largeur / 2, intro.texte_y);
      const echelle = drole && ecoule < 130 ? agrandi : 1;
      cible.scale(echelle, echelle);
      cible.font = policeDessin("police", texte.taille);
      cible.textAlign = "center";
      cible.textBaseline = "middle";
      cible.lineJoin = "round";
      cible.lineWidth = 20;
      cible.strokeStyle = "#000";
      cible.fillStyle = "#fff";
      const hautLigne = (index) => (index - (texte.lignes.length - 1) / 2) * texte.taille;
      texte.lignes.forEach((ligne, index) => cible.strokeText(ligne, 0, hautLigne(index)));
      texte.lignes.forEach((ligne, index) => cible.fillText(ligne, 0, hautLigne(index)));
    }
    cible.restore();
  }

  // Le texte affiché est mis en avant dans son onglet et sur la frise.
  function marquerTexte(courant, conteneur, piste) {
    [...piste.children].forEach((bloc) => {
      bloc.classList.toggle("actif", Boolean(courant) && objets.get(bloc) === courant);
    });
    [...conteneur.children].forEach((ligne) => {
      const ici = Boolean(courant) && objets.get(ligne) === courant;
      const change = ligne.classList.contains("courant") !== ici;
      ligne.classList.toggle("courant", ici);
      if (change && ici && !conteneur.contains(document.activeElement)) {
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

  /* Frise : les clips se suivent dans l'ordre des passages. Tout le reste est gardé
     en temps de la base (voir ordre.js), et suit donc son clip quand il bouge. */

  const objets = new WeakMap(); // bloc ou ligne affichée → élément du montage
  const ZOOMS = JSON.parse(page.dataset.zooms);
  const SONS = JSON.parse(page.dataset.sons);
  const DUREE_MIN_MORCEAU = 0.2;

  const dureeRestante = () => window.Ordre.total(passages());
  // Avec l'image figée, si la voix est lue avant le clip.
  const dureeVideo = () => dureeRestante() + dureeFigee();

  function instantMonte() {
    const morceau = passages()[etat.rang];
    return morceau
      ? window.Ordre.debuts(passages())[etat.rang] +
          borner(source.currentTime, morceau.debut, morceau.fin) - morceau.debut
      : 0;
  }

  // Instant de la vidéo créée, intro comprise.
  const instantVideo = () => tempsIntro ?? dureeFigee() + instantMonte();

  function allerVideo(instant) {
    const figee = dureeFigee();
    allerMonte(instant - figee);
    if (instant < figee) {
      source.pause();
      tempsIntro = Math.max(0, instant);
    }
    dessiner();
  }

  function allerMonte(instant) {
    montrerFinale(false);
    arreterIntro();
    tempsIntro = null;
    const { rang, base } = window.Ordre.lieu(
      passages(), borner(instant, 0, Math.max(0, dureeRestante() - 0.05))
    );
    etat.rang = rang;
    source.currentTime = base;
    dernierSon = null;
  }

  // 0 : la voix commence avec la vidéo, même si un autre clip est passé devant.
  const placeVoix = () => {
    const { debut } = etat.montage.voix;
    return debut && (window.Ordre.placer(passages(), debut, Infinity) ?? 0);
  };

  // Va à un instant de la base, dans le morceau qui le contient.
  function allerA(base) {
    allerMonte(window.Ordre.placer(passages(), base, Infinity) ?? 0);
  }

  const clipDe = (base) => etat.ajouts.findLast((ajout) => base >= ajout.debut - 0.01) || null;
  // Un clip Twitch a un titre ; un clip de VOD se reconnaît à ses paroles.
  const nomCourt = (clip) => clip.titre || clip.phrase || nomLisible(clip);
  const nomClip = (base) => clipDe(base)?.nom || nomCourt(clipActuel());

  let figeeListes = 0;

  function majDuree() {
    const figee = dureeFigee();
    if (tempsIntro !== null) {
      tempsIntro = figee ? Math.min(tempsIntro, figee - 0.01) : null;
    }
    position.max = String(dureeAxe());
    dureeFinale.textContent = `/ ${formaterTemps(dureeVideo())}`;
    ongletTikTok.majDuree();
    const listes = [listePlans, listeTextes, listeTitres];
    if (figee !== figeeListes && !listes.some((l) => l.contains(document.activeElement))) {
      figeeListes = figee; // les temps des listes comptent l'intro
      afficherPlans();
      afficherTextes();
    }
    afficherFrise();
  }

  function afficherFrise() {
    afficherMorceaux();
    afficherBlocs();
    afficherRegle();
    majMusique();
  }

  function afficherRegle() {
    const axe = dureeAxe();
    const pas = [1, 2, 5, 10, 15, 30, 60].find((valeur) => axe / valeur <= 10) || 120;
    element("regle").replaceChildren(
      ...Array.from({ length: Math.ceil(axe / pas) }, (_, index) => {
        const repere = document.createElement("span");
        const secondes = index * pas;
        repere.style.left = partAxe(secondes);
        repere.textContent = `${Math.floor(secondes / 60)}:${String(secondes % 60).padStart(2, "0")}`;
        return repere;
      })
    );
  }

  const estChoisi = (objet) => etat.choisi?.objet === objet;

  function choisir(sorte, objet) {
    etat.choisi = sorte ? { sorte, objet } : null;
    pistes.querySelectorAll(".piste button").forEach((bloc) => {
      bloc.classList.toggle("choisi", Boolean(sorte) && objets.get(bloc) === objet);
    });
    boutonSupprimer.disabled = !etat.choisi;
  }

  function afficherMorceaux() {
    const actif = document.activeElement;
    const garde = pisteVideo.contains(actif) ? objets.get(actif) : null;
    const places = window.Ordre.debuts(passages());
    pisteVideo.replaceChildren(
      ...blocIntro(),
      ...passages().map((morceau, rang) => {
        const duree = morceau.fin - morceau.debut;
        const bloc = document.createElement("button");
        bloc.type = "button";
        bloc.className = "morceau";
        bloc.style.left = pourcent(places[rang]);
        bloc.style.width = partAxe(duree);
        const nom = document.createElement("span");
        nom.textContent = nomClip(morceau.debut);
        bloc.append(document.createElement("canvas"), nom);
        bloc.title = `${nom.textContent}, ${formaterTemps(duree)}`;
        bloc.setAttribute("aria-label", `Clip ${rang + 1} : ${nom.textContent}`);
        bloc.setAttribute("aria-keyshortcuts", "ArrowLeft ArrowRight Delete");
        objets.set(bloc, morceau);
        rendreMobile(
          bloc, { sorte: "passages", objet: morceau, nom: nom.textContent }, ["gauche", "droit"]
        );
        bloc.addEventListener("click", (evenement) => {
          if (vientDeGlisser()) {
            return;
          }
          choisir("passages", morceau);
          if (evenement.detail) {
            allerMonte(instantSouris(evenement) ?? places[rang]);
          }
        });
        bloc.addEventListener("keydown", (evenement) => {
          const pas = { ArrowRight: 1, ArrowLeft: -1 }[evenement.key];
          if (pas && passages()[rang + pas]) {
            evenement.preventDefault();
            deplacerMorceau(morceau, pas > 0 ? rang + 2 : rang - 1);
          }
        });
        return bloc;
      })
    );
    if (garde) {
      [...pisteVideo.children].find((bloc) => objets.get(bloc) === garde)?.focus();
    }
    choisir(etat.choisi?.sorte, etat.choisi?.objet);
    dessinerVignettes();
  }

  // Premier bloc de la frise, quand la voix est lue avant les clips.
  function blocIntro() {
    if (!voixAvant()) {
      return [];
    }
    const { voix } = etat.montage;
    const bloc = document.createElement("button");
    bloc.type = "button";
    bloc.className = "morceau intro";
    bloc.style.left = "0";
    bloc.style.width = partAxe(dureeFigee());
    const nom = document.createElement("span");
    nom.textContent = introVoulue() ? "Intro" : "Voix";
    bloc.append(document.createElement("canvas"), nom);
    bloc.title = `${nom.textContent}, ${formaterTemps(dureeFigee())}`;
    bloc.setAttribute("aria-label", `${nom.textContent} : ${voix.texte}`);
    bloc.setAttribute("aria-keyshortcuts", "Delete");
    objets.set(bloc, voix);
    if (introVoulue()) {
      rendreMobile(bloc, { sorte: "voix", objet: voix, fixe: true }, ["droit"]);
    }
    bloc.addEventListener("click", (evenement) => {
      if (vientDeGlisser()) {
        return;
      }
      choisir("voix", voix);
      ouvrirOnglet("voix");
      chargerVoix();
      if (evenement.detail) {
        allerVideo(Math.min(instantAxe(evenement), dureeFigee() - 0.01));
      }
    });
    return [bloc];
  }

  // Change les morceaux en gardant la lecture sur la même image quand c'est possible.
  function changerPassages(suite, choisi) {
    if (window.Ordre.total(suite) < 1) {
      afficherMessage("Il doit rester au moins une seconde de vidéo.", true);
      return;
    }
    const courant = passages()[etat.rang];
    const instant = instantMonte();
    const intro = tempsIntro;
    etat.montage.passages = suite;
    etat.choisi = choisi ? { sorte: "passages", objet: choisi } : null;
    etat.rang = suite.indexOf(courant);
    if (
      etat.rang < 0 || source.currentTime < courant.debut || source.currentTime > courant.fin
    ) {
      allerMonte(instant);
    }
    if (intro !== null) {
      allerVideo(intro); // l'intro montre le nouveau premier clip
    }
    afficherPlans();
    afficherTextes();
    afficherReglagesVoix();
    modifier();
  }

  function deplacerMorceau(morceau, rang) {
    const avant = passages().indexOf(morceau);
    const suite = passages().filter((autre) => autre !== morceau);
    const place = rang > avant ? rang - 1 : rang;
    if (place !== avant) {
      suite.splice(place, 0, morceau);
      changerPassages(suite, morceau);
    }
  }

  function poserClip({ debut, fin }, rang = passages().length) {
    const morceau = { debut, fin };
    const suite = [...passages()];
    suite.splice(rang, 0, morceau);
    changerPassages(suite, morceau);
  }

  boutonCouperClip.addEventListener("click", () => {
    const morceau = passages()[etat.rang];
    const instant = arrondir(source.currentTime);
    if (
      instant - morceau.debut < DUREE_MIN_MORCEAU || morceau.fin - instant < DUREE_MIN_MORCEAU
    ) {
      afficherMessage("Place d'abord la lecture à l'endroit où couper.", true);
      return;
    }
    source.pause();
    const suite = [...passages()];
    const apres = { debut: instant, fin: morceau.fin };
    suite.splice(etat.rang, 1, { debut: morceau.debut, fin: instant }, apres);
    etat.rang += 1;
    etat.montage.passages = suite;
    etat.choisi = { sorte: "passages", objet: apres };
    afficherPlans();
    afficherTextes();
    modifier();
  });

  function supprimer() {
    if (!etat.choisi) {
      return;
    }
    const { sorte, objet } = etat.choisi;
    if (sorte === "passages") {
      changerPassages(passages().filter((morceau) => morceau !== objet));
      return;
    }
    etat.choisi = null;
    if (sorte === "musique") {
      choixMusique.value = "";
      choixMusique.dispatchEvent(new Event("change"));
    } else if (sorte === "voix") {
      texteVoix.value = "";
      changerVoix();
    } else {
      etat.montage[sorte] = etat.montage[sorte].filter((element) => element !== objet);
      afficherTextes();
      modifier();
    }
    choisir(null);
  }
  boutonSupprimer.addEventListener("click", supprimer);

  // Blocs qui se chevauchent : chacun sur sa ligne, pour rester visible.
  function ranger(piste, blocs) {
    const lignes = [];
    blocs.forEach(({ bloc, place, duree }) => {
      let ligne = lignes.findIndex((fin) => fin <= place + 0.01);
      ligne = ligne < 0 ? lignes.length : ligne;
      lignes[ligne] = place + duree;
      bloc.style.left = pourcent(place);
      bloc.style.width = partAxe(duree);
      bloc.style.setProperty("--ligne", ligne);
    });
    piste.style.setProperty("--lignes", Math.max(1, lignes.length));
    piste.replaceChildren(...blocs.map(({ bloc }) => bloc));
  }

  function creerBloc(sorte, objet, texte, place, duree, ouvrirBloc) {
    const bloc = document.createElement("button");
    bloc.type = "button";
    bloc.dataset.sorte = sorte;
    bloc.textContent = texte;
    bloc.title = `${formaterTemps(dureeFigee() + place)} : ${texte}`;
    bloc.classList.toggle("choisi", estChoisi(objet));
    objets.set(bloc, objet);
    bloc.addEventListener("click", () => {
      if (!vientDeGlisser()) {
        choisir(sorte, objet);
        ouvrirBloc();
      }
    });
    return { bloc, place, duree: Math.min(duree, dureeRestante() - place) };
  }

  function afficherBlocs() {
    const { titres, zooms, sons, sous_titres: textes, musique } = etat.montage;
    const effets = (sorte, liste, noms, onglet) =>
      liste.flatMap((effet) => {
        const place = placeDe(effet);
        if (place === null) {
          return [];
        }
        const nom = noms[effet.sorte].nom;
        const resultat = creerBloc(sorte, effet, nom, place, effet.duree, () => {
          ouvrirOnglet(onglet);
          allerMonte(place);
        });
        rendreMobile(resultat.bloc, { sorte, objet: effet, nom }, ["gauche", "droit"]);
        return [resultat];
      });
    const parPlace = (a, b) => a.place - b.place;
    ranger(
      pisteTitres,
      [
        ...textesMontes(titres).map(({ texte, place }) => {
          const resultat = creerBloc(
            "titres", texte, texte.texte, place, texte.fin - texte.debut,
            () => {
              ouvrirOnglet("titres");
              modifierTexte(listeTitres, texte);
            }
          );
          rendreMobile(
            resultat.bloc, { sorte: "titres", objet: texte, nom: texte.texte },
            ["gauche", "droit"]
          );
          return resultat;
        }),
        ...effets("zooms", zooms, ZOOMS, "cadrage"),
      ].sort(parPlace)
    );
    ranger(
      pisteTextes,
      textes
        .flatMap((texte) =>
          window.Ordre.parties(passages(), texte.debut, texte.fin).map(([place, fin]) => {
            const resultat = creerBloc(
              "sous_titres", texte, texte.texte, place, fin - place, () => {
                ouvrirOnglet("textes");
                modifierTexte(listeTextes, texte);
              }
            );
            // Un sous-titre coupé en deux n'a pas de bord à tirer.
            if (fin - place > texte.fin - texte.debut - 0.01) {
              rendreMobile(
                resultat.bloc, { sorte: "sous_titres", objet: texte, fixe: true },
                ["gauche", "droit"]
              );
            }
            return resultat;
          })
        )
        .sort(parPlace)
    );
    const fond = musique ? [blocMusique()] : [];
    ranger(pisteSons, [...fond, ...effets("sons", sons, SONS, "musique").sort(parPlace)]);
    element("nombre-textes").textContent = textesMontes(textes).length || "";
    element("nombre-titres").textContent = textesMontes(titres).length || "";
  }

  function blocMusique() {
    const { musique, musique_place: objet } = etat.montage;
    const { debut, fin } = placeMusique();
    const nom = `♪ ${musique}`;
    const resultat = creerBloc("musique", objet, nom, debut, fin - debut, () =>
      ouvrirOnglet("musique")
    );
    rendreMobile(resultat.bloc, { sorte: "musique", objet, nom }, ["gauche", "droit"]);
    return resultat;
  }

  /* Glisser et déposer, à la souris ou au doigt */

  let prise = null;
  let axeFige = 0; // durée de la frise pendant qu'on tire un bord
  let finGlisse = 0;
  const vientDeGlisser = () => performance.now() - finGlisse < 50;

  // Instant monté sous la souris (négatif sur l'intro), même un peu au-dessus ou au-dessous de la frise.
  function instantSouris({ clientX, clientY }) {
    const { left, right, width } = pisteVideo.getBoundingClientRect();
    const { top, bottom } = pistes.getBoundingClientRect();
    if (
      clientY < top - 30 || clientY > bottom + 30 || clientX < left - 90 || clientX > right + 30
    ) {
      return null;
    }
    return ((clientX - left) / width) * dureeAxe() - dureeFigee();
  }

  // Instant de la vidéo créée à cet endroit de la frise.
  function instantAxe({ clientX }) {
    const { left, width } = pisteVideo.getBoundingClientRect();
    return Math.max(0, ((clientX - left) / width) * dureeAxe());
  }

  // « fixe » : le bloc ne se déplace pas, seuls ses bords se tirent.
  function rendreMobile(bloc, quoi, bords = []) {
    bloc.classList.toggle("mobile", !quoi.fixe);
    bloc.addEventListener("pointerdown", (evenement) => {
      if (evenement.button !== 0) {
        return;
      }
      const { left, right, width } = bloc.getBoundingClientRect();
      const prisable = Math.min(10, width / 4);
      const bord = bords.find((cote) =>
        cote === "gauche"
          ? evenement.clientX - left < prisable
          : right - evenement.clientX < prisable
      );
      if (quoi.fixe && !bord) {
        return;
      }
      prise = {
        ...quoi,
        x: evenement.clientX,
        y: evenement.clientY,
        ecart: quoi.objet ? evenement.clientX - left : 0,
        bord,
        parti: false,
      };
    });
    bords.forEach((cote) => {
      const poignee = document.createElement("i");
      poignee.className = `bord ${cote}`;
      bloc.append(poignee);
    });
  }

  function suivreGlisse(evenement) {
    if (!prise) {
      return;
    }
    const { clientX: x, clientY: y } = evenement;
    if (!prise.parti && Math.hypot(x - prise.x, y - prise.y) < (prise.bord ? 2 : 5)) {
      return;
    }
    if (prise.bord) {
      if (!prise.parti) {
        prendreBord();
      }
      tirerBord(evenement);
      return;
    }
    prise.parti = true;
    document.body.classList.add("glisse");
    const instant = instantSouris(evenement);
    fantome.hidden = false;
    fantome.textContent = prise.nom;
    fantome.style.translate = `${x + 12}px ${y + 12}px`;
    pistes.classList.toggle("accueille", instant !== null);
    const clip = ["passages", "clip"].includes(prise.sorte);
    depot.hidden = instant === null;
    if (instant !== null) {
      const bornes = [...window.Ordre.debuts(passages()), dureeRestante()];
      depot.style.left = pourcent(
        clip
          ? bornes[window.Ordre.rangDepose(passages(), instant)]
          : debutDepose(instant)
      );
    }
  }

  function debutDepose(instant) {
    const { width } = pisteVideo.getBoundingClientRect();
    return borner(
      instant - (prise.ecart / width) * dureeAxe(),
      prise.sorte === "musique" ? -dureeFigee() : 0,
      Math.max(0, dureeRestante() - 0.3)
    );
  }

  function finirGlisse(evenement) {
    const quoi = prise;
    if (!quoi) {
      return;
    }
    if (quoi.bord && quoi.parti) {
      lacherBord();
      return;
    }
    const instant =
      quoi.parti && evenement.type === "pointerup" ? instantSouris(evenement) : null;
    const debut = instant === null ? 0 : debutDepose(instant);
    prise = null;
    fantome.hidden = true;
    depot.hidden = true;
    document.body.classList.remove("glisse");
    pistes.classList.remove("accueille");
    if (!quoi.parti) {
      return;
    }
    finGlisse = performance.now();
    if (instant === null || !etat.montage) {
      return;
    }
    if (quoi.sorte === "clip") {
      poserClip(quoi.clip, window.Ordre.rangDepose(passages(), instant));
    } else if (quoi.sorte === "passages") {
      deplacerMorceau(quoi.objet, window.Ordre.rangDepose(passages(), instant));
    } else if (quoi.poser) {
      quoi.poser(debut);
    } else {
      deplacerBloc(quoi, debut);
    }
  }
  window.addEventListener("pointermove", suivreGlisse);
  window.addEventListener("pointerup", finirGlisse);
  window.addEventListener("pointercancel", finirGlisse);

  function deplacerBloc({ sorte, objet }, monte) {
    if (sorte === "musique") {
      const { debut, fin } = placeMusique();
      if (objet.fin !== null) {
        finirMusique(objet, fin + monte - debut);
      }
      commencerMusique(objet, monte);
      choisir(sorte, objet);
      modifier();
      return;
    }
    const debut = arrondir(window.Ordre.lieu(passages(), monte).base);
    if (sorte === "voix") {
      placerVoix(debut);
      return;
    }
    if (sorte === "titres") {
      objet.fin = arrondir(debut + objet.fin - objet.debut);
    }
    objet.debut = debut;
    etat.montage[sorte].sort((a, b) => a.debut - b.debut);
    etat.choisi = { sorte, objet };
    afficherTextes();
    modifier();
  }

  /* Bords des blocs : le montage change pendant le geste, et s'enregistre à la fin */

  const DUREE_MIN_BLOC = 0.3;

  // Pendant le geste, le bord gauche d'un clip suit la souris et la suite ne bouge pas.
  function decalageBord(instant) {
    if (prise?.bord !== "gauche" || !prise.parti || prise.sorte !== "passages") {
      return 0;
    }
    const { objet, depart } = prise;
    return instant >= depart.place - 0.001
      ? Math.max(objet.debut - depart.debut, -depart.place - dureeFigee())
      : 0;
  }

  function prendreBord() {
    const { sorte, objet } = prise;
    source.pause();
    arreterIntro();
    axeFige = dureeAxe(); // l'échelle ne change pas sous la souris
    const musique = sorte === "musique" && placeMusique();
    const place = musique ? musique.debut
      : sorte === "passages"
        ? window.Ordre.debuts(passages())[passages().indexOf(objet)]
        : placeDe(objet);
    const { debut, fin, duree = fin - debut, depart = 0 } = musique || objet;
    prise.depart = {
      debut, fin: fin ?? debut + duree, duree, place, depart, figee: dureeFigee(),
    };
    prise.parti = true;
    document.body.classList.add("glisse", "tire");
    choisir(sorte, objet);
  }

  function tirerBord({ clientX, clientY }) {
    const { sorte, objet, x } = prise;
    const ecart = ((clientX - x) / pisteVideo.getBoundingClientRect().width) * dureeAxe();
    const duree = {
      passages: tirerClip, voix: tirerIntro, sous_titres: tirerSousTitre, musique: tirerMusique,
    };
    const montree = (duree[sorte] || tirerBloc)(objet, prise, ecart);
    fantome.hidden = false;
    fantome.textContent = `${formaterNombre(montree)} s`;
    fantome.style.translate = `${clientX + 12}px ${clientY + 12}px`;
    majDuree();
    dessiner();
  }

  // Un clip s'allonge tant qu'il reste de sa vidéo, et montre l'image de son bord.
  function tirerClip(objet, { bord, depart }, ecart) {
    const clip = clipsReserve().findLast(({ debut }) => depart.debut >= debut - 0.01);
    const autres = dureeRestante() - (objet.fin - objet.debut);
    const mini = Math.max(DUREE_MIN_MORCEAU, 1 - autres);
    if (bord === "gauche") {
      objet.debut = arrondir(
        borner(depart.debut + ecart, Math.min(clip.debut, depart.debut), depart.fin - mini)
      );
    } else {
      objet.fin = arrondir(
        borner(depart.fin + ecart, depart.debut + mini, Math.max(clip.fin, depart.fin))
      );
    }
    tempsIntro = null;
    etat.rang = passages().indexOf(objet);
    source.currentTime =
      bord === "gauche" ? objet.debut : Math.max(objet.debut, objet.fin - 0.05);
    return objet.fin - objet.debut;
  }

  function tirerIntro(voix, { depart }, ecart) {
    const voulue = Math.round((depart.figee + ecart) * 10) / 10;
    voix.duree_intro = borner(voulue, Number(dureeIntro.min), Number(dureeIntro.max));
    dureeIntro.value = String(voix.duree_intro);
    afficherReglagesVoix();
    return dureeFigee();
  }

  // Un sous-titre reste dans son clip, sans recouvrir ses voisins.
  function tirerSousTitre(objet, { bord, depart }, ecart) {
    const morceau = passages().find((p) => p.debut <= depart.debut && depart.debut < p.fin);
    const autres = etat.montage.sous_titres.filter((texte) => texte !== objet);
    const mini = Math.min(DUREE_MIN_BLOC, depart.duree);
    if (bord === "gauche") {
      const avant = autres.filter(({ fin }) => fin <= depart.debut + 0.01).map(({ fin }) => fin);
      const limite = Math.min(depart.debut, Math.max(morceau.debut, ...avant));
      objet.debut = arrondir(borner(depart.debut + ecart, limite, depart.fin - mini));
    } else {
      const apres = autres
        .filter(({ debut }) => debut >= depart.fin - 0.01).map(({ debut }) => debut);
      const limite = Math.max(depart.fin, Math.min(morceau.fin, ...apres));
      objet.fin = arrondir(borner(depart.fin + ecart, depart.debut + mini, limite));
    }
    return objet.fin - objet.debut;
  }

  // Comme pour un clip, tirer le bord gauche retire le début du morceau.
  function tirerMusique(objet, { bord, depart }, ecart) {
    if (bord === "gauche") {
      const debut = borner(depart.debut + ecart, -depart.figee, depart.fin - DUREE_MIN_BLOC);
      objet.depart = arrondir(Math.max(0, depart.depart + debut - depart.debut));
      commencerMusique(objet, debut);
    } else {
      finirMusique(objet, Math.max(depart.fin + ecart, depart.debut + DUREE_MIN_BLOC));
    }
    const { debut, fin } = placeMusique();
    return fin - debut;
  }

  // Textes, zooms et sons : ils peuvent passer d'un clip à l'autre.
  function tirerBloc(objet, { sorte, bord, depart }, ecart) {
    const entier = bord === "gauche" ? 0 : depart.depart;
    const maxi = { zooms: 60, sons: SONS[objet.sorte]?.duree - entier }[sorte] ?? Infinity;
    const mini = Math.min(sorte === "sons" ? 0.2 : DUREE_MIN_BLOC, depart.duree);
    let { place, duree } = depart;
    if (bord === "gauche") {
      const fin = place + duree;
      // Un petit son ne remonte pas avant son propre début.
      const limite = sorte === "sons" ? place - depart.depart : fin - maxi;
      place = borner(place + ecart, Math.max(0, limite), fin - mini);
      duree = fin - place;
      if (sorte === "sons") {
        objet.depart = arrondir(Math.max(0, depart.depart + place - depart.place));
      }
      objet.debut = arrondir(window.Ordre.lieu(passages(), place).base);
    } else {
      const reste = Math.max(mini, Math.min(maxi, dureeRestante() - place));
      duree = borner(duree + ecart, mini, reste);
    }
    if (objet.duree === undefined) {
      objet.fin = arrondir(objet.debut + duree);
    } else {
      objet.duree = arrondir(duree);
    }
    return duree;
  }

  function lacherBord() {
    const { sorte } = prise;
    prise = null;
    axeFige = 0;
    fantome.hidden = true;
    document.body.classList.remove("glisse", "tire");
    finGlisse = performance.now();
    if (!["passages", "voix", "musique"].includes(sorte)) {
      etat.montage[sorte].sort((a, b) => a.debut - b.debut);
    }
    afficherPlans();
    afficherTextes();
    afficherReglagesVoix();
    demanderVignettes();
    modifier();
  }

  /* Textes, zooms et sons à prendre */

  function poserEffet(sorte, nom, duree, monte) {
    const instant = Math.min(monte, Math.max(0, dureeRestante() - 0.3));
    const effet = { sorte: nom, debut: arrondir(window.Ordre.lieu(passages(), instant).base), duree };
    etat.montage[sorte].push(effet);
    etat.montage[sorte].sort((a, b) => a.debut - b.debut);
    etat.choisi = { sorte, objet: effet };
    afficherBlocs();
    modifier();
  }

  function garnirTuiles(conteneur, sorte, modeles) {
    Object.entries(modeles).forEach(([cle, { nom, duree }]) => {
      const tuile = document.createElement("button");
      tuile.type = "button";
      tuile.className = "element";
      tuile.dataset.sorte = sorte;
      tuile.textContent = nom;
      const poser = (monte) => poserEffet(sorte, cle, duree, monte);
      rendreMobile(tuile, { sorte, nom, poser });
      tuile.addEventListener("click", () => {
        if (!vientDeGlisser()) {
          if (sorte === "sons") {
            jouerSon(cle);
          }
          poser(instantMonte());
        }
      });
      conteneur.append(tuile);
    });
  }
  garnirTuiles(element("tuiles-zooms"), "zooms", ZOOMS);
  garnirTuiles(element("tuiles-sons"), "sons", SONS);

  const tuileTitre = element("btn-ajouter-titre");
  const poserTitre = (monte) =>
    ajouterTexte(listeTitres, etat.montage.titres, 4, "titre", monte);
  rendreMobile(tuileTitre, { sorte: "titres", nom: "Texte", poser: poserTitre });
  tuileTitre.addEventListener("click", () => {
    if (!vientDeGlisser()) {
      poserTitre(instantMonte());
    }
  });

  // Les petits sons se jouent quand la lecture passe dessus.
  const lecteursSons = {};
  let dernierSon = null;

  function jouerSon(sorte, duree = Infinity, depart = 0) {
    lecteursSons[sorte] ||= new Audio(`${page.dataset.mediaEffetUrl}${sorte}`);
    const lecteur = lecteursSons[sorte].cloneNode();
    lecteur.currentTime = depart;
    lecteur.play().catch(() => {});
    if (duree < SONS[sorte].duree - depart) {
      window.setTimeout(() => lecteur.pause(), duree * 1000);
    }
  }

  function suivreSons() {
    const instant = instantMonte();
    if (dernierSon !== null) {
      etat.montage.sons.forEach((son) => {
        const place = placeDe(son);
        if (place !== null && place >= dernierSon && place < instant) {
          jouerSon(son.sorte, son.duree, son.depart);
        }
      });
    }
    dernierSon = instant;
  }

  /* Clips à prendre, et ajout d'une vidéo */

  const clipsReserve = () => [
    { nom: nomClip(0), debut: 0, fin: etat.dureeClip },
    ...etat.ajouts,
  ];

  function afficherReserve() {
    reserve.querySelectorAll(".tuile-clip").forEach((tuile) => tuile.remove());
    clipsReserve().forEach((clip) => {
      const tuile = document.createElement("button");
      tuile.type = "button";
      tuile.className = "element tuile-clip";
      const nom = document.createElement("span");
      nom.textContent = clip.nom;
      const duree = document.createElement("small");
      duree.textContent = `${Math.round(clip.fin - clip.debut)} s`;
      const image = document.createElement("canvas");
      image.width = VIGNETTE[0] * 2;
      image.height = VIGNETTE[1] * 2;
      const bas = document.createElement("span");
      bas.className = "tuile-bas";
      bas.append(nom, duree);
      tuile.append(image, bas);
      tuile.title = `${clip.nom} : glisse-le sur la frise, ou clique pour le mettre à la fin`;
      tuile.setAttribute("aria-label", `Ajouter ${clip.nom} à la fin de la vidéo`);
      objets.set(tuile, clip);
      rendreMobile(tuile, { sorte: "clip", clip, nom: clip.nom });
      tuile.addEventListener("click", () => {
        if (!vientDeGlisser()) {
          poserClip(clip);
        }
      });
      reserve.append(tuile);
    });
  }

  boutonAjouterClip.addEventListener("click", () => {
    const autres = etat.clips.filter((_, index) => index !== etat.index);
    element("liste-dialogue-clips").replaceChildren(
      ...autres.map((clip) => {
        const ligne = document.createElement("li");
        const bouton = document.createElement("button");
        bouton.type = "button";
        const nom = document.createElement("span");
        nom.textContent = nomCourt(clip);
        const lieu = document.createElement("small");
        lieu.textContent = `${clip.vod_nom}, ${Math.round(clip.fin - clip.debut)} s`;
        bouton.append(nom, lieu);
        bouton.addEventListener("click", () => {
          dialogueClips.close();
          ajouterClip("/clips", { corps: { cle: clip.cle } });
        });
        ligne.append(bouton);
        return ligne;
      })
    );
    element("dialogue-clips-vide").hidden = autres.length > 0;
    dialogueClips.showModal();
  });
  element("btn-clip-pc").addEventListener("click", () => fichierClip.click());
  element("btn-fermer-clips").addEventListener("click", () => dialogueClips.close());
  fichierClip.addEventListener("change", () => {
    const [fichier] = fichierClip.files;
    fichierClip.value = "";
    if (fichier) {
      dialogueClips.close();
      ajouterClip(`/fichiers/${encodeURIComponent(fichier.name)}`, {
        headers: { "Content-Type": "application/octet-stream" },
        body: fichier,
      });
    }
  });

  async function ajouterClip(route, options) {
    const clip = clipActuel();
    const texte = boutonAjouterClip.querySelector("span");
    boutonAjouterClip.disabled = true;
    texte.textContent = "Ajout en cours…";
    try {
      if (!(await enregistrer())) {
        throw new Error("tes corrections ne sont pas enregistrées");
      }
      const donnees = await demander(clip.montage_url + route, { method: "POST", ...options });
      if (etat.montage && clipActuel().montage_url === clip.montage_url) {
        integrerClip(donnees);
      }
    } catch (erreur) {
      afficherMessage(`Clip non ajouté : ${erreur.message}.`, true);
    }
    texte.textContent = "Ajouter un clip";
    boutonAjouterClip.disabled = false;
  }

  // Le nouveau clip va à la fin de la base : rien de ce qui existe ne change de place.
  function integrerClip(donnees) {
    const { debut, nom } = donnees.ajouts[donnees.ajouts.length - 1];
    const completer = (montage) => ({
      ...montage,
      passages: montage.passages.map((p) => ({ ...p, fin: Math.min(p.fin, debut) })),
      plans: [
        ...montage.plans.filter((plan) => plan.debut === 0 || plan.debut < debut - 0.2),
        ...donnees.plans.filter((plan) => plan.debut >= debut - 0.01),
      ],
      sous_titres: [
        ...montage.sous_titres,
        ...donnees.sous_titres.filter((texte) => texte.debut >= debut - 0.01),
      ],
    });
    const instant = instantVideo();
    etat.montage = completer(etat.montage);
    etat.passe = etat.passe.map((avant) => JSON.stringify(completer(JSON.parse(avant))));
    etat.dernier = JSON.stringify(etat.montage);
    etat.duree = donnees.duree;
    etat.dureeClip = donnees.duree_clip;
    etat.ajouts = donnees.ajouts;
    etat.choisi = null;
    chargerSource(donnees.source_url);
    afficherReserve();
    afficherTout();
    allerVideo(instant);
    modifier();
    afficherMessage(`« ${nom} » est prêt : glisse-le sur la frise.`);
  }

  /* Petites images des clips, tirées de la même vidéo que l'aperçu */

  const VIGNETTE = [54, 96];
  const videoVignettes = document.createElement("video");
  videoVignettes.muted = true;
  videoVignettes.preload = "auto";
  const imageIntro = document.createElement("canvas"); // première image, pour le bloc de l'intro
  const vignettes = new Map(); // instant de la base → image
  let signatureVignettes = "";
  let minuteurVignettes = 0;

  function chargerSource(url) {
    source.pause();
    source.src = url;
    videoVignettes.src = url;
    signatureVignettes = "";
  }

  const pasVignettes = ({ debut, fin }) => Math.max(1, (fin - debut) / 14);

  function demanderVignettes() {
    window.clearTimeout(minuteurVignettes);
    minuteurVignettes = window.setTimeout(faireVignettes, 400);
  }

  async function faireVignettes() {
    const { plans, centre_jeu: jeu, centre_camera: camera } = etat.montage || {};
    const premier = etat.montage && voixAvant() ? passages()[0].debut : null;
    const signature = JSON.stringify([videoVignettes.src, plans, jeu, camera, premier]);
    if (!plans || signature === signatureVignettes) {
      return;
    }
    signatureVignettes = signature;
    // La première image de chaque clip d'abord : c'est celle de sa tuile.
    const instants = clipsReserve().map((clip) => clip.debut);
    clipsReserve().forEach((clip) => {
      for (let t = clip.debut + pasVignettes(clip); t < clip.fin - 0.1; t += pasVignettes(clip)) {
        instants.push(t);
      }
    });
    if (premier !== null) {
      instants.unshift(premier);
    }
    const neuves = new Map();
    for (const instant of instants) {
      const lue = await new Promise((fini) => {
        const arret = window.setTimeout(() => fini(false), 4000);
        videoVignettes.addEventListener(
          "seeked",
          () => {
            window.clearTimeout(arret);
            fini(true);
          },
          { once: true }
        );
        videoVignettes.currentTime = instant + 0.05;
      });
      if (signature !== signatureVignettes || !etat.montage) {
        return;
      }
      if (!lue || videoVignettes.readyState < 2) {
        continue;
      }
      if (instant === premier) {
        imageIntro.width = 480;
        imageIntro.height = (480 * videoVignettes.videoHeight) / videoVignettes.videoWidth;
        imageIntro.getContext("2d")
          .drawImage(videoVignettes, 0, 0, imageIntro.width, imageIntro.height);
      }
      const image = document.createElement("canvas");
      [image.width, image.height] = VIGNETTE.map((taille) => taille * 2);
      const cible = image.getContext("2d");
      cible.scale(image.width / etat.geometrie.largeur, image.height / etat.geometrie.hauteur);
      dessinerImage(cible, videoVignettes, etat.montage.plans[planA(instant + 0.05)].cadrage);
      neuves.set(instant, image);
      vignettes.set(instant, image);
      dessinerVignettes();
    }
    [...vignettes.keys()].forEach((instant) => {
      if (!neuves.has(instant)) {
        vignettes.delete(instant);
      }
    });
    dessinerVignettes();
  }

  function dessinerVignettes() {
    const instants = [...vignettes.keys()].sort((a, b) => a - b);
    reserve.querySelectorAll(".tuile-clip").forEach((tuile) => {
      const image = vignettes.get(objets.get(tuile).debut);
      if (image) {
        tuile.querySelector("canvas").getContext("2d").drawImage(image, 0, 0);
      }
    });
    [...pisteVideo.children].forEach((bloc) => {
      if (bloc.classList.contains("intro")) {
        dessinerVignetteIntro(bloc);
        return;
      }
      const { debut, fin } = objets.get(bloc);
      const clip = clipsReserve().findLast((candidat) => debut >= candidat.debut - 0.01);
      const images = instants.filter((t) => t >= clip.debut - 0.01 && t < clip.fin);
      const bande = bloc.querySelector("canvas");
      const { width, height } = bloc.getBoundingClientRect();
      if (!width || !images.length) {
        return;
      }
      bande.width = Math.min(8000, Math.round(width));
      bande.height = Math.round(height);
      const cible = bande.getContext("2d");
      const largeur = (bande.height * VIGNETTE[0]) / VIGNETTE[1];
      for (let x = 0; x < bande.width; x += largeur) {
        const instant = debut + ((x + largeur / 2) / bande.width) * (fin - debut);
        const proche = images.reduce((a, b) =>
          Math.abs(b - instant) < Math.abs(a - instant) ? b : a
        );
        cible.drawImage(vignettes.get(proche), x, 0, largeur, bande.height);
      }
    });
  }

  function dessinerVignetteIntro(bloc) {
    const { width, height } = bloc.getBoundingClientRect();
    const image = document.createElement("canvas");
    [image.width, image.height] = VIGNETTE.map((taille) => taille * 2);
    if (!width) {
      return;
    }
    if (introVoulue()) {
      const cible = image.getContext("2d");
      cible.scale(image.width / etat.geometrie.largeur, image.height / etat.geometrie.hauteur);
      dessinerIntro(cible, imageIntro, momentIntro());
    } else if (vignettes.has(passages()[0].debut)) {
      image.getContext("2d").drawImage(vignettes.get(passages()[0].debut), 0, 0);
    }
    const bande = bloc.querySelector("canvas");
    bande.width = Math.round(width);
    bande.height = Math.round(height);
    const largeur = (bande.height * VIGNETTE[0]) / VIGNETTE[1];
    for (let x = 0; x < bande.width; x += largeur) {
      bande.getContext("2d").drawImage(image, x, 0, largeur, bande.height);
    }
  }
  new ResizeObserver(() => {
    if (etat.montage) {
      dessinerVignettes();
    }
  }).observe(pisteVideo);

  /* Lecture : à la fin d'un morceau, on passe au suivant */

  function morceauSuivant() {
    const suivant = passages()[etat.rang + 1];
    if (!suivant) {
      source.pause();
      return;
    }
    const fin = passages()[etat.rang].fin;
    etat.rang += 1;
    // Après une simple coupe, la lecture continue sans sauter.
    if (Math.abs(suivant.debut - fin) > 0.02) {
      source.currentTime = suivant.debut;
    }
  }

  function animer() {
    const morceau = passages()[etat.rang];
    if (!source.seeking && source.currentTime >= morceau.fin - 0.01) {
      morceauSuivant();
    }
    suivreSons();
    dessiner();
    suivreMusique();
    if (!source.paused && !source.ended) {
      window.requestAnimationFrame(animer);
    }
  }
  // Le dernier clip ajouté finit avec le fichier, mais pas forcément avec la vidéo.
  source.addEventListener("ended", () => {
    if (etat.montage && passages()[etat.rang + 1]) {
      morceauSuivant();
      source.play().catch(() => {});
    }
  });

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

  // Le premier cadrage d'un clip ne bouge pas : il commence avec lui.
  const debutDeClip = (plan) =>
    plan.debut === 0 || etat.ajouts.some((ajout) => Math.abs(ajout.debut - plan.debut) < 0.01);

  function afficherPlans() {
    const plans = etat.montage.plans;
    const avant = dureeFigee(); // les temps affichés sont ceux de la vidéo créée
    listePlans.textContent = "";
    plans
      .map((plan, index) => ({
        plan,
        index,
        place: window.Ordre.placer(passages(), plan.debut, finPlan(index)),
      }))
      .filter(({ place }) => place !== null)
      .sort((a, b) => a.place - b.place)
      .forEach(({ plan, index, place }, rang) => {
        const ligne = document.createElement("li");
        if (debutDeClip(plan)) {
          const debut = document.createElement("span");
          debut.className = "debut-fixe";
          debut.textContent = rang === 0 ? "Au début" : `À ${formaterTemps(avant + place)}`;
          ligne.append(debut);
        } else {
          ligne.append(
            champTemps(avant + place, `Début de la partie ${rang + 1}, en secondes`, (valeur) => {
              plan.debut = arrondir(
                borner(
                  plan.debut + valeur - avant - place,
                  plans[index - 1].debut + DUREE_MIN_PLAN,
                  finPlan(index) - DUREE_MIN_PLAN
                )
              );
              modifier();
            })
          );
        }
        const choix = document.createElement("select");
        choix.setAttribute("aria-label", `Cadrage de la partie ${rang + 1}`);
        Object.entries(CADRAGES).forEach(([valeur, nom]) => {
          choix.add(new Option(nom, valeur, false, valeur === plan.cadrage));
        });
        choix.addEventListener("change", () => {
          plan.cadrage = choix.value;
          if (planA(source.currentTime) !== index) {
            allerMonte(place);
          }
          afficherPlans();
          listePlans.querySelectorAll("select")[rang].focus();
          modifier();
        });
        ligne.append(choix);
        if (!debutDeClip(plan)) {
          ligne.append(
            boutonRetirer(`Retirer la partie ${rang + 1}`, () => {
              plans.splice(index, 1);
              afficherPlans();
              modifier();
            })
          );
        }
        objets.set(ligne, plan);
        listePlans.append(ligne);
      });
    const utilise = (...noms) => plans.some((plan) => noms.includes(plan.cadrage));
    element("champ-centre-jeu").hidden = !utilise("camera-jeu", "jeu-large", "jeu-plein");
    element("champ-centre-camera").hidden = !utilise("camera-seule", "camera-pleine");
    demanderVignettes();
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
    const ligne = [...listePlans.children].find(
      (candidate) => objets.get(candidate) === etat.montage.plans[index + 1]
    );
    ligne?.querySelector("select").focus();
    modifier();
  });

  listePlans.addEventListener("relire", afficherPlans);

  /* Sous-titres */

  // Textes présents dans la vidéo, dans l'ordre où on les voit.
  const textesMontes = (textes) =>
    textes
      .map((texte) => ({ texte, place: placeDe(texte) }))
      .filter(({ place }) => place !== null)
      .sort((a, b) => a.place - b.place);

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

  function remplirTextes(conteneur, textes, nom) {
    conteneur.textContent = "";
    const avant = dureeFigee();
    textesMontes(textes).forEach(({ texte, place }, index) => {
      const ligne = document.createElement("li");
      const numero = index + 1;
      const debut = document.createElement("span");
      debut.className = "debut-fixe";
      debut.textContent = formaterTemps(avant + place);
      const champ = document.createElement("textarea");
      champ.rows = 1;
      champ.maxLength = 500;
      champ.value = texte.texte;
      champ.setAttribute("aria-label", `Texte du ${nom} ${numero}`);
      champ.addEventListener("focus", () => {
        const monte = instantMonte();
        if (monte < place || monte >= place + texte.fin - texte.debut) {
          source.pause();
          allerMonte(place + 0.01);
        }
      });
      champ.addEventListener("input", () => {
        texte.texte = champ.value;
        afficherBlocs();
        modifier();
      });
      // Les temps affichés sont ceux de la vidéo créée.
      const temps = document.createElement("div");
      temps.className = "temps-texte";
      temps.append(
        champTemps(avant + place, `Début du ${nom} ${numero}, en secondes`, (valeur) => {
          const avance = texte.debut + valeur - avant - place;
          const morceau = passages().find((p) => p.debut <= avance && avance < p.fin);
          const mini = morceau ? 0 : texte.debut;
          texte.debut = arrondir(borner(avance, mini, texte.fin - 0.1));
          modifier();
        }),
        "à",
        champTemps(avant + place + texte.fin - texte.debut, `Fin du ${nom} ${numero}, en secondes`, (valeur) => {
          texte.fin = arrondir(borner(texte.debut + valeur - avant - place, texte.debut + 0.1, etat.duree + 59));
          modifier();
        })
      );
      ligne.append(
        debut,
        champ,
        temps,
        boutonRetirer(`Retirer le ${nom} ${numero}`, () => {
          textes.splice(textes.indexOf(texte), 1);
          afficherTextes();
          modifier();
        })
      );
      objets.set(ligne, texte);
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

  // Pose un texte à cet instant de la vidéo, sans recouvrir ceux qui y sont déjà.
  function ajouterTexte(conteneur, textes, duree, nom, monte = instantMonte()) {
    source.pause();
    const { rang, base } = window.Ordre.lieu(passages(), monte);
    const voisins = textesMontes(textes);
    const suivant = voisins.find(({ place }) => place > monte);
    const limite = Math.min(
      monte + duree,
      suivant ? suivant.place : dureeRestante(),
      // Un sous-titre appartient à son clip : il finit avec lui.
      nom === "titre" ? Infinity : monte + passages()[rang].fin - base
    );
    const fin = arrondir(base + limite - monte);
    const debut = arrondir(base);
    if (
      fin - debut < 0.3 ||
      voisins.some(({ texte, place }) => monte >= place && monte < place + texte.fin - texte.debut)
    ) {
      afficherMessage(`Pas assez de place pour un ${nom} à cet endroit.`, true);
      return;
    }
    const nouveau = { debut, fin, texte: "Nouveau texte" };
    textes.push(nouveau);
    textes.sort((a, b) => a.debut - b.debut);
    etat.choisi = { sorte: nom === "titre" ? "titres" : "sous_titres", objet: nouveau };
    afficherTextes();
    modifier();
    modifierTexte(conteneur, nouveau, true);
  }

  function modifierTexte(conteneur, texte, toutChoisir = false) {
    const ligne = [...conteneur.children].find((candidate) => objets.get(candidate) === texte);
    const champ = ligne?.querySelector("textarea");
    champ?.focus();
    if (toutChoisir) {
      champ?.select();
    }
  }

  boutonAjouterTexte.addEventListener("click", () => {
    ajouterTexte(listeTextes, etat.montage.sous_titres, 2, "sous-titre");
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
  const apercuImageIntro = element("apercu-image-intro");
  const fondIntro = document.createElement("canvas");
  fondIntro.width = 270;
  fondIntro.height = 480;
  const dessinFondIntro = fondIntro.getContext("2d");
  let tempsIntro = null; // instant dans l'intro, si la lecture y est
  let introLue = false; // l'intro est en train d'être lue
  let phrasesIntro = { groupes: [], entiere: null };
  let textePhrases = "";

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
    element("debut-voix").textContent = formaterTemps(placeVoix());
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
    // Lue avant les clips, elle est dans leur piste : voir blocIntro.
    element("nom-piste-voix").hidden = !presente || avant;
    pisteVoix.hidden = !presente || avant;
    pisteVoix.textContent = "";
    if (presente && !avant) {
      const bloc = document.createElement("button");
      bloc.type = "button";
      const place = placeVoix();
      bloc.style.left = pourcent(place);
      bloc.style.width = partAxe(Math.min(dureeVoix(), dureeRestante() - place));
      bloc.textContent = texte;
      bloc.title = `${formaterTemps(place)} : ${texte}`;
      bloc.setAttribute("aria-label", `Modifier la voix : ${texte}`);
      rendreMobile(bloc, { sorte: "voix", objet: etat.montage.voix, nom: "Voix" });
      bloc.addEventListener("click", () => {
        if (!etat.montage.voix || vientDeGlisser()) {
          return;
        }
        choisir("voix", etat.montage.voix);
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
    apercuImageIntro.hidden = !image;
    if (image) {
      apercuImageIntro.src = `${clipActuel().intro_url}?v=${Date.now()}`;
    } else {
      apercuImageIntro.removeAttribute("src");
    }
    element("nom-image-intro").textContent = image ? "Image" : "Image : celle du clip";
    element("btn-retirer-image-intro").hidden = !image;
  }

  apercuImageIntro.addEventListener("load", montrerIntro);

  function montrerIntro() {
    if (etat.montage) {
      dessinerVignettes();
      dessiner();
    }
  }

  // Le serveur met le texte en lignes, comme pour la vidéo créée.
  async function demanderPhrases() {
    const texte = etat.montage.voix.texte.trim();
    if (texte === textePhrases) {
      return;
    }
    textePhrases = texte;
    try {
      const phrases = await demander(page.dataset.introVoixUrl, {
        method: "POST", corps: { texte },
      });
      if (texte === textePhrases) {
        phrasesIntro = phrases;
        montrerIntro();
      }
    } catch (erreur) {
      textePhrases = "";
      direVoix(`Texte de l'intro non affiché : ${erreur.message}.`, true);
    }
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
    } else if (choixVoix.options.length > 0) {
      // La voix montrée est celle du montage, même si le texte a été écrit avant la liste.
      etat.montage.voix.nom = choixVoix.value;
      if (texte.trim()) {
        modifier();
      }
    }
    choixVoix.disabled = choixVoix.options.length === 0;
    vitesseVoix.value = String(vitesse);
    volumeVoix.value = String(volume);
    modeVoix.value = mode;
    effetVoix.value = effet;
    ambianceIntro.value = ambiance;
    dureeIntro.value = String(etat.montage.voix.duree_intro);
    afficherImageIntro();
    demanderPhrases();
    arreterIntro();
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
        if (etat.montage && !etat.montage.voix.texte.trim()) {
          etat.montage.voix.nom = ""; // rien d'écrit : une voix naturelle est proposée d'abord
        }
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
    arreterIntro();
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
    demanderPhrases().then(() => {
      // On voit ce qu'on règle : au tout début, l'image n'est pas encore arrivée.
      if (etat.montage && introVoulue() && !introLue && source.paused && !(tempsIntro > 0.05)) {
        allerVideo(momentIntro());
      }
    });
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
  element("btn-voix-ici").addEventListener("click", () => {
    // Jamais 0 ici, qui veut dire « au début de la vidéo ».
    placerVoix(instantMonte() > 0 ? Math.max(0.001, source.currentTime) : 0);
  });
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
    if (tempsIntro !== null) {
      return;
    }
    if (voixAvant()) {
      source.volume = 1;
      lecteurMusique.volume = etat.montage.volume_musique;
      lecteurVoix.pause();
      return;
    }
    const ecoule = instantMonte() - placeVoix();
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

  // Lit l'intro depuis l'endroit choisi ; les clips démarrent quand elle a fini.
  async function lancerIntro() {
    introLue = true;
    element("lecture-libelle").textContent = "Pause";
    const montage = etat.montage;
    await preparerVoix(); // sans voix, l'intro se lit quand même
    if (!introLue || etat.montage !== montage || tempsIntro === null) {
      return;
    }
    if (tempsIntro < 0.05 && introVoulue() && montage.voix.ambiance === "drole") {
      jouerBoing();
    }
    const depart = performance.now() - tempsIntro * 1000;
    const suite = () => {
      if (!introLue) {
        return;
      }
      tempsIntro = Math.max(0, (performance.now() - depart) / 1000);
      if (tempsIntro >= dureeFigee()) {
        // L'aperçu est déjà sur la première image des clips.
        introLue = false;
        tempsIntro = null;
        source.play().catch(arreterLecture);
        return;
      }
      const ecoule = tempsIntro - avanceVoix();
      if (lecteurVoix.paused && voixPrete() && ecoule >= 0 && ecoule < dureeVoix() - 0.05) {
        lecteurVoix.currentTime = ecoule;
        lecteurVoix.play().catch(() => {});
      }
      lecteurMusique.volume = montage.volume_musique * etat.geometrie.volume_sous_voix;
      suivreMusique();
      dessiner();
      window.requestAnimationFrame(suite);
    };
    suite();
  }

  function arreterLecture() {
    lecteurVoix.pause();
    lecteurMusique.pause();
    element("lecture-libelle").textContent = "Lire";
  }

  function arreterIntro() {
    if (introLue) {
      introLue = false;
      arreterLecture();
    }
  }

  // Même petit son que SON_INTRO dans vertical.py.
  let audioBoing = null;
  function jouerBoing() {
    audioBoing ||= new AudioContext();
    const { sampleRate } = audioBoing;
    const son = audioBoing.createBuffer(1, sampleRate / 2, sampleRate);
    son.getChannelData(0).forEach((_, index, donnees) => {
      const t = index / sampleRate;
      donnees[index] =
        0.28 * Math.sin(2 * Math.PI * (260 * t + 1100 * t * t) + 4 * Math.sin(2 * Math.PI * 19 * t)) *
        Math.exp(-9 * t) * Math.min(1, t * 200);
    });
    const lecture = audioBoing.createBufferSource();
    lecture.buffer = son;
    lecture.connect(audioBoing.destination);
    lecture.start();
  }

  boutonEcouterVoix.addEventListener("click", async () => {
    boutonEcouterVoix.disabled = true;
    if (await preparerVoix()) {
      source.pause();
      if (voixAvant()) {
        allerVideo(0);
        lancerIntro();
      } else {
        allerMonte(placeVoix());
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
    afficherBlocs();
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

  // Place de la musique, comptée depuis le premier clip : même calcul que vertical.py.
  function placeMusique() {
    const { debut, fin, depart } = etat.montage.musique_place;
    const total = dureeRestante();
    const tot = -dureeFigee();
    const place = {
      debut: debut === null ? tot : Math.max(debut, tot),
      fin: fin === null || fin >= total - 0.05 ? total : fin,
      depart: depart + (debut === null ? 0 : Math.max(0, tot - debut)),
    };
    return place.fin - place.debut < DUREE_MIN_BLOC
      ? { debut: tot, fin: total, depart: 0 }
      : place;
  }

  // Collée à un bout de la vidéo, la musique y reste même si la vidéo change de durée.
  function commencerMusique(objet, debut) {
    objet.debut = debut <= -dureeFigee() + 0.05 ? null : arrondir(debut);
  }
  function finirMusique(objet, fin) {
    objet.fin = fin >= dureeRestante() - 0.05 ? null : arrondir(fin);
  }

  const instantMusique = () => instantVideo() - dureeFigee();

  function synchroniserMusique() {
    const { debut, fin, depart } = placeMusique();
    const instant = instantMusique();
    const lue = introLue || (!source.paused && tempsIntro === null);
    if (!lecteurMusique.hasAttribute("src") || !lue || instant < debut || instant >= fin) {
      lecteurMusique.pause();
      return;
    }
    const endroit = depart + instant - debut;
    const duree = lecteurMusique.duration;
    lecteurMusique.currentTime = Number.isFinite(duree) ? endroit % duree : endroit;
    lecteurMusique.play().catch(() => {});
  }

  // Lance, baisse ou arrête la musique quand la lecture passe sur ses bords.
  function suivreMusique() {
    const { debut, fin } = placeMusique();
    const instant = instantMusique();
    if ((instant >= debut && instant < fin) === lecteurMusique.paused) {
      synchroniserMusique();
    }
    if (etat.montage.musique_place.fin !== null) {
      lecteurMusique.volume *= borner((fin - instant) / 0.8, 0, 1);
    }
  }

  function choisirMusique(nom) {
    const ancienne = etat.montage.musique;
    etat.montage.musique = nom;
    etat.montage.musique_place.depart = 0; // un autre morceau commence à son début
    if (!nom) {
      Object.assign(etat.montage.musique_place, { debut: null, fin: null });
    }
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
      arreterIntro();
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
      passages: donnees.passages,
      zooms: donnees.zooms,
      sons: donnees.sons,
      titres: donnees.titres,
      musique: donnees.musique,
      volume_musique: donnees.volume_musique,
      musique_place: donnees.musique_place,
      police: donnees.police,
      police_titre: donnees.police_titre,
      voix: donnees.voix,
    };
    etat.ajouts = donnees.ajouts;
    etat.dureeClip = donnees.duree_clip;
    etat.rang = 0;
    etat.choisi = null;
    hauteurTexte.min = String(donnees.geometrie.decalage_min);
    hauteurTexte.max = String(donnees.geometrie.decalage_max);
    afficherReserve();
    afficherTout();
    afficherPolices();
  }

  // Tout ce qui dépend du montage, après l'ouverture d'un clip ou un retour en arrière.
  function afficherTout() {
    centreJeu.value = String(etat.montage.centre_jeu);
    centreCamera.value = String(etat.montage.centre_camera);
    hauteurTexte.value = String(etat.montage.decalage_texte);
    decrireCurseurs();
    afficherPlans();
    afficherTextes();
    afficherMusique();
    afficherVoix();
    Object.entries(choixPolices).forEach(([nom, choix]) => {
      choix.value = etat.montage[nom] || "";
    });
    majDuree();
    dessiner();
  }

  async function ouvrir(index) {
    if (etat.modifie && !(await enregistrer())) {
      return;
    }
    arreterIntro();
    tempsIntro = null;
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
    window.ListeVod.montrer(liste, clip.groupe);
    try {
      const donnees = await demander(clip.montage_url);
      if (etat.index !== index) {
        return;
      }
      chargement.hidden = true;
      editeur.hidden = false;
      etat.passe = [];
      boutonAnnuler.disabled = true;
      chargerSource(donnees.source_url);
      afficherMontage(donnees);
      etat.dernier = JSON.stringify(etat.montage);
      allerVideo(0);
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
    if (introLue) {
      arreterIntro();
    } else if (source.paused) {
      if (instantMonte() >= dureeRestante() - 0.1) {
        allerVideo(0);
      }
      if (tempsIntro !== null) {
        lancerIntro();
        return;
      }
      source.play().catch(() => afficherMessage("Lecture impossible.", true));
    } else {
      source.pause();
    }
  }

  boutonLecture.addEventListener("click", basculerLecture);
  document.addEventListener("keydown", (evenement) => {
    const cible = evenement.target;
    const ecrit = cible.closest?.("textarea, select, input:not([type=range])");
    const visible = etat.montage && !element("partie-montage").hidden && !dialogueClips.open;
    if (visible && !ecrit && evenement.ctrlKey && evenement.key.toLowerCase() === "z") {
      evenement.preventDefault();
      annuler();
      return;
    }
    if (visible && !ecrit && evenement.key === "Delete") {
      evenement.preventDefault();
      supprimer();
      return;
    }
    const saisie = cible.closest?.(
      "textarea, select, summary, a, dialog, .bouton, .element, .menu-lien, .bouton-retirer, .liste-clips button, .menu-plus button, .liste-titres-ia button, input:not([type=range])"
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
    if (introLue) {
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
  position.addEventListener("input", () => {
    allerVideo(position.valueAsNumber);
    position.setAttribute("aria-valuetext", formaterTemps(instantVideo()));
  });
  source.addEventListener("seeked", () => {
    position.setAttribute("aria-valuetext", formaterTemps(instantVideo()));
  });
  // Un clic dans le vide d'une piste y place la lecture.
  pistes.querySelectorAll(".piste").forEach((piste) => {
    piste.addEventListener("click", (evenement) => {
      if (evenement.target === piste && !vientDeGlisser()) {
        choisir(null);
        allerVideo(instantAxe(evenement));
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
      demanderVignettes();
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
