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
  const boutonParcourir = document.getElementById("btn-parcourir");
  const boutonGenerer = document.getElementById("btn-generer");
  const etatValeur = document.getElementById("etat-valeur");
  const etatDossier = document.getElementById("etat-dossier");
  const etatMessage = document.getElementById("etat-message");
  const lienTri = document.getElementById("lien-tri");

  const LIBELLES_ETAT = {
    inactif: "inactif",
    en_cours: "en cours",
    termine: "terminé",
    erreur: "erreur",
  };
  const DELAI_SONDAGE = 1500;

  let dialogueEnCours = false;
  let sondageEnCours = false;
  let etatCourant = "inactif";

  function majBoutons() {
    const occupe = etatCourant === "en_cours";
    boutonGenerer.disabled = occupe || dialogueEnCours;
    boutonParcourir.disabled = occupe || dialogueEnCours;
  }

  function afficherEtat(donnees) {
    const etat = String(donnees.etat || "inactif");
    etatCourant = etat;
    etatValeur.textContent = LIBELLES_ETAT[etat] || etat;
    etatValeur.className = `etat-valeur etat-${etat}`;
    etatDossier.textContent = donnees.dossier
      ? `Dossier : ${donnees.dossier}`
      : "";
    etatMessage.textContent = donnees.message || "";
    etatMessage.classList.toggle("erreur", etat === "erreur");
    lienTri.hidden = !(
      etat === "termine" ||
      (etat === "erreur" && donnees.clips_prets === true)
    );
    majBoutons();
  }

  function afficherErreur(texte) {
    etatMessage.textContent = texte;
    etatMessage.classList.add("erreur");
  }

  async function lireEtat() {
    try {
      const reponse = await fetch(application.dataset.etatUrl);
      if (!reponse.ok) {
        throw new Error(`HTTP ${reponse.status}`);
      }
      const donnees = await reponse.json();
      afficherEtat(donnees);
      return donnees;
    } catch (erreur) {
      afficherErreur("Impossible de lire l'état de l'analyse.");
      return null;
    }
  }

  async function sonder() {
    if (sondageEnCours) {
      return;
    }
    sondageEnCours = true;
    try {
      const donnees = await lireEtat();
      if (
        donnees &&
        donnees.etat === "en_cours" &&
        etatCourant === "en_cours"
      ) {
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
        etatMessage.classList.remove("erreur");
        etatMessage.textContent = "Fichier choisi. La VOD n'est pas copiée.";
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
    const nombreTexte = champNombre.value.trim();
    const nombre = nombreTexte === "" ? 10 : Number(nombreTexte);
    const corps = {
      vod: champChemin.value.trim(),
      debut: champDebut.value.trim(),
      fin: champFin.value.trim(),
      nombre: Number.isInteger(nombre) ? nombre : nombreTexte,
      repartir: caseRepartir.checked,
      accroche: caseAccroche.checked,
    };
    etatMessage.classList.remove("erreur");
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

  boutonParcourir.addEventListener("click", parcourir);
  formulaire.addEventListener("submit", generer);

  lireEtat().then((donnees) => {
    if (donnees && donnees.etat === "en_cours") {
      window.setTimeout(sonder, DELAI_SONDAGE);
    }
  });
})();
