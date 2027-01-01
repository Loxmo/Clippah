(() => {
  "use strict";

  const application = document.getElementById("stockage");
  const liste = document.getElementById("liste-stockage");
  const resume = document.getElementById("stockage-resume");
  const chargement = document.getElementById("chargement-stockage");
  const vide = document.getElementById("stockage-vide");
  const message = document.getElementById("message-stockage");
  const alerteAnalyse = document.getElementById("alerte-analyse");
  const modeleCarte = document.getElementById("modele-carte-stockage");
  const dialogue = document.getElementById("dialogue-suppression");
  const titreDialogue = document.getElementById("titre-dialogue");
  const corpsDialogue = document.getElementById("corps-dialogue");
  const erreurDialogue = document.getElementById("erreur-dialogue");
  const boutonAnnuler = document.getElementById("btn-annuler");
  const boutonConfirmer = document.getElementById("btn-confirmer");

  const DELAI_RAFRAICHISSEMENT = 3000;
  const TEXTE_IRREVERSIBLE =
    "Suppression définitive et irréversible, sans passage par la Corbeille.";

  const etat = {
    dossiers: [],
    analyseEnCours: false,
    envoiEnCours: false,
    confirmation: null,
    minuteur: null,
  };

  function formaterTaille(octets) {
    const valeur = Math.max(0, Number(octets) || 0);
    const unites = ["o", "Ko", "Mo", "Go", "To"];
    let reste = valeur;
    let index = 0;
    while (reste >= 1024 && index < unites.length - 1) {
      reste /= 1024;
      index += 1;
    }
    if (index === 0) {
      return `${Math.round(reste)} ${unites[index]}`;
    }
    return `${reste.toFixed(1).replace(".", ",")} ${unites[index]}`;
  }

  const compter = (nombre, mot) =>
    `${Number(nombre) || 0} ${mot}${Number(nombre) > 1 ? "s" : ""}`;

  function resumerClips(dossier) {
    const details = [
      [dossier.clips_garder, "gardé"],
      [dossier.clips_jeter, "jeté"],
      [dossier.clips_non_tries, "à trier"],
    ]
      .filter(([nombre]) => Number(nombre) > 0)
      .map(([nombre, mot]) => (mot === "à trier" ? `${nombre} ${mot}` : compter(nombre, mot)));
    return [compter(dossier.clips, "clip"), details.join(", ")].filter(Boolean).join(" : ");
  }

  function creerElement(balise, classe, texte) {
    const element = document.createElement(balise);
    if (classe) {
      element.className = classe;
    }
    if (texte !== undefined) {
      element.textContent = texte;
    }
    return element;
  }

  function afficherMessage(texte, estErreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", estErreur);
  }

  function majEtatAnalyse() {
    alerteAnalyse.hidden = !etat.analyseEnCours;
  }

  function majBoutons() {
    liste.querySelectorAll("button[data-action]").forEach((bouton) => {
      const action = bouton.dataset.action;
      const dossier = etat.dossiers[Number(bouton.dataset.index)];
      const occupe = etat.envoiEnCours || etat.analyseEnCours;
      if (!dossier) {
        bouton.disabled = true;
        return;
      }
      if (action === "clips_jetes") {
        bouton.hidden = !dossier.clips_jeter;
        bouton.disabled = occupe || !dossier.clips_jeter;
      } else {
        bouton.disabled = occupe;
      }
    });
    boutonConfirmer.disabled = etat.envoiEnCours;
    boutonAnnuler.disabled = etat.envoiEnCours;
  }

  function afficherInventaire(donnees) {
    etat.dossiers = Array.isArray(donnees.dossiers) ? donnees.dossiers : [];
    etat.analyseEnCours = donnees.analyse_en_cours === true;
    liste.textContent = "";
    chargement.hidden = true;
    liste.setAttribute("aria-busy", "false");
    vide.hidden = etat.dossiers.length > 0;
    resume.textContent = etat.dossiers.length
      ? `${compter(etat.dossiers.length, "dossier")}, ${formaterTaille(donnees.total_taille)} en tout`
      : "";

    let groupe = null;
    etat.dossiers.forEach((dossier, index) => {
      // Les imports se suivent : un seul titre pour tous, mais chacun se supprime seul.
      const importe = dossier.groupe !== dossier.serie;
      if (importe && dossier.groupe !== groupe) {
        const siens = etat.dossiers.filter((autre) => autre.groupe === dossier.groupe);
        const total = (champ) => siens.reduce((somme, autre) => somme + Number(autre[champ]), 0);
        const entete = creerElement("li", "stockage-groupe");
        entete.append(
          creerElement("h3", "", dossier.groupe_nom),
          creerElement("span", "", `${compter(total("clips"), "clip")}, ${formaterTaille(total("taille"))}`)
        );
        liste.appendChild(entete);
      }
      groupe = dossier.groupe;
      const nomDossier = importe && dossier.titres.length ? dossier.titres.join(", ") : dossier.nom;
      const fragment = modeleCarte.content.cloneNode(true);
      const element = fragment.querySelector(".carte-stockage");
      element.querySelector(".carte-nom").textContent = nomDossier;
      const details = element.querySelector(".carte-dossier");
      details.textContent = `Dossier : ${dossier.serie}`;
      details.hidden = nomDossier === dossier.serie;
      const taille = element.querySelector(".carte-taille");
      taille.textContent = formaterTaille(dossier.taille);
      taille.title = `${Number(dossier.taille) || 0} octets`;
      element.querySelector(".carte-details").textContent = resumerClips(dossier);

      const boutonJetes = element.querySelector(
        'button[data-action="clips_jetes"]'
      );
      boutonJetes.dataset.index = String(index);
      boutonJetes.setAttribute(
        "aria-label",
        `Supprimer les clips jetés : ${nomDossier}`
      );
      boutonJetes.addEventListener("click", () => {
        demanderApercu("clips_jetes", dossier.jeton);
      });

      const boutonDossier = element.querySelector(
        'button[data-action="dossier"]'
      );
      boutonDossier.dataset.index = String(index);
      boutonDossier.setAttribute(
        "aria-label",
        `Supprimer ce dossier : ${nomDossier}`
      );
      boutonDossier.addEventListener("click", () => {
        demanderApercu("dossier", dossier.jeton);
      });

      liste.appendChild(fragment);
    });

    majEtatAnalyse();
    majBoutons();
    if (etat.analyseEnCours) {
      programmerRafraichissement();
    }
  }

  function programmerRafraichissement() {
    if (etat.minuteur !== null) {
      return;
    }
    etat.minuteur = window.setTimeout(async () => {
      etat.minuteur = null;
      await rafraichir(true);
    }, DELAI_RAFRAICHISSEMENT);
  }

  async function rafraichir(silencieux = false) {
    try {
      const reponse = await fetch(application.dataset.inventaireUrl);
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      const messageAvant = message.textContent;
      const erreurAvant = message.classList.contains("erreur");
      afficherInventaire(donnees);
      if (silencieux && !etat.analyseEnCours) {
        message.textContent = messageAvant;
        message.classList.toggle("erreur", erreurAvant);
      }
    } catch (erreur) {
      chargement.hidden = true;
      liste.setAttribute("aria-busy", "false");
      afficherMessage(
        `Impossible de lire les dossiers de clips : ${erreur.message}`,
        true
      );
    }
  }

  function ajouterTexte(corps, texte, classe) {
    const paragraphe = creerElement("p", classe || "", texte);
    corps.appendChild(paragraphe);
    return paragraphe;
  }

  function ajouterListe(corps, titre, elements) {
    if (!elements.length) {
      return;
    }
    ajouterTexte(corps, titre, "dialogue-sous-titre");
    const ul = creerElement("ul", "dialogue-liste");
    elements.forEach((texte) => {
      ul.appendChild(creerElement("li", "", texte));
    });
    corps.appendChild(ul);
  }

  function remplirDialogue(apercu) {
    titreDialogue.textContent = apercu.titre || "Confirmer la suppression";
    corpsDialogue.textContent = "";
    erreurDialogue.textContent = "";
    dialogue.querySelector(".dialogue-avertissement").textContent =
      TEXTE_IRREVERSIBLE;
    ajouterListe(corpsDialogue, "Éléments concernés :", apercu.noms || []);
    if (apercu.action === "dossier") {
      const dossier = etat.dossiers.find((element) => element.jeton === etat.confirmation?.jeton);
      ajouterListe(corpsDialogue, "Clips de ce dossier :", dossier?.titres || []);
    }
    ajouterTexte(
      corpsDialogue,
      `À supprimer définitivement : ${compter(Number(apercu.clips) || 0, "clip")}, ${compter(Number(apercu.fichiers) || 0, "fichier")}, ${formaterTaille(apercu.taille)}.`
    );
    if (apercu.clips_file?.length) {
      ajouterTexte(
        corpsDialogue,
        "Attention : ces clips attendent dans la file d'attente YouTube et ne partiront pas :",
        "dialogue-alerte"
      );
      const ul = creerElement("ul", "dialogue-liste dialogue-alerte");
      apercu.clips_file.forEach((nom) => ul.appendChild(creerElement("li", "", nom)));
      corpsDialogue.appendChild(ul);
    }
    if (apercu.action === "dossier") {
      if (Array.isArray(apercu.clips_garder) && apercu.clips_garder.length) {
        ajouterTexte(
          corpsDialogue,
          `Attention, ces clips marqués « garder » seront aussi supprimés (${apercu.clips_garder.length}) :`,
          "dialogue-alerte"
        );
        const ul = creerElement("ul", "dialogue-liste dialogue-alerte");
        apercu.clips_garder.forEach((nom) => {
          ul.appendChild(creerElement("li", "", nom));
        });
        corpsDialogue.appendChild(ul);
      } else {
        ajouterTexte(
          corpsDialogue,
          "Aucun clip marqué « garder » dans ce dossier."
        );
      }
      if (Number(apercu.clips_non_tries) > 0) {
        ajouterTexte(
          corpsDialogue,
          `Clips pas encore triés, supprimés aussi : ${apercu.clips_non_tries}.`
        );
      }
    } else {
      if (
        Array.isArray(apercu.clips_garder_conserves) &&
        apercu.clips_garder_conserves.length
      ) {
        ajouterTexte(
          corpsDialogue,
          `Clips marqués « garder » conservés (${apercu.clips_garder_conserves.length}) :`,
          "dialogue-sous-titre"
        );
        const ul = creerElement("ul", "dialogue-liste");
        apercu.clips_garder_conserves.forEach((nom) => {
          ul.appendChild(creerElement("li", "", nom));
        });
        corpsDialogue.appendChild(ul);
      } else {
        ajouterTexte(
          corpsDialogue,
          "Aucun clip marqué « garder » n'est concerné par cette suppression."
        );
      }
      if (Number(apercu.clips_non_tries_conserves) > 0) {
        ajouterTexte(
          corpsDialogue,
          `Clips pas encore triés, conservés : ${apercu.clips_non_tries_conserves}.`
        );
      }
    }
  }

  function ouvrirDialogue() {
    if (typeof dialogue.showModal === "function") {
      if (!dialogue.open) {
        dialogue.showModal();
      }
    } else {
      dialogue.setAttribute("open", "");
    }
  }

  function fermerDialogue() {
    if (dialogue.open) {
      if (typeof dialogue.close === "function") {
        dialogue.close();
      } else {
        dialogue.removeAttribute("open");
      }
    }
  }

  async function demanderApercu(action, jeton) {
    if (etat.envoiEnCours) {
      return;
    }
    etat.declencheur = document.activeElement;
    if (etat.analyseEnCours) {
      afficherMessage(
        "Analyse en cours : aucune suppression n'est possible pour le moment.",
        true
      );
      return;
    }
    etat.envoiEnCours = true;
    majBoutons();
    afficherMessage("Préparation de la confirmation...");
    try {
      const reponse = await fetch(application.dataset.apercuUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, jeton }),
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      etat.confirmation = {
        action,
        jeton,
        jeton_apercu: donnees.jeton_apercu,
        apercu: donnees,
      };
      message.textContent = "";
      message.classList.remove("erreur");
      remplirDialogue(donnees);
      ouvrirDialogue();
    } catch (erreur) {
      afficherMessage(
        `Suppression impossible : ${erreur.message}`,
        true
      );
      await rafraichir(true);
    } finally {
      etat.envoiEnCours = false;
      majBoutons();
      if (dialogue.open) {
        // Suppression définitive : Entrée ne doit pas la lancer par erreur.
        boutonAnnuler.focus();
      }
    }
  }

  async function confirmerSuppression() {
    if (!etat.confirmation || etat.envoiEnCours) {
      return;
    }
    const confirmation = etat.confirmation;
    etat.envoiEnCours = true;
    erreurDialogue.textContent = "";
    majBoutons();
    boutonConfirmer.textContent = "Suppression en cours…";
    try {
      const reponse = await fetch(application.dataset.supprimerUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: confirmation.action,
          jeton: confirmation.jeton,
          jeton_apercu: confirmation.jeton_apercu,
        }),
      });
      const donnees = await reponse.json().catch(() => ({}));
      if (!reponse.ok) {
        throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
      }
      fermerDialogue();
      etat.confirmation = null;
      afficherMessage(
        donnees.message || "Suppression définitive terminée."
      );
      await rafraichir(true);
    } catch (erreur) {
      fermerDialogue();
      etat.confirmation = null;
      afficherMessage(
        `Suppression impossible : ${erreur.message}`,
        true
      );
      await rafraichir(true);
    } finally {
      etat.envoiEnCours = false;
      boutonConfirmer.textContent = "Supprimer définitivement";
      majBoutons();
    }
  }

  boutonAnnuler.addEventListener("click", fermerDialogue);
  boutonConfirmer.addEventListener("click", confirmerSuppression);
  dialogue.addEventListener("close", () => {
    etat.confirmation = null;
    majBoutons();
    // Le bouton de départ, ou la page s'il a disparu avec son dossier.
    const { declencheur } = etat;
    (declencheur?.isConnected && !declencheur.disabled ? declencheur : application).focus();
  });
  dialogue.addEventListener("cancel", () => {
    etat.confirmation = null;
  });

  rafraichir();
})();
