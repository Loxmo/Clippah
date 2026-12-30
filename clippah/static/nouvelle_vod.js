(() => {
  "use strict";

  const application = document.getElementById("nouvelle-vod");
  const formulaire = document.getElementById("formulaire-vod");
  const champChemin = document.getElementById("vod-chemin");
  const champDebut = document.getElementById("debut");
  const champFin = document.getElementById("fin");
  const champNombre = document.getElementById("nombre");
  const caseRepartir = document.getElementById("repartir");
  const caseAccroche = document.getElementById("accroche");
  const caseYoutube = document.getElementById("youtube");
  const caseTiktok = document.getElementById("tiktok");
  const dureeClip = document.getElementById("duree-clip");
  const boutonParcourir = document.getElementById("btn-parcourir");
  const boutonGenerer = document.getElementById("btn-generer");
  const messageFormulaire = document.getElementById("message-formulaire");
  const suivi = document.getElementById("suivi");
  const suiviTitre = document.getElementById("suivi-titre");
  const suiviPourcentage = document.getElementById("suivi-pourcentage");
  const suiviVod = document.getElementById("suivi-vod");
  const suiviBarre = document.getElementById("suivi-barre");
  const suiviRemplie = document.getElementById("suivi-remplie");
  const suiviEtape = document.getElementById("suivi-etape");
  const suiviRaison = document.getElementById("suivi-raison");
  const suiviTemps = document.getElementById("suivi-temps");
  const suiviEtapes = document.getElementById("suivi-etapes");
  const suiviJournal = document.getElementById("suivi-journal");
  const etatDossier = document.getElementById("etat-dossier");
  const etatMessage = document.getElementById("etat-message");
  const lienTri = document.getElementById("lien-tri");
  const lienSuite = document.getElementById("lien-suite");
  const formulaireImport = document.getElementById("formulaire-import");
  const champLiens = document.getElementById("liens-twitch");
  const caseSansSousTitres = document.getElementById("sans-sous-titres");
  const boutonImporter = document.getElementById("btn-importer");
  const messageImport = document.getElementById("message-import");

  const TITRES = {
    en_cours: "Analyse en cours",
    termine: "Analyse terminée",
    erreur: "Analyse arrêtée par une erreur",
  };
  const TITRES_IMPORT = {
    en_cours: "Import en cours",
    termine: "Clips prêts dans Export",
    erreur: "Import arrêté par une erreur",
  };
  const LIBELLES_ETAPE = {
    fait: "fait",
    en_cours: "en cours",
    a_venir: "à venir",
    erreur: "erreur",
  };
  const DELAI_SONDAGE = 1500;

  let dialogueEnCours = false;
  let sondageEnCours = false;
  let etatCourant = "inactif";
  let lectureEnEchec = false;

  function majBoutons() {
    const occupe = etatCourant === "en_cours";
    boutonGenerer.disabled = occupe || dialogueEnCours;
    boutonParcourir.disabled = occupe || dialogueEnCours;
    boutonImporter.disabled = occupe;
  }

  function formaterDuree(secondes) {
    if (secondes < 60) {
      return `${secondes} s`;
    }
    const minutes = Math.floor(secondes / 60);
    if (minutes < 60) {
      return `${minutes} min ${String(secondes % 60).padStart(2, "0")} s`;
    }
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
  }

  function formaterReste(secondes) {
    if (secondes < 45) {
      return "moins d'une minute";
    }
    return `environ ${Math.round(secondes / 60)} min`;
  }

  // Le texte n'est réécrit que s'il change : un lecteur d'écran ne se répète pas.
  function ecrire(element, texte) {
    if (element.textContent !== texte) {
      element.textContent = texte;
    }
  }

  function afficherEtapes(etapes) {
    if (suiviEtapes.children.length !== etapes.length) {
      suiviEtapes.replaceChildren(
        ...etapes.map(() => {
          const ligne = document.createElement("li");
          const nom = document.createElement("span");
          nom.className = "etape-nom";
          const etat = document.createElement("span");
          etat.className = "etape-etat";
          ligne.append(nom, etat);
          return ligne;
        })
      );
    }
    etapes.forEach((etape, index) => {
      const ligne = suiviEtapes.children[index];
      ligne.className = `etape etape-${etape.etat}`;
      if (etape.etat === "en_cours") {
        ligne.setAttribute("aria-current", "step");
      } else {
        ligne.removeAttribute("aria-current");
      }
      ecrire(ligne.children[0], etape.nom);
      ecrire(
        ligne.children[1],
        etape.detail || LIBELLES_ETAPE[etape.etat] || etape.etat
      );
    });
  }

  function afficherSuivi(etat, donnees) {
    const avancement = donnees.avancement;
    const sansSousTitres = etat === "erreur" && donnees.sans_sous_titres === true;
    const titres = donnees.importation ? TITRES_IMPORT : TITRES;
    suivi.hidden = etat === "inactif";
    ecrire(
      suiviTitre,
      sansSousTitres ? "Vidéos prêtes, sans tous les sous-titres" : titres[etat] || "Analyse"
    );
    suivi.classList.toggle("en-erreur", etat === "erreur");
    ecrire(suiviVod, donnees.vod_nom || "");
    // La raison d'une erreur est la dernière ligne du journal.
    const lignes = String(donnees.message || "").trim().split("\n");
    const raison = etat === "erreur" ? lignes[lignes.length - 1].trim() : "";
    ecrire(suiviRaison, [donnees.avertissement, raison].filter(Boolean).join(" "));
    if (!avancement) {
      return;
    }
    const pourcentage = avancement.pourcentage;
    ecrire(suiviPourcentage, `${pourcentage} %`);
    suiviRemplie.style.width = `${pourcentage}%`;
    suiviBarre.setAttribute("aria-valuenow", String(pourcentage));
    afficherEtapes(avancement.etapes);

    const active = avancement.etapes.find(
      // Une étape ratée avant celle en cours n'arrête pas l'analyse.
      (etape) => etape.etat === etat
    );
    if (etat === "termine") {
      ecrire(suiviEtape, "Tout est prêt.");
    } else if (sansSousTitres) {
      ecrire(
        suiviEtape,
        donnees.importation
          ? "Tu peux déjà exporter tes vidéos."
          : "Tu peux déjà trier et exporter tes vidéos."
      );
    } else if (active) {
      const detail = active.detail ? `, ${active.detail}` : "";
      ecrire(
        suiviEtape,
        etat === "erreur"
          ? `Erreur pendant : ${active.nom}${detail}`
          : `${active.nom}${detail}`
      );
    }
    let temps = `Temps écoulé : ${formaterDuree(avancement.ecoule)}`;
    if (avancement.reste !== null) {
      temps += ` · Reste ${formaterReste(avancement.reste)}`;
    }
    ecrire(suiviTemps, temps);
  }

  function afficherEtat(donnees) {
    const etat = String(donnees.etat || "inactif");
    etatCourant = etat;
    afficherSuivi(etat, donnees);
    etatDossier.textContent = donnees.dossier
      ? `Dossier : ${donnees.dossier}`
      : "";
    etatMessage.textContent = donnees.message || "";
    etatMessage.classList.toggle("erreur", etat === "erreur");
    suiviJournal.hidden = !donnees.message || etat === "en_cours";
    lienTri.hidden = !(
      etat === "termine" ||
      (etat === "erreur" && donnees.clips_prets === true)
    );
    // Des clips importés sont déjà choisis : ils sautent le tri.
    lienSuite.href = donnees.importation ? lienSuite.dataset.export : lienSuite.dataset.tri;
    ecrire(lienSuite, donnees.importation ? "Aller à l'export" : "Aller au tri des clips");
    majBoutons();
  }

  function afficherErreur(texte) {
    messageFormulaire.textContent = texte;
    messageFormulaire.classList.add("erreur");
  }

  function effacerMessage() {
    champChemin.removeAttribute("aria-invalid");
    messageFormulaire.textContent = "";
    messageFormulaire.classList.remove("erreur");
  }

  async function lireEtat() {
    try {
      const reponse = await fetch(application.dataset.etatUrl);
      if (!reponse.ok) {
        throw new Error(`HTTP ${reponse.status}`);
      }
      const donnees = await reponse.json();
      if (lectureEnEchec) {
        lectureEnEchec = false;
        effacerMessage();
      }
      afficherEtat(donnees);
      return donnees;
    } catch (erreur) {
      lectureEnEchec = true;
      afficherErreur("Impossible de lire l'état de l'analyse. Nouvel essai…");
      return null;
    }
  }

  async function sonder() {
    if (sondageEnCours) {
      return;
    }
    sondageEnCours = true;
    try {
      await lireEtat();
      // Une lecture ratée ne doit pas figer l'affichage : on réessaie.
      if (etatCourant === "en_cours") {
        window.setTimeout(sonder, DELAI_SONDAGE);
      }
    } finally {
      sondageEnCours = false;
    }
  }

  async function parcourir() {
    if (dialogueEnCours || etatCourant === "en_cours") {
      return;
    }
    dialogueEnCours = true;
    majBoutons();
    boutonParcourir.textContent = "Choix en cours…";
    try {
      const reponse = await fetch(application.dataset.parcourirUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      if (donnees.chemin) {
        champChemin.value = donnees.chemin;
        messageFormulaire.classList.remove("erreur");
        messageFormulaire.textContent = "Fichier choisi. La VOD n'est pas copiée.";
      }
    } catch (erreur) {
      afficherErreur(
        `Parcourir indisponible : ${erreur.message}. Colle le chemin à la main.`
      );
    } finally {
      dialogueEnCours = false;
      boutonParcourir.textContent = "Parcourir…";
      majBoutons();
    }
  }

  async function generer(evenement) {
    evenement.preventDefault();
    if (etatCourant === "en_cours" || dialogueEnCours) {
      return;
    }
    if (!champChemin.value.trim()) {
      afficherErreur("Choisis d'abord une VOD avec « Parcourir », ou colle son chemin.");
      champChemin.setAttribute("aria-invalid", "true");
      champChemin.focus();
      return;
    }
    const nombreTexte = champNombre.value.trim();
    const nombre = nombreTexte === "" ? 10 : Number(nombreTexte);
    const corps = {
      vod: champChemin.value.trim(),
      debut: champDebut.value.trim(),
      fin: champFin.value.trim(),
      nombre: Number.isInteger(nombre) ? nombre : nombreTexte,
      repartir: caseRepartir.checked,
      accroche: caseAccroche.checked,
      youtube: caseYoutube.checked,
      tiktok: caseTiktok.checked,
    };
    effacerMessage();
    boutonGenerer.disabled = true;
    try {
      const reponse = await fetch(application.dataset.genererUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(corps),
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      afficherEtat(donnees);
      suivi.scrollIntoView({ block: "start" });
      if (donnees.etat === "en_cours") {
        window.setTimeout(sonder, DELAI_SONDAGE);
      }
    } catch (erreur) {
      await lireEtat();
      afficherErreur(`Génération refusée : ${erreur.message}`);
    } finally {
      majBoutons();
    }
  }

  async function importer(evenement) {
    evenement.preventDefault();
    if (etatCourant === "en_cours") {
      return;
    }
    messageImport.textContent = "";
    messageImport.classList.remove("erreur");
    champLiens.removeAttribute("aria-invalid");
    boutonImporter.disabled = true;
    try {
      const reponse = await fetch(application.dataset.importerUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          liens: champLiens.value,
          sans_sous_titres: caseSansSousTitres.checked,
        }),
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      champLiens.value = "";
      afficherEtat(donnees);
      suivi.scrollIntoView({ block: "start" });
      window.setTimeout(sonder, DELAI_SONDAGE);
    } catch (erreur) {
      messageImport.textContent = `Import refusé : ${erreur.message}.`;
      messageImport.classList.add("erreur");
      champLiens.setAttribute("aria-invalid", "true");
    } finally {
      majBoutons();
    }
  }

  formulaireImport.addEventListener("submit", importer);
  boutonParcourir.addEventListener("click", parcourir);
  formulaire.addEventListener("submit", generer);
  // YouTube veut moins d'une minute, TikTok plus d'une minute : jamais les deux.
  [[caseYoutube, caseTiktok], [caseTiktok, caseYoutube]].forEach(([choisie, autre]) => {
    choisie.addEventListener("change", () => {
      if (choisie.checked) {
        autre.checked = false;
      }
      const { youtube, tiktok, normale } = dureeClip.dataset;
      dureeClip.textContent = caseTiktok.checked ? tiktok : caseYoutube.checked ? youtube : normale;
    });
  });

  // Des clips répartis sont choisis au volume seul.
  function majAccroche() {
    caseAccroche.disabled = caseRepartir.checked;
  }
  caseRepartir.addEventListener("change", majAccroche);
  majAccroche();

  lireEtat().then((donnees) => {
    if (donnees && donnees.etat === "en_cours") {
      window.setTimeout(sonder, DELAI_SONDAGE);
    }
  });
})();
