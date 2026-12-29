/* Dates de sortie, écrites pareil sur l'Accueil et dans la File d'attente. */
window.Dates = (() => {
  "use strict";

  const formatMois = new Intl.DateTimeFormat("fr-FR", { month: "short" });
  const formatJour = new Intl.DateTimeFormat("fr-FR", { weekday: "long" });
  const formatHeure = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const minuit = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());

  const formatDate = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long" });

  function texte(balise, contenu) {
    const cree = document.createElement(balise);
    cree.textContent = contenu;
    cree.setAttribute("aria-hidden", "true");
    return cree;
  }

  // Petit calendrier : le mois, puis le jour en grand. Sans date, un tiret.
  function tuile(valeur) {
    const cree = document.createElement("time");
    cree.className = "tuile-date";
    if (!valeur) {
      cree.append(texte("strong", "–"));
      return cree;
    }
    const date = new Date(valeur);
    cree.dateTime = date.toISOString();
    // Un lecteur d'écran dit « 29 décembre », pas « déc. 29 ».
    const lisible = document.createElement("span");
    lisible.className = "visuellement-cache";
    lisible.textContent = formatDate.format(date);
    cree.append(lisible);
    cree.append(texte("span", formatMois.format(date)), texte("strong", String(date.getDate())));
    return cree;
  }

  // Le jour et l'heure ; le numéro et le mois sont déjà dans le calendrier.
  function phrase(valeur) {
    const date = new Date(valeur);
    const ecart = Math.round((minuit(date) - minuit(new Date())) / 86400000);
    const jour = { "-1": "hier", 0: "aujourd'hui", 1: "demain" }[ecart] || formatJour.format(date);
    return `${jour} à ${formatHeure.format(date)}`;
  }

  return { tuile, phrase };
})();
