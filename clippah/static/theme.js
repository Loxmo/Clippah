// Charge sans "defer", dans le <head>, pour appliquer le theme avant l'affichage.
(() => {
  "use strict";

  const CLE_THEME = "clips.theme";
  const racine = document.documentElement;
  const systeme = window.matchMedia("(prefers-color-scheme: dark)");

  function themeMemorise() {
    try {
      const valeur = window.localStorage.getItem(CLE_THEME);
      return valeur === "sombre" || valeur === "clair" ? valeur : null;
    } catch (erreur) {
      return null;
    }
  }

  function appliquer(theme) {
    racine.dataset.theme = theme;
    const bouton = document.getElementById("btn-theme");
    if (bouton) {
      bouton.querySelector(".theme-libelle").textContent =
        theme === "sombre" ? "Mode clair" : "Mode sombre";
    }
  }

  function themeActuel() {
    return themeMemorise() || (systeme.matches ? "sombre" : "clair");
  }

  appliquer(themeActuel());
  systeme.addEventListener("change", () => appliquer(themeActuel()));

  document.addEventListener("DOMContentLoaded", () => {
    appliquer(racine.dataset.theme);
    const bouton = document.getElementById("btn-theme");
    if (!bouton) {
      return;
    }
    bouton.addEventListener("click", () => {
      const theme = racine.dataset.theme === "sombre" ? "clair" : "sombre";
      try {
        window.localStorage.setItem(CLE_THEME, theme);
      } catch (erreur) {
        // Sans stockage local, le choix vaut pour cette page seulement.
      }
      appliquer(theme);
    });
  });
})();
