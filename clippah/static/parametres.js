(() => {
  "use strict";

  const page = document.getElementById("parametres");
  const formulaire = document.getElementById("formulaire-outro");
  const caseActive = document.getElementById("outro-active");
  const champLogo = document.getElementById("outro-logo");
  const champTexte = document.getElementById("outro-texte");
  const champDuree = document.getElementById("outro-duree");
  const champPolice = document.getElementById("outro-police");
  const boutonLogo = document.getElementById("btn-logo");
  const boutonRetirer = document.getElementById("btn-retirer-logo");
  const message = document.getElementById("message-parametres");
  const ecran = document.getElementById("apercu-ecran");
  const apercuLogo = document.getElementById("apercu-logo");
  const apercuTexte = document.getElementById("apercu-texte");

  // Mêmes règles que vertical.py, pour un aperçu fidèle.
  const CARACTERES_PAR_LIGNE = 18;
  const TAILLE_TEXTE = 6.4;

  function lignes(texte) {
    const resultat = [];
    for (const mot of texte.split(/\s+/).filter(Boolean)) {
      const derniere = resultat[resultat.length - 1];
      if (
        derniere !== undefined &&
        derniere.length + 1 + mot.length <= CARACTERES_PAR_LIGNE
      ) {
        resultat[resultat.length - 1] = `${derniere} ${mot}`;
      } else {
        resultat.push(mot);
      }
    }
    return resultat;
  }

  function majApercu() {
    const texte = lignes(champTexte.value);
    const longueur = Math.max(
      CARACTERES_PAR_LIGNE,
      ...texte.map((ligne) => ligne.length),
    );
    apercuTexte.textContent = texte.join("\n");
    apercuTexte.style.fontFamily = `"police-${champPolice.value}"`;
    apercuTexte.style.fontSize =
      `${(TAILLE_TEXTE * CARACTERES_PAR_LIGNE) / longueur}cqw`;
    ecran.classList.toggle("sans-texte", texte.length === 0);
    ecran.classList.toggle("sans-logo", apercuLogo.hidden);
    ecran.classList.toggle("inactif", !caseActive.checked);
  }

  function afficherLogo(url) {
    apercuLogo.hidden = !url;
    if (url) {
      apercuLogo.src = url;
    } else {
      apercuLogo.removeAttribute("src");
    }
    boutonRetirer.hidden = !url;
    boutonLogo.textContent = url ? "Changer de logo…" : "Choisir un logo…";
  }

  function afficherMessage(texte, erreur = false, zone = message) {
    zone.textContent = texte;
    zone.classList.toggle("erreur", erreur);
  }

  function occuper(occupe) {
    for (const bouton of [boutonLogo, boutonRetirer]) {
      bouton.disabled = occupe;
    }
  }

  async function demander(url, options) {
    const reponse = await fetch(url, options).catch(() => {
      throw new Error("l'application ne répond plus, relance-la.");
    });
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  // Les envois se suivent, pour que le dernier réglage choisi gagne toujours.
  let file = Promise.resolve();
  function enFile(action) {
    const resultat = file.then(action);
    file = resultat.catch(() => {});
    return resultat;
  }

  const DELAI_ENREGISTREMENT = 600;
  const sauvegardes = [];

  /* Enregistre une partie de la page peu après le dernier changement. */
  function creerSauvegarde(lire, zone, verifier = () => "") {
    let minuteur = null;
    let version = 0;

    function envoyer(options = {}) {
      return demander(page.dataset.parametresUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(lire()),
        ...options,
      });
    }

    async function enregistrer() {
      minuteur = null;
      const actuelle = version;
      let refus = verifier();
      if (!refus) {
        try {
          await enFile(() => envoyer());
        } catch (erreur) {
          refus = erreur.message;
        }
      }
      // Un changement plus récent affichera son propre résultat.
      if (actuelle === version) {
        afficherMessage(
          refus ? `Pas enregistré : ${refus}` : "✓ Enregistré",
          Boolean(refus),
          zone,
        );
      }
    }

    const sauvegarde = {
      programmer(delai = DELAI_ENREGISTREMENT) {
        version += 1;
        clearTimeout(minuteur);
        minuteur = setTimeout(enregistrer, delai);
        afficherMessage("Enregistrement…", false, zone);
      },
      // La page se ferme : le changement en attente part tout de suite.
      vider() {
        if (minuteur !== null) {
          clearTimeout(minuteur);
          minuteur = null;
          if (!verifier()) {
            envoyer({ keepalive: true }).catch(() => {});
          }
        }
      },
    };
    sauvegardes.push(sauvegarde);
    return sauvegarde;
  }

  window.addEventListener("pagehide", () => {
    sauvegardes.forEach((sauvegarde) => sauvegarde.vider());
  });

  /* Remet les valeurs de départ ; un second clic reprend les réglages. */
  function brancherDefaut(bouton, formulairePartie, lire, remplir, defauts, sauvegarde) {
    const texteDepart = bouton.textContent;
    let precedents = null;
    function retenir(valeurs) {
      precedents = valeurs;
      bouton.textContent = valeurs ? "Reprendre mes réglages" : texteDepart;
    }
    bouton.addEventListener("click", () => {
      const suivants = precedents || defauts;
      retenir(precedents ? null : lire());
      remplir(suivants);
      sauvegarde.programmer(0);
    });
    formulairePartie.addEventListener("input", () => retenir(null));
  }

  async function executer(action, succes) {
    occuper(true);
    afficherMessage("");
    try {
      await enFile(action);
      afficherMessage(succes);
    } catch (erreur) {
      afficherMessage(`Échec : ${erreur.message}`, true);
    } finally {
      occuper(false);
      majApercu();
    }
  }

  const sauvegardeOutro = creerSauvegarde(
    () => ({
      active: caseActive.checked,
      texte: champTexte.value,
      duree: Number(champDuree.value),
      police: champPolice.value,
    }),
    message,
  );
  formulaire.addEventListener("submit", (evenement) => evenement.preventDefault());
  formulaire.addEventListener("input", (evenement) => {
    if (evenement.target !== champLogo) {
      sauvegardeOutro.programmer();
    }
  });

  boutonLogo.addEventListener("click", () => champLogo.click());

  champLogo.addEventListener("change", () => {
    const fichier = champLogo.files[0];
    champLogo.value = "";
    if (!fichier) {
      return;
    }
    executer(async () => {
      const donnees = await demander(page.dataset.logoUrl, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: fichier,
      });
      afficherLogo(donnees.logo);
      // Le logo peut suffire à activer un écran de fin refusé juste avant.
      sauvegardeOutro.programmer(0);
    }, "Logo enregistré.");
  });

  boutonRetirer.addEventListener("click", () => {
    executer(async () => {
      const donnees = await demander(page.dataset.retirerUrl, { method: "POST" });
      afficherLogo(donnees.logo);
      if (!donnees.active && !champTexte.value.trim()) {
        caseActive.checked = false;
      }
    }, "Logo retiré.");
  });

  champTexte.addEventListener("input", majApercu);
  caseActive.addEventListener("change", majApercu);
  champPolice.addEventListener("change", majApercu);

  /* Découpe des VOD et vidéos verticales */

  const DEFAUTS = JSON.parse(page.dataset.defauts);
  const element = (id) => document.getElementById(id);
  const nombreFrancais = (valeur) =>
    valeur.toLocaleString("fr-FR", { maximumFractionDigits: 1 });

  const decoupe = {
    duree: element("decoupe-duree"),
    avant: element("decoupe-avant"),
    sensibilite: element("decoupe-sensibilite"),
    nombre: element("decoupe-nombre"),
    repartir: element("decoupe-repartir"),
    accroche: element("decoupe-accroche"),
    youtube: element("decoupe-youtube"),
    tiktok: element("decoupe-tiktok"),
    souffle: element("decoupe-souffle"),
  };
  // Le curseur va de peu à beaucoup de moments ; l'écart en dB fait l'inverse.
  const SOMME_SENSIBILITE = 15;

  // Un lecteur d'écran dit « 12 s avant, 8 s après », pas « 67 ».
  function decrire(curseur, sortie) {
    curseur.setAttribute("aria-valuetext", element(sortie).textContent);
  }

  function majDecoupe() {
    const duree = decoupe.duree.valueAsNumber;
    const avant = Math.round((duree * decoupe.avant.valueAsNumber) / 100);
    const ecart = SOMME_SENSIBILITE - decoupe.sensibilite.valueAsNumber;
    element("sortie-duree").textContent = `${duree} s`;
    element("sortie-avant").textContent =
      `${avant} s avant, ${duree - avant} s après`;
    const niveau = ecart > 7 ? "basse" : ecart < 5 ? "haute" : "normale";
    element("sortie-sensibilite").textContent =
      `${niveau} (pic de ${nombreFrancais(ecart)} dB)`;
    ["duree", "avant", "sensibilite"].forEach((nom) => decrire(decoupe[nom], `sortie-${nom}`));
    // Des clips répartis sont choisis au volume seul.
    decoupe.accroche.disabled = decoupe.repartir.checked;
  }

  function remplirDecoupe(valeurs) {
    decoupe.duree.value = String(valeurs.duree);
    decoupe.avant.value = String(Math.round(valeurs.avant * 100));
    decoupe.sensibilite.value = String(SOMME_SENSIBILITE - valeurs.ecart_min);
    decoupe.nombre.value = String(valeurs.nombre);
    decoupe.repartir.checked = valeurs.repartir;
    decoupe.accroche.checked = valeurs.accroche;
    decoupe.youtube.checked = valeurs.youtube;
    decoupe.tiktok.checked = valeurs.tiktok;
    decoupe.souffle.checked = valeurs.filtrer_souffle;
    majDecoupe();
  }

  function lireDecoupe() {
    const avant = decoupe.avant.valueAsNumber;
    return {
      duree: decoupe.duree.valueAsNumber,
      // 67 % veut dire deux tiers : la valeur de départ exacte est gardée.
      avant:
        avant === Math.round(DEFAUTS.decoupe.avant * 100)
          ? DEFAUTS.decoupe.avant
          : avant / 100,
      ecart_min: SOMME_SENSIBILITE - decoupe.sensibilite.valueAsNumber,
      nombre: decoupe.nombre.valueAsNumber,
      repartir: decoupe.repartir.checked,
      accroche: decoupe.accroche.checked,
      youtube: decoupe.youtube.checked,
      tiktok: decoupe.tiktok.checked,
      filtrer_souffle: decoupe.souffle.checked,
    };
  }

  const formulaireDecoupe = element("formulaire-decoupe");
  const sauvegardeDecoupe = creerSauvegarde(
    () => ({ decoupe: lireDecoupe() }),
    element("message-decoupe"),
    () =>
      decoupe.nombre.value !== "" && decoupe.nombre.validity.valid
        ? ""
        : "le nombre de clips va de 1 à 50.",
  );
  formulaireDecoupe.addEventListener("submit", (evenement) => evenement.preventDefault());
  formulaireDecoupe.addEventListener("input", ({ target }) => {
    // YouTube veut moins d'une minute, TikTok plus d'une minute : jamais les deux.
    if (target === decoupe.youtube && target.checked) {
      decoupe.tiktok.checked = false;
    } else if (target === decoupe.tiktok && target.checked) {
      decoupe.youtube.checked = false;
    }
    majDecoupe();
    sauvegardeDecoupe.programmer();
  });
  brancherDefaut(
    element("btn-decoupe-defaut"),
    formulaireDecoupe,
    lireDecoupe,
    remplirDecoupe,
    DEFAUTS.decoupe,
    sauvegardeDecoupe,
  );

  const champTaille = element("video-taille");
  const champDecalage = element("video-decalage");
  const champPoliceTexte = element("video-police");
  const champPoliceTitre = element("video-police-titre");
  const choixClip = element("zone-clip");
  const imageZone = element("zone-image");
  const dessin = imageZone.getContext("2d");
  const videoZone = element("zone-video-source");
  const positionZone = element("zone-position");
  const nombresZone = [...document.querySelectorAll("[data-zone] input")];
  const CAMERAS = [
    { cle: "grande_camera", nom: "Grande caméra", couleur: "#addaff" },
    { cle: "camera", nom: "Petite caméra", couleur: "#b0ec9c" },
  ];
  const COTE_MIN = 100;
  const zones = {};
  let prise = null;

  function majVideo() {
    element("exemple-texte").style.fontFamily = `"police-${champPoliceTexte.value}"`;
    element("exemple-titre").style.fontFamily = `"police-${champPoliceTitre.value}"`;
    element("sortie-taille").textContent = `${champTaille.value} px`;
    const decalage = champDecalage.valueAsNumber;
    element("sortie-decalage").textContent =
      decalage === 0
        ? "normale"
        : `${Math.abs(decalage)} px plus ${decalage < 0 ? "haut" : "bas"}`;
    decrire(champTaille, "sortie-taille");
    decrire(champDecalage, "sortie-decalage");
  }

  function dessinerZones() {
    if (!zones.camera) {
      return;
    }
    const echelle = imageZone.width / 1920;
    dessin.fillStyle = "#15181d";
    dessin.fillRect(0, 0, imageZone.width, imageZone.height);
    if (videoZone.readyState >= 2) {
      // Comme dans la vidéo créée : l'image tient entière dans le cadre 16:9.
      const taille = Math.min(
        imageZone.width / videoZone.videoWidth, imageZone.height / videoZone.videoHeight
      );
      const largeur = videoZone.videoWidth * taille;
      const hauteur = videoZone.videoHeight * taille;
      dessin.drawImage(
        videoZone, (imageZone.width - largeur) / 2, (imageZone.height - hauteur) / 2,
        largeur, hauteur
      );
    }
    dessin.font = "600 16px Inter, sans-serif";
    dessin.textBaseline = "middle";
    for (const { cle, nom, couleur } of CAMERAS) {
      const [x, y, largeur, hauteur] = zones[cle].map((valeur) => valeur * echelle);
      dessin.lineWidth = 6;
      dessin.strokeStyle = "#000000";
      dessin.strokeRect(x, y, largeur, hauteur);
      dessin.lineWidth = 3;
      dessin.strokeStyle = couleur;
      dessin.strokeRect(x, y, largeur, hauteur);
      dessin.fillStyle = couleur;
      dessin.fillRect(x, y, dessin.measureText(nom).width + 16, 26);
      dessin.fillStyle = "#15181d";
      dessin.fillText(nom, x + 8, y + 14);
    }
    nombresZone.forEach((champ) => {
      if (champ !== document.activeElement) {
        champ.value = String(zones[champ.closest("[data-zone]").dataset.zone][champ.dataset.rang]);
      }
    });
  }

  function remplirVideo(valeurs) {
    champTaille.value = String(valeurs.taille_texte);
    champDecalage.value = String(valeurs.decalage_texte);
    champPoliceTexte.value = valeurs.police;
    champPoliceTitre.value = valeurs.police_titre;
    zones.camera = [...valeurs.camera];
    zones.grande_camera = [...valeurs.grande_camera];
    zones.centres = {
      centre_jeu: valeurs.centre_jeu,
      centre_camera: valeurs.centre_camera,
    };
    majVideo();
    dessinerZones();
  }

  function pointZone(evenement) {
    const cadre = imageZone.getBoundingClientRect();
    const limiter = (valeur, maxi) => Math.round(Math.min(maxi, Math.max(0, valeur)));
    return [
      limiter(((evenement.clientX - cadre.left) / cadre.width) * 1920, 1920),
      limiter(((evenement.clientY - cadre.top) / cadre.height) * 1080, 1080),
    ];
  }

  const RAYON_COIN = 45;

  // Un coin proche agrandit sa caméra ; ailleurs, on déplace celle sous la souris.
  function saisirZone([x, y]) {
    let proche = null;
    for (const { cle } of CAMERAS) {
      const [gauche, haut, largeur, hauteur] = zones[cle];
      for (const coinX of [gauche, gauche + largeur]) {
        for (const coinY of [haut, haut + hauteur]) {
          const distance = Math.hypot(coinX - x, coinY - y);
          if (distance <= RAYON_COIN && (!proche || distance < proche.distance)) {
            const oppose = [2 * gauche + largeur - coinX, 2 * haut + hauteur - coinY];
            proche = { cle, distance, oppose };
          }
        }
      }
    }
    if (proche) {
      return proche;
    }
    const dessous = CAMERAS.filter(({ cle }) => {
      const [gauche, haut, largeur, hauteur] = zones[cle];
      return x >= gauche && x <= gauche + largeur && y >= haut && y <= haut + hauteur;
    }).sort((a, b) => zones[a.cle][2] * zones[a.cle][3] - zones[b.cle][2] * zones[b.cle][3]);
    if (dessous.length === 0) {
      return null;
    }
    const { cle } = dessous[0];
    return { cle, ecart: [x - zones[cle][0], y - zones[cle][1]] };
  }

  imageZone.addEventListener("pointerdown", (evenement) => {
    evenement.preventDefault();
    imageZone.setPointerCapture(evenement.pointerId);
    prise = zones.camera ? saisirZone(pointZone(evenement)) : null;
  });
  imageZone.addEventListener("pointermove", (evenement) => {
    if (!prise) {
      return;
    }
    const point = pointZone(evenement);
    const zone = zones[prise.cle];
    if (prise.ecart) {
      [1920, 1080].forEach((maxi, axe) => {
        const valeur = point[axe] - prise.ecart[axe];
        zone[axe] = Math.max(0, Math.min(maxi - zone[axe + 2], valeur));
      });
    } else {
      [0, 1].forEach((axe) => {
        const taille = Math.abs(point[axe] - prise.oppose[axe]);
        if (taille >= COTE_MIN) {
          zone[axe] = Math.min(point[axe], prise.oppose[axe]);
          zone[axe + 2] = taille;
        }
      });
    }
    dessinerZones();
  });
  ["pointerup", "pointercancel"].forEach((nom) => {
    imageZone.addEventListener(nom, () => {
      if (prise) {
        sauvegardeVideo.programmer(0);
      }
      prise = null;
    });
  });
  nombresZone.forEach((champ) => {
    champ.addEventListener("input", () => {
      if (Number.isFinite(champ.valueAsNumber)) {
        const { zone } = champ.closest("[data-zone]").dataset;
        zones[zone][champ.dataset.rang] = Math.round(champ.valueAsNumber);
        dessinerZones();
      }
    });
  });

  function placerVideo() {
    positionZone.setAttribute("aria-valuetext", `${Math.round(positionZone.valueAsNumber * 100)} %`);
    if (Number.isFinite(videoZone.duration)) {
      videoZone.currentTime = positionZone.valueAsNumber * (videoZone.duration - 0.1);
    }
  }
  choixClip.addEventListener("change", () => {
    videoZone.src = choixClip.value;
  });
  videoZone.addEventListener("loadedmetadata", placerVideo);
  videoZone.addEventListener("seeked", dessinerZones);
  positionZone.addEventListener("input", placerVideo);

  function lireVideo() {
    return {
      ...zones.centres,
      camera: [...zones.camera],
      grande_camera: [...zones.grande_camera],
      taille_texte: champTaille.valueAsNumber,
      decalage_texte: champDecalage.valueAsNumber,
      police: champPoliceTexte.value,
      police_titre: champPoliceTitre.value,
    };
  }

  const formulaireVideo = element("formulaire-video");
  const sauvegardeVideo = creerSauvegarde(
    () => ({ video: lireVideo() }),
    element("message-video"),
  );
  formulaireVideo.addEventListener("submit", (evenement) => evenement.preventDefault());
  formulaireVideo.addEventListener("input", (evenement) => {
    // Le clip affiché et son moment servent à regarder, pas à régler.
    if (evenement.target !== choixClip && evenement.target !== positionZone) {
      majVideo();
      sauvegardeVideo.programmer();
    }
  });
  brancherDefaut(
    element("btn-video-defaut"),
    formulaireVideo,
    lireVideo,
    remplirVideo,
    DEFAUTS.video,
    sauvegardeVideo,
  );

  demander(page.dataset.clipsUrl)
    .then(({ clips }) => {
      clips.forEach((clip) => {
        const nom = clip.titre || clip.clip.replace(/^clip_/, "Clip ");
        choixClip.add(new Option(`${nom}, ${clip.vod_nom}`, clip.video_url));
      });
      if (clips.length > 0) {
        videoZone.src = clips[0].video_url;
      }
    })
    .catch(() => {});

  // Rien ne se règle avant la lecture : la page écraserait les vrais réglages.
  const controles = [formulaire, formulaireDecoupe, formulaireVideo].flatMap(
    (partie) => [...partie.elements],
  );
  function bloquer(bloque) {
    controles.forEach((controle) => {
      controle.disabled = bloque;
    });
  }

  bloquer(true);
  demander(page.dataset.parametresUrl)
    .then((donnees) => {
      bloquer(false);
      remplirDecoupe(donnees.decoupe);
      remplirVideo(donnees.video);
      caseActive.checked = donnees.active;
      champTexte.value = donnees.texte;
      champDuree.value = String(donnees.duree);
      champPolice.value = donnees.police;
      afficherLogo(donnees.logo);
    })
    .catch(() => {
      for (const nom of ["message-decoupe", "message-video", "message-parametres"]) {
        afficherMessage("Réglages illisibles : recharge la page.", true, element(nom));
      }
    })
    .finally(majApercu);
})();
