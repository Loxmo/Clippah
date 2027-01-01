/* Clé facultative d'Openverse, dans Paramètres. Elle n'est jamais réaffichée. */
(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const panneau = element("openverse");
  const formulaire = element("formulaire-openverse");
  const champs = [element("openverse-id"), element("openverse-secret")];
  const retirer = element("btn-openverse-retirer");

  function dire(texte, erreur = false) {
    element("message-openverse").textContent = texte;
    element("message-openverse").classList.toggle("erreur", erreur);
  }

  async function demander(options) {
    const reponse = await fetch(panneau.dataset.url, options);
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `HTTP ${reponse.status}`);
    }
    element("openverse-etat").textContent = donnees.cle
      ? "Clé enregistrée."
      : "Pas de clé : environ 10 recherches par jour.";
    element("openverse-inscription").href = donnees.inscription;
    formulaire.hidden = donnees.cle;
    retirer.hidden = !donnees.cle;
  }

  formulaire.addEventListener("submit", (evenement) => evenement.preventDefault());
  element("btn-openverse-cle").addEventListener("click", async () => {
    const [client_id, client_secret] = champs.map((champ) => champ.value.trim());
    dire("Vérification de la clé…");
    try {
      await demander({
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_id, client_secret }),
      });
      champs.forEach((champ) => {
        champ.value = "";
      });
      dire("");
    } catch (erreur) {
      dire(`Clé non enregistrée : ${erreur.message}.`, true);
    }
  });

  retirer.addEventListener("click", async () => {
    try {
      await demander({ method: "DELETE" });
      dire("Clé retirée.");
    } catch (erreur) {
      dire(`Clé non retirée : ${erreur.message}.`, true);
    }
  });

  demander().catch((erreur) => {
    element("openverse-etat").textContent = `État inconnu : ${erreur.message}.`;
  });
})();
