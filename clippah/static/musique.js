/* Alertes « musique possible » à côté des clips (Tri et Export). */
window.Musique = (() => {
  "use strict";

  const DELAI = 1500;
  let resultats = {};
  let erreur = null;

  function temps(secondes) {
    const total = Math.round(secondes);
    return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
  }

  const passages = (cle) => resultats[cle] || [];

  // Relit l'état jusqu'à ce que tous les clips aient été écoutés.
  async function suivre(url, auChangement) {
    try {
      const reponse = await fetch(url);
      if (!reponse.ok) {
        throw new Error(`HTTP ${reponse.status}`);
      }
      const donnees = await reponse.json();
      resultats = donnees.clips;
      erreur = donnees.erreur;
      if (donnees.en_cours) {
        window.setTimeout(() => suivre(url, auChangement), DELAI);
      }
    } catch (echec) {
      erreur = "Détection de musique indisponible.";
    }
    auChangement();
  }

  function marquer(bouton, cle) {
    let marque = bouton.querySelector(".marque-musique");
    const trouves = passages(cle);
    if (trouves.length === 0) {
      marque?.remove();
      return;
    }
    if (!marque) {
      marque = document.createElement("span");
      marque.className = "marque-musique";
      marque.textContent = "⚠ musique";
      bouton.append(marque);
    }
    marque.title = `Musique possible : ${trouves
      .map(([debut, fin]) => `${temps(debut)} à ${temps(fin)}`)
      .join(", ")}`;
  }

  function detailler(zone, cle, aller, garder = () => true) {
    const trouves = passages(cle).filter(garder);
    zone.hidden = trouves.length === 0 && !erreur;
    zone.textContent = "";
    if (trouves.length === 0) {
      zone.textContent = erreur || "";
      return;
    }
    zone.append("⚠ Musique possible :");
    trouves.forEach(([debut, fin]) => {
      const bouton = document.createElement("button");
      bouton.type = "button";
      bouton.className = "passage-musique";
      bouton.textContent = `${temps(debut)} à ${temps(fin)}`;
      bouton.title = "Écouter ce passage";
      bouton.addEventListener("click", () => {
        aller(debut);
        if (!bouton.matches(":focus-visible")) {
          bouton.blur();
        }
      });
      zone.append(bouton);
    });
  }

  return { suivre, passages, marquer, detailler };
})();
