(() => {
  "use strict";

  const indicateur = document.getElementById("indicateur-analyse");
  if (!indicateur) {
    return;
  }
  const pourcentage = document.getElementById("indicateur-pourcentage");

  const urlEtat = indicateur.dataset.etatUrl || "/api/nouvelle-vod/etat";
  const DELAI_ACTIF = 1500;
  const DELAI_REPOS = 2500;
  const DELAI_ERREUR = 5000;

  let minuteur = null;
  let requeteEnCours = false;
  let actif = false;

  function afficherEtat(analyseEnCours, avancement) {
    actif = analyseEnCours;
    pourcentage.textContent = avancement ? ` : ${avancement.pourcentage} %` : "…";
    indicateur.hidden = !analyseEnCours;
  }

  function programmer(delai) {
    if (minuteur !== null) {
      window.clearTimeout(minuteur);
    }
    minuteur = window.setTimeout(() => {
      minuteur = null;
      verifier();
    }, delai);
  }

  async function verifier() {
    if (requeteEnCours) {
      return;
    }
    requeteEnCours = true;
    try {
      const reponse = await fetch(urlEtat);
      if (!reponse.ok) {
        throw new Error(`HTTP ${reponse.status}`);
      }
      const donnees = await reponse.json();
      afficherEtat(donnees.etat === "en_cours", donnees.avancement);
    } catch (erreur) {
      programmer(DELAI_ERREUR);
      return;
    } finally {
      requeteEnCours = false;
    }
    if (!document.hidden) {
      programmer(actif ? DELAI_ACTIF : DELAI_REPOS);
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (minuteur !== null) {
        window.clearTimeout(minuteur);
        minuteur = null;
      }
    } else if (minuteur === null && !requeteEnCours) {
      verifier();
    }
  });

  verifier();
})();
