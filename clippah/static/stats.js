(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("stats");
  const url = page.dataset.url;
  const message = element("stats-message");
  const boutonActualiser = element("btn-actualiser");
  const DELAI_CLASSEMENT = 4000;

  let etat = null;
  let minuteur = null;
  let occupe = false;

  const nombre = new Intl.NumberFormat("fr-FR");
  const decimal = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
  const formatJour = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long" });
  const formatLecture = new Intl.DateTimeFormat("fr-FR", {
    day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
  });
  const ABSENT = "–";
  const entier = (valeur) => (valeur === null || valeur === undefined ? ABSENT : nombre.format(Math.round(valeur)));
  const pourcent = (valeur) => (valeur === null || valeur === undefined ? ABSENT : `${decimal.format(valeur)} %`);
  const compter = (total, mot) => `${nombre.format(total)} ${mot}${total > 1 ? "s" : ""}`;

  function creer(balise, texte, classe) {
    const cree = document.createElement(balise);
    if (texte !== undefined) {
      cree.textContent = texte;
    }
    if (classe) {
      cree.className = classe;
    }
    return cree;
  }

  function ligne(cellules, balise = "td") {
    const rangee = creer("tr");
    cellules.forEach((contenu, index) => {
      const cellule = creer(index === 0 && balise === "td" ? "th" : balise);
      cellule.scope = balise === "th" ? "col" : index === 0 ? "row" : "";
      if (!cellule.scope) {
        cellule.removeAttribute("scope");
      }
      cellule.append(contenu);
      rangee.append(cellule);
    });
    return rangee;
  }

  // Une date seule est lue à midi : le jour reste le même dans tous les fuseaux.
  const jour = (date) => new Date(`${date}T12:00:00`);

  function periode(semaine) {
    const debut = jour(semaine.debut);
    const fin = new Date(debut);
    fin.setDate(fin.getDate() + 6);
    return `du ${formatJour.format(debut)} au ${formatJour.format(fin)}`;
  }

  function phrasesSemaine(semaine) {
    const phrases = [];
    if (semaine.exact) {
      let vues = `${compter(semaine.vues, "vue")} sur tes shorts`;
      if (semaine.evolution !== undefined) {
        const signe = semaine.evolution > 0 ? "+" : "";
        vues += ` (${signe}${semaine.evolution} % par rapport à la semaine d'avant)`;
      }
      phrases.push(`${vues}, ${compter(semaine.sortis, "short")} sorti${semaine.sortis > 1 ? "s" : ""}.`);
      if (semaine.abonnes) {
        phrases.push(`${compter(semaine.abonnes, "abonné")} gagné${semaine.abonnes > 1 ? "s" : ""}.`);
      }
    } else if (semaine.sortis) {
      phrases.push(
        `${compter(semaine.sortis, "short")} sorti${semaine.sortis > 1 ? "s" : ""}, ` +
        `${compter(semaine.vues, "vue")} jusqu'à maintenant.`,
      );
    } else {
      phrases.push("Aucun short sorti.");
    }
    if (semaine.meilleur) {
      phrases.push(`Le plus vu : « ${semaine.meilleur.titre} » (${compter(semaine.meilleur.vues, "vue")}).`);
    }
    if (semaine.provisoire) {
      phrases.push("YouTube n'a pas fini de compter cette semaine : les chiffres peuvent encore monter.");
    }
    return phrases;
  }

  const phraseAttente = () =>
    "Pas encore de différence nette. Il faut au moins " +
    `${etat.groupe_min} shorts dans deux groupes à comparer, sortis depuis 3 jours ou plus ` +
    `(${compter(etat.comparables, "short")} pour l'instant).`;

  function afficherSemaines() {
    const [derniere, ...avant] = etat.semaines;
    element("section-semaines").hidden = !derniere;
    if (!derniere) {
      return;
    }
    element("titre-semaines").textContent = `Semaine ${periode(derniere)}`;
    element("semaine-derniere").replaceChildren(
      ...phrasesSemaine(derniere).map((phrase) => creer("p", phrase)),
    );
    element("semaines-avant").hidden = !avant.length;
    element("liste-semaines").replaceChildren(
      ...avant.map((semaine) => {
        const item = creer("li");
        item.append(creer("span", periode(semaine)), creer("strong", phrasesSemaine(semaine).join(" ")));
        return item;
      }),
    );
  }

  function afficherLecons() {
    element("lecons-vide").hidden = etat.lecons.length > 0;
    element("lecons-vide").textContent = phraseAttente();
    element("liste-lecons").replaceChildren(...etat.lecons.map((phrase) => creer("li", phrase)));
    element("bloc-consignes").hidden = !etat.consignes.length;
    element("liste-consignes").replaceChildren(...etat.consignes.map((phrase) => creer("li", phrase)));
  }

  function afficherTableaux() {
    const tableaux = etat.tableaux.filter((tableau) => tableau.groupes.length);
    element("section-tableaux").hidden = !tableaux.length;
    element("tableaux").replaceChildren(
      ...tableaux.map((tableau) => {
        const table = creer("table", undefined, "stats-table");
        table.append(creer("caption", tableau.titre));
        const entete = creer("thead");
        entete.append(ligne(["Groupe", "Shorts", "Vues", "Réactions", "Regardé"], "th"));
        const corps = creer("tbody");
        tableau.groupes.forEach((groupe) => {
          const nom = creer("span", groupe.nom);
          if ([tableau.plus_vu, tableau.plus_engageant].includes(groupe.nom)) {
            nom.append(" ", creer("span", "marche mieux", "badge garder"));
          }
          corps.append(ligne([
            nom, entier(groupe.nombre), entier(groupe.vues),
            pourcent(groupe.engagement), pourcent(groupe.retention),
          ]));
        });
        table.append(entete, corps);
        return table;
      }),
    );
  }

  function choixReaction(short) {
    const choix = creer("select");
    choix.setAttribute("aria-label", `Type de moment de « ${short.titre} »`);
    if (!short.reaction) {
      const vide = new Option("À choisir", "", true, true);
      vide.disabled = true;
      choix.append(vide);
    }
    Object.entries(etat.reactions).forEach(([cle, nom]) => {
      const suffixe = short.reaction === cle && short.reaction_auto ? " (proposé)" : "";
      choix.append(new Option(nom + suffixe, cle, false, short.reaction === cle));
    });
    choix.addEventListener("change", () => demander("/reaction", { id: short.id, reaction: choix.value }));
    return choix;
  }

  function titreShort(short) {
    const bloc = creer("div");
    const lien = creer("a", short.titre);
    lien.href = `https://www.youtube.com/shorts/${encodeURIComponent(short.id)}`;
    lien.target = "_blank";
    lien.rel = "noopener noreferrer";
    bloc.append(lien);
    const details = [formatJour.format(new Date(short.publiee))];
    if (short.recent) {
      details.push("trop récent pour comparer");
    }
    bloc.append(creer("small", details.join(", ")));
    return bloc;
  }

  function afficherShorts() {
    element("section-shorts").hidden = !etat.shorts.length;
    element("stats-classement").hidden = !etat.classement;
    // Une liste ouverte se fermerait sous la souris.
    if (element("corps-shorts").contains(document.activeElement)) {
      return;
    }
    element("entete-shorts").replaceChildren(ligne(
      ["Short", "Type de moment", "Vues", "Likes", "Commentaires", "Partages", "Abonnés", "Regardé"], "th",
    ));
    element("corps-shorts").replaceChildren(...etat.shorts.map((short) => ligne([
      titreShort(short), choixReaction(short), entier(short.vues), entier(short.likes),
      entier(short.commentaires), entier(short.partages), entier(short.abonnes),
      pourcent(short.retention),
    ])));
  }

  function afficher(donnees) {
    etat = donnees;
    const lu = etat.lu ? `lu le ${formatLecture.format(new Date(etat.lu))}` : "jamais lu";
    element("stats-resume").textContent = etat.shorts.length
      ? `${compter(etat.shorts.length, "short")} public${etat.shorts.length > 1 ? "s" : ""}, ${lu}.`
      : etat.lu ? `Aucun short public sur ta chaîne, ${lu}.` : "Vois ce qui plaît le plus sur ta chaîne.";
    element("stats-connexion").hidden = etat.connecte;
    boutonActualiser.disabled = occupe || !etat.connecte;
    element("stats-inactive").hidden = etat.detail !== "inactive";
    if (etat.activation) {
      element("stats-activation").href = etat.activation;
    }
    element("stats-autorisation").hidden = etat.detail !== "autorisation" || !etat.connecte;
    element("section-lecons").hidden = !etat.shorts.length;
    afficherSemaines();
    afficherLecons();
    afficherTableaux();
    afficherShorts();
    clearTimeout(minuteur);
    if (etat.classement) {
      minuteur = setTimeout(() => demander(""), DELAI_CLASSEMENT);
    }
  }

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  async function appeler(adresse, corps) {
    const reponse = await fetch(adresse, corps === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    });
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  async function demander(action, corps) {
    try {
      afficher(await appeler(url + action, corps));
      return true;
    } catch (erreur) {
      afficherMessage(erreur.message, true);
      return false;
    }
  }

  async function actualiser(forcer) {
    occupe = true;
    boutonActualiser.disabled = true;
    afficherMessage("Lecture de ta chaîne…");
    const reussi = await demander("/actualiser", { forcer });
    occupe = false;
    boutonActualiser.disabled = !etat?.connecte;
    if (reussi) {
      afficherMessage(etat.detail === "panne" ? "YouTube n'a pas donné les stats détaillées. Réessaie plus tard." : "");
    }
  }

  function texteResume() {
    const lignes = [
      `Résumé des shorts, semaine ${periode(etat.semaines[0])}`,
      ...phrasesSemaine(etat.semaines[0]),
      "",
      "Ce qui marche :",
      ...(etat.lecons.length ? etat.lecons.map((phrase) => `- ${phrase}`) : [phraseAttente()]),
    ];
    etat.tableaux.forEach((tableau) => {
      if (tableau.groupes.length) {
        lignes.push("", `${tableau.titre} :`);
        tableau.groupes.forEach((groupe) => lignes.push(
          `- ${groupe.nom} : ${compter(groupe.nombre, "short")}, ${entier(groupe.vues)} vues, ` +
          `${pourcent(groupe.engagement)} de réactions, ${pourcent(groupe.retention)} regardé`,
        ));
      }
    });
    return lignes.join("\n");
  }

  boutonActualiser.addEventListener("click", () => actualiser(true));
  element("btn-copier").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(texteResume());
      afficherMessage("Résumé copié.");
    } catch {
      afficherMessage("La copie n'a pas marché.", true);
    }
  });
  element("btn-autoriser").addEventListener("click", async () => {
    try {
      await appeler("/api/youtube/connexion", {});
      afficherMessage("Accepte dans la page de Google qui vient de s'ouvrir, puis clique sur Actualiser.");
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
  });

  demander("").then((reussi) => {
    if (reussi && etat.a_relire) {
      actualiser(false);
    }
  });
})();
