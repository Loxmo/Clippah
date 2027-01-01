/* Clips repliés sous le nom de leur VOD, dans la barre de gauche (Tri et Export).
   Les clips importés de Twitch partagent une seule catégorie : voir clip.groupe. */
window.ListeVod = (() => {
  "use strict";

  let groupeChoisi = null;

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
    bouton.dataset.groupe = clip.groupe;
    bouton.title = clip.groupe_nom;
    const nom = document.createElement("span");
    nom.className = "serie-nom";
    nom.textContent = clip.groupe_nom;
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
  function montrer(liste, groupe) {
    if (groupe === groupeChoisi) {
      return;
    }
    liste.querySelectorAll(".serie-titre").forEach((bouton) => {
      if (bouton.dataset.groupe === groupe) {
        deplier(bouton, true);
      } else if (bouton.dataset.groupe === groupeChoisi) {
        deplier(bouton, false);
      }
    });
    groupeChoisi = groupe;
  }

  // Le nombre affiché à côté du nom, utile quand la VOD est repliée.
  function compter(liste, clips, texte) {
    liste.querySelectorAll(".serie-titre").forEach((bouton) => {
      const siens = clips.filter((clip) => clip.groupe === bouton.dataset.groupe);
      bouton.querySelector(".serie-compte").textContent = texte(siens);
    });
  }

  // Un clip importé de Twitch a un titre au lieu d'un moment dans une VOD.
  function lieu(clip) {
    return clip.titre ? `« ${clip.titre} »` : `à ${clip.moment}`;
  }

  // Dans la liste : le titre d'un clip importé, sinon son numéro et ses paroles.
  function nommer(clip) {
    const nom = document.createElement("span");
    nom.className = "clip-nom";
    if (clip.titre) {
      nom.textContent = clip.titre;
      return nom;
    }
    const numero = document.createElement("span");
    numero.className = "clip-numero";
    numero.textContent = clip.clip.replace(/^clip_/, "");
    nom.append(numero, clip.phrase || "Sans paroles");
    return nom;
  }

  return { ajouter, montrer, compter, lieu, nommer };
})();
