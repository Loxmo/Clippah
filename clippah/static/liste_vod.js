/* Clips repliés sous le nom de leur VOD, dans la barre de gauche (Tri et Export). */
window.ListeVod = (() => {
  "use strict";

  let serieChoisie = null;

  function deplier(bouton, ouvert) {
    bouton.setAttribute("aria-expanded", String(ouvert));
    bouton.nextElementSibling.hidden = !ouvert;
  }

  // Ajoute une VOD repliée et renvoie la liste qui recevra ses clips.
  function ajouter(liste, clip, tuile = null) {
    const groupe = document.createElement("li");
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "serie-titre";
    bouton.dataset.serie = clip.serie;
    bouton.title = clip.vod_nom;
    const nom = document.createElement("span");
    nom.className = "serie-nom";
    nom.textContent = clip.vod_nom;
    const compte = document.createElement("span");
    compte.className = "serie-compte";
    const fleche = document.createElement("span");
    fleche.className = "serie-fleche";
    fleche.setAttribute("aria-hidden", "true");
    bouton.append(...(tuile ? [tuile] : []), nom, compte, fleche);
    const clips = document.createElement("ul");
    clips.className = "serie-clips";
    groupe.append(bouton, clips);
    liste.append(groupe);
    deplier(bouton, false);
    bouton.addEventListener("click", () => {
      deplier(bouton, bouton.getAttribute("aria-expanded") !== "true");
    });
    return clips;
  }

  // Changer de VOD déplie la nouvelle et replie celle qu'on quitte.
  function montrer(liste, serie) {
    if (serie === serieChoisie) {
      return;
    }
    liste.querySelectorAll(".serie-titre").forEach((bouton) => {
      if (bouton.dataset.serie === serie) {
        deplier(bouton, true);
      } else if (bouton.dataset.serie === serieChoisie) {
        deplier(bouton, false);
      }
    });
    serieChoisie = serie;
  }

  // Le nombre affiché à côté du nom, utile quand la VOD est repliée.
  function compter(liste, clips, texte) {
    liste.querySelectorAll(".serie-titre").forEach((bouton) => {
      const siens = clips.filter((clip) => clip.serie === bouton.dataset.serie);
      bouton.querySelector(".serie-compte").textContent = texte(siens);
    });
  }

  // Un clip importé de Twitch a un titre au lieu d'un moment dans une VOD.
  function lieu(clip) {
    return clip.titre ? `« ${clip.titre} »` : `à ${clip.moment}`;
  }

  return { ajouter, montrer, compter, lieu };
})();
