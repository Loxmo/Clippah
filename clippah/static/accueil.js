(() => {
  "use strict";

  const { creer, courbe, formats } = Graphiques;
  const element = (id) => document.getElementById(id);
  const page = element("accueil");
  const adresses = page.dataset;
  const DELAI = 60000;

  const formatCourt = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const compter = (total, mot) => `${formats.entier(total)} ${mot}${total > 1 ? "s" : ""}`;

  // Le nombre, quand il y en a un, est détaché de la phrase pour se lire d'un coup d'œil.
  function tache(texte, action, adresse, alerte = false) {
    const item = creer("li", undefined, alerte ? "alerte" : undefined);
    const [, nombre, suite] = texte.match(/^(\d[\d\s]*) (.+)$/) || [];
    const lien = creer("a", action, "bouton secondaire");
    lien.href = adresse;
    const signe = creer("strong", nombre || (alerte ? "!" : "✓"));
    if (!nombre) {
      signe.setAttribute("aria-hidden", "true");
    }
    item.append(signe, creer("span", suite || texte), lien);
    return item;
  }

  function afficherTaches(donnees) {
    const taches = [];
    if (donnees.alerte_file) {
      taches.push(tache(donnees.alerte_file, "Voir la file", adresses.file, true));
    }
    if (!donnees.connecte) {
      taches.push(tache("Ta chaîne YouTube n'est pas connectée.", "Connecter", `${adresses.parametres}#youtube`, true));
    }
    if (donnees.analyse.erreur) {
      taches.push(tache("La dernière analyse de VOD a échoué.", "Voir pourquoi", adresses.vod, true));
    }
    if (donnees.analyse.en_cours) {
      taches.push(tache("1 VOD en cours d'analyse", "Suivre", adresses.vod));
    }
    if (donnees.a_trier) {
      taches.push(tache(`${compter(donnees.a_trier, "clip")} à trier`, "Trier", adresses.tri));
    }
    if (donnees.a_creer) {
      taches.push(tache(`${compter(donnees.a_creer, "vidéo")} à créer ou à refaire`, "Ouvrir Export", adresses.export));
    }
    if (donnees.a_publier) {
      taches.push(tache(`${compter(donnees.a_publier, "vidéo")} ${donnees.a_publier > 1 ? "prêtes" : "prête"}, pas encore dans la file`, "Préparer", adresses.export));
    }
    if (donnees.a_programmer) {
      taches.push(tache(`${compter(donnees.a_programmer, "clip")} dans la file, à programmer`, "Programmer", adresses.file));
    }
    if (donnees.stats.nouveau) {
      taches.push(tache("1 résumé de la semaine à lire", "Lire", adresses.stats));
    }
    if (!taches.length) {
      taches.push(tache("Tout est fait. Prochaine étape : un nouveau live.", "Générer des clips", adresses.vod));
    }
    // Un seul bouton plein : la première chose à faire.
    taches[0].querySelector(".bouton").className = "bouton action";
    element("liste-faire").replaceChildren(...taches);
  }

  function tuile(nom, valeur, note) {
    const bloc = creer("div");
    bloc.append(creer("span", nom), creer("strong", valeur));
    if (note) {
      bloc.append(creer("small", note));
    }
    return bloc;
  }

  function afficherChaine(stats) {
    const direct = stats.direct;
    const gain = direct && direct.gagnees !== null
      ? `${direct.gagnees >= 0 ? "+" : ""}${formats.entier(direct.gagnees)} depuis le ${formatCourt.format(new Date(direct.depuis))}`
      : "";
    element("chaine-chiffres").replaceChildren(...(stats.lu ? [
      tuile("Vues", formats.entier(stats.vues), gain),
      tuile("Abonnés", formats.entier(stats.abonnes)),
      tuile("Likes", formats.entier(stats.likes)),
      tuile("Commentaires", formats.entier(stats.commentaires)),
    ] : []));
    const points = (direct?.points || []).map((point) => ({ x: formatCourt.format(new Date(point.t)), y: point.vues, t: Date.parse(point.t) }));
    const trace = element("chaine-courbe");
    trace.hidden = points.length < 3;
    if (points.length >= 3) {
      courbe(trace, { nom: "Vues relevées", points, hauteur: 160 });
    }
    element("chaine-note").textContent = stats.lu
      ? points.length >= 3 ? "Total des vues, à chaque lecture de ta chaîne." : "La courbe des vues apparaît après quelques lectures de ta chaîne."
      : "Connecte ta chaîne pour voir tes vues ici.";
  }

  function remplir(id, items, vide) {
    element(id).replaceChildren(...(items.length ? items : [creer("li", vide, "aide")]));
  }

  let affiche = "";

  function afficher(donnees) {
    // Redessiner sans raison ferait perdre sa place au clavier.
    const contenu = `${new Date().toDateString()} ${JSON.stringify(donnees)}`;
    if (contenu === affiche) {
      return;
    }
    affiche = contenu;
    const { stats } = donnees;
    element("accueil-resume").textContent = stats.chaine ? `Chaîne ${stats.chaine}` : "Tout ce qui attend une action";
    afficherTaches(donnees);
    afficherChaine(stats);
    remplir("liste-sorties", donnees.prochaines.map((sortie) => {
      const item = creer("li");
      const infos = creer("div");
      infos.append(
        creer("strong", sortie.titre),
        creer("small", Dates.phrase(sortie.date) + (sortie.etat === "programme" ? "" : ", pas encore envoyée")),
      );
      item.append(Dates.tuile(sortie.date), infos);
      return item;
    }), "Aucune sortie programmée.");
    remplir("liste-vues", stats.videos.map((video) => {
      const item = creer("li");
      const lien = creer("a", video.titre);
      lien.href = `${adresses.stats}#video=${encodeURIComponent(video.id)}`;
      const vues = creer("span", undefined, "accueil-mesure");
      vues.append(creer("strong", formats.entier(video.vues)), creer("small", video.vues > 1 ? "vues" : "vue"));
      item.append(lien, vues);
      return item;
    }), "Aucune vidéo publique pour l'instant.");
    remplir("liste-lives", donnees.lives.map((live) => {
      const item = creer("li");
      const piste = creer("span", undefined, "barre-piste");
      const barre = creer("span", undefined, "barre-valeur");
      barre.style.width = `${(100 * live.tries) / live.total}%`;
      piste.append(barre);
      const reste = live.total - live.tries;
      item.append(
        creer("strong", live.nom),
        creer("span", reste ? `${live.tries} sur ${live.total} triés` : "✓ Tout trié", reste ? undefined : "fini"),
        piste,
        creer("small", `${compter(live.gardes, "gardé")}, ${compter(live.publies, "envoyé")} sur YouTube`),
      );
      return item;
    }), "Aucun clip pour l'instant.");
  }

  async function lire(adresse, options) {
    const reponse = await fetch(adresse, options);
    if (!reponse.ok) {
      throw new Error(`erreur HTTP ${reponse.status}`);
    }
    return reponse.json();
  }

  async function actualiser() {
    try {
      const donnees = await lire(adresses.url);
      afficher(donnees);
      if (donnees.stats.a_relire) {
        // Un échec n'enlève rien : les derniers chiffres restent affichés.
        await lire(adresses.actualiserUrl, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
        }).then(() => lire(adresses.url)).then(afficher).catch(() => {});
      }
    } catch (erreur) {
      element("accueil-resume").textContent = `Lecture impossible : ${erreur.message}`;
    }
    setTimeout(actualiser, DELAI);
  }

  actualiser();
})();
