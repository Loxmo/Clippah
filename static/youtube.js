(() => {
  "use strict";

  const panneau = document.getElementById("youtube");
  const etat = document.getElementById("youtube-etat");
  const message = document.getElementById("message-youtube");
  const champFichier = document.getElementById("youtube-fichier");
  const lien = document.getElementById("youtube-lien");
  const boutons = {
    fichier: document.getElementById("btn-youtube-fichier"),
    connecter: document.getElementById("btn-youtube-connecter"),
    annuler: document.getElementById("btn-youtube-annuler"),
    deconnecter: document.getElementById("btn-youtube-deconnecter"),
  };
  const activation = document.getElementById("youtube-activation");
  let suivi = null;

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  function afficher(donnees) {
    const { identifiants, connecte, chaine, en_attente: attente } = donnees;
    if (attente) {
      etat.textContent = "En attente de ton accord dans la page de Google…";
    } else if (connecte) {
      etat.textContent = chaine ? `Connecté à la chaîne « ${chaine} ».` : "Connecté, chaîne à vérifier.";
    } else if (identifiants) {
      etat.textContent = "Identifiants enregistrés. Il reste à connecter ta chaîne.";
    } else {
      etat.textContent = "Pas encore connecté. Choisis d'abord le fichier téléchargé chez Google.";
    }
    boutons.fichier.hidden = attente || connecte;
    boutons.fichier.textContent = identifiants
      ? "Changer de fichier d'identifiants…"
      : "Choisir le fichier d'identifiants…";
    boutons.connecter.hidden = !identifiants || attente || connecte;
    boutons.annuler.hidden = !attente;
    boutons.deconnecter.hidden = attente || !connecte;
    lien.hidden = !attente || !lien.hasAttribute("href");
    // Un message d'un ancien essai disparaît dès que l'état change.
    afficherMessage(donnees.erreur || "", Boolean(donnees.erreur));
    activation.hidden = !donnees.activation;
    if (donnees.activation) {
      activation.href = donnees.activation;
    }
    clearTimeout(suivi);
    if (attente) {
      suivi = setTimeout(() => actualiser(), 1500);
    } else if (donnees.activation) {
      suivi = setTimeout(() => actualiser("/verifier", { method: "POST" }), 20000);
    }
  }

  async function demander(action, options = { method: "POST" }) {
    const reponse = await fetch(`${panneau.dataset.url}${action}`, options);
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  async function executer(action, options) {
    Object.values(boutons).forEach((bouton) => { bouton.disabled = true; });
    afficherMessage("");
    try {
      const donnees = await demander(action, options);
      if (donnees.url) {
        lien.href = donnees.url;
      }
      afficher(donnees);
      if (donnees.avertissement) {
        afficherMessage(donnees.avertissement, true);
      }
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
    Object.values(boutons).forEach((bouton) => { bouton.disabled = false; });
  }

  async function actualiser(action = "", options = {}) {
    try {
      afficher(await demander(action, options));
    } catch {
      suivi = setTimeout(() => actualiser(action, options), 5000);
    }
  }

  boutons.fichier.addEventListener("click", () => champFichier.click());
  champFichier.addEventListener("change", () => {
    const fichier = champFichier.files[0];
    champFichier.value = "";
    if (fichier) {
      executer("/identifiants", {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: fichier,
      });
    }
  });
  boutons.connecter.addEventListener("click", () => executer("/connexion"));
  boutons.annuler.addEventListener("click", () => executer("/annuler"));
  boutons.deconnecter.addEventListener("click", () => executer("/deconnexion"));

  demander("", {})
    .then((donnees) => {
      afficher(donnees);
      // Vérifie que l'autorisation est encore valable.
      return donnees.connecte && !donnees.en_attente ? demander("/verifier").then(afficher) : null;
    })
    .catch((erreur) => afficherMessage(erreur.message, true));
})();
