(() => {
  "use strict";

  const page = document.getElementById("parametres");
  const formulaire = document.getElementById("formulaire-outro");
  const caseActive = document.getElementById("outro-active");
  const champLogo = document.getElementById("outro-logo");
  const champTexte = document.getElementById("outro-texte");
  const champDuree = document.getElementById("outro-duree");
  const boutonLogo = document.getElementById("btn-logo");
  const boutonRetirer = document.getElementById("btn-retirer-logo");
  const boutonEnregistrer = document.getElementById("btn-enregistrer");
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

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  function occuper(occupe) {
    for (const bouton of [boutonLogo, boutonRetirer, boutonEnregistrer]) {
      bouton.disabled = occupe;
    }
  }

  async function demander(url, options) {
    const reponse = await fetch(url, options);
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  async function executer(action, succes) {
    occuper(true);
    afficherMessage("");
    try {
      await action();
      afficherMessage(succes);
    } catch (erreur) {
      afficherMessage(`Échec : ${erreur.message}`, true);
    } finally {
      occuper(false);
      majApercu();
    }
  }

  formulaire.addEventListener("submit", (evenement) => {
    evenement.preventDefault();
    executer(async () => {
      const donnees = await demander(page.dataset.parametresUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          active: caseActive.checked,
          texte: champTexte.value,
          duree: Number(champDuree.value),
        }),
      });
      champTexte.value = donnees.texte;
    }, "Réglages enregistrés.");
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
    souffle: element("decoupe-souffle"),
  };
  // Le curseur va de peu à beaucoup de moments ; l'écart en dB fait l'inverse.
  const SOMME_SENSIBILITE = 15;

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
  }

  function remplirDecoupe(valeurs) {
    decoupe.duree.value = String(valeurs.duree);
    decoupe.avant.value = String(Math.round(valeurs.avant * 100));
    decoupe.sensibilite.value = String(SOMME_SENSIBILITE - valeurs.ecart_min);
    decoupe.nombre.value = String(valeurs.nombre);
    decoupe.repartir.checked = valeurs.repartir;
    decoupe.accroche.checked = valeurs.accroche;
    decoupe.souffle.checked = valeurs.filtrer_souffle;
    majDecoupe();
  }

  async function enregistrerPartie(nom, valeurs, formulairePartie, texteEtat) {
    const bouton = formulairePartie.querySelector("[type=submit]");
    bouton.disabled = true;
    texteEtat.classList.remove("erreur");
    texteEtat.textContent = "";
    try {
      await demander(page.dataset.parametresUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [nom]: valeurs }),
      });
      texteEtat.textContent = "Réglages enregistrés.";
    } catch (erreur) {
      texteEtat.textContent = `Échec : ${erreur.message}`;
      texteEtat.classList.add("erreur");
    }
    bouton.disabled = false;
  }

  element("formulaire-decoupe").addEventListener("input", majDecoupe);
  element("formulaire-decoupe").addEventListener("submit", (evenement) => {
    evenement.preventDefault();
    const avant = decoupe.avant.valueAsNumber;
    enregistrerPartie(
      "decoupe",
      {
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
        filtrer_souffle: decoupe.souffle.checked,
      },
      evenement.target,
      element("message-decoupe"),
    );
  });
  element("btn-decoupe-defaut").addEventListener("click", () => {
    remplirDecoupe(DEFAUTS.decoupe);
    element("message-decoupe").textContent =
      "Valeurs de départ remises. Enregistre pour les garder.";
  });

  const champTaille = element("video-taille");
  const champDecalage = element("video-decalage");
  const choixZone = element("zone-choix");
  const choixClip = element("zone-clip");
  const imageZone = element("zone-image");
  const dessin = imageZone.getContext("2d");
  const videoZone = element("zone-video-source");
  const positionZone = element("zone-position");
  const nombresZone = [...element("zone-nombres").querySelectorAll("input")];
  const COTE_MIN = 100;
  const zones = {};
  let departZone = null;

  function majVideo() {
    element("sortie-taille").textContent = `${champTaille.value} px`;
    const decalage = champDecalage.valueAsNumber;
    element("sortie-decalage").textContent =
      decalage === 0
        ? "normale"
        : `${Math.abs(decalage)} px plus ${decalage < 0 ? "haut" : "bas"}`;
  }

  function dessinerZone() {
    const zone = zones[choixZone.value];
    if (!zone) {
      return;
    }
    const echelle = imageZone.width / 1920;
    dessin.fillStyle = "#15181d";
    dessin.fillRect(0, 0, imageZone.width, imageZone.height);
    if (videoZone.readyState >= 2) {
      dessin.drawImage(videoZone, 0, 0, imageZone.width, imageZone.height);
    }
    const [x, y, largeur, hauteur] = zone.map((valeur) => valeur * echelle);
    dessin.lineWidth = 6;
    dessin.strokeStyle = "#000000";
    dessin.strokeRect(x, y, largeur, hauteur);
    dessin.lineWidth = 3;
    dessin.strokeStyle = "#b0ec9c";
    dessin.strokeRect(x, y, largeur, hauteur);
    nombresZone.forEach((champ, rang) => {
      if (champ !== document.activeElement) {
        champ.value = String(zone[rang]);
      }
    });
  }

  function remplirVideo(valeurs) {
    champTaille.value = String(valeurs.taille_texte);
    champDecalage.value = String(valeurs.decalage_texte);
    zones.camera = [...valeurs.camera];
    zones.grande_camera = [...valeurs.grande_camera];
    zones.centres = {
      centre_jeu: valeurs.centre_jeu,
      centre_camera: valeurs.centre_camera,
    };
    majVideo();
    dessinerZone();
  }

  function pointZone(evenement) {
    const cadre = imageZone.getBoundingClientRect();
    const limiter = (valeur, maxi) => Math.round(Math.min(maxi, Math.max(0, valeur)));
    return [
      limiter(((evenement.clientX - cadre.left) / cadre.width) * 1920, 1920),
      limiter(((evenement.clientY - cadre.top) / cadre.height) * 1080, 1080),
    ];
  }

  imageZone.addEventListener("pointerdown", (evenement) => {
    evenement.preventDefault();
    imageZone.setPointerCapture(evenement.pointerId);
    departZone = pointZone(evenement);
  });
  imageZone.addEventListener("pointermove", (evenement) => {
    if (!departZone) {
      return;
    }
    const arrivee = pointZone(evenement);
    const zone = [0, 1].map((axe) => Math.min(departZone[axe], arrivee[axe]));
    zone.push(...[0, 1].map((axe) => Math.abs(departZone[axe] - arrivee[axe])));
    if (zone[2] >= COTE_MIN && zone[3] >= COTE_MIN) {
      zones[choixZone.value] = zone;
      dessinerZone();
    }
  });
  ["pointerup", "pointercancel"].forEach((nom) => {
    imageZone.addEventListener(nom, () => {
      departZone = null;
    });
  });
  nombresZone.forEach((champ, rang) => {
    champ.addEventListener("input", () => {
      if (Number.isFinite(champ.valueAsNumber)) {
        zones[choixZone.value][rang] = Math.round(champ.valueAsNumber);
        dessinerZone();
      }
    });
  });

  function placerVideo() {
    if (Number.isFinite(videoZone.duration)) {
      videoZone.currentTime = positionZone.valueAsNumber * (videoZone.duration - 0.1);
    }
  }
  choixZone.addEventListener("change", dessinerZone);
  choixClip.addEventListener("change", () => {
    videoZone.src = choixClip.value;
  });
  videoZone.addEventListener("loadedmetadata", placerVideo);
  videoZone.addEventListener("seeked", dessinerZone);
  positionZone.addEventListener("input", placerVideo);
  element("formulaire-video").addEventListener("input", majVideo);
  element("formulaire-video").addEventListener("submit", (evenement) => {
    evenement.preventDefault();
    enregistrerPartie(
      "video",
      {
        ...zones.centres,
        camera: zones.camera,
        grande_camera: zones.grande_camera,
        taille_texte: champTaille.valueAsNumber,
        decalage_texte: champDecalage.valueAsNumber,
      },
      evenement.target,
      element("message-video"),
    );
  });
  element("btn-video-defaut").addEventListener("click", () => {
    remplirVideo(DEFAUTS.video);
    element("message-video").textContent =
      "Valeurs de départ remises. Enregistre pour les garder.";
  });

  demander(page.dataset.clipsUrl)
    .then(({ clips }) => {
      clips.forEach((clip) => {
        const nom = clip.clip.replace(/^clip_/, "Clip ");
        choixClip.add(new Option(`${nom}, ${clip.serie}`, clip.video_url));
      });
      if (clips.length > 0) {
        videoZone.src = clips[0].video_url;
      }
    })
    .catch(() => {});

  occuper(true);
  demander(page.dataset.parametresUrl)
    .then((donnees) => {
      remplirDecoupe(donnees.decoupe);
      remplirVideo(donnees.video);
      caseActive.checked = donnees.active;
      champTexte.value = donnees.texte;
      champDuree.value = String(donnees.duree);
      afficherLogo(donnees.logo);
      occuper(false);
    })
    .catch(() => afficherMessage("Impossible de lire les réglages.", true))
    .finally(majApercu);
})();
