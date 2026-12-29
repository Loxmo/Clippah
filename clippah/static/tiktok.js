/* Connexion à TikTok, dans Paramètres. */
(() => {
  "use strict";

  const panneau = document.getElementById("tiktok");
  const etat = document.getElementById("tiktok-etat");
  const message = document.getElementById("message-tiktok");
  const formulaire = document.getElementById("formulaire-tiktok");
  const cle = document.getElementById("tiktok-cle");
  const secret = document.getElementById("tiktok-secret");
  const lien = document.getElementById("tiktok-lien");
  const boutons = {
    cle: document.getElementById("btn-tiktok-cle"),
    connecter: document.getElementById("btn-tiktok-connecter"),
    annuler: document.getElementById("btn-tiktok-annuler"),
    deconnecter: document.getElementById("btn-tiktok-deconnecter"),
  };
  let suivi = null;

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  function afficher(donnees) {
    document.getElementById("tiktok-retour").textContent = donnees.retour;
    const { identifiants, connecte, compte, en_attente: attente } = donnees;
    if (attente) {
      etat.textContent = "En attente de ton accord dans la page de TikTok…";
    } else if (connecte) {
      etat.textContent = compte ? `Connecté au compte « ${compte} ».` : "Connecté, compte à vérifier.";
    } else if (identifiants) {
      etat.textContent = "Clé enregistrée. Il reste à connecter ton compte.";
    } else {
      etat.textContent = "Pas encore connecté. L'onglet TikTok d'Export marche déjà sans connexion.";
    }
    formulaire.hidden = attente || connecte;
    boutons.connecter.hidden = !identifiants || attente || connecte;
    boutons.annuler.hidden = !attente;
    boutons.deconnecter.hidden = attente || !connecte;
    if (donnees.url) {
      lien.href = donnees.url;
    }
    lien.hidden = !attente || !lien.hasAttribute("href");
    afficherMessage(donnees.erreur || donnees.avertissement || "", Boolean(donnees.erreur || donnees.avertissement));
    clearTimeout(suivi);
    if (attente) {
      suivi = setTimeout(actualiser, 1500);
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
    let reussi = true;
    try {
      afficher(await demander(action, options));
    } catch (erreur) {
      afficherMessage(erreur.message, true);
      reussi = false;
    }
    Object.values(boutons).forEach((bouton) => { bouton.disabled = false; });
    return reussi;
  }

  async function actualiser() {
    try {
      afficher(await demander("", {}));
    } catch {
      suivi = setTimeout(actualiser, 5000);
    }
  }

  async function enregistrerCle() {
    const reussi = await executer("/identifiants", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_key: cle.value, client_secret: secret.value }),
    });
    if (reussi) {
      // Le secret ne reste pas dans la page.
      formulaire.reset();
      boutons.connecter.focus();
    }
  }

  formulaire.addEventListener("submit", (evenement) => evenement.preventDefault());
  formulaire.addEventListener("keydown", (evenement) => {
    if (evenement.key === "Enter" && evenement.target.matches("input")) {
      evenement.preventDefault();
      enregistrerCle();
    }
  });
  boutons.cle.addEventListener("click", enregistrerCle);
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
